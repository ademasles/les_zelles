// Step 4, "All values": every value read in the CCTP, field by field, each with its page
// and passage. The recap picks among them; this is the whole reading, to search.
import { useMemo, useState } from "preact/hooks";
import { Search } from "lucide-preact";
import type { Requirement } from "../lib/api";
import { count, fieldLabels, t } from "../lib/i18n";
import { showSource } from "../lib/source";
import "./Sheet.css";

const flat = (s: string) =>
  s
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");

export function ValuesStep({ values }: { values: Requirement[] }) {
  const [query, setQuery] = useState("");
  const label = (field: string) => fieldLabels.value[field] ?? field;

  const groups = useMemo(() => {
    const words = flat(query).split(/\s+/).filter(Boolean);
    const at = new Map<string, Requirement[]>();
    for (const v of values) {
      const said = flat(`${label(v.field)} ${v.value} ${v.scope ?? ""} ${v.citation?.quote ?? ""}`);
      if (!words.every((w) => said.includes(w))) continue;
      at.set(v.field, [...(at.get(v.field) ?? []), v]);
    }
    return [...at.entries()].sort(([a], [b]) => label(a).localeCompare(label(b)));
  }, [values, query, fieldLabels.value]);

  const shown = groups.reduce((n, [, vs]) => n + vs.length, 0);

  return (
    <section aria-labelledby="step-title" class="sheet">
      <div class="sheet-head">
        <div>
          <h2 id="step-title">{t("All values")}</h2>
          <p class="small muted">
            {count(values.length, "{n} value read in the CCTP", "{n} values read in the CCTP")}
            {query && <>, {count(shown, "{n} shown", "{n} shown")}</>}
          </p>
        </div>
        <label class="values-search">
          <Search aria-hidden="true" />
          <span class="visually-hidden">{t("Search the values")}</span>
          <input type="search" placeholder={t("Search the values")} value={query} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
        </label>
      </div>

      {groups.length === 0 ? (
        <p class="small muted">{t("No value matches.")}</p>
      ) : (
        <div class="sheet-scroll" tabIndex={0} role="region" aria-label={t("All values")}>
          <table class="values-table">
            <thead>
              <tr>
                <th scope="col">{t("Field")}</th>
                <th scope="col">{t("Value")}</th>
                <th scope="col">{t("Applies to")}</th>
                <th scope="col" class="values-page">{t("Page")}</th>
              </tr>
            </thead>
            <tbody>
              {groups.flatMap(([field, vs]) =>
                vs.map((v, i) => {
                  const cite = v.citation;
                  const loose = v.status !== "verified";
                  return (
                    <tr class={i === 0 ? "values-first" : undefined}>
                      {i === 0 ? (
                        <th scope="rowgroup" rowSpan={vs.length} class="small">
                          {label(field)}
                        </th>
                      ) : null}
                      <td>
                        {cite ? (
                          <button
                            type="button"
                            class="recap-source sheet-value"
                            onClick={() => showSource({ chunk_id: cite.chunk_id, page: cite.page, quote: cite.quote, value: v.value, where: label(field), picked: true })}
                          >
                            {v.value}
                          </button>
                        ) : (
                          <span class="sheet-value">{v.value}</span>
                        )}
                        {loose && <span class="small sheet-why"> {v.status === "invalid" ? t("does not look like a valid value") : t("quote not found word for word")}</span>}
                      </td>
                      <td class="small muted">{v.scope ?? ""}</td>
                      <td class="small values-page">{cite?.page ?? ""}</td>
                    </tr>
                  );
                }),
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
