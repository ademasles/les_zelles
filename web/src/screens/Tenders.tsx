import { useEffect, useRef, useState } from "preact/hooks";
import { FilePlus2, X } from "lucide-preact";
import { Button } from "../components/Button";
import { TopBar } from "../components/TopBar";
import { api, type DocumentRow } from "../lib/api";
import { count, date, say, t, time } from "../lib/i18n";
import { href } from "../lib/router";
import { info } from "../lib/session";
import { addTender, dismiss, uploads } from "../lib/upload";
import "./Tenders.css";

const ACCEPT = ".pdf,.docx,.txt,.md";

const STATUS: Record<string, string> = {
  ready: say("Analysed"),
  done: say("Analysed"),
  queued: say("Waiting"),
  running: say("Analysing"),
  failed: say("Failed"),
};

export function Tenders() {
  const [rows, setRows] = useState<DocumentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const load = () =>
    api.documents().then(
      (docs) => setRows(docs),
      (e: Error) => setError(e.message),
    );
  useEffect(() => void load(), []);

  const take = (files: FileList | null) => {
    for (const file of Array.from(files ?? [])) void addTender(file, load);
  };

  useEffect(() => {
    let depth = 0;
    const enter = (e: DragEvent) => {
      if (!e.dataTransfer?.types.includes("Files")) return;
      depth += 1;
      setDragging(true);
    };
    const leave = () => {
      depth = Math.max(0, depth - 1);
      if (!depth) setDragging(false);
    };
    const over = (e: DragEvent) => e.preventDefault();
    const drop = (e: DragEvent) => {
      e.preventDefault();
      depth = 0;
      setDragging(false);
      take(e.dataTransfer?.files ?? null);
    };
    addEventListener("dragenter", enter);
    addEventListener("dragleave", leave);
    addEventListener("dragover", over);
    addEventListener("drop", drop);
    return () => {
      removeEventListener("dragenter", enter);
      removeEventListener("dragleave", leave);
      removeEventListener("dragover", over);
      removeEventListener("drop", drop);
    };
  }, []);

  const sentTo = info.value?.sends_text_to ?? [];

  return (
    <>
      <TopBar trail={<span class="here">{t("Tenders")}</span>} />
      <main id="main" tabIndex={-1} class="page">
        <div class="page-head">
          <div>
            <h1>{t("Tenders")}</h1>
            {rows && <p class="muted small">{count(rows.length, "{n} tender", "{n} tenders")}</p>}
          </div>
          <div class="page-actions">
            <input ref={picker} type="file" accept={ACCEPT} multiple hidden onChange={(e) => take((e.currentTarget as HTMLInputElement).files)} />
            <Button variant="primary" icon={<FilePlus2 />} onClick={() => picker.current?.click()}>
              {t("New tender")}
            </Button>
          </div>
        </div>

        <p class="drop-line small muted">
          {t("For now a tender starts from the joinery lot's CCTP: drop it anywhere on this page (PDF, DOCX, TXT or MD, up to {mb} MB). Reading the whole tender folder comes next.", { mb: info.value?.max_upload_mb ?? 50 })}
          {sentTo.length > 0 && (
            <strong class="sent"> {t("Its text will be sent to {where}", { where: sentTo.join(", ") })}</strong>
          )}
        </p>

        {uploads.value.length > 0 && (
          <ul class="uploads" aria-live="polite">
            {uploads.value.map((u) => (
              <li class={u.error ? "upload upload-failed" : "upload"}>
                <span class="mono clip">{u.name}</span>
                <span class="upload-stage small">{u.error ? t(u.error) : t(u.stage)}</span>
                <span class="upload-bar" aria-hidden="true"><span style={{ width: `${Math.round(u.progress * 100)}%` }} /></span>
                {u.done && u.documentId && !u.error ? (
                  <a class="small" href={href({ name: "tender", id: u.documentId, step: "check" })}>{t("Open")}</a>
                ) : (
                  <span />
                )}
                {u.done && (
                  <button type="button" class="icon-btn" aria-label={t("Dismiss")} onClick={() => dismiss(u.name)}>
                    <X />
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}

        {error && <p class="notice-error" role="alert">{t(error)}</p>}

        {rows && rows.length === 0 && (
          <div class="empty">
            <p>{t("No tender yet.")}</p>
            <p class="muted small">{t("Start one from the CCTP of a joinery lot: each value read comes with the passage it comes from.")}</p>
          </div>
        )}

        {rows && rows.length > 0 && (
          <table class="grid tenders">
            <thead>
              <tr>
                <th scope="col">{t("Tender")}</th>
                <th scope="col">{t("Added by")}</th>
                <th scope="col">{t("Added on")}</th>
                <th scope="col" class="num">{t("Values")}</th>
                <th scope="col">{t("State")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((doc) => (
                <tr>
                  <td>
                    <a class="row-link" href={href({ name: "tender", id: doc.id, step: "check" })}>
                      <span class="tender-title">{doc.title || doc.filename}</span>
                      {doc.title && <span class="faint xs">{doc.filename}</span>}
                    </a>
                  </td>
                  <td class="by">{doc.added_by ?? <span class="faint">{t("Not recorded")}</span>}</td>
                  <td class="nowrap when">
                    {date(doc.created_at)} <span class="faint">{time(doc.created_at)}</span>
                  </td>
                  <td class="num">
                    {doc.requirements}
                    <span class="narrow-only"> {t("values")}</span>
                  </td>
                  <td>
                    <span class={`status status-${doc.status}`}>{t(STATUS[doc.status] ?? doc.status)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </main>
      {dragging && (
        <div class="drop-veil" aria-hidden="true">
          <p>{t("Drop to analyse")}</p>
        </div>
      )}
    </>
  );
}
