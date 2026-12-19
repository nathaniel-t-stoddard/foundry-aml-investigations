import { LocalOntologyClient } from "./local";
import type { OntologyClient } from "./types";

let instance: OntologyClient | null = null;

/** Local emulator by default; the OSDK client when a Foundry stack is configured. */
export async function getOntologyClient(): Promise<OntologyClient> {
  if (instance) return instance;
  const foundryUrl = process.env.NEXT_PUBLIC_FOUNDRY_URL;
  if (foundryUrl) {
    const { OsdkOntologyClient } = await import("./osdk");
    instance = new OsdkOntologyClient(
      foundryUrl,
      process.env.NEXT_PUBLIC_FOUNDRY_ONTOLOGY_RID ?? "",
      process.env.NEXT_PUBLIC_FOUNDRY_CLIENT_ID ?? "",
      `${window.location.origin}/auth/callback`,
    );
  } else {
    instance = new LocalOntologyClient();
  }
  return instance;
}

export const localClient = new LocalOntologyClient();
