# Zeal

[![CI](https://github.com/ademasles/les_zelles/actions/workflows/ci.yml/badge.svg)](https://github.com/ademasles/les_zelles/actions/workflows/ci.yml)
![Python 3.12 | 3.13](https://img.shields.io/badge/python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
[![uv](https://img.shields.io/badge/deps-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![Ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](https://docs.astral.sh/ruff/)
![mypy strict](https://img.shields.io/badge/types-mypy%20strict-2A6DB2)
![License: proprietary](https://img.shields.io/badge/license-proprietary-lightgrey)

**Turn a French joinery tender spec (CCTP) into a cited, verified spec sheet in seconds, with a local model or none at all.**

![Spec sheet extracted from a synthetic CCTP: 55 requirements, all verified against the source](docs/assets/ui-sheet.png)

A joinery contractor answering a public tender (PVC, aluminium or wood windows, doors, curtain walls, shutters) receives a *DCE* with a 40 to 200 page *CCTP*. Before pricing, an estimator has to find every requirement that changes the cost or the product choice: frame material, Uw, glazing build-up, AEV class, acoustic Ra,tr, colours, security class, shutters, installation method, and the standards to comply with. Today that is a manual read, line by line, with a highlighter. Missing one line (an RC2 class on the ground floor, a 36 dB façade) means a wrong quote or a non-compliant delivery.

Zeal does that read and **shows its work**: every value comes with the exact quote, the page and a highlight on the page image. A value that cannot be found in the source is flagged, never silently kept.

Zeal is the product's name. The code still says `zelles`: the Python package, the `zelles` command and the `ZELLES_*` settings keep that name, so existing installs and settings keep working.

## Results on real tenders

Measured on **public joinery tenders** found on BOAMP and split by buyer into training (39 keyed tenders), validation and a sealed test set. Keys for the validation and test tenders are written from the CCTP alone by annotators who never see the system's output, and validation misses are not read while tuning. Scores are strict: the expected value must be in the extracted value, not just in its quote.

| Rules only, scorer v6, December 2026 | Strict F1 | Lenient F1 |
|---|---|---|
| **Sealed test set**, blind, scored once | **0.542** (95 % CI 0.49 to 0.59) | 0.655 |
| Validation, blind | 0.511 (95 % CI 0.48 to 0.55) | 0.608 |
| Train, 39 keyed (the rules are tuned here) | 0.58 to 0.75 by batch | 0.67 to 0.78 |
| Two annotators keying the same tender | about 0.86 to 0.88 | |

Cost per CCTP: $0, a few seconds on a laptop.

What the numbers say:

- Numeric fields (Uw, Ug, Sw, AEV classes) are rarely wrong. Most errors are in free-text fields such as hardware, shutters and installation, where the value has to be cut out of a sentence.
- The sealed test score sits within the validation interval, so validation was not flattering the rules. Without the standards, which the rules read well and which weigh a quarter of the test keys, strict F1 is 0.445 on test.
- These scores are lower than the earlier ones on nine private tenders (held-out 0.769 under scorer v2) because the new keys are unbiased: they were not drafted from the rules' output, and they cover more free text. History in [docs/evaluation.md](docs/evaluation.md).
- A small local model adds little over the rules, so it is opt-in. Model choice is a measured decision, not a hope.
- The tender documents and their keys stay on the annotator's machine, outside this repository. A public synthetic case runs in CI as a quality gate. The sealed test set is scored once per milestone; its first run was on 15 December 2026.

## How it works

```mermaid
flowchart LR
    A[CCTP<br/>PDF, DOCX, scan] --> B[Outline-aware parse<br/>lots, articles, bboxes]
    B --> C[Rules engine<br/>CCTP wording]
    B --> D[Hybrid retrieval<br/>BM25 + dense, RRF]
    D --> E[LLM per field group<br/>schema-constrained, optional]
    C --> F{Verify against source<br/>quote, page, number, validators}
    E --> F
    F --> G[Spec sheet]
    F --> H[Knowledge graph<br/>standards, conflicts]
    G --> I[Web UI · JSON / CSV / XLSX]
    G --> R[Recap per joinery item<br/>with DPGF priced lines]
    G --> J[Product compliance check]
    H --> K[Questions for the architect]
    G & H --> L[Agent tools<br/>HTTP · MCP · CLI]
```

<table>
<tr>
<td width="45%"><img src="docs/assets/ui-source.png" alt="Source viewer: the quote for Uw is highlighted on the page image"></td>
<td>

**Every value is grounded.** Click a requirement and the viewer opens the page with the source passage highlighted. Model output is schema-constrained, each quote is located in the document (exact, then fuzzy match), every number must appear in its quote, and domain validators check ranges and formats (Uw, Ug, Sw, AEV classes per EN 12207/12208/12210, RAL codes).

**The graph catches what a reader misses.** Document → Lot → Section → Passage → Requirement, linked to Standards, Certifications, Materials and Topics, with article cross-references and conflict detection when the same scope gets two values.

![Knowledge graph of a synthetic CCTP](docs/assets/ui-graph.png)

</td>
</tr>
</table>

## Features

- **Cited spec sheet.** 26 joinery fields in 10 categories, each requirement with value, unit, comparator (`≤ 1.3 W/m².K`), scope (lot, building, room type), confidence and a verified quote.
- **Technical recap.** One column per joinery item (window type, door, shutter), with the sizes its CCTP gives in millimetres, each value with its page, laid out on the company's own form (a TOML file kept outside the code). An item its CCTP prices apart from the base offer (a variant, an option, an optional work or phase, a price "pour mémoire") says so, with the words and their page. Rows can be limited to a kind of item or to topics of a field, such as installation split into fitting, pre-frames, sealing and fixings.
- **Recap review.** Correct the draft in the browser, line by line: keep, correct, remove or add. A fix to a general clause reaches every item that inherits it, and the recap download carries the review. The page counts the share of drafted lines kept as they are, and the reviewed lines download as draft answer keys for the evaluation set. Lines from rules that are often wrong on public tenders stay out of the cells: each cell offers them apart, to take in with one click (a general clause once for every item it binds), and the download lists them on a To check sheet. When an item shows two classes or colours it takes one of (two frame materials, two AEV classes, a RAL code beside a colour left to the architect), the page and a Questions sheet ask which holds, once for all the items concerned; values that each say what they are for ("Fenêtres", "Portes-fenêtres") are not asked about. When nothing read gives an item its frame material, a window or a door set with fixed lights its glazing or Uw, or an item its colour, an Empty cells sheet asks for it, with what the other items of its chapter, or the article a variant repeats, say ("5.2.1 has double vitrage 4/16/4"), until the estimator fills the cell. A repair or an adaptation of joinery that stays is not asked about, nor the glass of solid panels (by the item's title or its own text), an indoor frame's Uw, a temporary door's colour or the frame of a blind in fabric or inside the glass.
- **DPGF intake.** Given the tender's priced schedule (XLSX; save an XLS as XLSX), each item lists its priced lines with quantities, marks and sizes, linked by article number (or by title under the same parent article when the CCTP's numbering slips), by mark, or by heading words when the DPGF numbers its own way (short forms such as "OF 2 vtx" written out, leaf counts and frame materials that must agree, a model the item's text names). Doubtful links are flagged, and lines that price no item are listed apart, with a count of those numbered for an article the CCTP does not have (the DPGF may price another version of it). Each size the CCTP gives an item says whether its DPGF lines give the same.
- **Works without an LLM.** A rules engine written for CCTP wording extracts the common fields for free and deterministically. A model is optional, for the long tail.
- **Local first, cloud optional.** Ollama, llama.cpp, vLLM and LM Studio through one OpenAI-compatible adapter; Anthropic Claude through the official SDK with prompt caching; OpenAI, Mistral, Gemini and OpenRouter as presets. Cost is tracked per document. When a model or the embeddings run outside this computer's network, the web app and the CLI say so, with the host the tender text is sent to.
- **Decision support.** Check a manufacturer's product against the CCTP (pass, fail or review per requirement) and draft the clarification questions to send to the architect before pricing.
- **Agent harness.** Ten typed tools (search, read passage, requirements, graph walk, conflicts, product check, clarifications...) exposed identically to the built-in agent loop, the HTTP API and an **MCP server**, so Claude Desktop, an IDE or another agent can work on the tenders.
- **Measured.** The evaluation harness reports per-field precision, recall, F1, grounding rate and cost, and fails CI below a threshold.

## Engineering

- **Typed, tested, linted.** `mypy --strict` on the whole package, Ruff, 340 tests (86% coverage) with no network access, a rules-only eval gate and a Docker build in CI on Python 3.12 and 3.13.
- **Modular monolith.** One package, one process, no queue or vector database to operate. Each stage is a typed function or class, so Postgres, a worker pool or Neo4j can replace a component without touching the business logic ([architecture](docs/architecture.md)).
- **No LLM framework.** The `LLM` protocol is three methods; structured output, retries, JSON repair and cost accounting are explicit and tested per provider ([models and cost](docs/models.md)).
- **Production basics.** FastAPI with background jobs and SSE progress, SQLAlchemy 2 with Alembic migrations, content-addressed document ids, optional API key, structured logs.

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/ademasles/les_zelles && cd Zeal
uv sync --extra ocr

# 1. Rules only: free, offline, deterministic
uv run zelles analyze path/to/cctp.pdf -o sheet.xlsx

# Draft the technical recap: one column per joinery item, each value with its page.
# ZELLES_RECAP_TEMPLATE points at your own form(s); see docs/recap-template.example.toml
uv run zelles analyze path/to/cctp.pdf --recap recap.xlsx
# With the tender's DPGF, each item also lists its priced lines: quantity, marks, sizes
uv run zelles analyze path/to/cctp.pdf --recap recap.xlsx --dpgf path/to/dpgf.xlsx

# 2. With a local model (https://ollama.com)
ollama pull qwen3:8b && ollama pull bge-m3
uv run zelles analyze path/to/cctp.pdf -m ollama:qwen3:8b -e ollama:bge-m3 --save

# 3. With Claude: what it would cost, then the run
uv sync --extra anthropic
export ZELLES_LLM_API_KEY=sk-ant-...
uv run zelles analyze path/to/cctp.pdf -m anthropic:claude-sonnet-5-5 --estimate
uv run zelles analyze path/to/cctp.pdf -m anthropic:claude-sonnet-5-5 --save

# Web UI and API on http://127.0.0.1:8000
uv run zelles serve
```

No CCTP at hand? `evals/golden/residence_tilleuls/cctp.md` is a synthetic one you can upload.

Or with Docker:

```bash
docker compose up --build                      # rules only
docker compose --profile local up --build      # plus an Ollama container
docker compose exec ollama ollama pull qwen3:8b
```

The first start prints a key for a first administrator, `admin` (with Docker: `docker compose logs app`). The web page asks for it once; keep it in a password manager, add the others with `zelles users add NAME`, and replace a lost key with `zelles users key admin`. There is no way to run the app without signing in.

Either way the app answers this machine only. To serve a team, put it behind an HTTPS proxy: see [docs/deployment.md](docs/deployment.md).

## Using it

| Interface | Entry point |
|---|---|
| Web UI | `zelles serve`, then open `/`. Upload, follow progress live, browse the sheet with page highlights, ask questions, check a product, view the graph, review the recap line by line, download it (with the DPGF if you pick one), delete a document. |
| CLI | `zelles analyze`, `ask`, `agent --trace`, `eval`, `serve`, `mcp`, `purge --older-than DAYS`, and `corpus find`, `split`, `manifest` to build a tender set, `corpus examples` for the article reader. Run `zelles --help`. |
| REST API | `/api/v1`, OpenAPI docs at `/docs`. Optional `X-API-Key` header, the server's own key or a person's (`zelles users add`), never taken from a URL; the web UI asks for the key once and reads downloads, page images and progress with a 12-hour session cookie (`POST /api/v1/session`). `GET .../recap.xlsx` drafts the recap; `POST` it a `dpgf` file to add the priced lines. `GET .../recap` gives the recap with its review as JSON, `POST .../recap/review` records one change to a line, `GET .../recap/keys.zip` gives the reviewed lines as draft keys. `GET .../recap/changes` lists each change with who made it. `DELETE /api/v1/documents/{id}` (administrators) removes a document, its files, its analysis and its review. `GET /api/v1/me` says who the key signs in as. |
| MCP | `zelles mcp` (stdio). See [docs/agent-and-graph.md](docs/agent-and-graph.md) for the Claude Desktop config. |
| Python | `from zelles.pipeline import analyze` |

### Backups

`zelles backup FOLDER` writes the database and every document's files to one zip, `zelles-backup-<UTC time>.zip`, even while the server runs (a document still being analysed is saved as uploaded: upload it again after a restore); `--keep 14` then removes the backups in FOLDER past the 14 newest. Run it every night, to a folder on another disk:

```bash
# crontab: at 2:00, keeping two weeks
0 2 * * *  cd /opt/les_zelles && uv run zelles backup /mnt/nas/zelles --keep 14
```

`zelles restore ARCHIVE` puts a backup back into an empty data folder, with the server stopped. It checks every file against the archive's manifest before it writes anything, and brings a backup from an older version up to date; `--check` only checks. Both commands take `--data-dir`, the server's data folder. With Docker, run `docker compose exec app zelles backup /data/backups --keep 14`, then copy that folder off the machine with `docker compose cp`. A database other than SQLite is backed up with its own tool.

## Configuration

All settings are environment variables prefixed `ZELLES_` (or a `.env` file). See [.env.example](.env.example) and [`config.py`](src/zelles/config.py).

| Variable | Default | Notes |
|---|---|---|
| `ZELLES_LLM_MODEL` | `none` | `provider:model`, e.g. `ollama:qwen3:8b`, `anthropic:claude-sonnet-5-5` |
| `ZELLES_EMBEDDING_MODEL` | `none` | `none` means BM25 only; `ollama:bge-m3` adds dense retrieval |
| `ZELLES_LLM_CONCURRENCY` | `2` | Use `1` on a single local GPU |
| `ZELLES_LLM_READER` | `groups` | `articles` has a small extraction model read each joinery article; see [docs/models.md](docs/models.md) |
| `ZELLES_LLM_MAX_COST_USD` | unset | A tender whose model calls would cost more is read by the rules alone; `zelles analyze --estimate` gives the cost without running |
| `ZELLES_DATABASE_URL` | SQLite in `data/` | Any SQLAlchemy URL; migrations run on startup |
| `ZELLES_API_KEY` | unset | A key for scripts that signs in as `owner`, an administrator. People sign in with keys of their own (`zelles users add`); with neither, the first start adds `admin` and prints their key |
| `ZELLES_LABS` | `false` | Shows the features still being proven: free questions and the agent, knowledge graph, product check, tool API, MCP server |
| `ZELLES_ALLOWED_HOSTS` | `[]` | Names the server is reached by, beside `localhost`; other `Host` headers get a 400 |
| `ZELLES_LOG_FILE` | `true` | The server keeps a rotating log file in `<data dir>/logs`, with no tender text |
| `ZELLES_RETENTION_DAYS` | unset | Deletes each document, with its analysis and review, this many days after it was added; checked at start, then hourly |
| `ZELLES_OCR_ENABLED` | `true` | OCR for scanned pages (Tesseract, else Docling) |
| `ZELLES_RECAP_TEMPLATE` | unset | TOML recap form, or a folder of them; one row per field when unset. See [the example](docs/recap-template.example.toml). A file with team columns is the firm's hand-over sheet ([example](docs/handover-form.example.toml)) |
| `ZELLES_RECAP_CHECK_BELOW` | `0.4` | Recap lines from a rule right less often than this on the public train tenders are offered to check, not shown; `0` shows them all |

## Project layout

```
src/zelles/
  domain/        documents, spec fields, validators, items, sizes, topics, DPGF links (pure, no I/O)
  ingest/        PDF/DOCX/TXT parsing with bboxes, OCR, outline detection, chunking, DPGF reading
  retrieval/     French BM25, dense embeddings, RRF fusion
  llm/           provider-agnostic clients, pricing, registry
  extraction/    rules, LLM extractor, quote verification, merge
  graph/         ontology of standards and the knowledge graph
  agent/         typed tool registry and agent loop
  api/  web/     FastAPI app and the static UI
  storage/ jobs/ SQLAlchemy + Alembic, workspace, background jobs with SSE
  evaluation/    golden-set harness
  corpus/        BOAMP search, DCE unpacking, train/validation/test split
  recap.py       technical recap per joinery item
evals/golden/    public synthetic case used by the CI gate
tests/           unit and integration tests (no network)
docs/            architecture, models, agent and graph, evaluation, annotation guide
```

## Development

```bash
make install   # uv sync + pre-commit hooks
make check     # ruff, mypy --strict, pytest, eval gate
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/architecture.md](docs/architecture.md) before a larger change.

## Limits

- Scanned pages need Tesseract or Docling. With only Docling installed, it OCRs the pages without text and pdfium still reads the rest. Most CCTPs are exported from Word and have a text layer.
- Tables spanning several pages and drawings are not interpreted; requirements stated only in plans are out of scope. The DPGF is read for priced lines (quantities, marks, sizes), not for requirements.
- Extraction targets French CCTPs. Field labels and the code are in English; prompts ask the model to quote the French source verbatim.

## License

Proprietary. The source is public for reference only; all rights reserved. See [LICENSE](LICENSE).

The screenshots show a synthetic CCTP written for testing, not a real tender.
