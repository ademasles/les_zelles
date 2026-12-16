// Step 3, "Hand-over sheet": the firm's own sheet, its rows and team columns, with the
// proposed column drafted from the recap. Each mark opens the values behind it, and each
// value its passage. The column follows the recap: a change there changes the mark here.
import { Fragment } from "preact";
import { useEffect, useState } from "preact/hooks";
import { ChevronRight, Printer } from "lucide-preact";
import { Mark } from "../components/Mark";
import { fileUrl, tenders, type Evidence, type Handover, type HandoverRow } from "../lib/api";
import { count, lang, t } from "../lib/i18n";
import { href } from "../lib/router";
import { showSource } from "../lib/source";
import { columnName } from "./CheckStep";
import "./Sheet.css";

/** To check for a reason of its own, or because every value behind it is. */
export function doubtful(row: HandoverRow): boolean {
  return row.check.length > 0 || (row.evidence.length > 0 && row.evidence.every((e) => e.check));
}

function where(items: string[]): string {
  return items.map(columnName).join(", ");
}

function EvidenceLine({ ev, row }: { ev: Evidence; row: string }) {
  const words = (
    <>
      {ev.value}
      {ev.page != null && <span class="faint small"> {t("p. {n}", { n: ev.page })}</span>}
    </>
  );
  return (
    <li class={ev.check ? "is-check" : undefined}>
      {ev.chunk_id ? (
        <button
          type="button"
          class="recap-source sheet-value"
          onClick={() => showSource({ chunk_id: ev.chunk_id!, page: ev.page, quote: ev.quote, value: ev.value, where: row, picked: true })}
        >
          {words}
        </button>
      ) : (
        <span class="sheet-value">{words}</span>
      )}
      {ev.items.length > 0 && <span class="small muted"> {where(ev.items)}</span>}
      {!ev.chunk_id && ev.quote && <span class="small muted"> ({ev.quote})</span>}
      {ev.check && <span class="small sheet-why"> {t("To check: {why}.", { why: ev.check })}</span>}
    </li>
  );
}

export function HandoverStep({ id }: { id: string }) {
  const [sheet, setSheet] = useState<Handover | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const language = lang.value;

  useEffect(() => {
    setError(null);
    tenders.handover(id, language).then(setSheet, (e: Error) => setError(e.message));
  }, [id, language]);

  if (error) return <p class="notice-error" role="alert">{t(error)}</p>;
  if (!sheet) return <p class="muted small coming">{t("Loading…")}</p>;

  const rows = sheet.sections.flatMap((s) => s.rows);
  const filled = rows.filter((r) => r.mark).length;
  const toCheck = rows.filter((r) => r.mark && doubtful(r)).length;
  const yours = rows.filter((r) => r.manual).length;
  const toggle = (key: string) => {
    const next = new Set(open);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setOpen(next);
  };

  return (
    <section aria-labelledby="step-title" class="sheet">
      <div class="sheet-head">
        <div>
          <h2 id="step-title">{t("Hand-over sheet")}</h2>
          <p class="small muted">
            {t("{form}, column {role} drafted from the recap", { form: sheet.form, role: sheet.proposed })}
            {". "}
            {count(filled, "{n} row filled", "{n} rows filled")}, {count(toCheck, "{n} to check", "{n} to check")}, {count(yours, "{n} for you to fill", "{n} for you to fill")}.
          </p>
          <p class="small muted">
            {t("To change a mark, change its line in the recap.")} <a href={href({ name: "tender", id, step: "recap" })}>{t("Open the recap")}</a>
          </p>
        </div>
        <a class="btn" href={fileUrl(id, "handover.html")} target="_blank" rel="noopener">
          <Printer aria-hidden="true" />
          {t("Print the sheet")}
        </a>
      </div>

      {sheet.header.length > 0 && (
        <dl class="sheet-fields small">
          {sheet.header.map((h) => (
            <div>
              <dt>{h}</dt>
              <dd class="faint">{t("to fill")}</dd>
            </div>
          ))}
        </dl>
      )}

      <div class="sheet-scroll" tabIndex={0} role="region" aria-label={t("Hand-over sheet")}>
        <table class="sheet-table">
          <thead>
            <tr>
              <td class="sheet-corner" />
              {sheet.roles.map((role) => (
                <th scope="col" class={role === sheet.proposed ? "is-proposed" : undefined}>
                  {role}
                  {role === sheet.proposed && <span class="small muted sheet-draft">{t("draft")}</span>}
                </th>
              ))}
            </tr>
          </thead>
          {sheet.sections.map((section, s) => (
            <tbody>
              <tr class="sheet-section">
                <th scope="colgroup" colSpan={sheet.roles.length + 1}>{section.title}</th>
              </tr>
              {section.rows.map((row, r) => {
                const key = `${s}-${r}`;
                const shown = open.has(key);
                const doubt = row.mark !== "" && doubtful(row);
                const details = row.evidence.length > 0 || row.check.length > 0;
                return (
                  <Fragment key={key}>
                    <tr class={doubt ? "is-check" : undefined}>
                      <th scope="row" class="sheet-row small">
                        {details ? (
                          <button type="button" class="sheet-toggle" aria-expanded={shown} onClick={() => toggle(key)}>
                            <ChevronRight aria-hidden="true" class={shown ? "is-open" : undefined} />
                            {row.label}
                          </button>
                        ) : (
                          <span class="sheet-label">{row.label}</span>
                        )}
                      </th>
                      {sheet.roles.map((role) =>
                        role === sheet.proposed ? (
                          <td class="is-proposed">
                            {row.manual ? (
                              <span class="faint small">{t("for you")}</span>
                            ) : row.mark ? (
                              <span class="sheet-mark">
                                {doubt && <Mark state="check" quiet />}
                                <span class={row.mark === "X" || row.mark === "?" ? "sheet-tick" : "sheet-text"}>{row.text}</span>
                              </span>
                            ) : null}
                          </td>
                        ) : (
                          <td />
                        ),
                      )}
                    </tr>
                    {shown && (
                      <tr class="sheet-detail">
                        <td colSpan={sheet.roles.length + 1}>
                          {row.check.map((why) => (
                            <p class="small sheet-why">{t("To check: {why}.", { why })}</p>
                          ))}
                          <ul class="sheet-evidence">
                            {row.evidence.map((ev) => (
                              <EvidenceLine ev={ev} row={`${section.title}, ${row.label}`} />
                            ))}
                          </ul>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          ))}
        </table>
      </div>

      <section aria-labelledby="obs-title" class="sheet-obs">
        <h3 id="obs-title">{t("Observations (draft)")}</h3>
        {sheet.observations.length ? (
          <ul>
            {sheet.observations.map((o) => (
              <li>{o}</li>
            ))}
          </ul>
        ) : (
          <p class="small muted">{t("Nothing to note from the recap.")}</p>
        )}
      </section>
    </section>
  );
}
