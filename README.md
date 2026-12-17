# Veltrix analyst: answers from company documents, with sources

Ask questions in English, get answers with `[document > section]` sources, compare across documents, ask follow-ups, chart, download a PDF/Excel report. Fully open source, runs locally.

## Setup (about 10 minutes)
```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# LLM (default Llama 3.1 8B via Ollama, https://ollama.com):
ollama pull llama3.1:8b
python -m veltrix.ingest --rebuild                       # reads data/docs, builds the local index
streamlit run app.py
```
No GPU / no Ollama? Tick **"Offline extractive mode"** in the sidebar. It restates figures and sources without a language model (good for a demo, not for real answers).
Change model: edit `llm:` in `config.yaml` (`ollama`, `openai_compat` for Groq/LM Studio/vLLM, or `extractive`). Nothing else changes.

## Use it
* **Role switch** (sidebar): Staff or Leadership. Switching clears the chat.
* **Add / correct a document:** drop the file in `data/docs/` (put restricted ones in `data/docs/restricted/`) and re-run `python -m veltrix.ingest`, or upload in the sidebar as Leadership. No code or config edit.
* **Report:** "Report" tab -> PDF or Excel.  **Dashboard:** "Dashboard" tab.
* **Tests:** `pytest -q` (offline).  **Quality + speed:** `python -m eval.run_eval` (uses your LLM).  **Part 3 outputs:** `python -m scripts.run_part3`.

## How it works (one idea per file)
| File | Job |
|---|---|
| `parsers/` | PDF, DOCX, TXT -> headings, paragraphs, tables |
| `metadata.py` | title, date, status (draft/final), period; **access comes from the folder, never from content** (a "RESTRICTED" banner can only tighten it) |
| `chunking.py` | split by section; tables stay whole |
| `facts.py` | every table row / "X was N" sentence -> (metric, entity, period, value). No fixed schema; names mapped by `data/vocab.yaml` |
| `ingest.py` | incremental (file hash), links drafts to finals and "further to our March note" updates |
| `safety.py` | flags text aimed at AI assistants (removed from the prompt, shown to the user) and unverified claims |
| `retrieval.py` | BM25 (+ dense if available), one index per access tier, so Staff searches never touch restricted text |
| `analytics.py` | **all arithmetic**: changes, %, rankings, restated vs as-reported, draft exclusion, narrative-vs-data check |
| `qa.py` | rewrite follow-up -> retrieve -> computed facts -> prompt -> LLM -> verify -> 1 retry |
| `verify.py` | every number must appear in a cited source or computed fact; citations must exist |
| `llm.py` | the only model-specific file |

## Design rules that map to the three stakeholders
* **Finance:** numbers are computed in Python and checked against sources; conflicts and restatements are shown, not hidden; "Not found" instead of guessing.
* **Sales:** answers are streamed, repeated questions are cached, only 6 chunks go to the model; simple questions use one LLM call.
* **Security:** the access filter is applied when the index is built, not by asking the model to behave.

## Known limits
See `docs/FINANCE_NOTE.md` and `docs/FAILURES.md`. Not built: OCR, reranker, login, vector DB (swap point: `retrieval.py`, `store.py`).
