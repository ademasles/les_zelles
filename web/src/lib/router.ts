// Hash routes, so a link to a tender and a step can be shared and works behind any proxy.
import { signal } from "@preact/signals";

export type Step =
  | "summary" | "terms" | "asbestos" | "check" | "recap" | "handover" | "values" | "questions";
// whether to answer first, from the folder; then the joinery lot's pricing, from its CCTP
export const STEPS: Step[] = ["summary", "terms", "asbestos", "check", "recap", "handover", "values", "questions"];

export type Route =
  | { name: "tenders" }
  | { name: "tender"; id: string; step: Step }
  | { name: "kit" }
  | { name: "people" };

export function parse(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] === "t" && parts[1]) {
    const step = (STEPS as string[]).includes(parts[2] ?? "") ? (parts[2] as Step) : "summary";
    return { name: "tender", id: decodeURIComponent(parts[1]), step };
  }
  if (parts[0] === "kit") return { name: "kit" };
  if (parts[0] === "people") return { name: "people" };
  return { name: "tenders" };
}

export function href(route: Route): string {
  switch (route.name) {
    case "tender":
      return `#/t/${encodeURIComponent(route.id)}/${route.step}`;
    case "kit":
      return "#/kit";
    case "people":
      return "#/people";
    default:
      return "#/";
  }
}

// (outside a browser, in unit tests, there is no address to follow)
export const route = signal<Route>(parse(globalThis.location?.hash ?? ""));
globalThis.addEventListener?.("hashchange", () => {
  route.value = parse(location.hash);
});

export function go(next: Route): void {
  location.hash = href(next);
}
