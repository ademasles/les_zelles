// Words on screen. The texts are written in English in the code and looked up in the
// server's catalogue (/api/v1/i18n), the same one the workbook and the API use.
import { computed, signal } from "@preact/signals";
import { api } from "./api";

export type Lang = "fr" | "en";
const STORE = "zelles_lang";

export const lang = signal<Lang>((localStorage.getItem(STORE) as Lang | null) ?? "fr");
const texts = signal<Record<string, string>>({});
export const fieldLabels = signal<Record<string, string>>({});

/** Show ``next``; ``remember`` keeps it as the person's choice over the server's default. */
export async function setLanguage(next: Lang, remember = true): Promise<void> {
  const catalogue = await api.catalogue(next);
  texts.value = catalogue.texts;
  fieldLabels.value = catalogue.fields;
  lang.value = next;
  if (remember) localStorage.setItem(STORE, next);
  document.documentElement.lang = next;
}

/** Marks a text kept in a table or a state to be put in the chosen language later with
 *  ``t``. It changes nothing: the catalogue test finds the texts by it. */
export const say = (text: string): string => text;

/** ``text`` in the chosen language, with ``{name}`` slots filled from ``slots``. */
export function t(text: string, slots: Record<string, string | number> = {}): string {
  const said = texts.value[text] ?? text;
  return said.replace(/\{(\w+)\}/g, (whole, key: string) =>
    key in slots ? String(slots[key]) : whole,
  );
}

/** The word for ``n`` things: ``one`` for 1, ``many`` otherwise, both looked up. */
export function count(n: number, one: string, many: string): string {
  return t(n === 1 ? one : many, { n: n.toLocaleString(locale.value) });
}

export const locale = computed(() => (lang.value === "fr" ? "fr-FR" : "en-GB"));

export function date(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleDateString(locale.value, { day: "2-digit", month: "2-digit", year: "numeric" });
}

export function time(iso: string): string {
  return new Date(iso).toLocaleTimeString(locale.value, { hour: "2-digit", minute: "2-digit" });
}
