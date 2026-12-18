import { describe, expect, it } from "vitest";
import { daysLeft } from "./deadline";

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
