"""In-process full Nexus stack for E2E tests (S4b Task 8): no docker, no network, no live LLM.

The **real** services run in one event loop and talk HTTP to each other through one host-routing
ASGI transport (the ``Router`` pattern of ``apps/orchestrator/tests/orch_testkit.py``, here
routing to real apps instead of test doubles):

- the Context Service (``nexus_context_service.main.create_app``) on a temp Relate store;
- the orchestrator (``nexus_orchestrator.main.create_app``) on a temp SQLite file;
- one ``create_agent_app`` per enabled agent (SIGINT, GEOINT, Analysis), each on its own temp
  SQLite file, reading the committed agent manifests and fixtures.

Only the LLM is replaced: each agent gets the provider the test passes (``scripted`` canned
outputs, or a replay provider), wrapped in a capturing proxy that keeps every ``input_data``.
Bearer tokens and the task-grant secret come from :data:`ENV`, a fixed test environment fed to
the services' own loaders (``load_token_registry``); the grant secret is the non-secret dev value
compose uses.

Usage (inside an async test)::

    async with stack(tmp_path, providers={SIG: scripted([sigint_output]), ...}) as s:
        inv = await run_investigation(s, "baseline-corroboration")
        s.prompt_inputs(AgentId.ANALYSIS)        # what the analysis model was given
        await s.graph("MATCH (a:Assessment) RETURN a.id AS id")

:func:`context_only` starts the Context Service alone (same env, tokens and grant secret) and
returns a :class:`CsHandle` with per-caller HTTP clients; ``scripts/record_replay.py --agent
analysis-agent`` drives the specialists and analysis pipelines against it directly.

Not a CLI: import it from tests (``tests/e2e/conftest.py`` puts ``scripts/`` on ``sys.path``).
"""

from __future__ import annotations

import asyncio
import contextvars
import copy
import inspect
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from opentelemetry.sdk.trace import ReadableSpan
from pydantic import BaseModel

from nexus_analysis.settings import AnalysisSettings
from nexus_analysis.spec import ANALYSIS
from nexus_context_service.main import create_app as create_context_service
from nexus_context_service.settings import ContextServiceSettings
from nexus_context_service.settings import load_token_registry as cs_token_registry
from nexus_contracts.a2a.task import TaskRequest, TaskUsage
from nexus_contracts.api.investigations import Investigation
from nexus_contracts.common import AgentId, LlmMode
from nexus_geoint.settings import GeointSettings
from nexus_geoint.spec import GEOINT
from nexus_orchestrator.main import create_app as create_orchestrator
from nexus_orchestrator.settings import OrchestratorSettings
from nexus_shared.agent.app import create_agent_app
from nexus_shared.agent.context_client import ContextServiceClient
from nexus_shared.agent.runner import TaskRunner
from nexus_shared.agent.settings import AgentSettings
from nexus_shared.agent.settings import load_token_registry as agent_token_registry
from nexus_shared.agent.spec import AgentSpec
from nexus_shared.llm import LLMOutputInvalidError, LLMProvider, LLMResult
from nexus_shared.llm.schema import OutputParseError, parse_output
from nexus_shared.security import ORCHESTRATOR, token_env_var
from nexus_shared.telemetry import build_tracer_provider
from nexus_shared.testing import InMemorySpanExporter
from nexus_sigint.settings import SigintSettings
from nexus_sigint.spec import SIGINT

__all__ = [
    "ENV",
    "GRANT_SECRET",
    "TOKENS",
    "CapturingProvider",
    "CsHandle",
    "Stack",
    "analysis_output",
    "context_only",
    "geoint_output",
    "run_investigation",
    "scripted",
    "sigint_output",
    "stack",
    "wait_until",
]

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = REPO_ROOT / "data"

SIG, GEO, ANA = AgentId.SIGINT, AgentId.GEOINT, AgentId.ANALYSIS
CONTEXT_SERVICE = "context-service"

# Test-only bearer tokens (>= 32 chars), one per caller, and the dev grant secret (S4b FR-352).
TOKENS: dict[str, str] = {
    ORCHESTRATOR: "e2e-orchestrator-token-" + "o" * 16,
    SIG.value: "e2e-sigint-agent-token-" + "s" * 16,
    GEO.value: "e2e-geoint-agent-token-" + "g" * 16,
    ANA.value: "e2e-analysis-agent-token-" + "a" * 16,
    CONTEXT_SERVICE: "e2e-context-service-token-" + "c" * 16,
}
GRANT_SECRET = "nexus-dev-task-grant-secret-not-for-prod"
ENV: dict[str, str] = {
    **{token_env_var(caller): token for caller, token in TOKENS.items()},
    "NEXUS_TASK_GRANT_SECRET": GRANT_SECRET,
}

HOSTS: dict[str, str] = {
    CONTEXT_SERVICE: "context-service.test",
    ORCHESTRATOR: "orchestrator.test",
    SIG.value: "sigint.test",
    GEO.value: "geoint.test",
    ANA.value: "analysis.test",
}
_AGENTS: dict[AgentId, tuple[AgentSpec, type[AgentSettings]]] = {
    SIG: (SIGINT, SigintSettings),
    GEO: (GEOINT, GeointSettings),
    ANA: (ANALYSIS, AnalysisSettings),
}

# Fast orchestrator timings (as orch_testkit.make_settings); the domain defaults (deadlines,
# budgets, min analysis tokens) stay as shipped. ``settings_overrides`` replaces any of these.
_ORCHESTRATOR_TIMINGS: dict[str, Any] = {
    "nexus_max_concurrent_investigations": 10,
    "leader_heartbeat_seconds": 0.05,
    "leader_stale_seconds": 0.3,
    "leader_wait_seconds": 0.3,
    "leader_poll_seconds": 0.02,
    "context_retry_interval_seconds": 0.1,
    "sse_heartbeat_seconds": 0.2,
    "context_service_timeout_seconds": 10.0,
    "health_probe_timeout_seconds": 2.0,
    "poll_interval_seconds": 0.05,
    "poll_jitter_ratio": 0.0,
    "dispatch_backoff_seconds": 0.01,
    "dispatch_timeout_seconds": 10.0,
    "poll_connect_timeout_seconds": 2.0,
    "poll_read_timeout_seconds": 10.0,
    "agent_card_refresh_seconds": 0.2,
}


# -- scripted providers ---------------------------------------------------------------------------

Response = BaseModel | Mapping[str, Any] | Callable[[dict[str, Any]], Any] | BaseException


class ScriptedProvider:
    """Canned structured outputs, one per call, in order; the last one repeats.

    A response is a pydantic model or a dict (validated against the call's output schema like a
    real provider's output: a mismatch is ``LLMOutputInvalidError``, i.e. the repair path), a
    callable of ``input_data`` returning one of those (it may be ``async``, e.g. to block), or an
    exception instance, which is raised."""

    def __init__(self, responses: Sequence[Response], *, usage: tuple[int, int]) -> None:
        if not responses:
            raise ValueError("scripted() needs at least one response")
        self.responses = list(responses)
        self.usage = usage
        self.model_id = "scripted-model"

    async def generate_structured(
        self, *, input_data: dict[str, Any], output_schema: type[BaseModel], **_: Any
    ) -> LLMResult:
        item: Any = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, BaseException):
            raise item
        if callable(item) and not isinstance(item, BaseModel):
            item = item(input_data)
            if inspect.isawaitable(item):
                item = await item
        if isinstance(item, BaseModel):
            item = item.model_dump(mode="json")
        usage = TaskUsage(input_tokens=self.usage[0], output_tokens=self.usage[1], llm_calls=1)
        try:
            output = parse_output(output_schema, item)
        except OutputParseError as exc:
            raise LLMOutputInvalidError(
                exc.reason, usage=usage, model_id=self.model_id, raw_response=exc.raw
            ) from None
        return LLMResult(output=output, usage=usage, model_id=self.model_id, latency_ms=1)


def scripted(outputs: Sequence[Response], *, usage: tuple[int, int] = (100, 50)) -> LLMProvider:
    """A provider returning ``outputs`` in order (see :class:`ScriptedProvider`); each call
    reports ``usage`` as ``(input_tokens, output_tokens)``."""
    return ScriptedProvider(outputs, usage=usage)  # type: ignore[return-value]


def _label_all(input_data: dict[str, Any], label: str, statement: str) -> dict[str, Any]:
    return {
        "classifications": [
            {
                "candidate_id": c["candidate_id"],
                "pattern_label": label,
                "confidence": 0.8,
                "statement": statement,
                "reasoning_summary": "Scripted test output.",
            }
            for c in input_data["candidates"]
        ]
    }


def sigint_output(input_data: dict[str, Any]) -> dict[str, Any]:
    """SIGINT: every candidate labelled ``RECURRING_CONTACT``."""
    return _label_all(input_data, "RECURRING_CONTACT", "Repeated contacts were observed.")


def geoint_output(input_data: dict[str, Any]) -> dict[str, Any]:
    """GEOINT: every candidate labelled ``CO_LOCATION``."""
    return _label_all(input_data, "CO_LOCATION", "The subjects were observed together.")


def analysis_output(input_data: dict[str, Any]) -> dict[str, Any]:
    """Analysis: one conclusion citing every finding alias, one ``CORROBORATES`` edge F1–F2."""
    aliases = [f["alias"] for f in input_data["findings"]]
    edges = (
        [{"type": "CORROBORATES", "source": aliases[0], "target": aliases[1]}]
        if len(aliases) >= 2
        else []
    )
    return {
        "summary": "Scripted assessment over the committed findings.",
        "conclusions": [
            {
                "statement": "The reported findings describe one consistent pattern.",
                "kind": "INFERENCE",
                "confidence": 0.5,
                "confidence_band": "MODERATE",
                "supporting_findings": aliases,
                "limitations": ["Synthetic data only."],
            }
        ],
        "contradictions": [],
        "information_gaps": ["No independent third source."],
        "follow_up_questions": ["Is there later reporting?"],
        "proposed_edges": edges,
    }


class CapturingProvider:
    """Wraps a provider and keeps a deep copy of every call's ``input_data``. Has no ``aclose``:
    the agent app never closes it (it outlives an agent restart); :func:`stack` closes the
    wrapped provider at teardown."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.inputs: list[dict[str, Any]] = []

    async def generate_structured(self, **kwargs: Any) -> LLMResult:
        self.inputs.append(copy.deepcopy(kwargs["input_data"]))
        return await self.inner.generate_structured(**kwargs)


# -- transport, log and service tagging -----------------------------------------------------------

# Which service the running code belongs to. Set while a service handles a request (and inherited
# by the asyncio tasks it starts, e.g. an agent's task run), so log records can be told apart.
_SERVICE: contextvars.ContextVar[str | None] = contextvars.ContextVar("nexus_e2e_service")


class _Tagged:
    """ASGI wrapper setting :data:`_SERVICE` for the duration of each call into ``app``."""

    def __init__(self, app: FastAPI, service: str) -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        token = _SERVICE.set(self.service)
        try:
            await self.app(scope, receive, send)
        finally:
            _SERVICE.reset(token)


class Router(httpx.AsyncBaseTransport):
    """Routes each request by host to that service's ASGI app; a host that is unmounted or
    marked down is a connect error (a stopped container). Logs ``(host, method, path, body)``."""

    def __init__(self) -> None:
        self.transports: dict[str, httpx.ASGITransport] = {}
        self.down: set[str] = set()
        self.log: list[tuple[str, str, str, bytes]] = []

    def mount(self, service: str, app: FastAPI) -> None:
        tagged = _Tagged(app, service)
        self.transports[HOSTS[service]] = httpx.ASGITransport(
            app=tagged, raise_app_exceptions=False
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host in self.down or host not in self.transports:
            raise httpx.ConnectError(f"{host} is down (in-process stack)", request=request)
        self.log.append((host, request.method, request.url.path, request.content))
        return await self.transports[host].handle_async_request(request)


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[tuple[str | None, logging.LogRecord]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append((_SERVICE.get(None), record))


# -- the stack ------------------------------------------------------------------------------------


@dataclass
class _AgentNode:
    agent: AgentId
    settings: AgentSettings
    provider: CapturingProvider
    exporter: InMemorySpanExporter
    app: FastAPI | None = None
    exits: AsyncExitStack = field(default_factory=AsyncExitStack)


@dataclass
class Stack:
    client: httpx.AsyncClient  # orchestrator API (frontend view: no auth)
    cs: httpx.AsyncClient  # Context Service, orchestrator bearer token by default
    router: Router
    context_service: FastAPI
    orchestrator: FastAPI
    agents: dict[AgentId, _AgentNode]
    _logs: _Capture

    def runner(self, agent: AgentId) -> TaskRunner:
        return self._node(agent).app.state.runner  # type: ignore[union-attr]

    def log_records(self, agent: AgentId) -> list[logging.LogRecord]:
        """Records logged while running ``agent``'s code (requests and the task runs they
        start); calls it makes into the Context Service are logged as the Context Service."""
        return [r for service, r in self._logs.records if service == agent.value]

    def spans(self, agent: AgentId) -> list[ReadableSpan]:
        return list(self._node(agent).exporter.get_finished_spans())

    def prompt_inputs(self, agent: AgentId) -> list[dict[str, Any]]:
        return list(self._node(agent).provider.inputs)

    def task_requests(self, agent: AgentId) -> list[TaskRequest]:
        """``POST /v1/tasks`` bodies the orchestrator sent ``agent``, one per ``(task_id,
        attempt)`` in first-sent order (a byte-identical re-POST is not listed twice)."""
        host = HOSTS[agent.value]
        seen: dict[tuple[str, int], TaskRequest] = {}
        for h, method, path, body in self.router.log:
            if (h, method, path) == (host, "POST", "/v1/tasks"):
                request = TaskRequest.model_validate_json(body)
                seen.setdefault((request.task_id, request.attempt), request)
        return list(seen.values())

    async def graph(self, cypher: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        """Read the Context Service graph directly (its lane is the only store connection)."""
        lane = self.context_service.state.lane
        return await lane.run(
            "e2e.read",
            lambda conn: [dict(r) for r in conn.execute(cypher, dict(params or {})).fetchall()],
        )

    async def restart(self, agent: AgentId) -> None:
        """Stop ``agent`` (in-flight runs cancelled, rows left WORKING) and start a fresh app on
        the same SQLite file and provider: its boot sweep reports ``agent_restarted``. The host
        is a connect error in between."""
        node = self._node(agent)
        self.router.down.add(HOSTS[agent.value])
        try:
            await node.exits.aclose()
            node.exits = AsyncExitStack()
            await _start_agent(node, self.router)
        finally:
            self.router.down.discard(HOSTS[agent.value])

    def _node(self, agent: AgentId) -> _AgentNode:
        node = self.agents.get(agent)
        if node is None or node.app is None:
            raise KeyError(f"{agent.value} is not running in this stack")
        return node


async def _enter_tagged(exits: AsyncExitStack, app: FastAPI, service: str) -> None:
    token = _SERVICE.set(service)
    try:
        await exits.enter_async_context(app.router.lifespan_context(app))
    finally:
        _SERVICE.reset(token)


async def _start_agent(node: _AgentNode, router: Router) -> None:
    spec, _ = _AGENTS[node.agent]
    node.app = create_agent_app(
        spec,
        node.settings,
        token_registry=agent_token_registry(ENV),
        provider=node.provider,  # type: ignore[arg-type]
        context_transport=router,
        span_exporter=node.exporter,
    )
    await _enter_tagged(node.exits, node.app, node.agent.value)
    router.mount(node.agent.value, node.app)


def _agent_settings(agent: AgentId, tmp: Path) -> AgentSettings:
    _, settings_cls = _AGENTS[agent]
    return settings_cls(
        service_token=TOKENS[agent.value],
        sqlite_path=tmp / f"{agent.value}.sqlite",
        context_service_url=f"http://{HOSTS[CONTEXT_SERVICE]}",
        agent_manifests_dir=DATA / "agent-manifests",
        fixtures_dir=DATA / "fixtures",
        nexus_llm_mode=LlmMode.REPLAY,  # mode label only: the injected provider is what runs
        replay_dir=DATA / "replay",
        context_backoff_seconds=0.05,
    )


@asynccontextmanager
async def stack(
    tmp: Path,
    *,
    providers: Mapping[AgentId, LLMProvider],
    enabled: Sequence[AgentId] = (SIG, GEO, ANA),
    settings_overrides: Mapping[str, Any] | None = None,
) -> AsyncIterator[Stack]:
    """Start the Context Service, the ``enabled`` agents and the orchestrator in process.

    ``providers`` needs an entry per enabled agent. ``settings_overrides`` are orchestrator
    settings (e.g. ``nexus_max_tokens_per_investigation``). Shutdown runs in reverse order:
    orchestrator, agents, Context Service."""
    missing = [a.value for a in enabled if a not in providers]
    if missing:
        raise ValueError(f"no provider for enabled agent(s) {missing}")

    capture = _Capture()
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(capture)
    if old_level > logging.INFO:  # INFO records (e.g. "task finished") must reach the handler
        root.setLevel(logging.INFO)

    router = Router()
    async with AsyncExitStack() as exits:
        exits.callback(root.setLevel, old_level)
        exits.callback(root.removeHandler, capture)

        cs_app = await _start_context_service(exits, tmp, router)

        nodes: dict[AgentId, _AgentNode] = {}
        for agent in enabled:
            node = _AgentNode(
                agent=agent,
                settings=_agent_settings(agent, tmp),
                provider=CapturingProvider(providers[agent]),
                exporter=InMemorySpanExporter(),
            )
            nodes[agent] = node
            exits.push_async_callback(_close_provider, providers[agent])
            exits.push_async_callback(lambda n=node: n.exits.aclose())
            await _start_agent(node, router)

        values: dict[str, Any] = {
            "service_token": TOKENS[ORCHESTRATOR],
            "sqlite_path": tmp / "orchestrator.sqlite",
            "context_service_url": f"http://{HOSTS[CONTEXT_SERVICE]}",
            "scenarios_dir": DATA / "scenarios",
            "nexus_enabled_agents": tuple(enabled),
            "nexus_agent_urls": {a: f"http://{HOSTS[a.value]}" for a in enabled},
            "task_grant_secret": ENV["NEXUS_TASK_GRANT_SECRET"],
            **_ORCHESTRATOR_TIMINGS,
            **(settings_overrides or {}),
        }
        orch_settings = OrchestratorSettings(**values)
        orch_app = create_orchestrator(
            orch_settings,
            router,
            agent_transport=router,
            tracer_provider=build_tracer_provider(orch_settings, InMemorySpanExporter()),
        )
        await _enter_tagged(exits, orch_app, ORCHESTRATOR)
        router.mount(ORCHESTRATOR, orch_app)

        client = await exits.enter_async_context(
            httpx.AsyncClient(transport=router, base_url=f"http://{HOSTS[ORCHESTRATOR]}")
        )
        cs = await exits.enter_async_context(
            httpx.AsyncClient(
                transport=router,
                base_url=f"http://{HOSTS[CONTEXT_SERVICE]}",
                headers={"Authorization": f"Bearer {TOKENS[ORCHESTRATOR]}"},
            )
        )
        yield Stack(
            client=client,
            cs=cs,
            router=router,
            context_service=cs_app,
            orchestrator=orch_app,
            agents=nodes,
            _logs=capture,
        )


async def _start_context_service(exits: AsyncExitStack, tmp: Path, router: Router) -> FastAPI:
    """The real Context Service on a temp Relate store, mounted on ``router``; its lifespan is
    closed by ``exits``."""
    cs_settings = ContextServiceSettings(
        service_token=TOKENS[CONTEXT_SERVICE],
        relate_store_path=tmp / "relate-store",
        task_grant_secret=ENV["NEXUS_TASK_GRANT_SECRET"],
    )
    cs_app = create_context_service(
        cs_settings,
        token_registry=cs_token_registry(ENV),
        span_exporter=InMemorySpanExporter(),
    )
    await _enter_tagged(exits, cs_app, CONTEXT_SERVICE)
    router.mount(CONTEXT_SERVICE, cs_app)
    return cs_app


@dataclass
class CsHandle:
    """A Context Service started alone by :func:`context_only`. Clients it hands out are closed
    with it. Use as ``async with await context_only(tmp) as cs:`` or call :meth:`aclose`."""

    app: FastAPI
    router: Router
    _exits: AsyncExitStack

    @property
    def base_url(self) -> str:
        return f"http://{HOSTS[CONTEXT_SERVICE]}"

    def client(self, caller: str, headers: Mapping[str, str] | None = None) -> httpx.AsyncClient:
        """A raw HTTP client authenticated as ``caller`` (an ``AgentId`` value or
        ``orchestrator``), with extra default ``headers``."""
        http = httpx.AsyncClient(
            transport=self.router,
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {TOKENS[caller]}", **(headers or {})},
        )
        self._exits.push_async_callback(http.aclose)
        return http

    def agent_client(self, agent: AgentId) -> ContextServiceClient:
        """The agent runtime's own Context Service client, as ``agent``."""
        client = ContextServiceClient(
            self.base_url, TOKENS[agent.value], transport=self.router, backoff_s=0.05
        )
        self._exits.push_async_callback(client.aclose)
        return client

    async def aclose(self) -> None:
        await self._exits.aclose()

    async def __aenter__(self) -> CsHandle:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()


async def context_only(tmp: Path) -> CsHandle:
    """Start only the Context Service (no orchestrator, no agents) on a store under ``tmp``,
    with the same tokens and grant secret as :func:`stack`."""
    exits = AsyncExitStack()
    router = Router()
    try:
        app = await _start_context_service(exits, tmp, router)
    except BaseException:
        await exits.aclose()
        raise
    return CsHandle(app=app, router=router, _exits=exits)


async def _close_provider(provider: LLMProvider) -> None:
    aclose = getattr(provider, "aclose", None)
    if aclose is not None:
        await aclose()


# -- driving it -----------------------------------------------------------------------------------


async def wait_until(
    predicate: Callable[[], Awaitable[bool]], timeout: float = 60.0, interval: float = 0.05
) -> None:
    """Poll an async predicate until it holds; ``AssertionError`` after ``timeout`` seconds."""
    end = time.monotonic() + timeout
    while not await predicate():
        if time.monotonic() > end:
            raise AssertionError(f"condition not met within {timeout} s")
        await asyncio.sleep(interval)


async def run_investigation(
    stack: Stack,
    scenario_id: str,
    *,
    timeout_s: float = 60,
    investigation_id: str | None = None,
) -> Investigation:
    """Create an investigation of ``scenario_id`` (or follow ``investigation_id``, one already
    created) and wait until it is terminal; returns its final view."""
    if investigation_id is None:
        r = await stack.client.post("/api/v1/investigations", json={"scenario_id": scenario_id})
        if r.status_code != 201:
            raise AssertionError(f"create failed: {r.status_code} {r.text}")
        investigation_id = r.json()["id"]
    last: list[Investigation] = []

    async def terminal() -> bool:
        r = await stack.client.get(f"/api/v1/investigations/{investigation_id}")
        r.raise_for_status()
        last[:] = [Investigation.model_validate(r.json())]
        return last[0].status.is_terminal

    try:
        await wait_until(terminal, timeout_s)
    except AssertionError:
        status = last[0].status.value if last else "unknown"
        raise AssertionError(
            f"investigation {investigation_id} not terminal within {timeout_s} s (last {status})"
        ) from None
    return last[0]
