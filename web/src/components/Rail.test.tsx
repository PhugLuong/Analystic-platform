import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Rail } from "./Rail";

describe("Rail", () => {
  it("shows exactly the six specified destinations", () => {
    render(<Rail wid="a" screen="data" />);

    for (const name of ["ViSight", "Workspace mới", "Nguồn dữ liệu", "Model View", "Page View", "Tri thức"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    expect(screen.queryByLabelText("Đánh giá")).not.toBeInTheDocument();
  });

  it("preserves the session in screen links and marks the current screen", () => {
    render(<Rail wid="a" sid="b" screen="model" />);

    expect(screen.getByRole("link", { name: "Model View" })).toHaveAttribute("href", "#/w/a/s/b/model");
    expect(screen.getByRole("link", { name: "Model View" })).toHaveAttribute("aria-current", "page");
  });

  it("disables workspace screens when there is no workspace", () => {
    render(<Rail />);

    for (const name of ["Nguồn dữ liệu", "Model View", "Page View", "Tri thức"]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }
  });
});
