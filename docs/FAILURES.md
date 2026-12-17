# Two failures (found while building; add your own from the real-model runs)

## 1. "Not found" returned for a question the documents can answer
- **Question:** "Did customer complaints improve? What drove the change?"
- **What happened:** the system answered "Not found in the documents. None of the documents mention: improve, drove, change."
- **Why:** my not-found gate (built so "What is our market share in the South?" is refused) counts query words that appear in no document. Question verbs like *improve / drove / change* are never in documents, so 3 of 5 content words looked "missing".
- **What I tried / fixed:** added a short list of question-form words (improve, change, drive, chart, plan ...) that never count as topic words. The gate still refuses "market share" (2 of 2 topic words absent) but no longer refuses this. Test: `test_not_found_and_no_false_positive`.
- **Remaining weakness:** it is a word-match heuristic. A topic word that is genuinely absent but harmless could still trigger it, and a paraphrase could slip past it. With embeddings enabled, the retrieval score threshold should back it up (not built).

## 2. Revenue figures attached to a question about the East warehouse
- **Question:** "Is anything changing for the East warehouse?"
- **What happened:** the prompt contained a computed Q1->Q2 revenue table that had nothing to do with the question.
- **Why:** the word "changing" matched my growth-intent pattern, and with no metric named the system falls back to a default metric (revenue).
- **Fix:** the default-metric fallback now fires only on strong growth words (grew, fastest, slower ...) or a chart request. Generic words like "change" no longer trigger it.
- **Lesson:** every "helpful default" is a place where wrong numbers can enter an answer. Finance's rule ("wrong once and I stop") argues for fewer defaults.
