# Threat model

One page on what les_zelles protects, from whom, and what it leaves to the people who host it. It describes the code on `main`; a line marked *planned* is not built yet.

## What is protected

- The tender documents a firm uploads, their analyses and the estimators' corrections. Tenders can be confidential.
- The firm's own recap forms and rules, kept in settings files outside the repository.
- The API key, and the key of a cloud model when a firm sets one.

## How it is deployed

One server per firm, inside the firm's network, opened in a browser. It listens on this machine only (127.0.0.1) and other computers reach it through an HTTPS proxy ([deployment guide](deployment.md)). It is not meant to be reachable from the internet. With the default settings no document text leaves the machine.

## Who could attack, and what stops them

| Threat | What stops it today | Left open |
| --- | --- | --- |
| Someone on the office network reads tenders | Sign-in always on with a personal key per person (stored as SHA-256, revocable), administrator and member roles, the server bound to this machine, HTTPS at the proxy. | Keys are bearer secrets with no second factor, and everyone signed in sees every tender (one workspace). *Planned*: company sign-in (OIDC) and teams. |
| A web page a user visits calls the server (DNS rebinding, cross-site upload) | The `Host` header must be a known name and a request from another site is refused. The session cookie is `SameSite=Strict` and opens reads only. | |
| A crafted PDF, DOCX, XLSX or other upload attacks a parser | Size limit, type checked from the bytes, `defusedxml` for XML. In Docker: read-only file system, no Linux capability, memory, CPU and process limits. | Parsing runs in the server process, so a file that hangs a parser holds a worker. *Planned*: parsing in a child process with time and memory limits. |
| A file brings the server down again and again | An analysis interrupted twice by a restart is marked failed and not retried. | |
| The server is published to the internet by mistake | Compose publishes the port on 127.0.0.1 only; unknown host names are refused. | An administrator can still expose the proxy. The guide says not to. |
| A tampered or vulnerable dependency, action or image | Locked dependencies with hashes, actions pinned by commit, the Ollama image pinned by digest, a dependency audit and a workflow audit in CI, weekly Dependabot; CodeQL on the Python and the web UI, a scan of the built image (fixable high or critical flaws fail) and a licence check of what the image ships, on each change and every Monday. | Releases come from a tag through one workflow, with CycloneDX SBOMs and signed build provenance for the wheel and the image (`docs/releasing.md`); no release has been published yet. Secret scanning is a repository setting still to switch on. |
| Tender text is sent to a cloud model | Off by default. The app says where text goes before a run. | An administrator can turn it on. *Planned*: a switch that forbids it. |
| Hidden instructions in a tender steer the question agent | The agent's tools only read analysed documents; none writes, deletes or calls out. Model output is escaped in the web page. | The agent can still give a wrong answer; every answer cites its passages. |
| Tender text leaks through logs, links or the browser | The log file takes no tender text (tested). The key never appears in a URL. API answers are sent with `Cache-Control: no-store`. | |
| A stolen disk or a copied backup | | Backups and the data folder are not encrypted: keep them on an encrypted disk. |
| A mistake inside the firm (wrong delete, lost data) | `zelles backup` and `zelles restore`, a damaged database refused at start, optional retention. | Anyone with the key can delete. *Planned*: roles and an audit log. |

## Left to the host

- An encrypted disk for the data folder and the backups.
- The HTTPS certificate, the proxy and the firewall.
- Who receives the API key, and changing it when someone leaves.
- Updating to the latest release.
