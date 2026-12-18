import { describe, expect, it } from "vitest";
import { href, parse } from "./router";

describe("routes", () => {
  it("reads a tender and its step from the address", () => {
    expect(parse("#/t/abc123/recap")).toEqual({ name: "tender", id: "abc123", step: "recap" });
  });
  it("opens the summary when the step is missing or unknown", () => {
    expect(parse("#/t/abc123")).toEqual({ name: "tender", id: "abc123", step: "summary" });
    expect(parse("#/t/abc123/nope")).toEqual({ name: "tender", id: "abc123", step: "summary" });
  });
  it("falls back to the list of tenders", () => {
    expect(parse("")).toEqual({ name: "tenders" });
    expect(parse("#/whatever")).toEqual({ name: "tenders" });
  });
  it("opens the people page", () => {
    expect(parse(href({ name: "people" }))).toEqual({ name: "people" });
  });
  it("writes back what it reads", () => {
    const route = { name: "tender", id: "a b", step: "values" } as const;
    expect(parse(href(route))).toEqual(route);
  });
});
