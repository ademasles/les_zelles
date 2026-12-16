"""Smoke test of an installed Zeal: start the server, add a tender, read its recap.

Run with the Python that has the wheel installed (no repository code on the path):

    python .github/scripts/smoke.py evals/golden/residence_tilleuls/cctp.md

It checks what a person does first on a fresh install: the server starts and answers,
the interface and the previous page are served, a CCTP is read with the rules alone,
and its recap downloads as a workbook. Standard library only, on Linux, macOS and Windows.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

KEY = "smoke-key"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def call(url: str, data: bytes | None = None, ctype: str | None = None) -> tuple[int, bytes, str]:
    request = urllib.request.Request(url, data=data, headers={"X-API-Key": KEY})  # noqa: S310
    if ctype:
        request.add_header("Content-Type", ctype)
    with urllib.request.urlopen(request, timeout=30) as res:  # noqa: S310 (localhost only)
        return res.status, res.read(), res.headers.get("Content-Type", "")


def upload(base: str, path: Path) -> dict[str, str]:
    boundary = uuid.uuid4().hex
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            "Content-Type: text/markdown\r\n\r\n"
        ).encode()
        + path.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    _, raw, _ = call(f"{base}/api/v1/documents", body, f"multipart/form-data; boundary={boundary}")
    return json.loads(raw)


def main(cctp: Path) -> None:
    zeal = shutil.which("zeal", path=str(Path(sys.executable).parent))
    assert zeal, "the zeal command is not installed beside this Python"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as data:
        env = {
            **os.environ,
            "ZEAL_DATA_DIR": data,
            "ZEAL_API_KEY": KEY,
            "ZEAL_LLM_MODEL": "none",
            "ZEAL_EMBEDDING_MODEL": "none",
            "ZEAL_OCR_ENABLED": "false",
        }
        server = subprocess.Popen([zeal, "serve", "--port", str(port)], env=env)  # noqa: S603
        try:
            for _ in range(120):
                try:
                    status, raw, _ = call(f"{base}/health")
                    if status == 200:
                        break
                except OSError:
                    time.sleep(0.5)
            else:
                raise SystemExit("the server did not answer /health within a minute")
            print("health:", raw.decode())

            _, page, _ = call(f"{base}/")
            assert b"/assets/" in page, "the interface is not served at /"
            assert call(f"{base}/classic/")[0] == 200, "the previous page is not served"

            added = upload(base, cctp)
            for _ in range(240):
                _, raw, _ = call(f"{base}/api/v1/jobs/{added['job_id']}")
                job = json.loads(raw)
                if job["status"] in {"done", "failed"}:
                    break
                time.sleep(0.5)
            assert job["status"] == "done", f"the CCTP was not read: {job}"

            doc = added["document_id"]
            _, raw, _ = call(f"{base}/api/v1/documents/{doc}")
            values = len(json.loads(raw)["sheet"]["requirements"])
            assert values > 10, f"only {values} values read"
            status, book, ctype = call(f"{base}/api/v1/documents/{doc}/recap.xlsx")
            assert status == 200 and "spreadsheet" in ctype and book[:2] == b"PK"
            print(f"read {values} values; recap workbook {len(book)} bytes")
        finally:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()
    print("smoke test passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
