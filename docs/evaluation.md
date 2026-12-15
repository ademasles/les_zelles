# Evaluation

Extraction quality is measured, not assumed. `zelles eval` runs the full pipeline on every case in `evals/golden/` and compares the result to the expected requirements.

```bash
uv run zelles eval                         # rules only
uv run zelles eval -m ollama:qwen3:8b      # with a model
uv run zelles eval --min-f1 0.85           # exit 1 below this strict F1 (used in CI)
uv run zelles eval --blind --json r.json   # counts only, for a held-out set
uv run zelles eval -m openrouter:<model> --save-predictions preds/  # keep each sheet
uv run zelles eval -m openrouter:<model> --save-predictions preds/ --resume  # finish it later
uv run zelles eval --predictions preds/    # score the saved sheets again, no model call
uv run zelles compare base.json new.json  # paired difference of two runs
```

## A golden case

```
evals/golden/<case>/
  cctp.md | cctp.pdf | cctp.docx   the source
  expected.json                     {"requirements": [{"field": "uw", "numeric": 1.3}, {"field": "frame_material", "value": "PVC"}, ...]}
  items.json                        optional: the recap's items and the values each should show
  dpgf.xlsx                         optional: the tender's DPGF, to check the sizes of the items
```

A prediction matches an expected requirement when the field is the same and either the number is equal (`numeric`) or the expected text appears, after folding wording variants (accents, case, plurals, "D.T.U. n°39" = "DTU 39"), in the predicted value (`value`). Since scorer v5 a curly apostrophe (’) folds to a straight one, so "bande d’étanchéité" matches "bande d'étanchéité".

Matching is **one to one** (scorer v2, November 2026):

- Predictions are first grouped by field and value. A key lists a value once per tender, while the sheet repeats it for every article that states it, so "PVC" found in three articles is one prediction.
- Groups and expected requirements are then paired by maximum bipartite matching. One long value that contains two expected values is credited once, and two near-duplicate values for one expected requirement count as one hit and one extra.
- Scope is not scored yet.

The **strict** score, the headline, looks at the extracted value only. The **lenient** score also accepts the expected text in the cited quote, which credits a correct line whose value is garbled ("laqué blanc placé entre 0" from a line that says RAL 9016). It shows how much is lost in cutting values, not in finding them.

Each report carries a **run manifest**: scorer version, code commit (marked `+dirty` when modified), a hash of the answer keys, the model, how it read (`groups`, or `articles` with the hash of its examples) and the start time. Two scores are comparable only when the scorer version and the key hash are the same.

**Saved predictions.** `--save-predictions DIR` writes each case's spec sheet to `DIR/<case>.json`, and `--predictions DIR` scores those sheets instead of running the pipeline. A paid model run can then be scored again under a later scorer or a corrected key without calling the model again; the manifest records the folder. A case with no saved sheet is an error, not a skipped case. A sealed set never saves its sheets, since they hold its values. With `--resume`, a run keeps the sheets already saved whose model calls all succeeded and runs only the other cases: a free API with a daily quota finishes a set over several days. The run prints how many model calls failed; a failed call leaves its fields empty, so a score with failed calls is not a measure of the model.

## Metrics

- **Precision, recall, F1** per case and micro-averaged, strict and lenient, with misses and extras per field.
- **95 % interval** of micro F1, by bootstrap over cases. Tenders are the unit of evidence, so with three held-out tenders the interval is wide; a change inside it is not a measured improvement.
- **Paired difference** (`zelles compare`): two runs on the same cases and keys, resampled together. A hard tender is hard for both runs, so the interval of the difference is much narrower than either run's own interval, and it is the one that says whether a change helps. Reports hold counts only, so blind runs compare too.
- **Grounded:** the share of predicted requirements whose quote was found in the source.
- **Overlap:** for each value, the share of words it has in common with its key value (token F1 after folding), summed over a one-to-one pairing of value groups and key values, best pairs first. Divided by the number of value groups it is a precision, by the number of key values a recall. Numbers and AEV classes score 1 or 0. A value cut two words short keeps most of its credit where the strict score gives none, and a value that runs on past the key's words loses some where the strict score gives it all. Overlap tells whether a change brought value boundaries closer to the key's even when no match changed. The public case scores 0.70 on it (strict 0.89): its values are longer than its key.
- **Per rule:** every value the rules find carries the name of its rule (`hardware.3`: the third hardware rule, in `extraction/rules/hardware.py`), and the report counts each rule's value groups and how many were right under the strict scorer. A rule that mostly adds extras on train is the first one to fix or remove. Blind reports leave these counts out, since rules are tuned on train only. The train counts are also the rules' record, which the recap judges them by (see lines to check below): `zelles eval corpus/train --rule-table src/zelles/extraction/rule_record.json` rewrites it, and is refused on a blind or sealed set, so held-out scores stay blind to it. Refresh the record when the rules change: a rule's name shifts when another is inserted before it.
- **Items:** a case may carry an item key (`items.json`, written by the [annotation guide](annotation.md#item-keys)): the tender's joinery items, each with every value that applies to it. The recap's items are paired with the key's by article number, then plan mark, then title, and the values of each pair are matched one to one under the strict scorer. The report gives the items found, and the key values shown on their own item as a share of the key's (coverage) and of the values shown (pasteable, an automatic stand-in for the estimator's check), in all and field by field, most wrong first. The items are the recap's: a value that a longer one of its field already says is left out, as in the recap's cells, and the values offered to check are not shown, and the report counts them apart, with the key values among them, and the lines the estimator reads to check them (a clause shared by several items once). A right value on the wrong item counts as a miss and an extra. Each miss is given its cause, checked in this order: its item was not found, the value is on its item but cut differently (the key value is in its quote only), it is offered to check on its item, it is shown on another item, it was read but shown on no item, or it was never read; a table counts the causes field by field, so a blind run says where each field's misses lie without naming a value. Each extra too: cut differently, belonging to another item's key, or in no item's key (a wrong value or a gap in the key). Item keys have their own hash in the manifest, so adding one leaves the value keys' hash alone. The public case finds 1 of its 3 items: the item book makes no item of a chapter ("2 Menuiseries PVC") once another heading names one (its shutters), and the shutters then inherit the windows' colours.
- **Sizes:** a case whose folder holds the tender's DPGF (`dpgf.xlsx`) is checked on sizes too, with the DPGF as a key that costs nothing. Its lines are linked to the recap's items as the recap links them, and each size the CCTP gives an item counts as agreed when a line of that item gives the same (a sloped bay's width and first height); only an item's own sizes count, not its parts' or a limit, but a part that a line prices apart is the item's own. A DPGF that cannot be read is counted as such, and the case keeps its other scores. The report gives the items sized from the CCTP, from the DPGF and from both, and the share of the CCTP's sizes on those items that the DPGF gives too. The DPGF is no perfect key: it may size each mark where the CCTP sizes the type, and the two documents can disagree, which is worth a question to the buyer.
- **Cost:** tokens and USD for the run.

## Current state

**Public case.** `evals/golden/residence_tilleuls` is a synthetic Lot 05 (PVC dwellings, an aluminium hall, shutters and air inlets). Rules alone find every expected requirement on it; strict F1 is 0.89 because some values are read twice in longer forms and a few details its short key leaves out count as extras. It was written alongside the rules, so it is a regression gate in CI (`--min-f1 0.85`), not a quality claim.

**Public corpus.** The current measure. Joinery tenders found on BOAMP (`zelles corpus find`) are split by buyer into train, validation and a sealed test set; keys follow the [annotation guide](annotation.md). Validation and test keys are written from the CCTP alone, so they do not lean towards what the rules already find. The documents and keys stay on the annotator's machine.

| Set (scorer v6, rules only, 15 December 2026) | Strict F1 | Lenient F1 |
|---|---|---|
| Sealed test, blind, scored once | **0.542** (95 % CI 0.490 to 0.586; P 0.539, R 0.545) | 0.655 |
| Validation, blind | 0.511 (95 % CI 0.479 to 0.545; P 0.480, R 0.545) | 0.608 |
| Train, 39 keyed, by batch | 0.576 to 0.749 | 0.673 to 0.779 |

Numeric fields are rarely wrong; most errors are in free-text fields (hardware, shutters, installation, opening types), where the gap between strict and lenient shows values found but cut badly. Validation is scored blind: its misses are not read while tuning.

**The sealed test set.** Its keys were written after the rules were frozen, one fresh annotator per tender reading only its CCTP, the annotation guide and the rulings; nobody tuning the rules saw them. A second annotator keyed three of its tenders blind: the two keys agree at 0.879 strict (validation: about 0.86), so the keys are as sound as validation's and about 0.88 is the ceiling. It was then scored once, on the shipped rules and on one precision fix in the same look (0.540 and 0.542 strict), and the run is logged in its `SEALED` file. Standards are a quarter of its keys and the rules read them well (289 right of 316 read); without them strict F1 is 0.445, close to validation's 0.452. The weakest fields on these unseen tenders are installation (29 right of 117 read), opening types (29 of 101) and hardware (111 of 282); shutters miss more than they misread (132 read for 167 expected). The set is now spent: the next milestone needs a fresh one.

Before the December work on the parts an estimator prices apart (hardware, shutters and blinds, air inlets, opening types, laminated glass), the rules scored 0.434 strict and 0.544 lenient on validation, 0.658 and 0.720 on train. Validation recall rose from 0.470 to 0.507 for a precision of 0.399 instead of 0.404: strict F1 +0.012, 95 % interval +0.003 to +0.021, somewhat optimistic since the changes kept were chosen on these tenders.

**Lines to check.** The recap keeps the values of rules that are often wrong out of its cells and offers them apart, one click from the recap. At the default threshold, 0.4, 9 of the 92 rules that gave a value on train are offered this way. A general clause is offered once, in the general clauses, with the number of items it binds, and taking it takes it on all of them; so is a clause several items inherit from their parent heading, offered on the first of them. Measured before shipping (rules at `982cc83`): on train, with each tender's rules judged on the other tenders only, the values shown on the five item-keyed tenders fall from 1,430 to 1,071, and the share on their right item rises from 43.5 % to 50.3 %. The key values shown fall from 33.7 % to 29.2 % of the key's, and the lines to check bring them back: they give the items 377 values, 84 of them right, so the key values within one click are 33.8 % of the key's, as before (33.7 %). Most of those values are wrong (22 % right): they are worth a look, not a paste. Grouped as the estimator reads them, a clause several items share once, the five tenders offer 151 lines to check instead of 397 values, about 30 a tender (265 when only general clauses were grouped), with the same 92 right values (in-sample: the shipped record also judges each tender on its own results; rules at `9e01ef4`). On validation, blind, the values left in the recap score a strict precision of 0.471 instead of 0.402 and a recall of 0.400 instead of 0.468, so F1 stays 0.433 (95 % interval of the change −0.014 to +0.010). At 0.5, validation F1 falls to 0.415. The threshold was read off these runs and only five train tenders have an item key: the estimator's review of new tenders decides. Run again by the same simulation on the rules of December's parts work (`de3c321`), 0.4 raises the share of shown values on their right item from 42.7 % to 46.7 % and lowers the key values shown from 39.7 % to 36.1 % of the key's; on validation, blind, the values left in the recap score F1 0.438 instead of 0.447 (95 % interval of the change −0.016 to −0.001); with the refreshed record, the five item-keyed tenders offer 117 lines to check (333 values, 79 right). The threshold now gives up a little F1 for a cleaner recap, and the values it holds back stay one click away.

**Private set (history).** Nine real joinery CCTPs from public tenders (16 to 73 pages, Word exports with a text layer), each with a hand-checked answer key. The documents are confidential and are not in this repository; the keys live next to them. Six cases are used for development and three are held out: their scores are reported, their misses are not read while tuning.

History, strict micro F1 under scorer v1 (many-to-one matching):

| Configuration | Held-out (3) | Dev (6) |
|---|---|---|
| First strict measure, 6 November | 0.775 | 0.922 |
| Rules + granite4.2 8B, gap-fill | 0.799 | 0.932 |
| Rules + qwen3:8b, gap-fill | 0.801 | 0.937 |
| Current rules, 10 November | **0.819** | 0.973 |

Same rules (commit `d7c60d6`), re-scored with scorer v2 on 10 November:

| Set | Strict P | Strict R | Strict F1 (95 % CI) | v1 strict F1 |
|---|---|---|---|---|
| Held-out (3) | 0.747 | 0.793 | **0.769** (0.690–0.822) | 0.819 |
| Dev (6) | 0.826 | 0.994 | 0.902 (0.870–0.944) | 0.988 |

Recall barely moves; precision falls because near-duplicate values (shutters, hardware, installation) no longer hide behind one key entry. With three held-out tenders the interval is about ±0.07, so the held-out score cannot yet rank two close variants; growing the set to 30 or more tenders with a sealed test split is the next step.

**Labelling choices.** Answer keys follow the estimator's reading where a value could go to two fields: shutter-box Dn,e,w ratings are acoustic requirements (apart from facade and air-inlet ratings), quality labels such as SNFQ are certifications, and a lacquered finish is a finish, not a colour.

## Questions

`zelles eval-questions <folder> -m <model>` asks each case's `questions.json`
(written as the [annotation guide](annotation.md#questions) says) of the
question agent, or with `--answerer qa` of the one-shot cited Q&A. The rules
read the tender, so only the answering changes between runs. An answer opens
with a short verdict: yes, no, the value, or "non précisé" when the tender says
nothing. It is right when the verdict fits the question's kind and holds every
`must` term, folded as key values are, with an AEV class's star dropped (`A*4`
is `A4`: question scorer 2). It is cited when it names a passage that
holds one of the question's evidence quotes and no passage that does not exist.
A question passes when its answer is right and, unless the tender says nothing,
cited. The pass rate comes with a 95% Wilson interval; the question agent's
gate is 85%. `--tool-calls native|json|auto` picks how the agent calls tools
(see [the agent loop](agent-and-graph.md#agent-loop)), and the manifest records
the way it used. `--blind` keeps counts only, and a sealed folder is always blind
and logs each run. `--check` only checks the keys, without a model (see the
[annotation guide](annotation.md#questions)).
`evals/golden/residence_tilleuls/questions.json` holds 14
questions on the synthetic case, a sample of the format.

## Adding a case

New cases come from public tenders: `zelles corpus find` lists them, `zelles corpus split` assigns them to train, validation or a sealed test set (one buyer per split), and keys are written by the [annotation guide](annotation.md). A folder holding a `SEALED` file is always scored blind, and each run is logged in that file. A case can be shared publicly only once it is anonymised (no project, client or address).
