import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChartView } from "../components/ChartView";
import { thumbnailCache } from "./thumbnailCache";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

describe("thumbnailCache", () => {
  afterEach(() => thumbnailCache.clear());

  it("keeps two sessions that both have kq_1 apart", () => {
    thumbnailCache.set("s1/kq_1", "data:a"); thumbnailCache.set("s2/kq_1", "data:b");
    expect(thumbnailCache.get("s1/kq_1")).toBe("data:a");
    expect(thumbnailCache.get("s2/kq_1")).toBe("data:b");
  });

  it("is emptied by clear and tells subscribers", () => {
    thumbnailCache.set("s1/kq_1", "data:a");
    const listener = vi.fn(); const stop = thumbnailCache.subscribe(listener);
    thumbnailCache.clear(); stop();
    expect(thumbnailCache.get("s1/kq_1")).toBeUndefined();
    expect(listener).toHaveBeenCalled();
  });
});

describe("ChartView and the thumbnail cache", () => {
  afterEach(() => thumbnailCache.clear());
  const spec = { mark: "bar" } as never;

  it("writes only when it is given a thumbnailKey", async () => {
    const listener = vi.fn(); const stop = thumbnailCache.subscribe(listener);
    render(<ChartView id="kq_9" spec={spec} onView={() => undefined} />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(listener).not.toHaveBeenCalled();
    expect(thumbnailCache.get("kq_9")).toBeUndefined();
    render(<ChartView id="kq_1" spec={spec} onView={() => undefined} thumbnailKey="s1/kq_1" />);
    await waitFor(() => expect(thumbnailCache.get("s1/kq_1")).toBe("data:image/png;base64,x"));
    stop();
  });
});
