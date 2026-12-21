"""Fitness function for ADR 0010: nothing in odiapi may need the internet at runtime."""
import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "odiapi"

# Modules that open arbitrary network connections or talk to external services.
FORBIDDEN_MODULES = {
    "requests", "httpx", "aiohttp", "urllib.request", "http.client", "ftplib", "smtplib",
    "telnetlib", "webbrowser", "socket", "xmlrpc.client", "poplib", "imaplib",
}
ASSET_SUFFIXES = {".html", ".htm", ".css", ".js", ".mjs", ".svg", ".json"}
ALLOWED_URL_PREFIXES = ("http://www.w3.org/",)  # XML namespaces, not network access
URL = re.compile(r"""(?:https?:)?//[A-Za-z0-9.-]+\.[A-Za-z]{2,}[^\s"')<>]*""")


def imported_modules(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_no_network_capable_imports_in_source():
    offenders = []
    for path in SRC.rglob("*.py"):
        for module in imported_modules(path):
            if path == SRC / "mcp_server.py" and module == "httpx":
                continue  # the separately invoked MCP client calls the configured API
            if any(module == m or module.startswith(m + ".") for m in FORBIDDEN_MODULES):
                offenders.append(f"{path.relative_to(SRC.parent)}: {module}")
    assert not offenders, "network-capable imports (ADR 0010):\n" + "\n".join(sorted(offenders))


def test_vendored_assets_have_no_external_urls():
    offenders = []
    for path in SRC.rglob("*"):
        if path.is_file() and path.suffix in ASSET_SUFFIXES and "vendor" not in path.parts:
            for match in URL.findall(path.read_text(errors="ignore")):
                if not match.startswith(ALLOWED_URL_PREFIXES):
                    offenders.append(f"{path.relative_to(SRC.parent)}: {match}")
    assert not offenders, "external URLs in assets (ADR 0010):\n" + "\n".join(sorted(offenders))


def test_vendored_files_match_their_manifest():
    import hashlib
    import json

    vendor = SRC / "ui" / "static" / "vendor"
    if not vendor.is_dir():
        return
    manifest = json.loads((vendor / "VENDOR.json").read_text())
    listed = set(manifest)
    present = {p.name for p in vendor.iterdir() if p.suffix in {".js", ".css", ".woff", ".woff2", ".map"}}
    assert present == listed, f"vendored files not in VENDOR.json: {sorted(present ^ listed)}"
    for name, meta in manifest.items():
        digest = hashlib.sha256((vendor / name).read_bytes()).hexdigest()
        assert digest == meta["sha256"], f"{name} changed since it was vendored"
        assert (vendor / (name.split(".")[0] + ".LICENSE")).exists(), f"licence file missing for {name}"
