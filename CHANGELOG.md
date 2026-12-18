# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- A tender now opens on its summary, the page an agency reads to decide whether to answer: the joinery lot and the place of the works, the frame materials and the joinery item types the CCTP describes, the units the DPGF prices for them and its lines with no quantity, the offers' deadline with the days left, the site visit and its day, the durations, qualifications, criteria, variants, price form, penalty and retention, the asbestos surveys' pages on joinery (or a survey to ask for), the lead survey and studies, the pieces the folder lacks, and the written pages that give no text to read. Each fact shows its passage and page, what no document gives is listed, it prints, and parts still being read fill in as they end. The steps now go from the decision (summary, rules and contract, asbestos) to pricing (to check, recap, hand-over sheet). `GET /api/v1/documents/{id}/summary`.
- The asbestos step reads what a survey's text layer hides: pages of images under a header (plans, a laboratory's scanned report) and fonts that give no real letters are read again by OCR (up to 300 pages a tender), and the pages still unread are listed for you to open. The surveys are read once the tender's job is done, so the spec does not wait for them. It also takes every joinery material under the list of those found with asbestos, finds a joint or foam named alone under a frame or joinery heading and a compression joint, takes the page headed "Conclusions" over a cover that mentions them, and leaves out soil and structure studies sorted with the surveys.
- A new step "Asbestos" points at the pages of the tender's asbestos surveys to read before pricing: their conclusions, and every page that finds asbestos in a material the joinery lot removes or seals (glazing putty, frame sealant, sill, shutter box), each with its passage and page. It never says a building holds no asbestos: with no such page found, or a survey that gives no text, it says the survey is still to be read; a folder with no survey says to ask for it. `GET /api/v1/documents/{id}/asbestos`.
- The delay penalty is the one for finishing late: penalties for late documents, the social clause, undeclared work or reservations are passed over, a floor or cap is never taken for the rate, the general terms' formula P = V x R / N is read as 1/N, and "300.00 €" reads as 300.
- The rules and contract terms tell your lot's value from another lot's the way an estimator does: by the lots the clause names ("lots 1, 3 et 5 : …", two clauses in one line apart), else a lot heading of its own just above, else the lot of the piece (one form of agreement per lot). Also read: "les offres sont valables N jours" and Qualibat codes joined by "et/ou".
- A piece given again in a tender's folder ("V2", "V1" against none, an update dated in its name, a "Modif" folder, an indice) replaces the first issue, as an estimator reads it: the latest consultation rules give the lot and the terms, an earlier issue's term is dropped when the latest gives the same field and marked "(earlier issue)" when it does not, an earlier spec or price breakdown is never the one read, and the folder list marks earlier issues.
- The joinery lot is read in the folder's consultation rules (their list of lots, else the CCAP's or the form of agreement's), as an estimator starts: its number then picks the lot's CCTP and DPGF when their names give only a number, sets apart another lot's pieces (shutters or glazing lots included), and shows first in "Rules and contract" with the page it comes from.
- When a tender's folder holds no file named as a CCTP, the upload offers its written pieces (unsorted files first) to pick the one that holds it, instead of stopping.
- A CCTP written for every lot is taken as the joinery lot's when its first pages (the contents) list the lot the consultation rules give, or a joinery lot when the folder has no rules, as an estimator opens it at its contents; when two specs both list it, the choice stays yours.
- A tender's consultation rules and contract terms, read from its RC, CCAP and AE: when the offers are due, whether the site visit is mandatory, the award criteria and their weights, the qualifications asked, variants and optional extras, how long the offers stay valid, the works and preparation periods, the delay penalty, the price form and the retention. Each term shows the passage, page and file it comes from; when two documents disagree, both show. A new step "Rules and contract" in the tender, and `GET /api/v1/documents/{id}/terms`.
- A DPGF in the older Excel format (.xls) is read like a current one, from a tender's folder or added by hand (`xlrd`, BSD). In a folder, a lot split into sub-lots (2A to 2E) keeps its own pieces apart from the other sub-lots', and a run of lots in a name ("lots 00-01-03 à 18") is read in full.

### Fixed
- Opening a tender's folder could stop the server: its summary, its job and its asbestos surveys read PDFs in several threads at once, and the PDF engine (PDFium) is not built for that, even on different files. PDFs are now read by one thread at a time, page by page, so a page that cannot be read gives no text instead of an error.

## [0.2.0] - 2026-12-16

Complete rewrite as an installable Python package (`zeal`). The project is now proprietary (source public, all rights reserved).

### Added
- The product is named Zeal, everywhere: the interface (with what it does beside it), the page titles, the API, the exports' properties, the MCP server, the release names, the distribution and package `zeal`, the `zeal` command and the `ZEAL_*` settings. A data folder from before keeps its database (`zelles.db` is renamed `zeal.db` the first time it is opened); `ZELLES_*` settings must be renamed `ZEAL_*`, and the container's volume is now `zeal-data`.
- Each analysis records the Zeal version, a fingerprint of the rules and one of the settings that change what it finds; every exported workbook carries them in its document properties.
- The server keeps a rotating log file in its data folder (`ZEAL_LOG_FILE`), tested to hold no tender text.
- Ingestion of PDF, DOCX, TXT and Markdown with line bounding boxes, Tesseract OCR fallback and CCTP outline detection (lots, articles).
- Hybrid retrieval: French BM25 with optional dense embeddings and RRF fusion.
- Provider-agnostic LLM layer: Ollama, llama.cpp, vLLM, LM Studio, Anthropic, OpenAI, Mistral, Gemini, OpenRouter, with structured outputs and cost tracking.
- Spec sheet extraction for 25 joinery fields: rules, LLM per field group, quote verification and domain validators.
- Knowledge graph with standards ontology, cross-references and conflict detection; JSON and Cypher exports.
- Product compliance check and clarification questions for the project owner.
- Agent tool registry shared by an agent loop, the HTTP API and an MCP server.
- FastAPI service with background jobs and SSE progress, SQLAlchemy and Alembic storage, web UI, typer CLI.
- Golden-set evaluation harness, CI, Docker image and compose file.
- A security workflow: CodeQL on the Python and the web UI, a Grype scan of the built image and a check that every shipped dependency's licence allows a closed product, on each change and weekly.
- The firm's hand-over sheet: its own rows and team columns, one column drafted from the recap (rows ticked from the tender's values, an acoustic ladder line picked by the figure asked), on screen, in print and first in the recap workbook with every mark's sources.
- A new web interface, built from `web/` and served at `/next/` while it replaces the current page step by step: its own design system (one signal colour for what needs checking, IBM Plex type shipped with the app), sign-in, the list of tenders and the tender workspace, in French and English, checked for WCAG 2.2 AA in the browser.
- A tender keeps its DPGF next to its CCTP (`PUT`, `GET` and `DELETE /api/v1/documents/{id}/dpgf`, listed by `GET …/files`); the recap uses it without uploading it again, and the new interface lists the tender's documents, adds the DPGF by button or drop, and removes it.
- The new interface's first two steps work: "To check" reads the lines the rules are least sure of one after the other, each taken as read, corrected or left out (keys K, C, X, U to undo), and "Recap" shows the whole form, where any line is corrected, removed, brought back or added. A line to check left out is recorded (`"leave"` in `POST …/recap/review`) and offered again by `"restore"`.
- The new interface has every step and is now served at `/`: the hand-over sheet (the firm's rows and team columns, each mark opening the values and passages behind it, `GET /api/v1/documents/{id}/handover`), all values read with a search, and the questions to the client, ready to copy. The previous page moves to `/classic/` for one release; `/next/` links lead to `/`.
- Administrators manage people from the interface (add someone, give a new key shown once, stop a key: `GET` and `POST /api/v1/users`, `POST …/users/{name}/key`, `DELETE …/users/{name}`) and delete a tender from the list after confirming. On a phone, the tender's documents fold under the steps.
- A tender comes from its whole consultation folder (DCE): drop the folder or its `.zip`, or pick it with "From a folder". Archives inside archives are opened (within size, count and depth limits, `ZEAL_MAX_FOLDER_MB`), each file is sorted by kind from its name, its folder or else its first page (rules, contract terms, plans, asbestos and lead surveys, thermal and acoustic studies, forms…), the joinery lot's CCTP is read and its DPGF attached, and every other file is kept and listed by kind in the tender. When several CCTPs remain and none names the joinery lot, the interface asks which one (`POST /api/v1/tenders`, `GET …/folder/{n}`).
- `Host` and `Origin` are checked on every request (`ZEAL_ALLOWED_HOSTS`), against DNS rebinding and cross-site calls.
- Personal accounts: each person signs in with a key of their own (`zeal users add | key | revoke | list`), as a member or an administrator, and documents and recap changes record who made them. Sign-in is always on: a server with no key and no user adds a first administrator and prints their key once.
- In the new interface, every value shows where it was read: the source pane shows its page with the passage marked when the CCTP has pages, and always the passage's text with the value underlined. The line being checked shows its source as it is reached; on a phone a picked value opens its source over the step.
- SQLite is opened with write-ahead logging, enforced foreign keys and a busy timeout, and a damaged database file is refused at start.
- A release workflow: pushing a version tag publishes the wheel, the source archive and the Docker image with CycloneDX SBOMs and signed build provenance, and a GitHub release (see `docs/releasing.md`).

### Changed
- Free questions and the agent, the knowledge graph, the product check, the tool API and the MCP server are off unless `ZEAL_LABS=true`: a default install shows the spec sheet, the recap review and the questions to the client.
- Analyses that were queued or running when the server stopped are queued again at the next start, from the file kept on disk, instead of being marked failed.
- The Compose file now runs the app read-only, without capabilities, with memory, CPU and process limits.
- Rules cover more real CCTP wordings (dotted AFNOR standards, SWC / TL global, facade dB apart from box and inlet ratings, plaxé and laqué finishes, "type X ou équivalent" routed by subject) and no longer emit free-text catch-alls for air inlets, caulking or profiles.
- The evaluation matcher treats separator, dotted-abbreviation and ordinal variants as equal ("NF P 20-501" = "20.501", "D.T.U. n°39" = "DTU 39", "1er" = "1").
- Shutter-box Dn,e,w ratings are filed under acoustic, apart from facade values and air-inlet ratings; SNFQ is a certification.
- Descriptive fields (hardware, glazing, accessibility, finish…) are no longer read from reference-list items, from works listed as outside the lot, or from the regulatory note on handle height.

### Removed
- The previous FastAPI backend and Streamlit frontend, with their torch, sentence-transformers, FAISS and PyMuPDF (AGPL) dependencies.
