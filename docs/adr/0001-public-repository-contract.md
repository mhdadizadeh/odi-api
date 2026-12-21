# Use a synthetic offline catalog and discover the live schema

The offline catalog represents the extractor and test contracts. A running service reads the schema from the configured repository so that a fixture cannot silently make an unavailable extractor appear usable. The synthetic Compose database exercises the normal reader with the same SQL used by the service.

The stdio MCP adapter calls the existing authenticated read endpoints. The adapter does not accept arbitrary SQL or duplicate the semantics engine. Clients discover the snapshot and pass its ID to subsequent calls.
