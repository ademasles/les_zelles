# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately through [GitHub security advisories](https://github.com/ademasles/les_zelles/security/advisories/new), not in public issues or pull requests.

- You get an answer within 7 days, with a first assessment.
- A confirmed critical flaw is fixed within 7 days of confirmation, other flaws in the next release.
- The report stays private until a fixed version is out, and for at most 90 days. The advisory then names the reporter, unless they ask otherwise.
- Good-faith research on your own installation is welcome. Do not test against a server you do not run, and do not use real tender documents that are not yours.

Only the latest released version gets security fixes. What the server defends against, and what it leaves to the people who host it, is in the [threat model](docs/threat-model.md).

## Deployment notes

- Set `ZELLES_API_KEY` whenever the API is reachable by anyone other than you. Without it the API is open.
- The server answers only requests whose `Host` header is `localhost`, `127.0.0.1`, `::1` or a name listed in `ZELLES_ALLOWED_HOSTS`, and refuses a browser request sent by another site's page (`Origin`), unless that site is in `ZELLES_CORS_ORIGINS`. A web page a user visits can therefore not reach the server through DNS rebinding or a cross-site upload.
- The key is read from the `X-API-Key` header only, never from a URL, where server logs and browser history would keep it. The web UI keeps it in the browser's local storage and gets a signed, HttpOnly, SameSite=Strict session cookie (12 hours) that opens downloads, page images and progress events; every write still needs the header. Changing the key ends every session. Behind an HTTPS reverse proxy on the same machine, `zelles serve` trusts the proxy's `X-Forwarded-Proto` header, so the cookie is marked Secure; for a proxy on another machine, set `FORWARDED_ALLOW_IPS` to its address.
- Tender documents can be confidential. With `ZELLES_LLM_MODEL=none` or a local provider, no document content leaves the machine. With a cloud provider, passages are sent to that provider under its data policy.
- The server answers this machine only (127.0.0.1, also in Docker). To serve other computers, keep it so and put an HTTPS proxy in front: see [docs/deployment.md](docs/deployment.md). It sends `nosniff`, frame and referrer headers, a content security policy for the web UI, and `Cache-Control: no-store` on API answers.
- Uploaded files are size-limited (`ZELLES_MAX_UPLOAD_MB`), type-checked from their bytes, and stored under a content hash; document ids are validated before any file path is built.
- Deleting a document (the web list, `DELETE /api/v1/documents/{id}`) removes its file, its analysis, its recap review and its jobs for good. Set `ZELLES_RETENTION_DAYS` to have the server delete every document that many days after it was added, or run `zelles purge --older-than DAYS` from a scheduled task. A document being analysed is never deleted. Backups of `data_dir` are not covered: delete there too.
- Never commit `.env`. Secrets are read from the environment only.
- Backups (`zelles backup`) hold the tenders, their analyses and reviews unencrypted: keep them on an encrypted disk or share that only the people who may read the tenders can open. A document deleted after a backup stays in it until that backup is removed; `--keep` bounds how long.
