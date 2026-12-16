// The state of a recap line: a mark and a word, so it reads without colour too.
import { Check, CornerLeftUp, Pencil, Plus, X, type LucideIcon } from "lucide-preact";
import { say, t } from "../lib/i18n";
import "./Mark.css";

export type LineState = "check" | "kept" | "fixed" | "removed" | "added" | "inherited";

const WORDS: Record<LineState, string> = {
  check: say("To check"),
  kept: say("Kept"),
  fixed: say("Corrected"),
  removed: say("Removed"),
  added: say("Added"),
  inherited: say("Inherited"),
};

/** "To check" is the only state drawn as a filled square: it is the one that needs a person. */
const ICONS: Record<Exclude<LineState, "check">, LucideIcon> = {
  kept: Check,
  fixed: Pencil,
  removed: X,
  added: Plus,
  inherited: CornerLeftUp,
};

export function Mark({ state, quiet = false }: { state: LineState; quiet?: boolean }) {
  return (
    <span class={`mark mark-${state} ${quiet ? "mark-quiet" : ""}`}>
      <span class="mark-glyph" aria-hidden="true">{state === "check" ? <CheckSquare /> : <Glyph icon={ICONS[state]} />}</span>
      <span class={quiet ? "visually-hidden" : ""}>{t(WORDS[state])}</span>
    </span>
  );
}

export function Kbd({ keys }: { keys: string }) {
  return <kbd class="kbd">{keys}</kbd>;
}

function Glyph({ icon: Icon }: { icon: LucideIcon }) {
  return <Icon size={12} strokeWidth={2.25} />;
}

/** A filled square with a question mark cut out: drawn, not typed. */
function CheckSquare() {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
      <path d="M4.3 4.4a1.75 1.75 0 1 1 2.4 1.6c-.45.2-.7.55-.7 1v.3" />
      <path d="M6 9.2v.05" />
    </svg>
  );
}
