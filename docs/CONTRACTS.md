# Internal contracts

- ModelProvider.generate(messages, tools, settings) yields normalized text, optional tool call, then one done event. Output and context budgets conservatively count UTF-8 bytes, not provider tokens.
- Every registered tool has a trusted scope, exact argument schema, risk disposition and timeout. Tool observations are bounded and are treated as data.
- Task state, operation state, policy decision and approval consumption persist before executing irreversible effects. Current storage is SQLite, and the only enabled effect is an explicitly approved local file replacement.
- Local MCP uses official SDK and operator-selected stdio command. Its narrow input schema is not advertised as support for every JSON Schema keyword.
