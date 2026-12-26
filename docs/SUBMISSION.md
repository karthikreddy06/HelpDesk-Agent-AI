# Wellfound submission draft

I built HelpDesk-Agent-AI, a local HR and IT helpdesk assistant for a fictional company. It uses LangGraph to route requests, Qdrant and MiniLM to retrieve policy passages with section-level citations, and a real FastMCP server for authorized PostgreSQL employee and ticket operations. The same guarded agent handles typed questions and microphone input through Whisper and Piper. Ticket creation requires an explicit preview and confirmation.

GitHub: https://github.com/karthikreddy06/HelpDesk-Agent-AI

Loom: **[Add the Loom URL after recording]**

The hardest part was making voice, retrieval and employee data work together without letting a transcription error bypass authorization or produce an unsupported answer. I kept voice on the existing secured chat path, validated citations against retrieved chunks, enforced employee access at the MCP server, and tested real audio exchanges. I also profiled latency and kept the full grounded text answer while shortening only the spoken reply.

With more time, I would add trusted production authentication, test the complete Docker stack and remote CI, and improve the CPU inference latency. The repository is currently private, so I will make it accessible to reviewers before submitting the link. The Loom link and final visibility decision are still pending.
