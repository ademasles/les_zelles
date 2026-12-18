// The consultation rules' and contract's terms, as the steps that show them word them.
import type { Term } from "./api";
import { count, locale, say, t } from "./i18n";

export const FIELDS: [string, string][] = [
  ["place", say("Place of the works")],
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

/** A term's answer as a sentence would give it. */
export function shown(term: Term): string {
  if (term.code) {
    const answer = t(CODES[term.code] ?? term.code);
    // a visit told with its day: "mandatory, on Friday 8 January 2027 at 10:00"
    return term.field === "visit" && term.text ? t("{answer}, on {date}", { answer, date: day(term.text) }) : answer;
  }
  if (term.field === "deadline" && term.text) return day(term.text);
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

/** A day written "2027-01-15 12:00" (the hour may be left out) as a sentence gives it. */
function day(text: string): string {
  const [date, hour] = text.split(" ");
  const when = new Date(`${date}T${hour ?? "00:00"}`);
  return new Intl.DateTimeFormat(locale.value, {
    dateStyle: "full",
    ...(hour ? { timeStyle: "short" } : {}),
  }).format(when);
}
