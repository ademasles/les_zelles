# Architecture

les_zelles is a modular monolith: one Python package, one process, no queue or vector database to operate. Every stage is a plain function or class with a typed interface, so it can be tested alone and replaced later (a Postgres database, a worker pool, Neo4j) without touching the business logic.

## Pipeline

`zelles.pipeline.analyze(data, filename, ...)` runs these stages and reports progress after each one.

1. **Parse** (`ingest/parsers.py`). The media type is sniffed from the bytes, not trusted from the extension. PDFs go through pypdfium2, which gives text lines with bounding boxes (needed for highlights) and has a permissive licence. Pages with no text layer are OCR'd with Tesseract (`fra`), or with Docling when only Docling is installed; Docling then reads a PDF made of those pages only, so a scanned annex costs seconds, not a full Docling run. DOCX files are converted to PDF with LibreOffice when it is installed, so they also get pages and boxes; otherwise python-docx keeps the heading styles and tables but no pages. Docling is an optional parser for complex layouts.
2. **Outline and chunk** (`ingest/outline.py`, `ingest/chunking.py`). CCTPs are structured by lots and numbered articles (`LOT 05 MENUISERIES EXTERIEURES`, `3.2.1 Vitrages`). The heading detector recognises those patterns (and avoids false positives like `4 mm` or `1,3 W/m².K`), and chunks follow the outline: each chunk carries its `section_path`, `lot` and `article`, and never mixes two articles. A title with nothing below it before the next heading ("3.2 Sans objet", a numbered list of sentences) is a chunk of its own, so no text is lost; a row of a schedule printed as text (empty cells, a width and a height in metres) is read as text, not as a title. The scope of a requirement ("Logements", "Hall") comes from there.
3. **Index** (`retrieval/`). A French BM25 (accent folding, light stemming) is always on. With an embedding model, dense vectors are added and both rankings are fused with reciprocal rank fusion. The index is per document and in memory; vectors are saved next to the document.
4. **Rules** (`extraction/rules/`, one module per family of fields). Regular expressions written for CCTP wording extract the frequent fields with their exact sentence as quote. They are free, deterministic and usually right, so they run first and also serve as hints for the LLM.
5. **LLM extraction** (`extraction/llm_extractor.py`). The model reads the joinery lot. When the lot fits its context window, the lot goes whole into a cached system prompt and each call asks for a few fields (ten small groups for a window of 64k tokens or more, five otherwise); when it does not fit, each group gets its retrieved passages. The prompt holds the annotation guide's conventions for each field, so the model writes values the way the answer keys do. Answers are JSON validated against a Pydantic schema; invalid JSON gets one repair round-trip.
6. **Verify** (`extraction/verify.py`). Every quote must be found in its passage (exact, then fuzzy at 0.88 or more), numeric values must appear in the quote, and domain validators check ranges and formats. The result is a status: `verified`, `unverified` or `invalid`.
7. **Merge** (`extraction/merge.py`). Rules and LLM results are deduplicated per field, value and scope. Agreement between the two raises confidence.
8. **Graph and insights** (`graph/`, `insights.py`). See [agent-and-graph.md](agent-and-graph.md).

From the spec sheet and the chunks, `domain/items.py` groups values by joinery item (a window type, a door, a shutter), using the outline: an item is a heading that names one, its values are those stated under it, and it inherits the general clauses of its own chapter, never another chapter's. A frame material or a class it does not state comes from the nearest heading that states one, so a chapter's aluminium is not joined by the lot's PVC, and a heading that names a material ("Menuiseries aluminium") keeps the clauses of another material out. `recap.py` lays the items out on a recap form, one column per item and one row per form line, each value with its page; inherited values are marked. A company's own form is a TOML file kept with its data (`ZELLES_RECAP_TEMPLATE`), so its wording never enters the code. A form row can be kept to one kind of item (door hardware) or to some topics of a field (installation split into fitting, pre-frames, sills, sealing, fixings; `domain/topics.py`), and a value never shows on two rows of one column. Given the tender's DPGF (`ingest/dpgf.py`), each item also lists the priced lines that repeat its article number, or name its mark when the DPGF numbers its own way, or failing that most of its heading's words (marked ≈ in the recap, to check) (`domain/dpgf.py`), with their quantities, marks and sizes; lines that price no item are listed apart. Each item also shows the sizes its CCTP gives (`domain/sizes.py`): its heading's, else those of its own text, but a profile's section, in millimetres whatever unit the text uses and with both heights of a sloped bay. The sizes a sentence lists after the item's own are noted as its parts (leaves, side lights), and a minimum or a maximum as a limit. With the DPGF, each of the item's own sizes says whether a line of the item gives the same, so a gap between the two documents shows; a part that a line prices apart, without the item's own size, is the item's own (`domain/dpgf.py`). A number is not taken on trust: a line whose words say it is something else than its article (a fixed light under a tilt-and-turn window's number, a provision sum) is listed apart with the reason. When the extraction read only the joinery lots of a CCTP for every trade, the items come from those lots only. The CLI takes the DPGF with `--dpgf`, the API as a file posted to the document's `recap.xlsx`, and the web app through its Recap + DPGF button.

## Serving

- `api/app.py`: FastAPI under `/api/v1`. Uploads return `202` with a job id; progress streams over Server-Sent Events. Re-uploading the same file returns the cached analysis, because the document id is the first 16 hex characters of its SHA-256.
- `jobs/runner.py`: an asyncio job manager inside the API process, with bounded concurrency. Jobs left running by a crash are marked failed at startup.
- `storage/`: SQLAlchemy 2 models for documents, jobs and feedback, Alembic migrations applied at startup, and a file workspace (`data/<document_id>/`) for the original, the PDF rendition, chunks and the spec sheet. Document ids are validated against `^[0-9a-f]{16}$` before any path is built. Deleting a document, on request or past `ZELLES_RETENTION_DAYS`, removes its folder and every row about it.
- `web/static/`: a dependency-free UI served by the same app.
- `storage/backup.py`: `zelles backup` copies the SQLite database with its online backup API, then the folders of the documents that copy lists, into one zip whose `manifest.json` gives each file's size and SHA-256; a document deleted meanwhile leaves the copy of the database too, and one being analysed keeps only its upload. `zelles restore` checks every file before it writes, only into a data folder holding no document, then runs the migrations.

## Scaling path

| Need | Change |
|---|---|
| Several API replicas | `ZELLES_DATABASE_URL` to Postgres; move `data/` to a shared volume or object storage |
| Many documents in parallel | Replace `JobManager` with a worker queue (arq, Celery); the job interface stays the same |
| Cross-document search | Persist chunks and vectors in Postgres with pgvector |
| Cross-document graph | Load `graph?fmt=cypher` exports into Neo4j |

## Design choices

- **No framework for the LLM layer.** The `LLM` protocol is 3 methods; adapters are short and the behaviour (structured output, retries, repair, cost) is explicit and tested.
- **Verification over trust.** A model can be wrong; a quote that is not in the document is caught. This is what makes small local models usable.
- **Deterministic first.** Rules give a free baseline and a regression net; the LLM adds recall.
