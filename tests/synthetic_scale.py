"""Invented repositories at scale for benchmarks and determinism tests (W11). Not a copy of any real topology:
independent mappings of source -> expression -> filter -> target with a few wide fan-ins and long chains."""
from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any


def make_snapshot(mappings: int = 50, width: int = 24, seed: int = 7, shuffle: bool = False,
                  hierarchy: bool = False) -> SimpleNamespace:
    rnd = random.Random(seed)
    comps, attrs, exprs, refs, props, conns, nodes, texts, cps, ends = [], [], [], [], [], [], [], [], [], []
    ids = {"c": 0, "a": 0, "e": 0, "r": 0, "p": 0, "cp": 0, "n": 0}

    def nid(k: str) -> int:
        ids[k] += 1
        return ids[k]

    for m in range(1, mappings + 1):
        src, exp, flt, tgt = (nid("c") for _ in range(4))
        for cid, ctype, store in ((src, "DATASTORE", "1"), (exp, "EXPRESSION", "0"), (flt, "FILTER", "0"),
                                  (tgt, "DATASTORE", "1")):
            comps.append({"comp_id": cid, "mapping_id": m, "mapping_name": f"M{m}", "comp_name": f"C{cid}",
                          "comp_type": ctype, "is_storage": store, "table_id": None, "ref_kind": None})
        for a, b in ((src, flt), (flt, exp), (exp, tgt)):
            conns.append({"conn_id": len(conns) + 1, "mapping_id": m, "from_comp": a, "to_comp": b})
        nodes.append({"id": nid("n"), "component_id": tgt, "integration_km": 1})
        src_attrs = []
        for i in range(width):
            aid = nid("a")
            src_attrs.append(aid)
            attrs.append({"id": aid, "cp_id": aid, "comp_id": src, "direction": "O", "mapping_id": m,
                          "ref_id": None, "ref_guid": None, "ref_name": f"S{i}"})
        exp_attrs = []
        for i in range(width):
            aid = nid("a")
            exp_attrs.append(aid)
            attrs.append({"id": aid, "cp_id": aid, "comp_id": exp, "direction": "O", "mapping_id": m,
                          "ref_id": None, "ref_guid": None, "ref_name": None})
            eid = nid("e")
            fan = rnd.choice((1, 2, 2, 3, 6))               # a few wide fan-ins
            chosen = rnd.sample(src_attrs, min(fan, len(src_attrs)))
            exprs.append({"id": eid, "attr_id": aid, "prop_id": None, "is_identity": int(fan == 1), "is_empty": 0})
            parsed = " + ".join(f"@{{R{k}}}" for k in range(len(chosen)))
            texts.append({"id": eid, "attr_id": aid, "prop_id": None, "cp_id": None, "raw_state": "present",
                          "text_length": len(parsed), "text": "t", "parsed_text": parsed})
            for k, s in enumerate(chosen):
                refs.append({"id": nid("r"), "expr_id": eid, "ref_key": f"R{k}", "attr_id": s, "comp_ref": None,
                             "object_ref": None})
        for i in range(width):
            aid = nid("a")
            attrs.append({"id": aid, "cp_id": aid, "comp_id": tgt, "direction": "O", "mapping_id": m,
                          "ref_id": None, "ref_guid": None, "ref_name": f"T{i}"})
            eid = nid("e")
            exprs.append({"id": eid, "attr_id": aid, "prop_id": None, "is_identity": 1, "is_empty": 0})
            texts.append({"id": eid, "attr_id": aid, "prop_id": None, "cp_id": None, "raw_state": "present",
                          "text_length": 5, "text": "t", "parsed_text": "@{R0}"})
            refs.append({"id": nid("r"), "expr_id": eid, "ref_key": "R0", "attr_id": exp_attrs[i], "comp_ref": None,
                         "object_ref": None})
        pid, eid = nid("p"), nid("e")
        props.append({"id": pid, "comp_id": flt, "name": "FILTER_CONDITION"})
        exprs.append({"id": eid, "attr_id": None, "prop_id": pid, "is_identity": 0, "is_empty": 0})
        texts.append({"id": eid, "attr_id": None, "prop_id": pid, "cp_id": None, "raw_state": "present",
                      "text_length": 10, "text": "t", "parsed_text": "@{R0} > 1"})
        refs.append({"id": nid("r"), "expr_id": eid, "ref_key": "R0", "attr_id": src_attrs[0], "comp_ref": None,
                     "object_ref": None})
    if shuffle:
        for rows in (comps, attrs, exprs, refs, props, conns, nodes, texts):
            rnd.shuffle(rows)
    detail = {"expression_text": tuple(texts), "connection_points": (), "connection_ends": (),
              "property_values": (), "attribute_types": ()}
    if hierarchy:      # one project, 100 folders (half of them nested), mappings spread over the folders
        detail["wf_projects"] = ({"id": 1, "name": "PROJECT", "code": "P", "guid": "p"},)
        detail["wf_folders"] = tuple({"id": 100 + i, "name": f"Folder {i}", "project_id": 1,
                                      "parent_id": (100 + i - 50) if i >= 50 else None} for i in range(100))
        detail["wf_mappings"] = tuple({"id": m, "name": f"M{m}", "folder_id": 100 + (m % 100), "project_id": 1,
                                       "reusable": "N"} for m in range(1, mappings + 1))
    return SimpleNamespace(
        snapshot_id=f"synthetic-{mappings}-{width}-{seed}", components=tuple(comps), attributes=tuple(attrs),
        expressions=tuple(exprs), references=tuple(refs), properties=tuple(props), connections=tuple(conns),
        physical_nodes=tuple(nodes), columns=None,
        detail=detail)
