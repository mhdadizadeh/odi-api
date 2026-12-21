# Architecture

```mermaid
flowchart TD
    UI[Web UI] --> REST[Authenticated REST API]
    Client[Applications] --> REST
    Agent[MCP client] --> MCP[Local stdio adapter]
    MCP --> REST
    REST --> Snapshot[Snapshot and derived metadata]
    Snapshot --> Reader[Read-only repository reader]
    Reader --> Repo[ODI repository on MySQL]
    REST --> AppDB[Local SQLite account store]
```

The reader checks the live schema for extractor availability. Each published snapshot binds the metadata model, lineage and evidence to the same acquisition. REST callers pass the snapshot ID to keep related requests on the same snapshot. The MCP transport delegates to the same HTTP endpoints and uses the application's authentication.
