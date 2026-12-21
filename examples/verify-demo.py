"""Verify the synthetic demo against a running API and database."""
import asyncio
import json
import os
import sys

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

url = os.environ.get("ODIAPI_URL", "http://127.0.0.1:8080")


def rest():
    with httpx.Client(base_url=url, timeout=30, trust_env=False) as client:
        assert client.get("/workspace/").status_code == 200
        assert client.get("/vendor/workspace.js").status_code == 200
        assert client.get("/api/model/snapshot").status_code == 401
        login = client.post("/api/login", json={"username": "demo", "password": os.environ["ODIAPI_DEMO_PASSWORD"]})
        login.raise_for_status()
        snapshot = client.get("/api/model/snapshot").json()["info"]
        sid = snapshot["snapshot_id"]
        assert snapshot["consistency"] == "consistent"
        columns = client.get("/api/model/lineage/columns", params={"snapshot": sid, "table": "REPORTING.NET_SALES"})
        columns.raise_for_status()
        key = columns.json()["items"][0]["key"]
        graph = client.get("/api/model/lineage/column-graph", params={"snapshot": sid, "key": key, "direction": "upstream"})
        graph.raise_for_status()
        edges = graph.json()["flows"]
        assert len(edges) == 2, graph.json()
        assert {"GROSS_AMOUNT", "DISCOUNT"} == {e["source"].rsplit(".", 1)[-1] for e in edges}, edges
        assert all(e["rules"] for e in edges)
        partial = next(row for row in columns.json()["items"] if row["name"] == "NET_ESTIMATE")
        assert partial["completeness"] == "partial", partial
        partial_graph = client.get("/api/model/lineage/column-graph", params={
            "snapshot": sid, "key": partial["key"], "direction": "upstream",
        })
        partial_graph.raise_for_status()
        assert {edge["source"] for edge in partial_graph.json()["flows"]} == {"RAW.ORDERS.GROSS_AMOUNT"}
        assert client.get("/api/model/mappings", params={"snapshot": "invalid-snapshot"}).status_code == 409
        print("REST: sign-in, snapshot consistency, complete and partial lineage with rule provenance, stale snapshot, UI assets")
        return login.json()["token"], sid, key, partial["key"]


async def mcp(token, sid, key, partial_key):
    params = StdioServerParameters(command=sys.executable, args=["-m", "odiapi.mcp_server"],
                                  env={**os.environ, "ODIAPI_TOKEN": token, "ODIAPI_URL": url})
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        async def call(name, **arguments):
            reply = await session.call_tool(name, arguments)
            assert not reply.isError, reply
            return reply.structuredContent or json.loads(reply.content[0].text)

        assert (await call("get_snapshot"))["info"]["snapshot_id"] == sid
        search = await call("search_mappings", snapshot=sid, query="LOAD_NET_SALES")
        assert [mapping["id"] for mapping in search["items"]] == [1]
        mapping = await call("get_mapping", snapshot=sid, mapping=1)
        evidence = await call("get_evidence", snapshot=sid, object_id=mapping["origin_links"][0]["operation_id"])
        assert evidence["evidence"]["inputs"]
        columns = await call("list_columns", snapshot=sid, table="REPORTING.NET_SALES")
        assert {item["key"] for item in columns["items"]} == {key, partial_key}
        full = await call("trace_column", snapshot=sid, key=key)
        assert {edge["source"] for edge in full["flows"]} == {"RAW.ORDERS.GROSS_AMOUNT", "RAW.ORDERS.DISCOUNT"}
        partial = await call("trace_column", snapshot=sid, key=partial_key)
        assert partial["completeness"][partial_key] == "partial"
        assert {edge["source"] for edge in partial["flows"]} == {"RAW.ORDERS.GROSS_AMOUNT"}
        result = await session.call_tool("trace_column", {"snapshot": "invalid-snapshot", "key": key})
        assert result.isError
        print("MCP: stdio handshake, snapshot, search, mapping, row evidence, complete and partial traces, stale snapshot")


if __name__ == "__main__":
    asyncio.run(mcp(*rest()))
