"""Fitness function for ADR 0001: a package may import only from layers at or below its own."""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "odiapi"

RANK = {"config": 0, "journal": 0, "auth": 0, "contracts": 0, "db": 1, "catalog": 2, "extract": 3, "exact": 4, "derive": 4, "snapshot": 4, "expressions": 4, "semantics": 4, "workflow": 4, "profiles": 4, "lineage": 4, "feedback": 4, "api": 5, "cli": 5, "mcp_server": 5}


def package_of(module: str) -> str | None:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 and parts[0] == "odiapi" else None


def imports_of(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append(node.module)
            found += [f"{node.module}.{a.name}" for a in node.names]
    return found


def test_no_upward_dependencies():
    violations = []
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC.parent)
        own = rel.parts[1].removesuffix(".py") if len(rel.parts) > 1 else None
        if own not in RANK:
            continue
        for module in imports_of(path):
            target = package_of(module)
            if target in RANK and RANK[target] > RANK[own]:
                violations.append(f"{rel}: {own} -> {target} ({module})")
    assert not violations, "\n".join(sorted(set(violations)))


def test_every_package_has_a_rank():
    packages = {p.name for p in SRC.iterdir() if p.is_dir() and (p / "__init__.py").exists()}
    packages |= {p.stem for p in SRC.glob("*.py") if p.stem != "__init__"}
    assert packages <= set(RANK), f"unranked: {sorted(packages - set(RANK))} (add to docs/adr/0001 and RANK)"
