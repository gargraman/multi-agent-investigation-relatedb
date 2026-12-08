import { ApiError } from "@/api/client";

/** Anything thrown by a request, as an ApiError that ProblemAlert can render. */
export function asApiError(err: unknown): ApiError {
  return err instanceof ApiError
    ? err
    : new ApiError({ type: "about:blank", title: "Unexpected error", status: 0, detail: String(err) });
}
