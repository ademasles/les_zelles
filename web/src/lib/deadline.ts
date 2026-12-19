// How long is left to answer a tender, as an agency counts it: in days, whatever the hour.
/** Whole days from `now` to a deadline written "2027-01-15 12:00"; negative once passed. */
export function daysLeft(deadline: string, now: Date = new Date()): number | null {
  const [day, hour] = deadline.split(" ");
  const when = new Date(`${day}T${hour ?? "23:59"}`);
  if (Number.isNaN(when.getTime())) return null;
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  return Math.round((midnight(when) - midnight(now)) / 86_400_000);
}

/** A day written "2027-01-15 12:00" (the hour may be left out) as a sentence gives it; a
 * day the documents give without its year, "--01-15", without it. */
export function day(text: string, locale: string): string {
  const [date = "", hour] = text.split(" ");
  if (date.startsWith("--")) {
    const when = new Date(`2000${date.slice(1)}T${hour ?? "00:00"}`);
    return new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "long",
      ...(hour ? { hour: "2-digit", minute: "2-digit" } : {}),
    }).format(when);
  }
  const when = new Date(`${date}T${hour ?? "00:00"}`);
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "full",
    ...(hour ? { timeStyle: "short" } : {}),
  }).format(when);
}
