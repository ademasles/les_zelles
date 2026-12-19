# Zeal: notes for Claude

French tender reader (CCTP, DPGF, RC/CCAP, asbestos surveys) for a joinery firm. Python 3.12+ (`src/zeal`), Preact UI (`web/`). Code and docs in English. Human guide: CONTRIBUTING.md (read only when needed).

## Commands
- Setup: `uv sync --extra anthropic --extra mcp --extra ocr` (without `mcp`, mypy fails on mcp_server.py).
- While working, run only what you touched: `uv run pytest -q tests/test_<x>.py`. Full suite is ~30 s, 1200+ tests.
- Before a PR: `make check` (ruff format/lint, mypy strict, pytest, eval gate `--min-f1 0.85` on evals/golden).
- Format: `make fmt`.
- Web: `cd web && npm ci && npm test`; `npm run build` writes the committed bundle to `src/zeal/web/static/app/` (commit it with any web/src change).
- Rules eval: `uv run zeal eval <set>`; compare two runs with `uv run zeal compare a.json b.json`.

## Layout (only what is not obvious)
- `extraction/rules/<family>.py`: pattern rules per field family; `domain/`: no I/O.
- `recap.py` items per joinery item; `terms.py` RC/CCAP/AE terms; `summary.py` go/no-go page; `asbestos.py`; `corpus/dce.py` sorts a DCE folder.
- `src/zeal/web/static/` is built output: never read or grep it.

## Rules that bite
- New rules go at the END of their field's rule list: rule names (`hardware.3`) are positional and `extraction/rule_record.json` is keyed on them.
- Every pypdfium2 use holds `with PDFIUM` (`ingest/pdf_lock.py`); a test fails otherwise. pdfium is not thread-safe.
- Test fixtures go in `tests/fixtures/`, not `tests/data/` (`.gitignore` drops `data/`).
- Tests never use the network (FakeLLM, HashEmbedder, respx).
- Repo is public. Never copy real tender wording (headings, product refs, names, addresses) into code, tests, comments, commits or PRs. Write synthetic text.
- Tenders: tune and read on TRAIN only. Validation is scored blind (counts only); the test set is sealed. Real DCEs and keys stay on the measuring PC.
- A change to rules, prompts or verification states the eval before and after.

## Git and PRs
- Fresh clone: first `git config user.name "Anton Demasles"` and `git config user.email 230970721+ademasles@users.noreply.github.com`; check `git log --format='%an %ae' origin/main..HEAD` before each push. Claude must not appear as author, co-author or contributor.
- Branch from main, one PR open at a time; Anton squash-merges.
- Conventional Commits for commits and PR title: `type(scope): subject` under 72 chars (~50). Small commits, body only when the why is not obvious.
- PR body: Summary / Why / Testing (template). No Claude footer, session link, "Requested by" line or co-author trailer. Do not post GitHub comments (tools add a Claude footer); say it in chat. User-facing changes get a CHANGELOG `[Unreleased]` line.

## Measuring on real tenders
Use the `train-measure` skill.
