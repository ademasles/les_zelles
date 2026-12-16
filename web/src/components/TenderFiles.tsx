// The tender's documents, by kind, with what was read in each. For now a tender is its
// CCTP and, when added, its DPGF; reading the whole folder comes with roadmap item 1A.0.
import { useRef, useState } from "preact/hooks";
import { FileSpreadsheet, FileText, Plus, X } from "lucide-preact";
import type { TenderFile } from "../lib/api";
import { count, t } from "../lib/i18n";
import "./TenderFiles.css";

interface Props {
  files: TenderFile[] | null;
  busy: boolean;
  error: string | null;
  onAddDpgf: (file: File) => void;
  onRemoveDpgf: () => void;
}

const KIND: Record<TenderFile["kind"], string> = { cctp: "CCTP", dpgf: "DPGF" };

export function TenderFiles({ files, busy, error, onAddDpgf, onRemoveDpgf }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [confirming, setConfirming] = useState(false);
  const dpgf = files?.find((f) => f.kind === "dpgf");

  return (
    <section class="tender-files" aria-labelledby="files-title">
      <h2 id="files-title" class="files-title">{t("Documents")}</h2>
      <ul>
        {files?.map((file) => (
          <li class="file" key={file.kind}>
            <span class="file-icon" aria-hidden="true">{file.kind === "dpgf" ? <FileSpreadsheet /> : <FileText />}</span>
            <span class="file-body">
              <span class="file-kind">{KIND[file.kind]}</span>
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
          <p class="xs faint file-hint">{t("An .xlsx file, or drop it on the page. Its priced lines go into the recap.")}</p>
          <input
            ref={input}
            type="file"
            accept=".xlsx,.xlsm"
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
      <p class="xs faint file-hint">{t("The other documents of the tender folder come with folder reading.")}</p>
    </section>
  );
}
