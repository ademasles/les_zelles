// The lines to check, in the order the estimator reads them, and the changes that answer
// them. It mirrors the server's `offered_once`: a general clause is offered once, in the
// general clauses, for every item it binds; a clause several items inherit from their
// parent heading is offered once, on the first of them.
import type { RecapColumn, RecapValue, ReviewChange, ReviewedRecap } from "./api";

export const GENERAL = "General clauses";

export interface Entry {
  /** Where the line sits: its column and row, as the server names them. */
  column: string;
  row: string;
  c: number;
  r: number;
  value: RecapValue;
  /** The items taking the line also takes it on, when it is offered for several. */
  binds: number;
}

const same = (a: RecapValue, b: RecapValue) => a.field === b.field && a.value === b.value;

/** Two items' copies of one inherited clause: the same line, read from the same passage. */
const sameClause = (a: RecapValue, b: RecapValue) =>
  a.inherited && b.inherited && a.chunk_id != null && same(a, b) && a.chunk_id === b.chunk_id;

const offered = (col: RecapColumn) => col.to_check.flat();

export function queueOf(reviewed: ReviewedRecap): Entry[] {
  const { columns, template } = reviewed.recap;
  const rows = template.sections.flatMap((s) => s.rows);
  const general = columns.filter((col) => col.title === GENERAL).flatMap(offered);
  const items = columns.filter((col) => col.title !== GENERAL);
  const isCopy = (col: RecapColumn, v: RecapValue) =>
    col.title !== GENERAL && v.inherited && general.some((g) => same(g, v));

  const queue: Entry[] = [];
  columns.forEach((col, c) => {
    col.to_check.forEach((cell, r) => {
      for (const value of cell) {
        if (isCopy(col, value)) continue;
        if (col.title !== GENERAL && value.inherited && queue.some((e) => sameClause(e.value, value))) continue;
        let binds = 0;
        if (col.title === GENERAL) {
          binds = items.filter((it) => offered(it).some((w) => w.inherited && same(w, value))).length;
        } else if (value.inherited) {
          const holders = items.filter((it) => offered(it).some((w) => sameClause(w, value))).length;
          binds = holders > 1 ? holders : 0;
        }
        queue.push({ column: col.title, row: rows[r]?.label ?? "", c, r, value, binds });
      }
    });
  });
  return queue;
}

const base = (e: Entry) => ({ column: e.column, row: e.row, field: e.value.field ?? "" });

/** What each answer to a line to check records, and what undoes it. */
export const answers = {
  take: (e: Entry): ReviewChange[] => [{ ...base(e), action: "add", new_value: e.value.value }],
  leave: (e: Entry): ReviewChange[] => [{ ...base(e), action: "leave", value: e.value.value }],
  /** The corrected text goes into the recap; the line as read is left out. */
  correct: (e: Entry, text: string): ReviewChange[] => [
    { ...base(e), action: "add", new_value: text },
    { ...base(e), action: "leave", value: e.value.value },
  ],
};

export const undo = {
  take: (e: Entry): ReviewChange[] => [{ ...base(e), action: "remove", value: e.value.value }],
  leave: (e: Entry): ReviewChange[] => [{ ...base(e), action: "restore", value: e.value.value }],
  correct: (e: Entry, text: string): ReviewChange[] => [
    { ...base(e), action: "remove", value: text },
    { ...base(e), action: "restore", value: e.value.value },
  ],
};
