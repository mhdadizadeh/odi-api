"""The UI bundle is built at development time from pinned packages; production receives only the built files."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "ui-build"


def test_build_dependencies_are_exact_pins_with_a_lockfile_and_integrity():
    pkg = json.loads((BUILD / "package.json").read_text())
    for section in ("dependencies", "devDependencies"):
        for name, version in pkg.get(section, {}).items():
            assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{name} is not an exact version: {version}"
    lock = json.loads((BUILD / "package-lock.json").read_text())["packages"]
    assert lock, "package-lock.json is missing"
    for path, meta in lock.items():
        if path:
            assert meta.get("integrity", "").startswith("sha512-"), f"{path} has no integrity hash"


def test_manifest_names_the_built_files_and_their_licences():
    vendor = ROOT / "src" / "odiapi" / "ui" / "static" / "vendor"
    manifest = json.loads((vendor / "VENDOR.json").read_text())
    assert set(manifest) == {"graph.js", "graph.css", "elk-worker.min.js", "workspace.js", "workspace.css", 'product-tour.js', 'product-tour.css'}
    assert (vendor / "workspace.LICENSE").is_file()
    assert manifest["elk-worker.min.js"]["license"] == "EPL-2.0"
    assert "EPL" in (vendor / "elk-worker.LICENSE").read_text() or "Eclipse" in (vendor / "elk-worker.LICENSE").read_text()
    assert not (vendor / "cytoscape.min.js").exists()


def test_the_page_loads_only_vendored_same_origin_assets():
    html = (ROOT / "src" / "odiapi" / "ui" / "static" / "index.html").read_text()
    assert "vendor/graph.js" in html and "vendor/graph.css" in html and "cytoscape" not in html.lower()
