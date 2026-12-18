// Step 6, "Rules and contract": what the consultation rules and the contract say about the
// offer and the works (deadline, visit, criteria, qualifications, variants, durations,
// penalty, price form), each term with its passage, page and file. Read from the tender's
// folder; nothing is guessed, a term no document gives says so.
import { useEffect, useState } from "preact/hooks";
import { FileText } from "lucide-preact";
import { tenders, type Term, type TenderTerms } from "../lib/api";
import { count, locale, say, t } from "../lib/i18n";
import "./Sheet.css";

const FIELDS: [string, string][] = [
  ["deadline", say("Offers due")],
  ["visit", say("Site visit")],
  ["criteria", say("Award criteria")],
  ["qualifications", say("Qualifications asked")],
  ["variants", say("Variants")],
  ["options", say("Optional extras (PSE)")],
  ["validity", say("Offers valid for")],
  ["duration", say("Works duration")],
  ["preparation", say("Preparation period")],
  ["penalty", say("Delay penalty")],
  ["price", say("Price form")],
  ["retention", say("Retention")],
];

const CODES: Record<string, string> = {
  mandatory: say("mandatory"),
  optional: say("optional"),
  none: say("none"),
  allowed: say("allowed"),
  "not allowed": say("not allowed"),
  yes: say("yes, see the passage"),
  firm: say("firm"),
  "firm, updatable": say("firm, updatable"),
  revisable: say("revisable"),
};

const UNITS: Record<string, [string, string]> = {
  days: [say("{n} day"), say("{n} days")],
  weeks: [say("{n} week"), say("{n} weeks")],
  months: [say("{n} month"), say("{n} months")],
};

function shown(term: Term): string {
  if (term.code) return t(CODES[term.code] ?? term.code);
  if (term.field === "deadline" && term.text) {
    const [day, hour] = term.text.split(" ");
    const when = new Date(`${day}T${hour ?? "00:00"}`);
    return new Intl.DateTimeFormat(locale.value, {
      dateStyle: "full",
      ...(hour ? { timeStyle: "short" } : {}),
    }).format(when);
  }
  const units = term.unit ? UNITS[term.unit] : undefined;
  if (term.amount != null && units) {
    return count(term.amount, units[0], units[1]);
  }
  const figure = term.amount != null ? new Intl.NumberFormat(locale.value).format(term.amount) : term.text ?? "";
  if (term.unit === "€ per day") return t("{n} € per day", { n: figure });
  if (term.unit === "of the price per day") return t("{n} of the price per day", { n: figure });
  if (term.unit === "%") return `${figure} %`;
  return figure;
}

export function TermsStep({ id }: { id: string }) {
  const [terms, setTerms] = useState<TenderTerms | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setTerms(null);
    tenders
      .terms(id)
      .then((found) => live && setTerms(found))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [id]);

  const given = terms ? FIELDS.filter(([f]) => terms.fields[f]?.length) : [];
  const missing = terms ? FIELDS.filter(([f]) => !terms.fields[f]?.length) : [];

  return (
    <section aria-labelledby="step-title" class="sheet">
      <div class="sheet-head">
        <div>
          <h2 id="step-title">{t("Rules and contract")}</h2>
          {terms && terms.folder && (
            <p class="small muted">
              {count(given.length, "{n} term found", "{n} terms found")}, {count(terms.read.length, "{n} document read", "{n} documents read")}
            </p>
          )}
        </div>
      </div>

      {error && <p class="notice-error" role="alert">{t(error)}</p>}
      {!terms && !error && <p class="muted small coming">{t("Reading the consultation rules and the contract…")}</p>}

      {terms && !terms.folder && (
        <p class="muted small coming">
          {t("This tender started from its CCTP alone. Add it again from its whole folder to read its consultation rules and contract.")}
        </p>
      )}
      {terms && terms.folder && terms.read.length === 0 && terms.unread.length === 0 && (
        <p class="muted small coming">{t("The folder holds no consultation rules (RC), contract terms (CCAP) or form of agreement (AE).")}</p>
      )}
      {terms && terms.unread.length > 0 && (
        <p class="small sheet-why">
          {t("No text could be read in: {files}. Check them by hand.", { files: terms.unread.join(", ") })}
        </p>
      )}

      {(given.length > 0 || terms?.lot) && (
        <dl class="terms">
          {terms?.lot && (
            <div class="term">
              <dt>{t("Joinery lot")}</dt>
              <dd>
                <p class="term-value">
                  {t("Lot {n}: {title}", { n: terms.lot.numbers.split(",").join(", "), title: terms.lot.title })}
                </p>
                <p class="small muted">
                  <a href={terms.links[terms.lot.path]} class="term-file">
                    <FileText aria-hidden="true" />
                    {terms.lot.path}
                  </a>
                  {terms.lot.page != null && <>, {t("page {n}", { n: terms.lot.page })}</>}
                </p>
              </dd>
            </div>
          )}
          {given.map(([field, label]) => {
            const found = terms!.fields[field]!;
            return (
              <div class="term">
                <dt>{t(label)}</dt>
                <dd>
                  <p class="term-value">
                    {shown(found[0]!)}
                    {found[0]!.lot === "other" && <span class="term-lot"> {t("(for another lot)")}</span>}
                    {found[0]!.earlier && <span class="term-lot"> {t("(earlier issue)")}</span>}
                  </p>
                  {found.length > 1 && (
                    <p class="small sheet-why">
                      {t("The documents give more than one answer: check which applies.")}
                    </p>
                  )}
                  <ul class="term-passages">
                    {found.map((term, i) => (
                      <li>
                        {i > 0 && (
                          <p class="term-value">
                            {shown(term)}
                            {term.lot === "other" && <span class="term-lot"> {t("(for another lot)")}</span>}
                            {term.earlier && <span class="term-lot"> {t("(earlier issue)")}</span>}
                          </p>
                        )}
                        <blockquote>{term.quote}</blockquote>
                        <p class="small muted">
                          <a href={terms!.links[term.document]} class="term-file">
                            <FileText aria-hidden="true" />
                            {term.document}
                          </a>
                          {term.page != null && <>, {t("page {n}", { n: term.page })}</>}
                        </p>
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            );
          })}
        </dl>
      )}

      {terms && terms.read.length > 0 && missing.length > 0 && (
        <p class="small muted terms-missing">
          {t("Not found in the documents read: {fields}.", { fields: missing.map(([, l]) => t(l).toLowerCase()).join(", ") })}
        </p>
      )}
    </section>
  );
}
