"""Workflow model (ADR 0027): control flow separate from dataflow, raw types kept, honest inventory."""
from types import SimpleNamespace

from odiapi.contracts import Reason, validate_document, envelope
from odiapi.workflow import build_workflow


def step(sid, pkg, pos, raw="F", mapping=None, proc=None, var=None, ok=None, ko=None, **kw):
    return {"id": sid, "package_id": pkg, "name": f"S{sid}", "position": pos, "raw_type": raw,
            "mapping_id": mapping, "procedure_id": proc, "variable_id": var, "interface_id": kw.get("interface"),
            "model_id": kw.get("model"), "ok_next_step": ok, "ko_next_step": ko, "ok_exit": None, "ko_exit": None,
            "retry_count": kw.get("retry"), "retry_interval": None, "variable_operation": None, "context_code": None}


def world(steps, **extra):
    detail = {"wf_steps": steps, "wf_packages": [{"id": 1, "name": "PK", "folder_id": None}],
              "wf_variables": [{"id": 30}], "wf_procedures": [{"id": 20, "raw_type": "P"}],
              "wf_scenarios": [{"id": 1, "name": "SC", "version": "001"}],
              "wf_load_plan_steps": [{"id": 1, "load_plan_id": 5, "scenario_name": "SC", "scenario_version": "001"},
                                     {"id": 2, "load_plan_id": 5, "scenario_name": "GONE", "scenario_version": "001"}]}
    detail.update(extra)
    return SimpleNamespace(components=({"mapping_id": 7},), detail=detail)


def test_steps_are_ordered_by_position_not_by_id_and_keep_the_raw_type():
    wf = build_workflow(world([step(3, 1, 20, "V", var=30), step(1, 1, 30, "X", mapping=7), step(2, 1, 10, "F",
                                                                                                 proc=20)]))
    assert wf.package_steps[1] == ["odi:step:2", "odi:step:3", "odi:step:1"]
    assert wf.steps["odi:step:3"].raw_type == "V" and wf.steps["odi:step:1"].raw_type == "X"
    assert wf.steps["odi:step:1"].invokes == "odi:mapping:7" and wf.steps["odi:step:2"].invokes == "odi:procedure:20"
    validate_document(envelope(wf.steps["odi:step:1"]))


def test_success_and_failure_successors_resolve_and_a_retry_loop_is_representable():
    wf = build_workflow(world([step(1, 1, 1, mapping=7, ok=2, ko=1), step(2, 1, 2, proc=20)]))
    first = wf.steps["odi:step:1"]
    assert first.on_success == "odi:step:2" and first.on_failure == "odi:step:1"      # a loop is control flow


def test_dangling_successor_and_missing_invocation_target_are_reasons():
    wf = build_workflow(world([step(1, 1, 1, mapping=999, ok=77)]))
    s = wf.steps["odi:step:1"]
    assert s.on_success is None and s.invokes is None
    assert Reason.UNBOUND_REFERENCE in s.quality.reasons


def test_legacy_interface_and_model_operations_are_kept_but_not_interpreted():
    wf = build_workflow(world([step(1, 1, 1, interface=5), step(2, 1, 2, model=9)]))
    assert wf.steps["odi:step:1"].unsupported == ("interface_id",) and wf.steps["odi:step:2"].unsupported == ("model_id",)


def test_step_that_stores_nothing_to_invoke_is_flagged_not_guessed():
    wf = build_workflow(world([step(1, 1, 1, "Z")]))
    assert Reason.PROPERTY_ENCODING_UNKNOWN in wf.steps["odi:step:1"].quality.reasons


def test_retry_settings_are_kept_as_stored_parameters():
    wf = build_workflow(world([step(1, 1, 1, mapping=7, retry="3")]))
    assert dict(wf.steps["odi:step:1"].parameters) == {"retry_count": "3"}


def test_inventory_counts_represented_interpreted_and_opaque_separately():
    wf = build_workflow(world([step(1, 1, 1, mapping=7), step(2, 1, 2, "Z")],
                              wf_functions=[{"id": 1}], wf_projects=[{"id": 1}]))
    inv = wf.inventory
    assert inv["step"] == {"represented": 2, "interpreted": 1, "opaque": 1, "unavailable": 0}
    assert inv["function"]["represented"] == 1 and inv["function"]["opaque"] == 1      # bodies are not read
    assert inv["load_plan_step"] == {"represented": 2, "interpreted": 1, "opaque": 1, "unavailable": 0}
    assert inv["mapping"]["represented"] == 1 and inv["_reasons"]["property_encoding_unknown"] == 1
