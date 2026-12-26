# Wellfound submission draft

I built HelpDesk-Agent-AI, a local HR and IT helpdesk assistant for a fictional company. It uses LangGraph to route requests, Qdrant and MiniLM to retrieve policy passages with section-level citations, and a real FastMCP server for authorized PostgreSQL employee and ticket operations. The same guarded agent handles typed questions and microphone input through Whisper and Piper. Ticket creation requires an explicit preview and confirmation.

GitHub: https://github.com/karthikreddy06/HelpDesk-Agent-AI

Loom: **[Add the Loom URL after recording]**

The hardest part was making voice, retrieval and employee data work together without letting a transcription error bypass authorization or produce an unsupported answer. I kept voice on the existing secured chat path, validated citations against retrieved chunks, enforced employee access at the MCP server, and tested real audio exchanges. I also profiled latency and kept the full grounded text answer while shortening only the spoken reply.

With more time, I would add trusted production authentication, test the complete Docker stack and remote CI, and improve the CPU inference latency. The repository is currently private, so I will make it accessible to reviewers before submitting the link. The Loom link and final visibility decision are still pending.
# Submission update — authenticated build

Repository (visibility must be verified before sharing): <https://github.com/karthikreddy06/HelpDesk-Agent-AI>.
Loom video: **[add real Loom link after recording]**.

HelpDesk-Agent-AI is a synthetic Northwind Labs HR/IT assistant with policy RAG and citations,
real FastMCP/PostgreSQL tools, employee login, protected history and tickets, and two-way local
Whisper/Piper voice. Groq is the primary LLM with Ollama fallback.

Hardest engineering challenge: binding the same authenticated employee to text, voice, MCP,
conversation persistence, and ticket confirmation without trusting browser or model-provided
identity. The solution uses a server-managed session, owner-scoped SQL, a private stdio MCP
identity binding, and the pre-existing tool authorization/idempotency checks.

With more time: add enterprise SSO and account recovery, shared login throttling, a UTF-8
production database, Docker runtime validation, and deeper browser/voice load testing.
Current local checks and limitations are recorded in `ENTERPRISE_UPGRADE_REPORT.md`. The repo
must have visibility and reviewer access checked before submission.

Suggested Wellfound message (send manually):

> Hello GoAified team, I completed the HelpDesk-Agent-AI take-home assignment. The private
> repository is https://github.com/karthikreddy06/HelpDesk-Agent-AI and the walkthrough is
> [insert Loom link]. It demonstrates grounded HR/IT answers, secure employee-specific MCP
> access, two-way voice, and confirmation-gated ticket creation. I also included setup,
> security notes, and actual validation evidence in the repository. Thank you for reviewing it.
