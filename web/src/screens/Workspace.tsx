import { useEffect, useLayoutEffect, useState } from "preact/hooks";
import { Download, Paperclip } from "lucide-preact";
import { Mark } from "../components/Mark";
import { Menu, type MenuItem } from "../components/Menu";
import { Splitter, usePaneWidth } from "../components/Splitter";
import { DropVeil } from "../components/DropVeil";
import { Tape } from "../components/Tape";
import { SourcePane } from "../components/SourcePane";
import { TenderFiles } from "../components/TenderFiles";
import { TopBar } from "../components/TopBar";
import { fileUrl, tenders, type DocumentDetail, type ReviewedRecap, type TenderFile } from "../lib/api";
import { useFileDrop } from "../lib/drop";
import { count, date, lang, say, t, time } from "../lib/i18n";
import { STEPS, href, type Step } from "../lib/router";
import { info } from "../lib/session";
import { showSource, source } from "../lib/source";
import { CheckStep } from "./CheckStep";
import { HandoverStep } from "./HandoverStep";
import { QuestionsStep } from "./QuestionsStep";
import { RecapStep } from "./RecapStep";
import { SummaryStep } from "./SummaryStep";
import { TermsStep } from "./TermsStep";
import { AsbestosStep } from "./AsbestosStep";
import { ValuesStep } from "./ValuesStep";
import "./Workspace.css";

const STEP_NAMES: Record<Step, string> = {
  summary: say("Summary"),
  check: say("To check"),
  recap: say("Recap"),
  handover: say("Hand-over sheet"),
  values: say("All values"),
  questions: say("Questions to the client"),
  terms: say("Rules and contract"),
  asbestos: say("Asbestos"),
};

export function Workspace({ id, step }: { id: string; step: Step }) {
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [recap, setRecap] = useState<ReviewedRecap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pane, setPane] = usePaneWidth("zeal_source_width", 480);
  const [files, setFiles] = useState<TenderFile[] | null>(null);
  const [filesBusy, setFilesBusy] = useState(false);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [filesOpen, setFilesOpen] = useState(false);

  const language = lang.value;
  const loadRecap = () =>
    tenders.recap(id, language).then(setRecap, () => setRecap(null));

  const refresh = () => {
    void loadRecap();
    tenders.files(id).then(setFiles, () => setFiles(null));
  };

  useEffect(() => {
    setDoc(null);
    setError(null);
    setFiles(null);
    setFilesError(null);
    tenders.detail(id).then(setDoc, (e: Error) => setError(e.message));
    refresh();
  }, [id]);

  useEffect(() => {
    void loadRecap();
  }, [language]);

  // each step picks its own source: cleared before the step's own effects run
  useLayoutEffect(() => showSource(null), [step]);

  const addDpgf = async (file: File) => {
    setFilesError(null);
    if (!/\.xls[xm]?$/i.test(file.name)) {
      setFilesError(say("Only the DPGF, as an Excel file, can be added to a tender for now."));
      return;
    }
    setFilesBusy(true);
    try {
      await tenders.addDpgf(id, file);
      refresh();
    } catch (e) {
      setFilesError((e as Error).message);
    } finally {
      setFilesBusy(false);
    }
  };

  const removeDpgf = async () => {
    setFilesError(null);
    try {
      await tenders.removeDpgf(id);
      refresh();
    } catch (e) {
      setFilesError((e as Error).message);
    }
  };

  const dragging = useFileDrop((dropped) => {
    const file = dropped[0];
    if (file) void addDpgf(file);
  });

  const sheet = doc?.sheet;
  const title = sheet?.title || sheet?.filename || "";
  const toCheck = recap?.counts.to_check ?? 0;

  const exports: MenuItem[] = [
    { label: t("Recap (.xlsx)"), hint: files?.some((f) => f.kind === "dpgf") ? t("One column per joinery item, with the DPGF's priced lines") : t("One column per joinery item, each value with its page"), href: fileUrl(id, "recap.xlsx"), download: true },
    ...(info.value?.handover
      ? [{ label: t("Hand-over sheet"), hint: t("The firm's sheet, ready to print"), href: fileUrl(id, "handover.html") }]
      : []),
    { label: t("All values (.xlsx)"), hint: t("Every value read, with its source"), href: fileUrl(id, "export.xlsx"), download: true },
    { label: "CSV", hint: t("For another tool"), href: fileUrl(id, "export.csv"), download: true },
    { label: "JSON", hint: t("For another tool"), href: fileUrl(id, "export.json"), download: true },
  ];

  return (
    <>
      <TopBar
        trail={
          <>
            <a href="#/">{t("Tenders")}</a>
            <span class="sep" aria-hidden="true">/</span>
            <span class="here clip">{title}</span>
          </>
        }
      />
      <div class="ws" style={{ "--pane": `${pane}px` }}>
        <header class="ws-head">
          <div class="ws-title">
            <h1 class="clip" title={title}>{title || " "}</h1>
            {sheet && (
              <p class="ws-meta small muted">
                {sheet.lots.length > 0 && <span>{sheet.lots.join(", ")}</span>}
                <span class="mono">{sheet.filename}</span>
                <span>
                  {t("read on {date} at {time}", { date: date(sheet.generated_at), time: time(sheet.generated_at) })}
                </span>
              </p>
            )}
          </div>
          <div class="ws-progress" aria-live="polite">
            {recap && (
              <>
                {toCheck ? (
                  <span class="to-check"><span aria-hidden="true"><Mark state="check" quiet /></span>{count(toCheck, "{n} line to check", "{n} lines to check")}</span>
                ) : (
                  <span class="all-checked"><span aria-hidden="true"><Mark state="kept" quiet /></span>{t("Nothing left to check")}</span>
                )}
                <Tape counts={recap.counts} />
                <span class="faint small">{count(recap.counts.drafted, "{n} line in the recap", "{n} lines in the recap")}</span>
              </>
            )}
          </div>
          <div class="ws-actions">
            <details class="about">
              <summary class="btn btn-ghost">{t("About this analysis")}</summary>
              {sheet && (
                <dl class="about-panel small">
                  <dt>{t("Read by")}</dt>
                  <dd>{sheet.model === "rules" ? t("the rules") : sheet.model}</dd>
                  <dt>{t("Version")}</dt>
                  <dd class="mono">{sheet.app_version ?? t("Not recorded")}</dd>
                  <dt>{t("Rules")}</dt>
                  <dd class="mono">{sheet.rules_fingerprint ?? t("Not recorded")}</dd>
                  <dt>{t("Settings")}</dt>
                  <dd class="mono">{sheet.settings_fingerprint ?? t("Not recorded")}</dd>
                  <dt>{t("Values read")}</dt>
                  <dd>{sheet.requirements.length}</dd>
                  <dt>{t("Fields covered")}</dt>
                  <dd>{Math.round((doc?.coverage ?? 0) * 100)} %</dd>
                </dl>
              )}
            </details>
            <Menu variant="primary" icon={<Download />} label={t("Export")} items={exports} />
          </div>
        </header>

        <div class="ws-rail">
        <nav class="ws-steps" aria-label={t("Steps")}>
          <ol>
            {STEPS.map((s, i) => (
              <li>
                <a href={href({ name: "tender", id, step: s })} aria-current={s === step ? "page" : undefined}>
                  <span class="step-no">{i + 1}</span>
                  <span>{t(STEP_NAMES[s])}</span>
                  {s === "check" && toCheck > 0 && <span class="step-count">{toCheck}</span>}
                </a>
              </li>
            ))}
          </ol>
        </nav>
        <button type="button" class="ws-files-toggle btn btn-ghost" aria-expanded={filesOpen} aria-controls="ws-files" onClick={() => setFilesOpen(!filesOpen)}>
          <Paperclip aria-hidden="true" />
          {t("Documents")}
          {files && <span class="faint">{files.length}</span>}
        </button>
        <div id="ws-files" class={`ws-files ${filesOpen ? "is-open" : ""}`}>
          <TenderFiles files={files} busy={filesBusy} error={filesError} onAddDpgf={(f) => void addDpgf(f)} onRemoveDpgf={() => void removeDpgf()} />
        </div>
        </div>

        <main id="main" tabIndex={-1} class="ws-main">
          {error ? (
            <p class="notice-error" role="alert">{t(error)}</p>
          ) : step === "summary" ? (
            <SummaryStep id={id} />
          ) : step === "check" && recap ? (
            <CheckStep id={id} reviewed={recap} onChanged={loadRecap} />
          ) : step === "recap" && recap ? (
            <RecapStep id={id} reviewed={recap} onChanged={loadRecap} />
          ) : step === "handover" && info.value?.handover ? (
            <HandoverStep id={id} />
          ) : step === "values" && sheet ? (
            <ValuesStep values={sheet.requirements} />
          ) : step === "questions" && recap ? (
            <QuestionsStep reviewed={recap} />
          ) : step === "terms" ? (
            <TermsStep id={id} />
          ) : step === "asbestos" ? (
            <AsbestosStep id={id} />
          ) : (
            <section aria-labelledby="step-title">
              <h2 id="step-title">{t(STEP_NAMES[step])}</h2>
              {step === "handover" && info.value && !info.value.handover ? (
                <p class="muted small coming">
                  {t("No hand-over sheet is set for this office. Its administrator adds the firm's sheet in the settings (ZEAL_RECAP_TEMPLATE); until then, the recap is the sheet to hand over.")}
                </p>
              ) : (
                <p class="muted small coming">{t("Loading…")}</p>
              )}
            </section>
          )}
        </main>

        <Splitter width={pane} onWidth={setPane} />

        <aside class={`ws-source ${source.value?.picked ? "is-open" : ""}`} aria-label={t("Source")}>
          <SourcePane id={id} paginated={!!doc?.paginated} />
        </aside>
      </div>
      {dragging && <DropVeil label={t("Drop the DPGF to add it to this tender")} />}
    </>
  );
}
