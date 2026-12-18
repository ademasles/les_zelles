// How long is left to answer a tender, as an agency counts it: in days, whatever the hour.
/** Whole days from `now` to a deadline written "2027-01-15 12:00"; negative once passed. */
export function daysLeft(deadline: string, now: Date = new Date()): number | null {
  const [day, hour] = deadline.split(" ");
  const when = new Date(`${day}T${hour ?? "23:59"}`);
  if (Number.isNaN(when.getTime())) return null;
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  return Math.round((midnight(when) - midnight(now)) / 86_400_000);
}
