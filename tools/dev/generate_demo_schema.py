"""Generate the synthetic schemas from extractor contracts and test relations."""
import ast
import json
from collections import defaultdict
from pathlib import Path

from odiapi.catalog.introspect import fingerprint
from odiapi.extract import REGISTRY
from odiapi.catalog.sensitive import CREDENTIAL_COLUMNS, NOT_CREDENTIAL
from odiapi.feedback.bundle import SENSITIVE_NAME_COLUMNS
from odiapi.feedback.probes import REGISTRY as PROBES

def catalog():
    requirements = defaultdict(set)
    for extractor in REGISTRY.values():
        for table, columns in extractor.requires.items():
            requirements[table].update(columns)
    for probe in PROBES.values():
        for table, columns in probe.requires.items():
            requirements[table].update(columns)
    for table, column in CREDENTIAL_COLUMNS | NOT_CREDENTIAL | set(SENSITIVE_NAME_COLUMNS):
        requirements[table].add(column)
    requirements["SNP_LOC_REPW"].add("REP_VERSION")
    fks = next(ast.literal_eval(node.value) for node in ast.parse(Path("tests/test_catalog.py").read_text()).body
               if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "REQUIRED_FKS" for t in node.targets))
    tables = {}
    for table, column, ref in fks:
        requirements[table].add(column)
        requirements[ref].add(ref.replace("SNP_", "I_"))
    requirements["SNP_TABLE"].update(("I_MOD", "I_SUB_MODEL"))
    requirements["SNP_SUB_MODEL"].update(("I_MOD", "I_SMOD"))
    for table, columns in sorted(requirements.items()):
        tables[table] = {"columns": [{"name": c, "type": "bigint" if c.startswith(("I_", "PAR_I_")) or c in {"POS", "ORDERING", "CP_ORDER", "CP_POS", "ATTR_POS", "NNO", "STEP_ORDER", "OK_NEXT_STEP", "KO_NEXT_STEP", "PAR_I_LP_STEP"} else "longtext",
                                      "nullable": True, "default": None, "extra": None} for c in sorted(columns or {"DEMO_PLACEHOLDER"})],
                         "primary_key": [], "unique_keys": {}, "foreign_keys": [], "referenced_by": [], "approx_rows": 0}
    for table, column, ref in fks:
        tables[table]["foreign_keys"].append({"columns": [column], "ref_table": ref, "ref_columns": [ref.replace("SNP_", "I_")]})
    tables["SNP_TABLE"]["foreign_keys"].append({"columns": ["I_MOD", "I_SUB_MODEL"], "ref_table": "SNP_SUB_MODEL", "ref_columns": ["I_MOD", "I_SMOD"]})
    result = {"schema": "odi_demo", "tables": tables}
    result["fingerprint"] = fingerprint(result)
    return result

result = catalog()
Path("src/odiapi/catalog/odi_schema.json").write_text(json.dumps(result, indent=1) + "\n")
lines = ["-- Synthetic schema inferred from the extractor contracts. No ODI installation is required.", "USE odi_demo;"]
for table, spec in result["tables"].items():
    columns = ", ".join(f'`{c["name"]}` {c["type"]}' for c in spec["columns"])
    lines.append(f"CREATE TABLE `{table}` ({columns}) ENGINE=InnoDB;")
Path("examples/demo-schema.sql").write_text("\n".join(lines) + "\n")
