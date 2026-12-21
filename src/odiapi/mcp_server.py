"""Read-only MCP tools backed by the existing, authenticated HTTP API."""
from __future__ import annotations

import logging
import os

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError


def create_server(base_url: str, token: str) -> FastMCP:
    server = FastMCP("ODI API")

    def read(path: str, **params: str | int) -> dict:
        try:
            with httpx.Client(base_url=base_url, timeout=30, trust_env=False,
                              headers={"Authorization": f"Bearer {token}"}) as client:
                response = client.get(path, params=params)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 409:
                raise ToolError("Snapshot is unavailable. Call get_snapshot and retry.") from None
            raise ToolError(f"ODI API returned HTTP {status}.") from None
        except (httpx.RequestError, ValueError):
            raise ToolError("Could not read the ODI API response.") from None

    @server.tool()
    def get_snapshot() -> dict:
        """Get the current published snapshot and its coverage."""
        return read("/api/model/snapshot")

    @server.tool()
    def search_mappings(snapshot: str, query: str = "", cursor: str = "", limit: int = 20) -> dict:
        """Search mappings by name using the snapshot returned by get_snapshot."""
        return read("/api/model/mappings", snapshot=snapshot, q=query, cursor=cursor, limit=limit)

    @server.tool()
    def get_mapping(snapshot: str, mapping: int) -> dict:
        """Get the component graph and evidence references for a mapping."""
        return read("/api/model/mapping-source", snapshot=snapshot, mapping=mapping)

    @server.tool()
    def list_columns(snapshot: str, table: str, cursor: str = "", limit: int = 20) -> dict:
        """List columns and their keys for a fully qualified ODI datastore."""
        return read("/api/model/lineage/columns", snapshot=snapshot, table=table, cursor=cursor, limit=limit)

    @server.tool()
    def trace_column(snapshot: str, key: str, direction: str = "upstream", depth: int = 3) -> dict:
        """Trace dependencies for a column key returned by list_columns."""
        return read("/api/model/lineage/column-graph", snapshot=snapshot, key=key, direction=direction, depth=depth)

    @server.tool()
    def get_evidence(snapshot: str, object_id: str) -> dict:
        """Retrieve available evidence for an operation or expression identifier."""
        return read("/api/model/evidence", snapshot=snapshot, id=object_id)

    return server


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    token = os.environ.get("ODIAPI_TOKEN")
    if not token:
        raise SystemExit("Set ODIAPI_TOKEN to a token from /api/login.")
    create_server(os.environ.get("ODIAPI_URL", "http://127.0.0.1:8080"), token).run(transport="stdio")


if __name__ == "__main__":
    main()
