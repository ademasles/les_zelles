// One tender to look at: the synthetic CCTP the evaluation set ships with.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { KEY } from "../playwright.config";

export const SAMPLE = join(import.meta.dirname, "..", "..", "evals", "golden", "residence_tilleuls", "cctp.md");

/** The sample DPGF, written once per run by e2e/make_dpgf.py. */
export const DPGF = join(tmpdir(), "zelles-e2e-dpgf.xlsx");

export default async function seed(): Promise<void> {
  execFileSync("uv", ["run", "python", join(import.meta.dirname, "make_dpgf.py"), DPGF], {
    cwd: join(import.meta.dirname, "..", ".."),
  });
  const base = "http://127.0.0.1:8771/api/v1";
  const headers = { "X-API-Key": KEY };
  const form = new FormData();
  form.append("file", new Blob([readFileSync(SAMPLE)], { type: "text/markdown" }), "cctp.md");
  const sent = (await (await fetch(`${base}/documents`, { method: "POST", headers, body: form })).json()) as {
    job_id: string | null;
  };
  for (let i = 0; sent.job_id && i < 120; i++) {
    const job = (await (await fetch(`${base}/jobs/${sent.job_id}`, { headers })).json()) as { status: string };
    if (job.status === "done") return;
    if (job.status === "failed") throw new Error("the sample tender failed to analyse");
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
}
