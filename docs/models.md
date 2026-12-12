# Models and cost

Set the model with `ZELLES_LLM_MODEL` (or `-m` on the CLI) as `provider:model`.

| Provider | Example | Notes |
|---|---|---|
| none | `none` | Rules only. Free, offline, deterministic. |
| Ollama | `ollama:qwen3:8b` | Local, native `/api/chat`. `OLLAMA_HOST` is honoured. |
| llama.cpp server | `llamacpp:local` | Local, `llama-server` on port 8080. |
| vLLM, LM Studio | `vllm:<model>`, `lmstudio:<model>` | Local or self-hosted GPU. |
| Anthropic | `anthropic:claude-sonnet-5-5` | Official SDK, structured outputs, prompt caching. |
| OpenAI, Mistral, Gemini, OpenRouter | `mistral:<model>` | OpenAI-compatible presets. |
| Any OpenAI-compatible server | `openai-compatible:<model>` + `ZELLES_LLM_BASE_URL` | |

Embeddings (`ZELLES_EMBEDDING_MODEL`) use any OpenAI-compatible `/embeddings` endpoint; `ollama:bge-m3` is a good multilingual default.

## Which one to choose

- **Getting started, or confidential documents with no GPU:** `none`. The rules cover the fields estimators check first.
- **Local, private, free per document:** an 8B to 14B instruct model through Ollama with `ZELLES_LLM_CONCURRENCY=1` on a single GPU. Verification filters most of what a small model gets wrong.
- **Best quality:** `anthropic:claude-sonnet-5-5`, or `anthropic:claude-opus-5-5` for long, messy CCTPs.

Use `zelles eval -m <model>` on your own golden cases to decide; the report includes cost.

## Measured: does a local LLM add anything over the rules?

Not yet. On 9 real tenders (6 DEV, 3 held out), November 2026, the rules alone beat every local LLM setup tried:

| Setup (strict F1) | DEV | HOLDOUT | Time per set |
|---|---|---|---|
| Rules only | 0.941 | 0.807 | ~3 s |
| granite4.2:8b, all fields | below rules | 0.847 lenient vs 0.860 | ~24 min for 9 tenders |
| granite4.2:8b, gap-fill | 0.932 | 0.799 | ~7 min |
| qwen3:8b, gap-fill | 0.937 | 0.801 | ~20 min |

Gap-fill asked the model only for fields the rules found nothing for, plus open lists (standards, regulations, certifications, profile systems), and kept only values whose quote and value were verified in the source. It recovered one or two profile systems and added values the answer keys do not list (glazing make-up, Ug, colour); it did not reach the real recall gaps (standards, regulations, installation, shutters).

A miss audit then showed why: of 53 held-out misses, 35 sat in a passage the rules already cited for that field and only 1 was absent from the parsed text. Recall was lost in how rules cut values, not in reading or retrieval, so the fixes went into the rules (DEV 0.941 → 0.985, HOLDOUT 0.807 → 0.819 after the answer-key review).

Worth re-measuring when the rules plateau on new, unseen tenders, with a stronger model (14B local, or a cloud model where the documents may leave the machine), restricted to the fields that still miss. The gap-fill code was about 30 lines (`llm_mode = "gaps"`, commit `d0b0e4c`).

## How much the model reads

The extractor reads the joinery lot, or the whole CCTP when no joinery lot is found. When the model's context window is known and the lot fits, the lot goes whole into the system prompt, which the provider caches, and each call asks for a few fields: ten calls when the window holds 64k tokens or more, five otherwise. Anthropic models declare a 200k window; for another cloud model set `ZELLES_LLM_CONTEXT_TOKENS`. The first call runs alone so that it writes the cache and the others read it.

When the window is unknown, only a document of up to about 24k characters is read whole. A longer one falls back to retrieval: each group gets its best passages, capped at about 14k characters, which is a small part of a long CCTP. Extraction has to be exhaustive, so retrieval is only the fallback for small local windows.

`ZELLES_RULES_ENABLED=false` (or `zelles eval --no-rules`) runs the model alone, to measure what it finds without the rules.

## Reading article by article with a small extraction model

`ZELLES_LLM_READER=articles` changes how the model reads. A small extraction model reads each joinery article that uses the vocabulary of a free-text field (hardware, shutters, installation, finish, profile system, regulation, glazing type, safety glazing, accessibility, opening type, air inlets) and copies the values it states. The rules still give every other field. `ZELLES_READER_FIELDS=hardware,shutters` narrows the fields read.

- The model is [NuExtract3](https://huggingface.co/numind/NuExtract3) (4B, Apache 2.0), trained to fill a JSON template from a document. Each article goes with a template of the fields, the [annotation guide](annotation.md)'s convention for each field as instructions, and a few worked examples, written in the model's own prompt format with reasoning off.
- Every value must be a span of its article: one the article does not contain is dropped, so the reader can miss a value but not invent one. A span must also name a value of its field: a standard's code (the `standards` field's), the field's bare name (`entrées d'air`) and a value the guide files elsewhere (an opening type under `profile_system`, safety glass under `glazing_type`, PMR under `regulation`) are dropped. A rule value that a span restates gives way to the span; the other rule values stay. With `ZELLES_READER_KEEPS_RULES=false` the reader alone answers for its fields.
- The prompt goes to the server as written, with no chat template around it: Ollama's `/api/generate` with `raw`, or the `/v1/completions` endpoint of llama.cpp, vLLM or LM Studio. A chat-only provider such as Anthropic is refused. Temperature is 0 so that a run can be repeated (NuMind suggests 0.2).
- Examples are dropped from the end when the prompt would not fit the context window (`ZELLES_OLLAMA_NUM_CTX`): a local server cuts an overlong prompt from the start, which would lose the template.
- An extraction model writes no prose, so this mode writes no estimator brief.

```bash
ollama pull hf.co/numind/NuExtract3-GGUF:Q4_K_M        # 2.8 GB; or llama-server -m NuExtract3-Q4_K_M.gguf
zelles corpus examples corpus/train -o reader_examples.json
export ZELLES_LLM_READER=articles ZELLES_READER_EXAMPLES=reader_examples.json
export ZELLES_OLLAMA_NUM_CTX=8192 ZELLES_LLM_CONCURRENCY=1
zelles eval corpus/train -m ollama:hf.co/numind/NuExtract3-GGUF:Q4_K_M --json reader_train.json
```

`zelles corpus examples` picks the examples from keyed train tenders: articles of at most `--max-chars` characters (1200) that state values of their key, covering the most fields from as many tenders as possible (`--count`, 4). It refuses a validation or test folder, since an example puts its key into the prompt, and when the reader reads the tender an example comes from, that example is left out. The file holds tender text: keep it out of any repository. The eval report's manifest names the reader and the hash of its examples file.

Not measured yet. It is kept only if, on blind validation, it beats the rules by a paired interval above zero (`zelles compare`), reaches a strict F1 of 0.50 with a precision no lower than the rules', and reads a tender in under ten minutes.

## Teaching the reader from a large model

The small reader can learn from a large model's answers (distillation). The large model, the teacher, labels public train tenders; its labels become NuExtract3's training data.

- **Teacher:** a model whose author allows training on its answers (OpenRouter's distillable flag) and whose license sets no limit on them (Apache 2.0, MIT or OpenMDW), such as NVIDIA's Nemotron 3 Ultra, free on OpenRouter. Never an Anthropic model, whose terms restrict training on its outputs: `corpus label` and `corpus silver` refuse an Anthropic model or sheet, and answer keys are never training data.
- **Tenders:** train only. `zelles corpus split --train-only` puts the tenders of new buyers in train, to be labelled; a tender whose buyer is already in validation or test follows its buyer there, so no buyer's template reaches a score through the training data.
- **`zelles corpus label`** runs the teacher over each tender folder. It reads the lot whole and alone: no rule candidates in its prompt, no rule values in its sheet. It saves one sheet per tender, skips the tenders already labelled, and stops at the first failed call, so a free quota (50 calls a day, about five tenders) labels a folder over several days. The sheets have the layout of `zelles eval --save-predictions`, so `zelles eval corpus/train --predictions runs/teacher` scores the teacher on the keyed train tenders without calling it.
- **`zelles corpus silver`** writes one JSON line per article the reader would read: its text, and for each free-text field the teacher's values in the article's own words, with their offsets. A value goes to every article that states it, and an article with no value is kept with empty fields, so the student learns to leave it alone. A value that no article states word for word, such as a hardware part joined to its maker as the annotation guide writes it, is taken in the words of the article it cites when that article holds all its words with at most three more ("crémone pompier Vachette" becomes "Crémone de type pompier, marque Vachette"), so the student still learns to copy. A value still not found is dropped and the article it cites is left out, since kept without it that article would teach the student to skip what it states. A span the reader would refuse is dropped too; all are counted. `--pairs` writes instead the tender, the reader's prompt without worked examples, and the answer: the student learns the task, so its prompts are shorter and faster to read.

```bash
zelles corpus split manifest.csv -o splits.json --train-only
export ZELLES_LLM_CONTEXT_TOKENS=1000000 ZELLES_LLM_CONCURRENCY=2
zelles corpus label corpus/train -m openrouter:nvidia/nemotron-3-ultra-550b-a55b:free --save-to runs/teacher
zelles corpus silver corpus/train runs/teacher --out silver.jsonl --pairs
```

The lines hold tender text: keep them out of any repository.

### Training the student

`scripts/train_student.py` trains NuExtract3 on the pairs with a LoRA adapter, following [Unsloth's Qwen3.5 recipe](https://unsloth.ai/docs/models/qwen3.5/fine-tune) (16-bit weights, rank 16). Each prompt is tokenized alone, as Ollama tokenizes it, and only the answer is learned. The script does not import zelles, so it runs in a bare notebook.

- **Where:** a CUDA GPU with 16 GB, such as a free Kaggle notebook (accelerator GPU T4 x2, internet on; a P100 cannot run Unsloth) or a free Colab T4. The pairs go up as a private dataset and are deleted after the run: they hold the text of public train tenders only, never a validation or test tender, never an answer key. `scripts/kaggle_train_student.ipynb` runs the steps below on Kaggle: import it, add the pairs as a private dataset, and Save & Run All; the student comes out in the version's Output tab. An 8 GB GPU may fit `--load-in-4bit --max-tokens 4096`, but Unsloth advises against 4-bit training for Qwen3.5.
- **`check`** tokenizes and counts, without a GPU: the articles longer than `--max-tokens` (6144, the reader's window), the share of articles with no value, and the tokens an epoch. Run it before a GPU session.
- **`train`** holds one tender out (`--held-out`), scores the loss on it after each epoch and keeps the best epoch; once the number of epochs is known, `--held-out 0` trains on every tender. `--max-empty-share` drops articles with no value at random, if the student learns to leave too many articles empty.
- **Out:** `adapter/` (the LoRA adapter), `student-q4_k_m.gguf` with its `Modelfile`, and `train_report.json` (data counts, losses, time, GPU). The export writes about 16 GB of merged weights on the way, which it deletes after: on Kaggle, train in `/tmp` and copy the folder to `/kaggle/working`. `export adapter/` writes the GGUF file again.

```bash
pip install --upgrade --force-reinstall --no-cache-dir unsloth unsloth_zoo  # Qwen3.5 needs transformers 5
python train_student.py check pairs.jsonl
python train_student.py train pairs.jsonl --out /tmp/student
```

Then, where Ollama runs, score the student on tenders it never saw:

```bash
cd student && ollama create zelles-student -f Modelfile
ZELLES_LLM_READER=articles zelles eval corpus/validation --blind -m ollama:zelles-student
```

Leave `ZELLES_READER_EXAMPLES` unset: the student learned the task without worked examples, and its prompt must be the one it learned on.

## Cost per document

Reading a 40-page lot whole is about 25k input tokens written once to the cache and read back nine times, about 10k tokens of task prompts, and about 15k tokens of answers over the ten calls. Current Claude models also think before they answer, and thinking is billed as output: at the model's default effort it can add as much again, so the estimates are ranges. Every analysis records its real token counts and cost in the spec sheet (`usage`): measure one tender before a large run.

| Model | USD per million tokens: input / output / cache write / cache read | Estimate per 40-page lot |
|---|---|---|
| claude-fable-5-2 | 8 / 40 / 10 / 0.20 | $1.00 to $2.00 |
| claude-opus-5-5 | 4 / 20 / 5 / 0.20 | $0.50 to $1.00 |
| claude-sonnet-5-5 | 2 / 10 / 2.50 / 0.10 | $0.25 to $0.50 |
| claude-haiku-5-5 | 0.10 / 0.50 / 0.125 / 0.01 | about $0.02 |
| any local model | 0 | electricity only |

`ZELLES_LLM_EFFORT` (`low` to `max`) sets how much an Anthropic model thinks; unset keeps the model's default.

Prices are [Anthropic's](https://platform.claude.com/docs/en/about-claude/pricing) as of December 2026. They change: override them with `ZELLES_LLM_PRICE_INPUT_PER_MTOK` and `ZELLES_LLM_PRICE_OUTPUT_PER_MTOK`.

## How a provider is called

- **Ollama adapter:** uses the native `/api/chat` endpoint so it can set the context window (`ZELLES_OLLAMA_NUM_CTX`, default 6144, which keeps an 8B model fully on an 8 GB GPU; Ollama's own default is often 4096 and silently cuts the start of long prompts) and turn reasoning off (`ZELLES_OLLAMA_THINK=false`). Thinking models such as granite4 or qwen3 otherwise spend the whole output budget reasoning and return no JSON. Passages sent to the model are sized to fit the window. A prompt already in the model's own format goes to `/api/generate` with `raw` set.
- **Timeouts:** 600 s per reply (`ZELLES_LLM_TIMEOUT_S`): a local GPU, or a cloud model writing out the values of a whole lot, can take minutes. A timeout is reported as such and not retried.
- **OpenAI-compatible adapter:** sends a JSON schema in `response_format`; falls back to `json_object` if the server rejects it (older llama.cpp or Ollama builds), then validates with Pydantic and asks once for a repair if needed. Retries with exponential backoff on 429 and 5xx. A prompt already in the model's own format goes to `/completions`.
- **Anthropic adapter:** streams structured answers with the Pydantic schema as `output_format` and a 64k-token cap: current models think before they answer, and only the tokens written are billed or rate-limited. It marks the system prompt (instructions plus the document) with `cache_control`, sends `output_config.effort` when `ZELLES_LLM_EFFORT` is set, enables server-side model fallbacks for the models that support them, and treats a `refusal`, or an answer that does not parse, as a failed group instead of stopping the analysis.
