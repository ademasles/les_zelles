import { useEffect, useRef, useState } from "preact/hooks";
import { FilePlus2, FolderPlus, Trash2, X } from "lucide-preact";
import { Button } from "../components/Button";
import { TopBar } from "../components/TopBar";
import { api, tenders, type DocumentRow } from "../lib/api";
import { count, date, say, t, time } from "../lib/i18n";
import { href } from "../lib/router";
import { auth, info } from "../lib/session";
import { addFolder, addTender, dismiss, uploads } from "../lib/upload";
import { DropVeil } from "../components/DropVeil";
import { pickedFiles, pickedFrom, useFileDrop, type Picked } from "../lib/drop";
import "./Tenders.css";

const ACCEPT = ".pdf,.docx,.txt,.md,.zip";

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
  const picker = useRef<HTMLInputElement>(null);
  const folderPicker = useRef<HTMLInputElement>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const admin = auth.value.state === "in" && auth.value.me.role === "admin";

  const remove = async (id: string) => {
    setError(null);
    try {
      await tenders.remove(id);
      setConfirm(null);
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const load = () =>
    api.documents().then(
      (docs) => setRows(docs),
      (e: Error) => setError(e.message),
    );
  useEffect(() => void load(), []);

  // One CCTP alone starts a tender as before; a folder, a zip or several files are one
  // tender's folder, sorted by the server.
  const take = (items: Picked[]) => {
    if (!items.length) return;
    const only = items[0]!;
    if (items.length === 1 && !/\.zip$/i.test(only.file.name) && !only.path.includes("/")) {
      void addTender(only.file, load);
      return;
    }
    const top = only.path.includes("/") ? only.path.split("/")[0]! : items.length === 1 ? only.file.name : t("Tender folder");
    void addFolder(top, items, load);
  };

  const dragging = useFileDrop((files, data) => void pickedFrom(data).then(take, () => take(pickedFiles(files))));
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
            <input ref={picker} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { take(pickedFiles(e.currentTarget.files)); e.currentTarget.value = ""; }} />
            <input ref={folderPicker} type="file" hidden {...{ webkitdirectory: "" }} onChange={(e) => { take(pickedFiles(e.currentTarget.files)); e.currentTarget.value = ""; }} />
            <Button icon={<FolderPlus />} onClick={() => folderPicker.current?.click()}>
              {t("From a folder")}
            </Button>
            <Button variant="primary" icon={<FilePlus2 />} onClick={() => picker.current?.click()}>
              {t("New tender")}
            </Button>
          </div>
        </div>

        <p class="drop-line small muted">
          {t("Drop the tender's whole folder (DCE) or its zip anywhere on this page: its files are sorted by kind, and the joinery lot's CCTP and DPGF are read. A CCTP alone works too (PDF, DOCX, TXT or MD).")}
          {sentTo.length > 0 && (
            <strong class="sent"> {t("Its text will be sent to {where}", { where: sentTo.join(", ") })}</strong>
          )}
        </p>

        {uploads.value.length > 0 && (
          <ul class="uploads" aria-live="polite">
            {uploads.value.map((u) => (
              <li class={u.error ? "upload upload-failed" : "upload"}>
                <span class="mono clip">
                  {u.name}
                  {u.files != null && <span class="faint"> {count(u.files, "{n} file", "{n} files")}</span>}
                </span>
                <span class="upload-stage small">
                  {u.error ? t(u.error) : t(u.stage)}
                  {u.choices && (
                    <span class="upload-choices">
                      {u.choices.cctps.map((path) => (
                        <button type="button" class="link-button" onClick={() => void addFolder(u.name, u.choices!.items, load, path)}>
                          {path}
                        </button>
                      ))}
                    </span>
                  )}
                </span>
                <span class="upload-bar" aria-hidden="true"><span style={{ width: `${Math.round(u.progress * 100)}%` }} /></span>
                {u.done && u.documentId && !u.error ? (
                  <a class="small" href={href({ name: "tender", id: u.documentId, step: "summary" })}>{t("Open")}</a>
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
                {admin && <th scope="col"><span class="visually-hidden">{t("Actions")}</span></th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((doc) => (
                <tr>
                  <td>
                    <a class="row-link" href={href({ name: "tender", id: doc.id, step: "summary" })}>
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
                  {admin && (
                    <td class="tender-acts">
                      {confirm === doc.id ? (
                        <span class="tender-confirm">
                          <span class="small">{t("Delete this tender, its files and its review, for good?")}</span>
                          <Button variant="danger" onClick={() => void remove(doc.id)}>{t("Delete")}</Button>
                          <Button variant="ghost" onClick={() => setConfirm(null)}>{t("Cancel")}</Button>
                        </span>
                      ) : (
                        <button type="button" class="icon-btn" aria-label={t("Delete {name}", { name: doc.title || doc.filename })} title={t("Delete")} onClick={() => setConfirm(doc.id)}>
                          <Trash2 />
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </main>
      {dragging && <DropVeil label={t("Drop to analyse")} />}
    </>
  );
}
