# Engineering decisions

- Keep the attached document unchanged as the canonical plan. Newer founder directions supersede it for model selection, downloads, development budget and continuing past repo scaffolding. This does not remove the real-model release gate.
- Use a scripted provider as the default development fixture. The native local Ollama adapter is operator-selected, points only to a literal loopback address, and never pulls models. Wire formats reviewed against the official Ollama Chat and Tool Calling documentation.
- Use a SQLite reference backend to exercise durability with no external services. Do not count that as meeting PostgreSQL/pgvector requirements.
- Keep arbitrary terminal execution disabled until isolation is tested. Do not let the agent author its own approvals or tool policy.
- Expose a loopback bearer-authenticated reference API and a local stdio MCP fixture. Neither implies deployment hardening or external connector approval.
- The owner approved publication in the public repository on a review branch. Keep private operational details out and leave main unchanged.
