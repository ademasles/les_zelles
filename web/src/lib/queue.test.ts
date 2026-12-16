import { describe, expect, it } from "vitest";
import type { RecapColumn, RecapValue, ReviewedRecap } from "./api";
import { GENERAL, answers, queueOf, undo } from "./queue";

const line = (value: string, extra: Partial<RecapValue> = {}): RecapValue => ({
  value,
  field: "uw",
  page: 3,
  inherited: false,
  quote: "",
  label: null,
  chunk_id: null,
  review: "drafted",
  drafted: null,
  check: "its rule is often wrong",
  asked: false,
  ...extra,
});

const column = (title: string, offered: RecapValue[]): RecapColumn => ({
  title,
  group: null,
  codes: [],
  kind: title === GENERAL ? null : "window",
  cells: [[]],
  to_check: [offered],
});

const recap = (columns: RecapColumn[]): ReviewedRecap => ({
  recap: { filename: "c.md", template: { sections: [{ title: "Thermal", rows: [{ label: "Uw", fields: ["uw"] }] }] }, columns, has_dpgf: false },
  counts: { drafted: 0, kept: 0, edited: 0, removed: 0, added: 0, taken: 0, to_check: 0, pasteable: 0 },
  minutes: null,
  unmatched: 0,
  questions: [],
  gaps: [],
});

describe("the queue of lines to check", () => {
  it("offers a general clause once, for the items it binds", () => {
    const clause = line("Uw ≤ 1,4");
    const copy = line("Uw ≤ 1,4", { inherited: true });
    const queue = queueOf(recap([column(GENERAL, [clause]), column("F1", [copy, line("Uw ≤ 1,3")]), column("F2", [copy])]));
    expect(queue.map((e) => [e.column, e.value.value, e.binds])).toEqual([
      [GENERAL, "Uw ≤ 1,4", 2],
      ["F1", "Uw ≤ 1,3", 0],
    ]);
  });

  it("offers a clause items inherit from their heading once, on the first of them", () => {
    const clause = line("Aluminium", { inherited: true, chunk_id: "c1" });
    const queue = queueOf(recap([column(GENERAL, []), column("F1", [clause]), column("F2", [clause])]));
    expect(queue.map((e) => [e.column, e.binds])).toEqual([["F1", 2]]);
  });

  it("answers a correction with the new text taken and the line as read left out, and undoes both", () => {
    const [entry] = queueOf(recap([column(GENERAL, []), column("F1", [line("Uw ≤ 1,3")])]));
    expect(answers.correct(entry!, "Uw ≤ 1,2").map((c) => [c.action, c.value ?? c.new_value])).toEqual([
      ["add", "Uw ≤ 1,2"],
      ["leave", "Uw ≤ 1,3"],
    ]);
    expect(undo.correct(entry!, "Uw ≤ 1,2").map((c) => [c.action, c.value])).toEqual([
      ["remove", "Uw ≤ 1,2"],
      ["restore", "Uw ≤ 1,3"],
    ]);
    expect(answers.take(entry!)[0]).toMatchObject({ column: "F1", row: "Uw", field: "uw", action: "add" });
  });
});
