// The server for the browser tests: a scratch data folder, a known key, rules only.
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [port, key] = process.argv.slice(2);
const server = spawn("uv", ["run", "zeal", "serve", "--port", port], {
  cwd: join(import.meta.dirname, "..", ".."),
  stdio: "inherit",
  env: {
    ...process.env,
    ZEAL_DATA_DIR: mkdtempSync(join(tmpdir(), "zeal-e2e-")),
    ZEAL_API_KEY: key,
    ZEAL_LLM_MODEL: "none",
    ZEAL_EMBEDDING_MODEL: "none",
    ZEAL_OCR_ENABLED: "false",
    // the made-up example sheet, so the hand-over step has one to draft
    ZEAL_RECAP_TEMPLATE: join(import.meta.dirname, "..", "..", "docs", "handover-form.example.toml"),
  },
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.kill(signal));
server.on("exit", (code) => process.exit(code ?? 0));
