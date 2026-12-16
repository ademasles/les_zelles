// Step 2, "Recap": the form the estimator hands over, one column per joinery item. Every
// line can be corrected, removed or brought back, and a line can be added to any cell.
import { useMemo, useState } from "preact/hooks";
import { Check, Pencil, Plus, Undo2, X } from "lucide-preact";
import { Mark, type LineState } from "../components/Mark";
import { tenders, type RecapValue, type ReviewChange, type ReviewedRecap } from "../lib/api";
import { count, fieldLabels, t } from "../lib/i18n";
import { answers, queueOf, type Entry } from "../lib/queue";
import { showSource } from "../lib/source";
import { columnName, sourceOf } from "./CheckStep";
import "./RecapStep.css";

type Editing = { c: number; r: number; i: number | null; text: string; field: string };

function stateOf(v: RecapValue): LineState | null {
  if (v.review === "edited") return "fixed";
  if (v.review === "removed") return "removed";
  if (v.review === "added") return "added";
  return v.inherited ? "inherited" : null;
}

function pct(share: number): string {
  return `${Math.round(share * 100)} %`;
}

/** A line's words; a button that shows where it was read, when it was read somewhere. */
function LineText({ v, column, row }: { v: RecapValue; column: string; row: string }) {
  const words = (
    <>
      {v.value}
      {v.label && <span class="muted"> ({v.label})</span>}
      {v.page != null && <span class="faint small"> {t("p. {n}", { n: v.page })}</span>}
    </>
  );
  const from = sourceOf(v, column, row);
  if (!from) return <span class="recap-text">{words}</span>;
  return (
    <button type="button" class="recap-text recap-source" onClick={() => showSource({ ...from, picked: true })}>
      {words}
    </button>
  );
}

export function RecapStep({ id, reviewed, onChanged }: { id: string; reviewed: ReviewedRecap; onChanged: () => Promise<void> }) {
  const { recap, counts } = reviewed;
  const rows = recap.template.sections.flatMap((s) => s.rows);
  const offered = useMemo(() => {
    const at = new Map<string, Entry[]>();
    for (const e of queueOf(reviewed)) at.set(`${e.c}-${e.r}`, [...(at.get(`${e.c}-${e.r}`) ?? []), e]);
    return at;
  }, [reviewed]);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const send = async (changes: ReviewChange[]) => {
    setBusy(true);
    setError(null);
    try {
      for (const change of changes) await tenders.review(id, change);
      await onChanged();
      setEditing(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const where = (c: number, r: number) => ({ column: recap.columns[c]!.title, row: rows[r]!.label });

  const save = (ed: Editing) => {
    const text = ed.text.trim();
    if (!text) return;
    if (ed.i === null) {
      void send([{ ...where(ed.c, ed.r), field: ed.field, action: "add", new_value: text }]);
      return;
    }
    const v = recap.columns[ed.c]!.cells[ed.r]![ed.i]!;
    if (text === v.value) return setEditing(null);
    void send([{ ...where(ed.c, ed.r), field: ed.field, action: "edit", value: v.value, new_value: text }]);
  };

  const editor = (ed: Editing, fields: string[]) => (
    <form
      class="recap-edit"
      onSubmit={(e) => {
        e.preventDefault();
        save(ed);
      }}
    >
      {ed.i === null && fields.length > 1 && (
        <select aria-label={t("What the line gives")} value={ed.field} onChange={(e) => setEditing({ ...ed, field: (e.target as HTMLSelectElement).value })}>
          {fields.map((f) => (
            <option value={f}>{fieldLabels.value[f] ?? f}</option>
          ))}
        </select>
      )}
      <input
        aria-label={ed.i === null ? t("New line") : t("The line as it should read")}
        value={ed.text}
        autoFocus
        onInput={(e) => setEditing({ ...ed, text: (e.target as HTMLInputElement).value })}
        onKeyDown={(e) => {
          if (e.key === "Escape") setEditing(null);
        }}
      />
      <span class="recap-edit-hint faint">{t("Enter to save, Escape to cancel")}</span>
    </form>
  );

  const spent = reviewed.minutes == null ? null : reviewed.minutes < 1 ? t("under a minute") : t("{n} min", { n: Math.round(reviewed.minutes) });

  return (
    <section aria-labelledby="step-title" class="recap">
      <div class="recap-head">
        <h2 id="step-title">{t("Recap")}</h2>
        <p class="small muted">
          {t("{pct} of the {n} drafted lines kept as they are", { pct: pct(counts.pasteable), n: counts.drafted })}
          {", "}
          {count(counts.edited, "{n} corrected", "{n} corrected")}, {count(counts.removed, "{n} removed", "{n} removed")}, {count(counts.added, "{n} added", "{n} added")}
          {spent && <>. {t("{time} from your first change to your last", { time: spent })}</>}
        </p>
      </div>
      {error && <p class="notice-error" role="alert">{t(error)}</p>}
      <div class="recap-scroll" tabIndex={0} role="region" aria-label={t("Recap table")}>
        <table class="recap-table" aria-busy={busy}>
          <thead>
            <tr>
              <td class="recap-corner" />
              {recap.columns.map((col) => (
                <th scope="col">
                  <span class="recap-col">{columnName(col.title)}</span>
                  {col.codes.length > 0 && <span class="recap-codes mono small muted">{col.codes.join(", ")}</span>}
                </th>
              ))}
            </tr>
          </thead>
          {recap.template.sections.map((section) => (
            <tbody>
              <tr class="recap-section">
                <th scope="colgroup" colSpan={recap.columns.length + 1}>{t(section.title)}</th>
              </tr>
              {section.rows.map((row) => {
                const r = rows.indexOf(row);
                return (
                  <tr>
                    <th scope="row" class="recap-row small">{t(row.label)}</th>
                    {recap.columns.map((col, c) => {
                      const cell = col.cells[r] ?? [];
                      const toCheck = offered.get(`${c}-${r}`) ?? [];
                      const adding = editing && editing.c === c && editing.r === r && editing.i === null;
                      return (
                        <td>
                          <ul class="recap-lines">
                            {cell.map((v, i) => {
                              const state = stateOf(v);
                              const mine = editing && editing.c === c && editing.r === r && editing.i === i;
                              if (mine) return <li class="recap-line">{editor(editing, row.fields)}</li>;
                              const base = { ...where(c, r), field: v.field ?? "" };
                              return (
                                <li class={`recap-line is-${v.review}`} title={v.review === "edited" && v.drafted ? t("Draft: {drafted}", { drafted: v.drafted }) : v.quote || undefined}>
                                  {state && <Mark state={state} quiet />}
                                  <LineText v={v} column={col.title} row={row.label} />
                                  {v.field && (
                                    <span class="recap-acts">
                                      {v.review === "removed" ? (
                                        <button type="button" class="icon-btn" aria-label={t("Bring it back")} title={t("Bring it back")} disabled={busy} onClick={() => void send([{ ...base, action: "restore", value: v.drafted ?? v.value }])}><Undo2 /></button>
                                      ) : (
                                        <>
                                          <button type="button" class="icon-btn" aria-label={t("Correct")} title={t("Correct")} disabled={busy} onClick={() => setEditing({ c, r, i, text: v.value, field: v.field! })}><Pencil /></button>
                                          {v.review === "edited" && (
                                            <button type="button" class="icon-btn" aria-label={t("Back to the draft")} title={t("Back to the draft")} disabled={busy} onClick={() => void send([{ ...base, action: "restore", value: v.drafted ?? v.value }])}><Undo2 /></button>
                                          )}
                                          <button type="button" class="icon-btn" aria-label={t("Remove")} title={t("Remove")} disabled={busy} onClick={() => void send([{ ...base, action: "remove", value: v.value }])}><X /></button>
                                        </>
                                      )}
                                    </span>
                                  )}
                                </li>
                              );
                            })}
                            {toCheck.map((e) => (
                              <li class="recap-line is-check" title={t("To check: {why}.", { why: e.value.check || t("its rule is often wrong") })}>
                                <Mark state="check" quiet />
                                <LineText v={e.value} column={col.title} row={row.label} />
                                <span class="recap-acts">
                                  <button type="button" class="icon-btn" aria-label={t("Take it into the recap")} title={t("Take it into the recap")} disabled={busy} onClick={() => void send(answers.take(e))}><Check /></button>
                                  <button type="button" class="icon-btn" aria-label={t("Leave out")} title={t("Leave out")} disabled={busy} onClick={() => void send(answers.leave(e))}><X /></button>
                                </span>
                              </li>
                            ))}
                            {adding && <li class="recap-line">{editor(editing, row.fields)}</li>}
                          </ul>
                          {!adding && row.fields.length > 0 && (
                            <button type="button" class="recap-add icon-btn" aria-label={t("Add a line to {item}, {row}", { item: columnName(col.title), row: t(row.label) })} title={t("Add a line")} disabled={busy} onClick={() => setEditing({ c, r, i: null, text: "", field: row.fields[0]! })}>
                              <Plus />
                            </button>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          ))}
        </table>
      </div>
    </section>
  );
}
