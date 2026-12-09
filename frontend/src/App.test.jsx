import { polling } from "./api.js";
import { describe, expect, it } from "vitest";

describe("App", () => {
  it("polls active review states and stops at a terminal result", () => {
    expect(polling({ state: { data: { status: "running" } } })).toBe(3000);
    expect(polling({ state: { data: { status: "completed" } } })).toBe(false);
    expect(
      polling({
        state: {
          data: { status: "completed", publication: { status: "queued" } },
        },
      }),
    ).toBe(3000);
    expect(
      polling({
        state: {
          data: { status: "completed", publication: { status: "reconciling" } },
        },
      }),
    ).toBe(3000);
    expect(
      polling({
        state: {
          data: { status: "completed", publication: { status: "uncertain" } },
        },
      }),
    ).toBe(false);
  });
});
