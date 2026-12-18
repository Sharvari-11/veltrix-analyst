**Use of AI Tools**

Claude (Anthropic) was used to assist with system design, code generation, debugging, and implementation. I reviewed, tested, and refined the generated code to ensure it met the assignment requirements.

**Where the AI was wrong**

The initial implementation of the not-found check incorrectly rejected a valid complaints-related question because it treated verbs such as "improve" as missing topics.

This issue was identified during testing. I verified the behavior and corrected the logic using an improved word list and a regression test (see docs/FAILURES.md, Failure #1).

**Where I challenged and improved the AI's approach**

During development, several AI-generated suggestions relied on hardcoded logic and approaches that would have been difficult to maintain or extend.

I challenged these suggestions and directed the implementation toward a more flexible, configuration-driven architecture.

**Key improvements included:**

Dynamic fact extraction: Instead of defining a fixed set of business metrics, the system extracts facts from document tables and statements, with terminology mappings maintained in data/vocab.yaml.

Document ingestion: New or corrected documents can be processed without modifying application code.

Access control: Document access is determined through metadata and ingestion rules rather than hardcoded document-name checks.

Modular architecture: Retrieval, analytics, verification, and LLM integration are separated into independent modules, making the system easier to maintain and extend.

Retrieval design: The initial proposal involved Chroma/FAISS. I chose rank_bm25 with a NumPy-based dense retrieval implementation because it was simpler and more appropriate for the small document collection, while keeping retrieval.py as the replacement point for future scaling.

These improvements required multiple iterations, code reviews, and corrections to align the AI-generated implementation with the intended architecture and assignment requirements.

**My contribution**

AI was used as a development assistant rather than as the final decision-maker.

I guided the architectural decisions, challenged unnecessary hardcoding, validated numerical outputs and document citations, identified implementation issues, and iteratively refined the solution.

I can explain the system architecture, individual modules, design decisions, and known limitations.
