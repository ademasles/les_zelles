import type { RecapCounts } from "../lib/api";
import { t } from "../lib/i18n";
import "./Tape.css";

type Part = { key: "kept" | "fixed" | "removed" | "check" | "open"; n: number };

/** The recap as a measuring tape: one graduation per line, coloured by
 *  where the line stands. It is the one picture on the workspace. */
export function Tape({ counts }: { counts: RecapCounts }) {
  const total = Math.max(counts.drafted + counts.added, 1);
  const parts: Part[] = [
    { key: "kept", n: counts.kept },
    { key: "fixed", n: counts.edited + counts.added },
    { key: "removed", n: counts.removed },
    { key: "check", n: counts.to_check },
  ];
  const used = parts.reduce((s, p) => s + p.n, 0);
  parts.push({ key: "open", n: Math.max(total - used, 0) });
  const step = total <= 60 ? 1 : total <= 300 ? 5 : 10;
  const ticks = Math.floor(total / step);
  const label = t("{kept} kept, {fixed} corrected, {removed} removed, {check} to check, out of {total}", {
    kept: counts.kept,
    fixed: counts.edited + counts.added,
    removed: counts.removed,
    check: counts.to_check,
    total,
  });
  return (
    <div class="tape" role="img" aria-label={label} title={label}>
      <div class="tape-band">
        {parts.filter((p) => p.n > 0).map((p) => (
          <span key={p.key} class={`tape-part tape-${p.key}`} style={{ flexGrow: p.n }} />
        ))}
      </div>
      <div class="tape-ticks" aria-hidden="true">
        {Array.from({ length: ticks + 1 }, (_, i) => (
          <span
            key={i}
            class={i % (step === 1 ? 10 : 2) === 0 ? "tick major" : "tick"}
            style={{ left: `${((i * step) / total) * 100}%` }}
          />
        ))}
      </div>
    </div>
  );
}
