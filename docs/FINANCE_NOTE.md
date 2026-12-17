# Note to the Finance head: what NOT to trust this system with yet

**Safe today:** looking up a figure that is printed in a document, with the document and section shown next to it. Every number in an answer is checked by code against the cited text; unmatched numbers are flagged in the answer.

**Do not yet rely on it for:**
1. **Anything that was not tested on a real model.** Accuracy figures in this repo come from 10 hand-checked questions on 9 documents. That is a smoke test, not proof.
2. **Like-for-like comparisons on new documents.** It handled the Q1 restatement (120.0 -> 114.0) because the Q2 review says "on the same basis". A restatement described in other words, or only in a chart or image, would be missed and growth would be wrong without a warning.
3. **Explaining *why* something changed.** It reports what documents say. For compressor complaints it must say the cause is not yet proven (teardown due in December); a language model can still phrase causes too strongly. Read those sentences.
4. **Contradictions it has not been taught to see.** It flags "narrative says complaints eased, table says +20.1%" and drafts vs finals. Other kinds of disagreement between documents may pass silently.
5. **Scanned or image-only PDFs, charts, footnotes in images.** Not read (no OCR).
6. **Questions the documents cannot answer.** The "Not found" check is a word-matching heuristic (see docs/FAILURES.md).
7. **Supplier claims.** Marketing claims (e.g. "40% fewer failures") are labelled unverified, but the system does not verify them.
8. **Scale.** Tested on 9 documents. Retrieval quality on hundreds is unmeasured.

**Always:** open the cited source for any number that leaves the team. Treat a yellow warning as "stop and check".
