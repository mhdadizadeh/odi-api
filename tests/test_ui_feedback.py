"""UI feedback (ADR 0042): the browser can send numbers and fixed words only; the export is closed-world audited."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api_model import client, snap  # noqa: F401

from odiapi.feedback import uifeedback

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ODIAPI_JOURNAL", str(tmp_path / "errors.jsonl"))
    return tmp_path


def selfcheck(**override):
    body = {"kind": "selfcheck", "browser": "chrome", "completed": True, "total_ms": 4200, "js_errors": 0,
            "failed_4xx": 1, "failed_5xx": 0, "failed_network": 0,
            "steps": [{"id": "api_overview", "state": "ok", "ms": 80, "count": 5},
                      {"id": "ui_atlas_render", "state": "timeout", "ms": 30000, "count": 0}]}
    body.update(override)
    return body


def test_a_selfcheck_a_problem_and_client_errors_are_recorded_and_exported(client, home):
    post = lambda body: client.post("/api/ui-feedback", json=body)  # noqa: E731
    assert post(selfcheck()).status_code == 202
    assert post({"kind": "problem", "page": "Atlas", "category": "order_differs"}).status_code == 202
    assert post({"kind": "client_errors", "js_errors": 2, "failed_4xx": 0, "failed_5xx": 1,
                 "failed_network": 3}).status_code == 202
    client.get("/api/model/snapshot")                                  # request statistics need some traffic
    client.app.state  # noqa: B018
    out = uifeedback.export_ui_feedback(home, "stage")
    data = json.loads(out.read_text())
    assert data["selfchecks"][0]["steps"][1] == {"id": "ui_atlas_render", "state": "timeout", "ms": 30000, "count": 0}
    assert data["problems"]["counts"] == {"Atlas": {"order_differs": 1}}
    assert data["client_errors"] == {"events": 2, "js_errors": 2, "failed_4xx": 1, "failed_5xx": 1, "failed_network": 3}
    routes = {r["route"]: r for r in data["requests"]}
    assert routes["/api/ui-feedback"]["s2xx"] >= 1 or "/api/model/snapshot" in routes
    assert uifeedback.audit(data) == []


def test_anything_but_numbers_and_fixed_words_is_refused(client, home):
    post = lambda body: client.post("/api/ui-feedback", json=body)  # noqa: E731
    assert post({"kind": "problem", "page": "Atlas", "category": "the SALES_FACT mapping is wrong"}).status_code == 422
    assert post({"kind": "problem", "page": "Payroll", "category": "other"}).status_code == 422
    assert post({"kind": "problem", "page": "Atlas", "category": "other", "note": "free text"}).status_code == 422
    assert post(selfcheck(browser="Mozilla/5.0 secret")).status_code == 422
    assert post(selfcheck(total_ms="4200")).status_code == 422                          # strict integers
    assert post(selfcheck(steps=[{"id": "api_overview", "state": "ok", "ms": 1, "count": 1, "name": "X"}])
                ).status_code == 422
    twice = [{"id": "api_overview", "state": "ok", "ms": 1, "count": 1}] * 2
    assert post(selfcheck(steps=twice)).status_code == 422
    assert uifeedback.read_events() == []                                                 # nothing was stored


def test_reporting_needs_a_session_and_is_rate_limited(client, home):
    assert TestClient(client.app).post("/api/ui-feedback", json=selfcheck()).status_code == 401
    assert TestClient(client.app).get("/api/ui-feedback/vocabulary").status_code == 401
    statuses = [client.post("/api/ui-feedback", json={"kind": "problem", "page": "Check", "category": "other"}).status_code
                for _ in range(62)]
    assert statuses.count(202) == uifeedback.RATE_LIMIT[0] and statuses[-1] == 429


def test_the_vocabulary_endpoint_is_the_single_source_for_the_ui(client, home):
    body = client.get("/api/ui-feedback/vocabulary").json()
    assert body["steps"] == list(uifeedback.STEPS) and body["categories"] == list(uifeedback.CATEGORIES)
    assert "Atlas" in body["pages"] and set(body["states"]) == {"ok", "absent", "failed", "timeout"}


def test_request_statistics_keep_templates_and_buckets_never_paths_or_values(home):
    stats = uifeedback.RequestStats()
    stats.observe("/api/model/atlas", 200, 4)
    stats.observe("/api/model/atlas", 200, 300)
    stats.observe("/api/model/atlas", 409, 9000)
    stats.observe("/api/model/atlas?parent=SALES_FACT", 200, 5)           # not a template: becomes 'unmatched'
    stats.flush()
    rows = {r["route"]: r for r in uifeedback.build_export("prod")["requests"]}
    atlas = rows["/api/model/atlas"]
    assert (atlas["count"], atlas["s2xx"], atlas["s4xx"]) == (3, 2, 1)
    assert atlas["histogram"]["le_10"] == 1 and atlas["histogram"]["le_500"] == 1 and atlas["histogram"]["over_5000"] == 1
    assert atlas["p50_ms_at_most"] == 500 and atlas["p95_ms_at_most"] == 10000
    assert rows["unmatched"]["count"] == 1 and "SALES_FACT" not in json.dumps(rows)
    again = uifeedback.RequestStats()                                       # a restart keeps adding to the same file
    again.observe("/api/model/atlas", 200, 20)
    again.flush()
    assert {r["route"]: r for r in uifeedback.build_export("prod")["requests"]}["/api/model/atlas"]["count"] == 4


def test_the_audit_rejects_content_wherever_it_hides(home):
    good = uifeedback.build_export("stage")
    assert uifeedback.audit(good) == []
    for tamper in (lambda d: d.update(instance="payroll"), lambda d: d.update(odiapi_version="SalesFact"),
                   lambda d: d.update(note="x"), lambda d: d.update(requests=[{"route": "SALES FACT"}]),
                   lambda d: d.update(problems={"counts": {"Atlas": {"the SALES mapping": 1}}, "recent": []}),
                   lambda d: d.update(selfchecks=[{"time": "yesterday"}])):
        broken = json.loads(json.dumps(good))
        tamper(broken)
        assert uifeedback.audit(broken), tamper
    with pytest.raises(uifeedback.ExportRejected):
        uifeedback.build_export("dev-box")


def test_the_event_file_stays_bounded(home, monkeypatch):
    monkeypatch.setattr(uifeedback, "MAX_EVENT_FILE", 5_000)
    monkeypatch.setattr(uifeedback, "KEEP_LINES", 40)
    for _ in range(200):
        uifeedback.append_event({"kind": "problem", "page": "Atlas", "category": "other"})
    assert len(uifeedback.read_events()) < 200 and (home / "ui-feedback.jsonl").stat().st_size < 12_000


def test_the_command_writes_the_export_without_a_repository_connection(home):
    uifeedback.append_event({"kind": "problem", "page": "Quality", "category": "too_slow"})
    result = subprocess.run([sys.executable, "-m", "odiapi.cli", "ui-feedback", "--out", str(home / "out"),
                             "--instance", "prod"], capture_output=True, text=True, cwd=ROOT,
                            env={**__import__("os").environ, "ODIAPI_JOURNAL": str(home / "errors.jsonl")})
    assert result.returncode == 0, result.stderr
    data = json.loads((home / "out" / "odiapi-ui-feedback-prod.json").read_text())
    assert data["problems"]["counts"] == {"Quality": {"too_slow": 1}} and data["instance"] == "prod"
