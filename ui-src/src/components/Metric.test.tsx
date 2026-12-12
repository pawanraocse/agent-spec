import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Metric } from "./Metric";

describe("Metric", () => {
  it("badges only figures less certain than a measurement", () => {
    const { unmount } = render(<Metric label="Runs" value={3} provenance="estimated" />);
    expect(screen.getByText("Estimated")).toBeTruthy();
    unmount();
    render(<Metric label="Runs" value={3} provenance="measured" />);
    expect(screen.queryByText("Measured")).toBeNull();
  });
});
