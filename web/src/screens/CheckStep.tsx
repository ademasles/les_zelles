// Step 1, "To check": the lines the rules are least sure of, one after the other. Each is
// taken into the recap as read, corrected, or left out, from the keyboard or the buttons,
// and the last answer can be undone.
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Check, Pencil, Undo2, X } from "lucide-preact";
import { Button } from "../components/Button";
import { Kbd, Mark } from "../components/Mark";
import { tenders, type RecapValue, type ReviewChange, type ReviewedRecap } from "../lib/api";
import { count, fieldLabels, say, t } from "../lib/i18n";
import { GENERAL, answers, queueOf, undo, type Entry } from "../lib/queue";
import { href } from "../lib/router";
import { showSource, type Source } from "../lib/source";
import "./CheckStep.css";

type Answer = "take" | "correct" | "leave";

const DONE: Record<Answer, string> = {
  take: say("Taken into the recap."),
  correct: say("Corrected and taken into the recap."),
  leave: say("Left out of the recap."),
};

interface Last {
  answer: Answer;
  entry: Entry;
  text: string;
}

const typing = (target: EventTarget | null) =>
  target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));

export function columnName(title: string): string {
  return title === GENERAL ? t(GENERAL) : title;
}

/** Where a recap line was read, for the source pane; null for a line read nowhere. */
export function sourceOf(v: RecapValue, column: string, row: string): Source | null {
  if (!v.chunk_id) return null;
  return { chunk_id: v.chunk_id, page: v.page, quote: v.quote, value: v.value, where: `${columnName(column)}, ${t(row)}` };
}

/** The value, marked where the passage says it. */
function Quote({ quote, value }: { quote: string; value: string }) {
  const at = quote.toLowerCase().indexOf(value.toLowerCase());
  if (!value || at < 0) return <blockquote class="check-quote">{quote}</blockquote>;
  return (
    <blockquote class="check-quote">
      {quote.slice(0, at)}
      <mark>{quote.slice(at, at + value.length)}</mark>
      {quote.slice(at + value.length)}
    </blockquote>
  );
}

export function CheckStep({ id, reviewed, onChanged }: { id: string; reviewed: ReviewedRecap; onChanged: () => Promise<void> }) {
  const queue = useMemo(() => queueOf(reviewed), [reviewed]);
  const [at, setAt] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<Last | null>(null);
  const picks = useRef<(HTMLButtonElement | null)[]>([]);
  const editor = useRef<HTMLInputElement>(null);

  const index = Math.min(at, Math.max(queue.length - 1, 0));
  const entry = queue[index];

  useEffect(() => {
    showSource(entry ? sourceOf(entry.value, entry.column, entry.row) : null);
  }, [entry?.column, entry?.row, entry?.value.value, entry?.value.chunk_id]);

  useEffect(() => {
    if (editing !== null) editor.current?.select();
  }, [editing !== null]);

  const send = async (changes: ReviewChange[]) => {
    setBusy(true);
    setError(null);
    try {
      for (const change of changes) await tenders.review(id, change);
      await onChanged();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const answer = async (kind: Answer, text = "") => {
    if (!entry || busy) return;
    const changes = kind === "correct" ? answers.correct(entry, text) : answers[kind](entry);
    if (await send(changes)) {
      setEditing(null);
      setLast({ answer: kind, entry, text });
      setStatus(t(DONE[kind]));
      picks.current[index]?.focus();
    }
  };

  const takeBack = async () => {
    if (!last || busy) return;
    const changes = last.answer === "correct" ? undo.correct(last.entry, last.text) : undo[last.answer](last.entry);
    if (await send(changes)) {
      setLast(null);
      setStatus(t("Undone."));
    }
  };

  const move = (by: number) => {
    const next = Math.max(0, Math.min(queue.length - 1, index + by));
    setAt(next);
    setEditing(null);
    picks.current[next]?.focus();
  };

  // the keys act on this render's state: the listener is added once and reads the latest
  const onKey = useRef<(e: KeyboardEvent) => void>(() => {});
  onKey.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return;
    const key = e.key.toLowerCase();
    if (key === "k") void answer("take");
    else if (key === "x") void answer("leave");
    else if (key === "c" && entry) setEditing(entry.value.value);
    else if (key === "u") void takeBack();
    else if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
    else return;
    e.preventDefault();
  };

  useEffect(() => {
    const listen = (e: KeyboardEvent) => onKey.current(e);
    document.addEventListener("keydown", listen);
    return () => document.removeEventListener("keydown", listen);
  }, []);

  const heading = (
    <div class="check-head">
      <h2 id="step-title">{t("To check")}</h2>
      <p class="muted small">
        {queue.length
          ? count(queue.length, "{n} line the rules are least sure of. Take it as read, correct it or leave it out.", "{n} lines the rules are least sure of. Take each as read, correct it or leave it out.")
          : ""}
      </p>
    </div>
  );

  const said = (
    <p class="check-status small" role="status">
      {status}
      {last && (
        <Button variant="ghost" aria-keyshortcuts="U" icon={<Undo2 />} onClick={() => void takeBack()} disabled={busy}>
          {t("Undo")} <span aria-hidden="true"><Kbd keys="U" /></span>
        </Button>
      )}
    </p>
  );

  if (!queue.length) {
    return (
      <section aria-labelledby="step-title" class="check">
        {heading}
        {said}
        <div class="check-done">
          <Mark state="kept" />
          <p>{t("Every line to check has been read.")}</p>
          <a class="btn btn-secondary" href={href({ name: "tender", id, step: "recap" })}>{t("Go to the recap")}</a>
        </div>
      </section>
    );
  }

  return (
    <section aria-labelledby="step-title" class="check">
      {heading}
      <p class="check-keys small muted" aria-hidden="true">
        <span><Kbd keys="K" /> {t("Take")}</span>
        <span><Kbd keys="C" /> {t("Correct")}</span>
        <span><Kbd keys="X" /> {t("Leave out")}</span>
        <span><Kbd keys="U" /> {t("Undo")}</span>
        <span><Kbd keys="↑" /><Kbd keys="↓" /> {t("Move")}</span>
      </p>
      {said}
      {error && <p class="notice-error" role="alert">{t(error)}</p>}
      <ol class="check-list">
        {queue.map((e, i) => {
          const open = i === index;
          const field = e.value.field ? fieldLabels.value[e.value.field] : undefined;
          const where = [t(e.row), field && field !== t(e.row) ? field : null].filter(Boolean).join(", ");
          const group = i === 0 || queue[i - 1]!.column !== e.column;
          return (
            <li class={`check-entry ${open ? "is-open" : ""}`} key={`${e.c}-${e.r}-${e.value.value}`}>
              {group && <h3 class="check-group small">{columnName(e.column)}</h3>}
              <button
                type="button"
                class="check-pick"
                aria-expanded={open}
                aria-controls={open ? "check-detail" : undefined}
                ref={(el) => {
                  picks.current[i] = el;
                }}
                onClick={() => {
                  setAt(i);
                  setEditing(null);
                }}
              >
                <Mark state="check" quiet />
                <span class="check-value">
                  {e.value.inherited && <span class="visually-hidden">{t("Inherited")} </span>}
                  {e.value.value}
                  {e.value.label && <span class="muted"> ({e.value.label})</span>}
                </span>
                <span class="check-where small muted">{where}</span>
                {e.value.page != null && <span class="check-page small faint">{t("p. {n}", { n: e.value.page })}</span>}
              </button>
              {open && (
                <div id="check-detail" class="check-detail">
                  <p class="small">
                    <span class="check-why">{t("To check: {why}.", { why: e.value.check || t("its rule is often wrong") })}</span>
                    {e.binds > 0 && <> {count(e.binds, "Taking it takes it on {n} item.", "Taking it takes it on {n} items.")}</>}
                  </p>
                  {e.value.quote && <Quote quote={e.value.quote} value={e.value.value} />}
                  {editing !== null ? (
                    <form
                      class="check-edit"
                      onSubmit={(ev) => {
                        ev.preventDefault();
                        const text = editing.trim();
                        if (!text) return;
                        void (text === e.value.value ? answer("take") : answer("correct", text));
                      }}
                    >
                      <label for="check-text" class="small">{t("The line as it should read")}</label>
                      <div class="check-edit-row">
                        <input
                          id="check-text"
                          ref={editor}
                          value={editing}
                          onInput={(ev) => setEditing((ev.target as HTMLInputElement).value)}
                          onKeyDown={(ev) => {
                            if (ev.key === "Escape") {
                              ev.preventDefault();
                              setEditing(null);
                              picks.current[i]?.focus();
                            }
                          }}
                        />
                        <Button type="submit" variant="primary" disabled={busy || !editing.trim()}>{t("Save")}</Button>
                        <Button variant="ghost" onClick={() => setEditing(null)}>{t("Cancel")}</Button>
                      </div>
                    </form>
                  ) : (
                    <div class="check-actions">
                      <Button variant="primary" aria-keyshortcuts="K" icon={<Check />} disabled={busy} onClick={() => void answer("take")}>
                        {t("Take")} <span aria-hidden="true"><Kbd keys="K" /></span>
                      </Button>
                      <Button aria-keyshortcuts="C" icon={<Pencil />} disabled={busy} onClick={() => setEditing(e.value.value)}>
                        {t("Correct")} <span aria-hidden="true"><Kbd keys="C" /></span>
                      </Button>
                      <Button variant="ghost" aria-keyshortcuts="X" icon={<X />} disabled={busy} onClick={() => void answer("leave")}>
                        {t("Leave out")} <span aria-hidden="true"><Kbd keys="X" /></span>
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
