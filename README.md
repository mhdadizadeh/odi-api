# ODI API

ODI API exposes Oracle Data Integrator metadata over a read-only connection to the ODI repository database. Browse mappings and workflows in the web UI, automate inspection with REST, or let an agent follow column dependencies through MCP. Results can include the repository evidence behind a relationship and the reason a dependency could not be resolved.

## Try the synthetic demo

The demo needs Python 3.11 or later and Docker Compose. It starts a synthetic MySQL repository on loopback. Run these commands from the source checkout.

```sh
docker compose up -d --wait
python3 -m venv .venv
. .venv/bin/activate
pip install '.[mcp]'
export MYSQL_DATABASE=odi_demo MYSQL_PORT=13357
export ODI_RO_USER=demo_reader ODI_RO_PASSWORD=demo-reader-only
odiapi user add demo
odiapi serve
```

Open <http://127.0.0.1:8080>, sign in as `demo`, and open the workspace. The `LOAD_NET_SALES` mapping gets `REPORTING.NET_SALES.NET_AMOUNT` from `RAW.ORDERS.GROSS_AMOUNT` and `RAW.ORDERS.DISCOUNT`. Stop the API with Ctrl-C and the demo database with `docker compose down`.

## REST and MCP

Authenticate with `POST /api/login`. Pass the returned token as an `Authorization: Bearer` header and fetch `GET /api/model/snapshot`. Use its `snapshot_id` in subsequent model calls. The API exposes its contract at `/api/openapi.json`.

To connect an MCP client, run the installed Python interpreter with `-m odiapi.mcp_server` as a stdio server. Pass the session token through `ODIAPI_TOKEN` and set `ODIAPI_URL` to the running API URL. The client can discover mappings, read a mapping, list columns, trace dependencies and request evidence. Keep tokens in the client's secret store. Use HTTPS when the API crosses a network boundary.

With the demo running, set `ODIAPI_DEMO_PASSWORD` to the local demo account password and run `python examples/verify-demo.py` to verify the published snapshot, reference edges and MCP calls.

## Compatibility

The release candidate uses the MySQL repository adapter. Its reproducible fixture runs on MySQL 5.7.44 and covers the declared extractor schema. Oracle Database as a repository backend needs a separate adapter and integration tests. For a deployment with an existing ODI repository, provision a database account with SELECT on the required metadata, set `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `ODI_RO_USER` and `ODI_RO_PASSWORD`, then use `odiapi list` to inspect extractor availability.

Results describe design-time metadata. Unsupported transformations, missing references and ambiguous targets can produce partial results. The public demo illustrates supported cases and does not estimate production-wide coverage.

The application stores login state in its own SQLite database. The database connection to ODI is read-only. Restrict API access to people allowed to read the repository metadata, including transformation expressions.

## Development

Install the dev and MCP extras with `pip install -e '.[dev,mcp]'`. Run `pytest -m 'not db'` for the offline regression suite. The [architecture notes](docs/architecture/overview.md) explain the data flow. The [third-party notices](THIRD_PARTY_NOTICES.md) describe the packaged UI assets.

The demo also includes `NET_ESTIMATE`, which is partial because one reference does not resolve. The expected results and assertions for both columns are in [the demo check](examples/verify-demo.py). See the [license](LICENSE) and [security guidance](SECURITY.md).
