# Use of AI tools

Claude (Anthropic) helped design and write most of this code in a chat session; I reviewed and ran it. I can explain every module (see README "How it works").

**One case where the tool was wrong (edit in your own words after you have reproduced it):**
The first version of the not-found check wrongly refused a valid complaints question because it treated verbs like "improve" as missing topics (details in docs/FAILURES.md #1). Claude's own first test run surfaced it; I confirmed it and kept the fix as a word list plus a regression test.

**Where I changed the plan:** the earlier plan said Chroma/FAISS; I used `rank_bm25` plus a NumPy matrix instead, because with a handful of documents it is simpler to explain, and the swap point is `retrieval.py`.
