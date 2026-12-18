# Veltrix Analyst: Answers from Company Documents, with Sources

Veltrix Analyst is a locally running, open-source RAG-based document intelligence application that answers business questions using company documents.

Users can ask questions in plain English, receive answers with `[document > section]` citations, compare information across documents, ask contextual follow-up questions, generate charts, and download PDF or Excel reports.

The system prioritizes **factual accuracy, response speed, source traceability, and access-controlled retrieval**.

## Setup

### 1. Create a Virtual Environment

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Mac/Linux**

```bash
python -m venv .venv
source .venv/bin/activate
```

### 2. Install Dependencies

```bash
python -m pip install -r requirements.txt
```

### 3. Install Ollama and Download the Model

Install Ollama from https://ollama.com.

The default model is **Llama 3.1 8B**, running locally through Ollama.

```bash
ollama pull llama3.1:8b
```

### 4. Build the Document Index

```bash
python -m veltrix.ingest --rebuild
```

This reads documents from `data/docs/`, extracts text and structured facts, and builds the local retrieval index.

### 5. Launch the Application

```bash
python -m streamlit run app.py
```

Open the application at:

http://localhost:8501

**No GPU or Ollama?**

Enable **Offline extractive mode** in the sidebar. This mode restates retrieved information without using a language model and is intended for demonstration rather than full question answering.

To change the model, modify the `llm:` configuration in `config.yaml`.

Supported backends include:
- `ollama`
- `openai_compat` (Groq, LM Studio, vLLM)
- `extractive`

## Using the Application

### Ask Questions

Ask business questions in plain English, such as:

- How did revenue change from Q1 to Q2?
- Which region grew fastest?
- Did customer complaints improve?
- What is our plan for the East region?

The application retrieves relevant document sections and provides source-grounded answers.

### Follow-up Questions

Users can ask contextual follow-ups such as:

- Why?
- What contributed to the change?
- Chart it against the other regions.

The system rewrites follow-up questions using conversation history to preserve context.

### Document Management

To add or correct documents:

1. Place the document in `data/docs/`.
2. Place Leadership-restricted documents in `data/docs/restricted/`.
3. Re-run:

```bash
python -m veltrix.ingest
```

The ingestion pipeline supports incremental processing without requiring application code changes.

Leadership users can also upload documents through the sidebar.

### Access Control

The application supports two access tiers:

- **Staff:** Access to general business documents.
- **Leadership:** Access to general and restricted documents.

Retrieval indexes are constructed separately for each access tier.

Staff queries therefore do not search restricted document content.

The role switch is intended for demonstration and does not implement user authentication.

### Dashboard and Reports

- **Dashboard:** View business metrics and charts.
- **Report:** Download PDF or Excel reports with supporting sources.

## How It Works

Veltrix uses a modular Retrieval-Augmented Generation (RAG) architecture.

The document ingestion pipeline extracts information, builds structured facts, and prepares searchable indexes.

The question-answering pipeline retrieves relevant evidence, performs calculations in Python, generates an answer using the configured language model, and verifies numerical claims and citations.

### Main Components

| File | Responsibility |
|---|---|
| `parsers/` | Extract headings, paragraphs, and tables from PDF, DOCX, and TXT documents |
| `metadata.py` | Extract document metadata, dates, versions, and access classifications |
| `chunking.py` | Split documents by section while preserving tables |
| `facts.py` | Extract numerical facts without relying on a fixed business schema |
| `ingest.py` | Incremental document ingestion and version linking |
| `safety.py` | Detect suspicious document instructions and unverified claims |
| `retrieval.py` | Hybrid BM25 and optional dense retrieval with access-tier filtering |
| `analytics.py` | Python-based calculations, comparisons, rankings, and restatement handling |
| `qa.py` | Follow-up rewriting, retrieval orchestration, prompting, and retry logic |
| `verify.py` | Numerical grounding and citation validation |
| `llm.py` | Language model integration |
| `dashboard.py` | Dashboard visualizations |
| `reports.py` | PDF and Excel report generation |
| `store.py` | Local data persistence |
| `embeddings.py` | Dense embedding support |

Business terminology mappings are maintained in `data/vocab.yaml`.

### Design Principles

The architecture addresses the requirements of three stakeholders.

**Finance: Trust and Accuracy**
- Numerical calculations are performed in Python.
- Numbers are checked against cited evidence.
- Restatements and conflicting figures are surfaced.
- Unsupported answers return "Not found" rather than guessed values.

**Sales: Speed
