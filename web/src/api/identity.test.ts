import { describe, expect, it } from "vitest";
import { workspaceIdentity } from "./identity";
import type { WorkspaceSchema } from "./types";

const base: WorkspaceSchema = {
  dataset: "olist", conventions_vi: [], tables: [], foreign_keys: [], workspace_id: "olist", readonly: true,
  edited: { tables: [], columns: [] },
};

describe("workspaceIdentity", () => {
  it("prefers the display name of a sample", () => {
    expect(workspaceIdentity("olist", { ...base, display_name: "Olist — thương mại điện tử Brazil" }))
      .toEqual({ id: "olist", name: "Olist — thương mại điện tử Brazil", origin: "sample" });
  });

  it("falls back to the dataset name and marks uploads", () => {
    expect(workspaceIdentity("ws_1", { ...base, dataset: "Bán hàng", readonly: false }))
      .toEqual({ id: "ws_1", name: "Bán hàng", origin: "upload" });
  });
});
