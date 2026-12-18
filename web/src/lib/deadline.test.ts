import { describe, expect, it } from "vitest";
import { day, daysLeft } from "./deadline";

describe("days left to a deadline", () => {
  const now = new Date(2027, 0, 5, 18, 30);
  it("counts whole days from today, whatever the hour", () => {
    expect(daysLeft("2027-01-15 12:00", now)).toBe(10);
    expect(daysLeft("2027-01-06", now)).toBe(1);
    expect(daysLeft("2027-01-05 09:00", now)).toBe(0);
  });
  it("is negative once the deadline has passed", () => {
    expect(daysLeft("2027-01-02 12:00", now)).toBe(-3);
  });
  it("says nothing of a date it cannot read", () => {
    expect(daysLeft("soon", now)).toBeNull();
  });
});

describe("a day as a sentence gives it", () => {
  it("names the weekday of a full date", () => {
    const said = day("2027-01-08 10:00", "en-GB");
    expect(said).toMatch(/^Friday,? 8 January 2027/);
    expect(said).toContain("10:00");
  });
  it("leaves out the year the documents leave out", () => {
    const said = day("--01-12 14:00", "fr-FR");
    expect(said).toMatch(/^12 janvier/);
    expect(said).toContain("14:00");
    expect(said).not.toContain("2000");
    expect(day("--12-15", "en-GB")).toBe("15 December");
  });
});
