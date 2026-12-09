import type { ScenarioEntity } from "@/api/types";

/** The scenario's display name for an entity id, or the id itself when the template does not know it. */
export function entityName(entities: readonly ScenarioEntity[], id: string): string {
  return entities.find((e) => e.id === id)?.display_name ?? id;
}
