// The tender's documents, by kind, with what was read in each: the joinery lot's CCTP and
// DPGF first, then the rest of the tender's folder, grouped by kind.
import { useRef, useState } from "preact/hooks";
import { FileSpreadsheet, FileText, Plus, X } from "lucide-preact";
import type { FileKind, TenderFile } from "../lib/api";
import { count, say, t } from "../lib/i18n";
import "./TenderFiles.css";

interface Props {
  files: TenderFile[] | null;
  busy: boolean;
  error: string | null;
  onAddDpgf: (file: File) => void;
  onRemoveDpgf: () => void;
}

export const KIND: Record<FileKind, string> = {
  cctp: "CCTP",
  dpgf: "DPGF",
  rc: say("Consultation rules"),
  ccap: say("Contract terms (CCAP)"),
  ae: say("Tender form (AE)"),
  cctp_other: say("Other lots' CCTPs"),
  dpgf_other: say("Other lots' price breakdowns"),
  plan: say("Plans"),
  asbestos: say("Asbestos surveys"),
  lead: say("Lead surveys"),
  thermal: say("Thermal studies"),
  acoustic: say("Acoustic studies"),
  survey: say("Other surveys and diagnostics"),
  safety: say("Site safety (PGC)"),
  schedule: say("Schedule"),
  form: say("Forms to fill"),
  photo: say("Photos"),
  other: say("Not sorted"),
};
// the order a joinery estimator looks for them in
const ORDER: FileKind[] = [
  "rc", "ccap", "ae", "asbestos", "lead", "thermal", "acoustic", "survey", "plan",
  "schedule", "safety", "form", "cctp_other", "dpgf_other", "photo", "other",
];

function Folder({ files }: { files: TenderFile[] }) {
  const rest = ORDER.map((kind) => [kind, files.filter((f) => f.kind === kind)] as const).filter(([, fs]) => fs.length);
  if (!rest.length) return null;
  return (
    <div class="folder">
      <h3 class="files-title">{t("Tender folder")}</h3>
      {rest.map(([kind, fs]) => (
        <details class="folder-kind">
          <summary>
            <span>{t(KIND[kind])}</span>
            <span class="faint">{fs.length}</span>
          </summary>
          <ul>
            {fs.map((f) => (
              <li>
                <a class="clip xs" href={f.url} download title={f.path ?? f.filename}>{f.path ?? f.filename}</a>
                {f.earlier && <span class="xs muted"> {t("(earlier issue)")}</span>}
              </li>
            ))}
          </ul>
        </details>
      ))}
    </div>
  );
}

export function TenderFiles({ files, busy, error, onAddDpgf, onRemoveDpgf }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [confirming, setConfirming] = useState(false);
  const dpgf = files?.find((f) => f.kind === "dpgf");

  return (
    <section class="tender-files" aria-labelledby="files-title">
      <h2 id="files-title" class="files-title">{t("Documents")}</h2>
      <ul>
        {files?.filter((f) => f.kind === "cctp" || f.kind === "dpgf").map((file) => (
          <li class="file" key={file.kind}>
            <span class="file-icon" aria-hidden="true">{file.kind === "dpgf" ? <FileSpreadsheet /> : <FileText />}</span>
            <span class="file-body">
              <span class="file-kind">{t(KIND[file.kind])}</span>
              <a class="file-name clip" href={file.url} download title={file.filename}>
                {file.filename}
              </a>
              <span class="file-read xs muted">
                {file.kind === "cctp"
                  ? count(file.read ?? 0, "{n} value read", "{n} values read")
                  : file.read === null
                    ? t("Not read")
                    : count(file.read, "{n} priced line read", "{n} priced lines read")}
              </span>
            </span>
            {file.kind === "dpgf" &&
              (confirming ? (
                <span class="file-confirm">
                  <button type="button" class="link-button danger" onClick={() => { setConfirming(false); onRemoveDpgf(); }}>
                    {t("Remove")}
                  </button>
                  <button type="button" class="link-button" onClick={() => setConfirming(false)}>
                    {t("Keep")}
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  class="icon-button"
                  aria-label={t("Remove the DPGF")}
                  title={t("Remove the DPGF")}
                  onClick={() => setConfirming(true)}
                >
                  <X aria-hidden="true" />
                </button>
              ))}
          </li>
        ))}
      </ul>

      {files && !dpgf && (
        <>
          <button type="button" class="file-add" disabled={busy} onClick={() => input.current?.click()}>
            <Plus aria-hidden="true" />
            <span>{busy ? t("Reading the DPGF…") : t("Add the DPGF")}</span>
          </button>
          <p class="xs faint file-hint">{t("An Excel file (.xlsx or .xls), or drop it on the page. Its priced lines go into the recap.")}</p>
          <input
            ref={input}
            type="file"
            accept=".xlsx,.xlsm,.xls"
            hidden
            onChange={(e) => {
              const file = e.currentTarget.files?.[0];
              if (file) onAddDpgf(file);
              e.currentTarget.value = "";
            }}
          />
        </>
      )}
      {error && <p class="file-error xs" role="alert">{t(error)}</p>}
      {files && <Folder files={files} />}
    </section>
  );
}
