# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately through [GitHub security advisories](https://github.com/ademasles/les_zelles/security/advisories/new), not in public issues or pull requests. Please do not test against a server you do not run, or with tender documents that are not yours.

What the server defends against, and what it leaves to the people who host it, is in the [threat model](docs/threat-model.md).

## Deployment notes

- Set `ZELLES_API_KEY`, or add users, whenever the API is reachable by anyone other than you. With neither, the API is open.
- The server answers only requests whose `Host` header is `localhost`, `127.0.0.1`, `::1` or a name listed in `ZELLES_ALLOWED_HOSTS`, and refuses a browser request sent by another site's page (`Origin`), unless that site is in `ZELLES_CORS_ORIGINS`. A web page a user visits can therefore not reach the server through DNS rebinding or a cross-site upload.
- Give each person a key of their own: `zelles users add NAME` prints it once (`--admin` lets them delete documents too); the server keeps only its SHA-256. `zelles users revoke NAME` stops a key and its sessions at once, `zelles users key NAME` gives a new one, and `zelles users list` shows who has access. Once a user has been added, every request needs a key, even when all users are revoked. The server's own key signs in as `owner`, an administrator. Each document records who added it, and each recap change who made it (`GET .../recap/changes`), from the key, never from the request. Users share one workspace: everyone sees every document, and roles only decide who may delete. Run one server per company.
- A key is read from the `X-API-Key` header only, never from a URL, where server logs and browser history would keep it. The web UI keeps it in the browser's local storage until "Sign out" and gets a signed, HttpOnly, SameSite=Strict session cookie (12 hours) that opens downloads, page images and progress events; every write still needs the header. The cookie names its holder and is signed with a secret kept in `data_dir/session.key`, over the holder's current key: a new key, a revoked user or a changed `ZELLES_API_KEY` ends their sessions. Behind an HTTPS reverse proxy on the same machine, `zelles serve` trusts the proxy's `X-Forwarded-Proto` header, so the cookie is marked Secure; for a proxy on another machine, set `FORWARDED_ALLOW_IPS` to its address.
- Tender documents can be confidential. With `ZELLES_LLM_MODEL=none` or a local provider, no document content leaves the machine. With a cloud provider, passages are sent to that provider under its data policy.
- The server answers this machine only (127.0.0.1, also in Docker). To serve other computers, keep it so and put an HTTPS proxy in front: see [docs/deployment.md](docs/deployment.md). It sends `nosniff`, frame and referrer headers, a content security policy for the web UI, and `Cache-Control: no-store` on API answers.
- Uploaded files are size-limited (`ZELLES_MAX_UPLOAD_MB`), type-checked from their bytes, and stored under a content hash; document ids are validated before any file path is built.
- Deleting a document (the web list, `DELETE /api/v1/documents/{id}`) removes its file, its analysis, its recap review and its jobs for good. Set `ZELLES_RETENTION_DAYS` to have the server delete every document that many days after it was added, or run `zelles purge --older-than DAYS` from a scheduled task. A document being analysed is never deleted. Backups of `data_dir` are not covered: delete there too.
- Never commit `.env`. Secrets are read from the environment only.
- Backups (`zelles backup`) hold the tenders, their analyses and reviews unencrypted: keep them on an encrypted disk or share that only the people who may read the tenders can open. A document deleted after a backup stays in it until that backup is removed; `--keep` bounds how long.
