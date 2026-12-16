// Every pairing of text and ground the interface uses passes WCAG 2.2 AA.
import { describe, expect, it } from "vitest";
import css from "../styles/tokens.css?raw";

const token = (name: string): string => {
  const found = css.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, "i"));
  if (!found?.[1]) throw new Error(`no colour token --${name}`);
  return found[1];
};

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

describe("colour tokens", () => {
  const grounds = ["paper", "surface", "sunk"];
  const texts = ["ink", "ink-2", "ink-3", "check", "kept", "fixed", "removed", "danger"];

  for (const ground of grounds)
    for (const text of texts)
      it(`${text} on ${ground} reads at 4.5:1 or more`, () => {
        expect(contrast(token(text), token(ground))).toBeGreaterThanOrEqual(4.5);
      });

  it("the signal colour reads on its own tint, and white reads on it", () => {
    expect(contrast(token("check"), token("check-bg"))).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#ffffff", token("check"))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token("kept"), token("kept-bg"))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token("fixed"), token("fixed-bg"))).toBeGreaterThanOrEqual(4.5);
  });

  it("field borders and the focus ring stand out at 3:1 or more", () => {
    expect(contrast(token("rule-strong"), token("surface"))).toBeGreaterThanOrEqual(3);
    expect(contrast(token("focus"), token("paper"))).toBeGreaterThanOrEqual(3);
  });
});
