// The server for the browser tests: a scratch data folder, a known key, rules only.
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [port, key] = process.argv.slice(2);
const server = spawn("uv", ["run", "zelles", "serve", "--port", port], {
  cwd: join(import.meta.dirname, "..", ".."),
  stdio: "inherit",
  env: {
    ...process.env,
    ZELLES_DATA_DIR: mkdtempSync(join(tmpdir(), "zelles-e2e-")),
    ZELLES_API_KEY: key,
    ZELLES_LLM_MODEL: "none",
    ZELLES_EMBEDDING_MODEL: "none",
    ZELLES_OCR_ENABLED: "false",
  },
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.kill(signal));
server.on("exit", (code) => process.exit(code ?? 0));
