import type { WorkspaceIdentity, WorkspaceSchema } from "./types";

/** Identity shown in the top bar: the friendly display name when the server provides one. */
export function workspaceIdentity(wid: string, schema: WorkspaceSchema): WorkspaceIdentity {
  return { id: wid, name: schema.display_name || schema.dataset, origin: schema.readonly ? "sample" : "upload" };
}
