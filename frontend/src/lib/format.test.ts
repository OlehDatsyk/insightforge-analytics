import { describe, expect, it } from "vitest";
import { formatBytes, formatCell, formatValue, plural, tickFormat, timeAgo } from "./format";

describe("formatValue", () => {
  it.each([
    [1234.5, "number", "1,234.50"],
    [1234, "number", "1,234"],
    [-0.004, "number", "-0.004"],
    [13.592, "percent", "13.6%"],
    [0, "percent", "0.0%"],
    [2.5e18, "number", "2.50e+18"],
    [null, "number", "–"],
    ["Jul 2025", "date", "Jul 2025"],
    // Whole numbers beyond 2^53 arrive as text and must not be rounded.
    ["9007199254740993", "integer", "9007199254740993"],
  ] as const)("writes %s as %s", (value, kind, text) => expect(formatValue(value, kind)).toBe(text));
});

it("shows cells without rounding", () => {
  expect(formatCell(0.123456789)).toBe("0.123456789");
  expect(formatCell(1234567.891)).toBe("1,234,567.891");
  expect(formatCell(null)).toBe("");
});

it("uses one style of label per axis", () => {
  expect([6000, 12000].map(tickFormat([18000]))).toEqual(["6K", "12K"]);
  expect([6000, 8000].map(tickFormat([9000]))).toEqual(["6,000", "8,000"]);
  expect([0.25, 0.5].map(tickFormat([0.9]))).toEqual(["0.25", "0.5"]);
});

it("writes sizes, counts and times", () => {
  expect(formatBytes(25 * 1024 * 1024)).toBe("25.0 MB");
  expect(plural(1, "row")).toBe("1 row");
  expect(plural(5416, "row")).toBe("5,416 rows");
  const now = Date.parse("2026-01-10T12:00:00Z");
  expect(timeAgo("2026-01-10T11:59:50Z", now)).toBe("just now");
  expect(timeAgo("2026-01-10T09:00:00Z", now)).toBe("3 hours ago");
  expect(timeAgo("2026-01-09T12:00:00Z", now)).toBe("yesterday");
});
