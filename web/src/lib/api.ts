// The HTTP API, typed. The key goes in the X-API-Key header only, never in a URL;
// a session cookie lets the browser fetch downloads and page images without it.

export const API = "/api/v1";
const KEY = "zeal_api_key"; // shared with the classic page, so one sign-in serves both

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** What the server said beside the message: the choices it asks for. */
    readonly detail?: unknown,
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
    const detail = body.detail;
    if (detail && typeof detail === "object" && "message" in detail) {
      const said = detail as { message: string };
      throw new ApiError(said.message, res.status, detail);
    }
    throw new ApiError(typeof detail === "string" ? detail : res.statusText, res.status);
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

export interface Person {
  name: string;
  role: "admin" | "member";
  created_at: string;
  revoked_at: string | null;
}

const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const people = {
  list: () => request<Person[]>("/users"),
  add: (name: string, role: Person["role"]) =>
    request<{ name: string; key: string }>("/users", { method: "POST", ...json({ name, role }) }),
  newKey: (name: string) =>
    request<{ name: string; key: string }>(`/users/${encodeURIComponent(name)}/key`, { method: "POST" }),
  revoke: (name: string) => request<void>(`/users/${encodeURIComponent(name)}`, { method: "DELETE" }),
};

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
  requirements: Requirement[];
  usage: Record<string, number>;
}

/** One value read in the CCTP, with the passage that states it. */
export interface Requirement {
  field: string;
  value: string;
  scope: string | null;
  citation: { chunk_id: string; quote: string; page: number | null; locator: string } | null;
  status: "verified" | "unverified" | "invalid";
  confidence: number;
  notes: string[];
}

export interface DocumentDetail {
  sheet: Sheet;
  coverage: number;
  conflicts: unknown[];
  /** Whether the CCTP has pages to show: a PDF, or a file turned into one. */
  paginated?: boolean;
}

/** A passage of the CCTP, as the outline cuts it. */
export interface Chunk {
  id: string;
  text: string;
  page_start: number | null;
  page_end: number | null;
  section_path: string[];
  locator: string;
}

export interface RecapCounts {
  drafted: number;
  kept: number;
  edited: number;
  removed: number;
  added: number;
  taken: number;
  to_check: number;
  left?: number;
  pasteable: number;
}

/** One line of the recap, with where it was read and what the estimator did with it. */
export interface RecapValue {
  value: string;
  field: string | null;
  page: number | null;
  inherited: boolean;
  quote: string;
  label: string | null;
  chunk_id: string | null;
  review: "drafted" | "edited" | "removed" | "added";
  drafted: string | null;
  check: string | null;
  asked: boolean;
}

export interface RecapRow {
  label: string;
  fields: string[];
}

export interface RecapSection {
  title: string;
  rows: RecapRow[];
}

export interface RecapColumn {
  title: string;
  group: string | null;
  codes: string[];
  kind: string | null;
  cells: RecapValue[][];
  to_check: RecapValue[][];
}

export interface RecapQuestion {
  row: string;
  field: string;
  text: string;
  items: string[];
  values: RecapValue[];
}

export interface RecapGap {
  row: string;
  needed: string;
  text: string;
  items: string[];
}

export interface ReviewedRecap {
  recap: { filename: string; template: { sections: RecapSection[] }; columns: RecapColumn[]; has_dpgf: boolean };
  counts: RecapCounts;
  minutes: number | null;
  unmatched: number;
  questions: RecapQuestion[];
  gaps: RecapGap[];
}

/** One change to the recap, as the server records it. */
export interface ReviewChange {
  column: string;
  row: string;
  field: string;
  action: "edit" | "remove" | "restore" | "add" | "leave";
  value?: string;
  new_value?: string;
}

/** The recap summary: what the header and the tape need. */
export type RecapSummary = Pick<ReviewedRecap, "counts">;

export interface FolderAdded {
  document_id: string;
  job_id: string | null;
  cached: boolean;
  cctp: string;
  dpgf: string | null;
  files: { path: string; kind: FileKind }[];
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

/** A value behind a mark of the hand-over sheet. */
export interface Evidence {
  value: string;
  field: string | null;
  page: number | null;
  quote: string;
  chunk_id: string | null;
  items: string[];
  check: string | null;
}

export interface HandoverRow {
  label: string;
  mark: "" | "X" | "value" | "?";
  text: string;
  evidence: Evidence[];
  check: string[];
  manual: boolean;
}

/** The firm's hand-over sheet, its proposed column drafted from the reviewed recap. */
export interface Handover {
  filename: string;
  form: string;
  roles: string[];
  proposed: string;
  header: string[];
  sections: { title: string; rows: HandoverRow[] }[];
  observations: string[];
}

export interface Term {
  field: string;
  quote: string;
  document: string;
  kind: "rc" | "ccap" | "ae";
  page: number | null;
  code: string | null;
  amount: number | null;
  unit: string | null;
  text: string | null;
  lot: "joinery" | "other" | null;
  /** From a piece the folder also holds in a later issue. */
  earlier?: boolean;
}

export interface TenderTerms {
  fields: Record<string, Term[]>;
  read: string[];
  unread: string[];
  links: Record<string, string>;
  folder: boolean;
  /** The joinery lot as the consultation rules list it, when they do. */
  lot?: { numbers: string; title: string; path: string; page: number | null } | null;
}

export interface SurveyPage {
  document: string;
  page: number | null;
  reason: "conclusions" | "joinery";
  quote: string;
}

/** The pages of the tender's asbestos surveys to read; never a finding of no asbestos. */
export interface TenderSurveys {
  pages: SurveyPage[];
  read: string[];
  unread: string[];
  /** The pages of a survey read that gave no text to trust, by survey. */
  skipped?: Record<string, number[]>;
  links: Record<string, string>;
  folder: boolean;
  /** How many files of the folder are asbestos surveys. */
  surveys: number;
}

/** A frame material the CCTP names, with the first passage that names it. */
export interface MaterialSaid {
  /** "pvc", "alu", "boi" (wood), "aci" (steel) or "mix". */
  material: string;
  value: string;
  quote: string;
  page: number | null;
  chunk_id: string | null;
  /** How many types of windows, doors or glazed walls are made of it; none when no item
   * gives a material and the CCTP's mentions are shown instead. */
  items?: number;
}

/** What a written piece of the folder gives no text for: scans, unreadable fonts. */
export interface PagesUnread {
  path: string;
  kind: FileKind;
  pages: number;
  unread: number[];
}

/** The go/no-go summary: each part as its reader found it, with its passages. */
/** A passage that shows why a drop rule is broken, met or left unchecked. */
export interface DropPassage {
  quote: string;
  document: string | null;
  page: number | null;
  link?: string | null;
}

/** One of the company's drop rules, checked on the summary. */
export interface DropCheck {
  rule: number;
  kind: "material" | "item_kind" | "place" | "deadline" | "lot_size" | "asbestos" | "penalty" | "fire_rated" | "visit" | "qualification";
  /** The company's own words for the reason. */
  label: string;
  status: "drop" | "met" | "unchecked" | "pending";
  /** Why it could not be checked. */
  why?: string;
  /** Materials ("aci"…) or the department ("67") read. */
  found?: string[];
  days?: number;
  /** Item types of each kind the company does not make. */
  counts?: Record<string, number>;
  types?: number;
  units?: number | null;
  /** Survey pages on the joinery. */
  pages?: number;
  passages?: DropPassage[];
}

export interface TenderSummary {
  /** The company's drop rules, broken ones first; empty when none are set. */
  drops?: DropCheck[];
  /** The drop rules are guesses the company has not confirmed. */
  drops_assumed?: boolean;
  folder: boolean;
  /** Parts still being read: ask again. */
  pending: ("cctp" | "terms" | "asbestos")[];
  lot: { numbers: string; title: string; path: string; page: number | null; link?: string } | null;
  /** Each term's first answer, and how many others the documents give. */
  terms: Record<string, Term & { others: number }>;
  missing_terms: string[];
  terms_read: boolean;
  materials: MaterialSaid[];
  /** The joinery items by kind; units where the DPGF counts them. */
  items: { kind: string; items: number; units?: number; uncounted?: number; titles?: string[] }[];
  dpgf: { filename: string; lines: number; for_memory: number; left: number } | null;
  asbestos: {
    surveys: number;
    read: string[];
    unread: string[];
    skipped: Record<string, number[]>;
    joinery: SurveyPage[];
    joinery_count: number;
    conclusions: SurveyPage[];
    conclusions_count: number;
  } | null;
  pieces: Record<"rc" | "ccap" | "ae" | "cctp" | "dpgf", string[]>;
  missing: ("rc" | "ccap" | "ae" | "cctp" | "dpgf")[];
  lead: string[];
  studies: { thermal: string[]; acoustic: string[] };
  plans: number;
  earlier: number;
  unread: PagesUnread[];
  /** Whether the server reads pages of images by OCR. */
  ocr: boolean;
  links: Record<string, string>;
}

export const tenders = {
  summary: (id: string) => request<TenderSummary>(`/documents/${encodeURIComponent(id)}/summary`),
  terms: (id: string) => request<TenderTerms>(`/documents/${encodeURIComponent(id)}/terms`),
  asbestos: (id: string) => request<TenderSurveys>(`/documents/${encodeURIComponent(id)}/asbestos`),
  handover: (id: string, lang: string) =>
    request<Handover>(`/documents/${encodeURIComponent(id)}/handover?lang=${encodeURIComponent(lang)}`),
  detail: (id: string) => request<DocumentDetail>(`/documents/${encodeURIComponent(id)}`),
  recap: (id: string, lang: string) =>
    request<ReviewedRecap>(`/documents/${encodeURIComponent(id)}/recap?lang=${encodeURIComponent(lang)}`),
  review: (id: string, change: ReviewChange) =>
    request<{ status: string }>(`/documents/${encodeURIComponent(id)}/recap/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(change),
    }),
  upload: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<{ document_id: string; job_id: string | null; cached: boolean }>("/documents", {
      method: "POST",
      body,
    });
  },
  /** A tender from its whole folder: each file sent with its path in the folder. */
  addFolder: (items: { file: File; path: string }[], cctp?: string) => {
    const body = new FormData();
    for (const { file, path } of items) body.append("files", file, path);
    const query = cctp ? `?cctp=${encodeURIComponent(cctp)}` : "";
    return request<FolderAdded>(`/tenders${query}`, { method: "POST", body });
  },
  job: (id: string) => request<Job>(`/jobs/${encodeURIComponent(id)}`),
  chunk: (id: string, chunk: string) =>
    request<Chunk>(`/documents/${encodeURIComponent(id)}/chunks/${encodeURIComponent(chunk)}`),
  files: (id: string) => request<TenderFile[]>(`/documents/${encodeURIComponent(id)}/files`),
  addDpgf: (id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<TenderFile>(`/documents/${encodeURIComponent(id)}/dpgf`, { method: "PUT", body });
  },
  remove: (id: string) => request<void>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  removeDpgf: (id: string) =>
    request<void>(`/documents/${encodeURIComponent(id)}/dpgf`, { method: "DELETE" }),
};

/** A file of the tender and what was read from it: values for a CCTP, priced lines for a DPGF. */
export type FileKind =
  | "cctp" | "dpgf" | "rc" | "ccap" | "ae" | "cctp_other" | "dpgf_other" | "plan"
  | "asbestos" | "lead" | "thermal" | "acoustic" | "survey" | "safety" | "schedule"
  | "form" | "photo" | "other";

export interface TenderFile {
  kind: FileKind;
  filename: string;
  /** Where it was in the tender's folder. */
  path?: string;
  lot?: string | null;
  /** A later issue of the same piece is in the folder. */
  earlier?: boolean;
  size: number | null;
  pages?: number;
  read: number | null;
  added_by?: string | null;
  added_at?: string;
  url: string;
}
