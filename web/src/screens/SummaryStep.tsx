// Step 1, "Summary": what an agency reads to decide whether to answer the tender. The lot
// and where the works are, the frame materials and how much joinery there is, the dates
// and terms, the asbestos surveys' pages on joinery, and what the folder holds or lacks.
// Each fact keeps its passage and page; what no document gives is said, never guessed.
// The other steps hold the rest.
import { useEffect, useState } from "preact/hooks";
import { FileText, Printer } from "lucide-preact";
import { KIND } from "../components/TenderFiles";
import { tenders, type DropCheck, type FileKind, type SurveyPage, type Term, type TenderSummary } from "../lib/api";
import { count, say, t } from "../lib/i18n";
import { spans } from "../lib/pages";
import { href, type Step } from "../lib/router";
import { showSource } from "../lib/source";
import { daysLeft } from "../lib/deadline";
import { FIELDS, shown } from "../lib/terms";
import "./Sheet.css";
import "./Summary.css";

const POLL_MS = 3000;
const POLL_MOST = 200; // ten minutes: OCR of a long survey

/** The terms under each heading, in the order an agency weighs them. */
const DATES = ["deadline", "visit", "duration", "preparation", "validity"];
const ANSWER = ["qualifications", "criteria", "variants", "options", "price", "penalty", "retention"];
const LABEL = Object.fromEntries(FIELDS);

const MATERIALS: Record<string, string> = {
  pvc: "PVC",
  alu: say("aluminium"),
  boi: say("wood"),
  aci: say("steel"),
  mix: say("mixed materials"),
};

/** Per kind of item: its types in the CCTP, then its units in the DPGF. */
const ITEMS: Record<string, [string, string, string, string]> = {
  window: [say("{n} window type"), say("{n} window types"), say("{n} window"), say("{n} windows")],
  door: [say("{n} door type"), say("{n} door types"), say("{n} door"), say("{n} doors")],
  facade: [say("{n} glazed wall type"), say("{n} glazed wall types"), say("{n} glazed wall"), say("{n} glazed walls")],
  shutter: [say("{n} shutter type"), say("{n} shutter types"), say("{n} shutter"), say("{n} shutters")],
};

const PIECES: ("rc" | "ccap" | "ae" | "cctp" | "dpgf")[] = ["rc", "ccap", "ae", "cctp", "dpgf"];

function Source({ file, page, link, inline }: { file: string; page: number | null; link?: string; inline?: boolean }) {
  const Tag = inline ? "span" : "p";
  return (
    <Tag class={inline ? "small muted summary-from" : "small muted"}>
      {link ? (
        <a href={link} class="term-file">
          <FileText aria-hidden="true" />
          {file}
        </a>
      ) : (
        <span class="term-file">
          <FileText aria-hidden="true" />
          {file}
        </span>
      )}
      {page != null && <>, {t("page {n}", { n: page })}</>}
    </Tag>
  );
}

function Passage({ quote, file, page, link }: { quote: string; file: string; page: number | null; link?: string }) {
  return (
    <li>
      <blockquote>{quote}</blockquote>
      <Source file={file} page={page} link={link} />
    </li>
  );
}

function StepLink({ id, step, label }: { id: string; step: Step; label: string }) {
  return (
    <a class="small summary-more" href={href({ name: "tender", id, step })}>
      {label}
    </a>
  );
}

function Deadline({ term }: { term: Term }) {
  const left = term.text ? daysLeft(term.text) : null;
  if (left == null) return null;
  if (left < 0) return <span class="summary-late"> {count(-left, "closed {n} day ago", "closed {n} days ago")}</span>;
  if (left === 0) return <span class="summary-soon"> {t("today")}</span>;
  return <span class="term-lot"> {count(left, "in {n} day", "in {n} days")}</span>;
}

function TermRow({ id, name, term, links }: { id: string; name: string; term: Term & { others: number }; links: Record<string, string> }) {
  return (
    <div class="term">
      <dt>{t(LABEL[name] ?? name)}</dt>
      <dd>
        <p class="term-value summary-line">
          <span>
            {shown(term)}
            {name === "deadline" && <Deadline term={term} />}
            {term.lot === "other" && <span class="term-lot"> {t("(for another lot)")}</span>}
            {term.earlier && <span class="term-lot"> {t("(earlier issue)")}</span>}
          </span>
          <Source file={term.document} page={term.page} link={links[term.document]} inline />
        </p>
        <blockquote class="summary-quote">{term.quote}</blockquote>
        {term.others > 0 && (
          <p class="small sheet-why">
            {count(term.others, "The documents give {n} other answer: ", "The documents give {n} other answers: ")}
            <StepLink id={id} step="terms" label={t("see Rules and contract")} />
          </p>
        )}
      </dd>
    </div>
  );
}

/** Why a drop rule could not be checked. */
const UNCHECKED: Record<string, string> = {
  no_material: say("No frame material was found."),
  no_place: say("No place of works was found."),
  no_postcode: say("The place gives no postcode."),
  no_deadline: say("No offer deadline was found."),
  no_year: say("The deadline gives no year."),
  no_items: say("No joinery item was found."),
  no_units: say("The DPGF counts no units."),
  units_partial: say("Some items have no quantity in the DPGF: the units read are too few to judge."),
  material_cited: say("The CCTP names it, but no item to supply is made of it: read the passage."),
  no_survey: say("The folder holds no asbestos survey: ask for one."),
  read_surveys: say("No survey page on the joinery was found. Zeal never says there is no asbestos: read the surveys."),
  no_penalty: say("No delay penalty was found."),
  penalty_form: say("The penalty is not given in the unit the rule sets."),
  no_visit: say("No site visit clause was found."),
  no_qualification: say("No qualification asked was found."),
};

const STATUS: Record<DropCheck["status"], [string, string]> = {
  drop: [say("Drop reason"), "summary-late"],
  pending: [say("Still being read"), "muted"],
  unchecked: [say("Not checked"), "summary-soon"],
  met: [say("Rule met"), "muted"],
};

/** What was read for the rule, in words. */
function read(d: DropCheck): string {
  if (d.kind === "material" && d.found?.length) return d.found.map((m) => t(MATERIALS[m] ?? m)).join(", ");
  if (d.kind === "item_kind" && d.counts)
    return Object.entries(d.counts)
      .map(([k, n]) => (ITEMS[k] ? count(n, ITEMS[k]![0], ITEMS[k]![1]) : k))
      .join(", ");
  if (d.kind === "place" && d.found?.length) return t("department {n}", { n: d.found[0]! });
  if (d.kind === "deadline" && d.days != null)
    return d.days < 0 ? count(-d.days, "closed {n} day ago", "closed {n} days ago") : count(d.days, "{n} day left", "{n} days left");
  if (d.kind === "lot_size" && d.types != null) {
    const types = count(d.types, "{n} item type", "{n} item types");
    return d.units != null ? `${types}, ${count(d.units, "{n} unit", "{n} units")}` : types;
  }
  if (d.kind === "fire_rated" && d.found?.length) return d.found.join(", ");
  if (d.kind === "visit" && d.status === "drop") return t("mandatory visit");
  if (d.kind === "qualification" && d.status === "drop" && d.found?.length)
    return t("not held: {codes}", { codes: d.found.join(", ") });
  if (d.kind === "asbestos" && d.pages) return count(d.pages, "{n} survey page on the joinery", "{n} survey pages on the joinery");
  return "";
}

/** The company's drop rules, at the top: the broken ones with their passages, then those
 * that could not be checked, then those met. */
function Drops({ drops, assumed }: { drops: DropCheck[]; assumed: boolean }) {
  if (!drops.length) return null;
  const broken = drops.filter((d) => d.status === "drop").length;
  return (
    <section class={broken ? "summary-drops is-drop" : "summary-drops"} aria-labelledby="drops-title">
      <h3 id="drops-title" class="summary-heading">
        {broken ? count(broken, "{n} drop reason", "{n} drop reasons") : t("The company's drop rules")}
      </h3>
      {assumed && (
        <p class="small sheet-why" role="note">
          {t("Assumed rules: guesses the company has not confirmed yet.")}
        </p>
      )}
      <dl class="terms">
        {drops.map((d) => {
          const [word, tone] = STATUS[d.status];
          const said = read(d);
          return (
            <div class="term">
              <dt>{d.label}</dt>
              <dd>
                <p class="term-value">
                  <span class={tone}>{t(word)}</span>
                  {said && <> · {said}</>}
                </p>
                {d.why && UNCHECKED[d.why] && <p class="small sheet-why">{t(UNCHECKED[d.why]!)}</p>}
                {d.status !== "met" && d.passages?.length ? (
                  <ul class="term-passages">
                    {d.passages.map((p) => (
                      <li>
                        <blockquote class="summary-quote">{p.quote}</blockquote>
                        {p.document && <Source file={p.document} page={p.page} link={p.link ?? undefined} />}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

function Missing({ names }: { names: string[] }) {
  if (!names.length) return null;
  return (
    <p class="small muted summary-missing">
      {t("Not found in the documents read: {fields}.", { fields: names.map((n) => t(LABEL[n] ?? n)).join(", ") })}
    </p>
  );
}

function Pages({ pages }: { pages: SurveyPage[] }) {
  return (
    <ul class="term-passages">
      {pages.map((p) => (
        <Passage quote={p.quote} file={p.document} page={p.page} />
      ))}
    </ul>
  );
}

export function SummaryStep({ id }: { id: string }) {
  const [found, setFound] = useState<TenderSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setFound(null);
    setError(null);
    const ask = (tries: number) =>
      tenders.summary(id).then(
        (summary) => {
          if (!live) return;
          setFound(summary);
          if (summary.pending.length && tries < POLL_MOST) timer = setTimeout(() => void ask(tries + 1), POLL_MS);
        },
        (e: Error) => live && setError(e.message),
      );
    void ask(0);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id]);

  const s = found;
  const links = s?.links ?? {};
  const pending = new Set(s?.pending ?? []);
  const term = (name: string) => s?.terms[name];
  const missing = (names: string[]) => names.filter((n) => s?.missing_terms.includes(n));
  const asbestos = s?.asbestos;
  const lot = s?.lot;
  const place = term("place");

  return (
    <section aria-labelledby="step-title" class="sheet summary">
      <div class="sheet-head">
        <div>
          <h2 id="step-title">{t("Summary")}</h2>
          <p class="small muted">{t("What decides whether to answer, each fact with its passage and page. The other steps hold the rest.")}</p>
        </div>
        <button type="button" class="btn btn-ghost summary-print" onClick={() => print()}>
          <Printer aria-hidden="true" />
          {t("Print")}
        </button>
      </div>

      {error && <p class="notice-error" role="alert">{t(error)}</p>}
      {!s && !error && <p class="muted small coming">{t("Gathering what each document gives…")}</p>}
      {s && s.pending.length > 0 && (
        <p class="small muted summary-pending" role="status">
          {pending.has("cctp")
            ? t("The CCTP is still being read: this page fills in as it ends.")
            : pending.has("terms")
              ? t("The consultation rules and contract are still being read.")
              : t("The asbestos surveys are still being read; the rest is here.")}
        </p>
      )}
      {s && !s.folder && (
        <p class="small sheet-why">
          {t("This tender started from its CCTP alone. Add it again from its whole folder to read its consultation rules, contract and surveys.")}
        </p>
      )}

      {s && (
        <>
          <Drops drops={s.drops ?? []} assumed={!!s.drops_assumed} />
          <h3 class="summary-heading">{t("The lot")}</h3>
          <dl class="terms">
            {lot && (
              <div class="term">
                <dt>{t("Joinery lot")}</dt>
                <dd>
                  <p class="term-value summary-line">
                    <span>{t("Lot {n}: {title}", { n: lot.numbers.split(",").join(", "), title: lot.title })}</span>
                    <Source file={lot.path} page={lot.page} link={lot.link} inline />
                  </p>
                </dd>
              </div>
            )}
            {place && <TermRow id={id} name="place" term={place} links={links} />}
            {s.materials.length > 0 && (
              <div class="term">
                <dt>{t("Frame materials")}</dt>
                <dd>
                  <p class="term-value">
                    {s.materials
                      .map((m) => {
                        const name = t(MATERIALS[m.material] ?? m.material);
                        return m.items ? `${name} (${count(m.items, say("{n} type"), say("{n} types"))})` : name;
                      })
                      .join(", ")}
                  </p>
                  <ul class="term-passages">
                    {s.materials.map((m) => (
                      <li>
                        <blockquote>{m.quote}</blockquote>
                        <p class="small muted">
                          {m.chunk_id ? (
                            <button
                              type="button"
                              class="summary-source term-file"
                              onClick={() => showSource({ chunk_id: m.chunk_id!, page: m.page, quote: m.quote, value: m.value, where: t("Frame materials"), picked: true })}
                            >
                              <FileText aria-hidden="true" />
                              {s.pieces.cctp[0]}
                            </button>
                          ) : (
                            s.pieces.cctp[0]
                          )}
                          {m.page != null && <>, {t("page {n}", { n: m.page })}</>}
                        </p>
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            )}
            {s.items.length > 0 && (
              <div class="term">
                <dt>{t("Joinery to supply")}</dt>
                <dd>
                  <p class="term-value">
                    {s.items
                      .map((i) => (ITEMS[i.kind] ? count(i.items, ITEMS[i.kind]![0], ITEMS[i.kind]![1]) : ""))
                      .filter(Boolean)
                      .join(", ")}
                    <span class="term-lot"> {t("in the CCTP")}</span>
                  </p>
                  {s.items.some((i) => i.units) && (
                    <p class="term-value">
                      {s.items
                        .filter((i) => i.units && ITEMS[i.kind])
                        .map((i) => count(i.units!, ITEMS[i.kind]![2], ITEMS[i.kind]![3]))
                        .join(", ")}
                      <span class="term-lot"> {t("priced in the DPGF")}</span>
                    </p>
                  )}
                  {s.dpgf && s.dpgf.left > 0 && (
                    <p class="small sheet-why">
                      {t(
                        s.dpgf.left === 1
                          ? "{n} of the DPGF's {m} lines gives no quantity: it is to measure."
                          : "{n} of the DPGF's {m} lines give no quantity: they are to measure.",
                        { n: s.dpgf.left, m: s.dpgf.lines },
                      )}
                    </p>
                  )}
                  <StepLink id={id} step="recap" label={t("See the recap")} />
                </dd>
              </div>
            )}
          </dl>
          {!pending.has("cctp") && !s.materials.length && !s.items.length && (
            <p class="small muted summary-missing">{t("The CCTP names no frame material and no joinery item that could be read.")}</p>
          )}
          <Missing names={missing(["place"])} />

          {(s.folder || s.terms_read) && <h3 class="summary-heading">{t("Dates")}</h3>}
          {s.terms_read ? (
            <>
              <dl class="terms">
                {DATES.map((n) => {
                  const found = term(n);
                  return found ? <TermRow id={id} name={n} term={found} links={links} /> : null;
                })}
              </dl>
              <Missing names={missing(DATES)} />
            </>
          ) : (
            !pending.has("terms") && s.folder && (
              <p class="small sheet-why">{t("The folder holds no consultation rules (RC), contract terms (CCAP) or form of agreement (AE) that could be read.")}</p>
            )
          )}

          {s.terms_read && (
            <>
              <h3 class="summary-heading">{t("Answering and contract")}</h3>
              <dl class="terms">
                {ANSWER.map((n) => {
                  const found = term(n);
                  return found ? <TermRow id={id} name={n} term={found} links={links} /> : null;
                })}
              </dl>
              <Missing names={missing(ANSWER)} />
            </>
          )}

          {s.folder && <h3 class="summary-heading">{t("Asbestos and lead")}</h3>}
          {pending.has("asbestos") && <p class="muted small">{t("Looking through the surveys…")}</p>}
          {asbestos && (
            <dl class="terms">
              {asbestos.surveys === 0 && asbestos.read.length === 0 ? (
                <div class="term">
                  <dt>{t("Asbestos survey")}</dt>
                  <dd>
                    <p class="term-value summary-ask">{t("None in the folder")}</p>
                    <p class="small sheet-why">{t("Ask for it before pricing work on existing frames.")}</p>
                  </dd>
                </div>
              ) : asbestos.joinery_count > 0 ? (
                <div class="term">
                  <dt>{t("Joinery materials with asbestos found")}</dt>
                  <dd>
                    <p class="term-value">{count(asbestos.joinery_count, "{n} page to read", "{n} pages to read")}</p>
                    <Pages pages={asbestos.joinery} />
                    <StepLink id={id} step="asbestos" label={t("See every page in Asbestos")} />
                  </dd>
                </div>
              ) : (
                asbestos.read.length > 0 && (
                  <div class="term">
                    <dt>{t("Joinery materials with asbestos found")}</dt>
                    <dd>
                      <p class="term-value">{t("No page found")}</p>
                      <p class="small sheet-why">{t("This is no proof there is none: read the conclusions.")}</p>
                      <Pages pages={asbestos.conclusions} />
                      <StepLink id={id} step="asbestos" label={t("See the surveys' pages in Asbestos")} />
                    </dd>
                  </div>
                )
              )}
              {(asbestos.unread.length > 0 || Object.keys(asbestos.skipped).length > 0) && (
                <div class="term">
                  <dt>{t("Survey pages not read")}</dt>
                  <dd>
                    <ul class="summary-list small">
                      {asbestos.unread.map((file) => (
                        <li>{t("{file}: no text could be read", { file })}</li>
                      ))}
                      {Object.entries(asbestos.skipped).map(([file, pages]) => (
                        <li>{t(pages.length === 1 ? "{file}: page {pages}" : "{file}: pages {pages}", { file, pages: spans(pages) })}</li>
                      ))}
                    </ul>
                    <p class="small sheet-why">{t("Read them by hand.")}</p>
                  </dd>
                </div>
              )}
            </dl>
          )}
          {s.folder && (
            <dl class="terms summary-tight">
              <div class="term">
                <dt>{t("Lead survey")}</dt>
                <dd>
                  {s.lead.length ? (
                    s.lead.map((f) => <Source file={f} page={null} link={links[f]} />)
                  ) : (
                    <p class="small muted">{t("None in the folder")}</p>
                  )}
                </dd>
              </div>
            </dl>
          )}

          <h3 class="summary-heading">{t("The folder")}</h3>
          <dl class="terms summary-tight">
            {PIECES.map((kind) => (
              <div class="term">
                <dt>{kind === "cctp" || kind === "dpgf" ? kind.toUpperCase() : t(KIND[kind as FileKind])}</dt>
                <dd>
                  {s.pieces[kind].length ? (
                    s.pieces[kind].map((f) => <Source file={f} page={null} link={links[f]} />)
                  ) : s.folder ? (
                    <p class="small sheet-why">{t("Not in the folder")}</p>
                  ) : (
                    <p class="small muted">{t("Not given")}</p>
                  )}
                  {kind === "dpgf" && s.pieces.dpgf.length > 0 && !s.dpgf && (
                    <p class="small muted">{t("Not read: only a DPGF in Excel is read.")}</p>
                  )}
                </dd>
              </div>
            ))}
            {s.folder && (
              <div class="term">
                <dt>{t("Studies")}</dt>
                <dd>
                  {[...s.studies.thermal, ...s.studies.acoustic].length ? (
                    [...s.studies.thermal, ...s.studies.acoustic].map((f) => <Source file={f} page={null} link={links[f]} />)
                  ) : (
                    <p class="small muted">{t("No thermal or acoustic study in the folder")}</p>
                  )}
                </dd>
              </div>
            )}
            {s.folder && (
              <div class="term">
                <dt>{t("Plans")}</dt>
                <dd>
                  <p class="small">{count(s.plans, "{n} plan", "{n} plans")}</p>
                  {s.earlier > 0 && (
                    <p class="small muted">
                      {count(s.earlier, "{n} piece is given again in a later issue: the latest is read.", "{n} pieces are given again in a later issue: the latest are read.")}
                    </p>
                  )}
                </dd>
              </div>
            )}
            {s.unread.length > 0 && (
              <div class="term">
                <dt>{t("Pages with no text")}</dt>
                <dd>
                  <ul class="summary-list small">
                    {s.unread.map((u) => (
                      <li>
                        {u.unread.length === u.pages
                          ? t("{file}: all {n} pages are images", { file: u.path, n: u.pages })
                          : t(u.unread.length === 1 ? "{file}: page {pages} of {n}" : "{file}: pages {pages} of {n}", { file: u.path, pages: spans(u.unread), n: u.pages })}
                      </li>
                    ))}
                  </ul>
                  <p class="small sheet-why">
                    {s.ocr ? t("They are read by OCR, which can misread: check what was read from them.") : t("They are not read here: read them by hand.")}
                  </p>
                </dd>
              </div>
            )}
          </dl>
        </>
      )}
    </section>
  );
}
