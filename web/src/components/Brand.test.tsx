import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import backdrop from "../assets/backdrop.svg?raw";
import { Brand } from "./Brand";

describe("Brand", () => {
  it("shows the mark and the Vi + Sight wordmark under one label", () => {
    const { container } = render(<Brand size={36} />);
    expect(screen.getByLabelText("ViSight")).toBeInTheDocument();
    expect(container.querySelector("img")).toHaveAttribute("alt", "");
    expect(container.querySelector(".brand-vi")).toHaveTextContent("Vi");
    expect(container.querySelector(".brand-sight")).toHaveTextContent("Sight");
  });

  it("shows only the mark without the wordmark", () => {
    const { container } = render(<Brand wordmark={false} />);
    expect(container.querySelector("img")).toBeInTheDocument();
    expect(container.querySelector(".brand-word")).toBeNull();
    expect(container).not.toHaveTextContent("Sight");
  });
});

describe("backdrop.svg", () => {
  it("is small, self-contained and has no text", () => {
    expect(new Blob([backdrop]).size).toBeLessThan(40 * 1024);
    expect(backdrop).not.toContain("data:");
    expect(backdrop).not.toContain("<text");
    expect(backdrop).toContain('viewBox="0 0 1600 1000"');
  });
});
