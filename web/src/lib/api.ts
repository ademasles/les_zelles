// The HTTP API, typed. The key goes in the X-API-Key header only, never in a URL;
// a session cookie lets the browser fetch downloads and page images without it.

export const API = "/api/v1";
const KEY = "zelles_api_key"; // shared with the classic page, so one sign-in serves both

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export function storedKey(): string | null {
  return localStorage.getItem(KEY);
}

export function storeKey(key: string | null): void {
  if (key) localStorage.setItem(KEY, key);
  else localStorage.removeItem(KEY);
}

function headers(extra?: HeadersInit): Headers {
  const h = new Headers(extra);
  const key = storedKey();
  if (key) h.set("X-API-Key", key);
  return h;
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(API + path, { ...init, headers: headers(init.headers) });
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown };
    const detail = typeof body.detail === "string" ? body.detail : res.statusText;
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface Me {
  name: string | null;
  role: "admin" | "member";
  open: boolean;
}

export interface Info {
  version: string;
  llm: string;
  embeddings: string;
  max_upload_mb: number;
  sends_text_to: string[];
  lang: "fr" | "en";
  handover: boolean;
  labs: boolean;
}

export interface DocumentRow {
  id: string;
  filename: string;
  title: string | null;
  status: string;
  pages: number;
  model: string | null;
  requirements: number;
  cost_usd: number;
  added_by: string | null;
  created_at: string;
}

export interface Catalogue {
  lang: "fr" | "en";
  texts: Record<string, string>;
  fields: Record<string, string>;
  langs: string[];
}

export const api = {
  me: () => request<Me>("/me"),
  info: () => request<Info>("/info"),
  catalogue: (lang: string) => request<Catalogue>(`/i18n/${lang}`),
  documents: () => request<DocumentRow[]>("/documents"),
  openSession: () => request<void>("/session", { method: "POST" }),
  closeSession: () => request<void>("/session", { method: "DELETE" }),
};

/** A download link the browser follows with its session cookie. */
export function fileUrl(documentId: string, name: string): string {
  return `${API}/documents/${documentId}/${name}`;
}

export interface Sheet {
  document_id: string;
  filename: string;
  title: string | null;
  model: string;
  generated_at: string;
  app_version?: string;
  rules_fingerprint?: string;
  settings_fingerprint?: string;
  lots: string[];
  requirements: unknown[];
  usage: Record<string, number>;
}

export interface DocumentDetail {
  sheet: Sheet;
  coverage: number;
  conflicts: unknown[];
}

export interface RecapCounts {
  drafted: number;
  kept: number;
  edited: number;
  removed: number;
  added: number;
  taken: number;
  to_check: number;
  pasteable: number;
}

export interface RecapSummary {
  counts: RecapCounts;
}

export interface Job {
  job_id: string;
  document_id: string;
  status: "queued" | "running" | "done" | "failed";
  stage: string;
  progress: number;
  message: string;
  error: string | null;
}

export const tenders = {
  detail: (id: string) => request<DocumentDetail>(`/documents/${encodeURIComponent(id)}`),
  recap: (id: string) => request<RecapSummary>(`/documents/${encodeURIComponent(id)}/recap`),
  upload: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<{ document_id: string; job_id: string | null; cached: boolean }>("/documents", {
      method: "POST",
      body,
    });
  },
  job: (id: string) => request<Job>(`/jobs/${encodeURIComponent(id)}`),
  files: (id: string) => request<TenderFile[]>(`/documents/${encodeURIComponent(id)}/files`),
  addDpgf: (id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<TenderFile>(`/documents/${encodeURIComponent(id)}/dpgf`, { method: "PUT", body });
  },
  removeDpgf: (id: string) =>
    request<void>(`/documents/${encodeURIComponent(id)}/dpgf`, { method: "DELETE" }),
};

/** A file of the tender and what was read from it: values for a CCTP, priced lines for a DPGF. */
export interface TenderFile {
  kind: "cctp" | "dpgf";
  filename: string;
  size: number | null;
  pages?: number;
  read: number | null;
  added_by?: string | null;
  added_at?: string;
  url: string;
}
