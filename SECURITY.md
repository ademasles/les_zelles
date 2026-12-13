# Security policy

Please report vulnerabilities privately through [GitHub security advisories](https://github.com/ademasles/les_zelles/security/advisories/new), not in public issues. You should get an answer within a week.

## Deployment notes

- Set `ZELLES_API_KEY`, or add users, whenever the API is reachable by anyone other than you. With neither, the API is open.
- Give each person a key of their own: `zelles users add NAME` prints it once (`--admin` lets them delete documents too); the server keeps only its SHA-256. `zelles users revoke NAME` stops a key and its sessions at once, `zelles users key NAME` gives a new one, and `zelles users list` shows who has access. Once a user has been added, every request needs a key, even when all users are revoked. The server's own key signs in as `owner`, an administrator. Each document records who added it, and each recap change who made it (`GET .../recap/changes`), from the key, never from the request.
- A key is read from the `X-API-Key` header only, never from a URL, where server logs and browser history would keep it. The web UI keeps it in the browser's local storage until "Sign out" and gets a signed, HttpOnly, SameSite=Strict session cookie (12 hours) that opens downloads, page images and progress events; every write still needs the header. The cookie names its holder and is signed with a secret kept in `data_dir/session.key`, over the holder's current key: a new key, a revoked user or a changed `ZELLES_API_KEY` ends their sessions. Behind an HTTPS reverse proxy on the same machine, `zelles serve` trusts the proxy's `X-Forwarded-Proto` header, so the cookie is marked Secure; for a proxy on another machine, set `FORWARDED_ALLOW_IPS` to its address.
- Tender documents can be confidential. With `ZELLES_LLM_MODEL=none` or a local provider, no document content leaves the machine. With a cloud provider, passages are sent to that provider under its data policy.
- Uploaded files are size-limited (`ZELLES_MAX_UPLOAD_MB`), type-checked from their bytes, and stored under a content hash; document ids are validated before any file path is built.
- Deleting a document (the web list, `DELETE /api/v1/documents/{id}`) removes its file, its analysis, its recap review and its jobs for good. Set `ZELLES_RETENTION_DAYS` to have the server delete every document that many days after it was added, or run `zelles purge --older-than DAYS` from a scheduled task. A document being analysed is never deleted. Backups of `data_dir` are not covered: delete there too.
- Never commit `.env`. Secrets are read from the environment only.
