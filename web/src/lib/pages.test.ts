import { describe, expect, it } from "vitest";
import { spans } from "./pages";

describe("spans", () => {
  it("writes runs of pages as ranges", () => {
    expect(spans([3, 5, 6, 7, 8, 9, 12])).toBe("3, 5-9, 12");
    expect(spans([4])).toBe("4");
    expect(spans([])).toBe("");
  });
});
