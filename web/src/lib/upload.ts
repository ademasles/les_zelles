import { say } from "./i18n";
// Adding a tender: send the file, then follow its analysis until it is done.
import { signal } from "@preact/signals";
import { ApiError, tenders } from "./api";
import type { Picked } from "./drop";

export interface Upload {
  name: string;
  stage: string;
  progress: number;
  documentId?: string;
  error?: string;
  done: boolean;
  /** For a folder: how many files it held. */
  files?: number;
  /** For a folder holding several CCTPs, none naming the joinery lot: the ones to pick from. */
  choices?: { items: Picked[]; cctps: string[] };
}

export const uploads = signal<Upload[]>([]);

function update(name: string, patch: Partial<Upload>): void {
  uploads.value = uploads.value.map((u) => (u.name === name ? { ...u, ...patch } : u));
}

export async function addTender(file: File, onDone: () => void): Promise<void> {
  uploads.value = [...uploads.value.filter((u) => u.name !== file.name), {
    name: file.name, stage: say("Sending"), progress: 0, done: false,
  }];
  try {
    const sent = await tenders.upload(file);
    update(file.name, { documentId: sent.document_id });
    if (!sent.job_id) {
      update(file.name, { stage: say("Already analysed"), progress: 1, done: true });
      onDone();
      return;
    }
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 700));
      const job = await tenders.job(sent.job_id);
      update(file.name, { stage: job.message || job.stage, progress: job.progress });
      if (job.status === "done") break;
      if (job.status === "failed") throw new ApiError(job.error ?? say("The analysis failed"), 500);
    }
    update(file.name, { done: true, progress: 1, stage: say("Analysed") });
    onDone();
  } catch (error) {
    update(file.name, { done: true, error: error instanceof Error ? error.message : String(error) });
  }
}

export function dismiss(name: string): void {
  uploads.value = uploads.value.filter((u) => u.name !== name);
}

/** A tender from its whole folder (or a zip): one tender, every file sorted by the server. */
export async function addFolder(name: string, items: Picked[], onDone: () => void, cctp?: string): Promise<void> {
  uploads.value = [...uploads.value.filter((u) => u.name !== name), {
    name, stage: say("Sending the folder"), progress: 0, done: false, files: items.length,
  }];
  try {
    const sent = await tenders.addFolder(items, cctp);
    update(name, { documentId: sent.document_id, files: sent.files.length, choices: undefined });
    if (!sent.job_id) {
      update(name, { stage: say("Already analysed"), progress: 1, done: true });
      onDone();
      return;
    }
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 700));
      const job = await tenders.job(sent.job_id);
      update(name, { stage: job.message || job.stage, progress: job.progress });
      if (job.status === "done") break;
      if (job.status === "failed") throw new ApiError(job.error ?? say("The analysis failed"), 500);
    }
    update(name, { done: true, progress: 1, stage: say("Analysed") });
    onDone();
  } catch (error) {
    const asked = error instanceof ApiError ? (error.detail as { cctps?: string[] } | undefined)?.cctps : undefined;
    update(name, {
      done: true,
      error: error instanceof Error ? error.message : String(error),
      choices: asked?.length ? { items, cctps: asked } : undefined,
    });
  }
}
