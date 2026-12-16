// Step 5, "Questions to the client": where the tender says two things for one figure, and
// what the hand-over needs that it never says. Copied as plain text, ready for a message.
import { useState } from "preact/hooks";
import { Copy } from "lucide-preact";
import type { ReviewedRecap } from "../lib/api";
import { count, t } from "../lib/i18n";
import { columnName, sourceOf } from "./CheckStep";
import { showSource } from "../lib/source";
import "./Sheet.css";

const items = (names: string[]) => names.map(columnName).join(", ");

export function QuestionsStep({ reviewed }: { reviewed: ReviewedRecap }) {
  const { questions, gaps } = reviewed;
  const [copied, setCopied] = useState(false);

  const text = [
    ...questions.map((q, i) => `${i + 1}. ${q.text}${q.items.length ? ` (${items(q.items)})` : ""}`),
    ...gaps.map((g, i) => `${questions.length + i + 1}. ${g.text}${g.items.length ? ` (${items(g.items)})` : ""}`),
  ].join("\n");

  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <section aria-labelledby="step-title" class="sheet">
      <div class="sheet-head">
        <div>
          <h2 id="step-title">{t("Questions to the client")}</h2>
          <p class="small muted">
            {count(questions.length, "{n} value the tender gives twice", "{n} values the tender gives twice")}, {count(gaps.length, "{n} thing it never says", "{n} things it never says")}
          </p>
        </div>
        {text && (
          <button type="button" class="btn" onClick={() => void copy()}>
            <Copy aria-hidden="true" />
            {copied ? t("Copied") : t("Copy the questions")}
          </button>
        )}
      </div>
      <p class="visually-hidden" aria-live="polite">{copied ? t("Copied") : ""}</p>

      {!text && <p class="small muted">{t("The recap raises no question.")}</p>}

      {questions.length > 0 && (
        <section aria-labelledby="q-title" class="questions">
          <h3 id="q-title">{t("Values that disagree")}</h3>
          <ol>
            {questions.map((q) => (
              <li>
                <p>{q.text}</p>
                {q.items.length > 0 && <p class="small muted">{items(q.items)}</p>}
                {q.values.length > 0 && (
                  <ul class="sheet-evidence">
                    {q.values.map((v) => {
                      const from = sourceOf(v, q.items[0] ?? "", q.row);
                      const words = (
                        <>
                          {v.value}
                          {v.page != null && <span class="faint small"> {t("p. {n}", { n: v.page })}</span>}
                        </>
                      );
                      return (
                        <li>
                          {from ? (
                            <button type="button" class="recap-source sheet-value" onClick={() => showSource({ ...from, picked: true })}>
                              {words}
                            </button>
                          ) : (
                            <span class="sheet-value">{words}</span>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}

      {gaps.length > 0 && (
        <section aria-labelledby="g-title" class="questions">
          <h3 id="g-title">{t("Not said in the tender")}</h3>
          <ol start={questions.length + 1}>
            {gaps.map((g) => (
              <li>
                <p>{g.text}</p>
                {g.items.length > 0 && <p class="small muted">{items(g.items)}</p>}
              </li>
            ))}
          </ol>
        </section>
      )}
    </section>
  );
}
