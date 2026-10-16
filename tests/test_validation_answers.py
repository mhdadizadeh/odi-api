"""Validation answers (ADR 0041): only counts and fixed words can travel back, and refusals never echo content."""
import json
import subprocess
import sys
from pathlib import Path

from odiapi.feedback import answers

ROOT = Path(__file__).resolve().parents[1]


def test_numbers_and_fixed_words_are_accepted():
    out = answers.parse("p01_flagged = 12\np02_sorter = matched\nb_binding_pass=4 # five were compared\n"
                        "a_collapsed_view_usable = pass\n# comment\n\np04_peak_memory_mb =\n")
    assert out["answers"] == {"p01_flagged": 12, "p02_sorter": "matched", "b_binding_pass": 4,
                              "a_collapsed_view_usable": "pass"}
    assert out["rejected_lines"] == [] and "p04_peak_memory_mb" in out["unanswered"]


def test_free_text_unknown_keys_wrong_kinds_and_duplicates_are_refused_by_line_number_only():
    text = ("p01_flagged = twelve\n"                      # 1 word where a number is needed
            "p02_sorter = SORTER_PROP_NAME\n"             # 2 a name instead of a fixed word
            "my_secret_key = 5\n"                          # 3 unknown key
            "p01_readable_in_studio = 3\n"                # 4 fine
            "p01_readable_in_studio = 4\n"                # 5 duplicate
            "p01_flagged = 99999999999\n"                  # 6 out of range
            "just some words\n")                           # 7 not a key = value line
    out = answers.parse(text)
    assert out["answers"] == {"p01_readable_in_studio": 3} and out["rejected_lines"] == [1, 2, 3, 5, 6, 7]
    blob = json.dumps(out)
    for leaked in ("SORTER_PROP_NAME", "my_secret_key", "twelve", "just some words"):
        assert leaked not in blob


def test_an_oversized_file_is_refused_whole():
    out = answers.convert("p01_flagged = 1\n" + "#" * 30_000)
    assert out["answers"] == {} and out["rejected_lines"] == [0]


def test_the_shipped_template_is_the_single_source_and_parses_empty():
    shipped = (ROOT / "tools/release/validation-answers.template.txt").read_text(encoding="utf-8")
    assert shipped == answers.template()
    parsed = answers.parse(shipped)
    assert parsed["answers"] == {} and parsed["rejected_lines"] == [] and set(parsed["unanswered"]) == set(answers.ITEMS)


def test_a_failure_reason_is_a_fixed_word_never_a_sentence():
    out = answers.parse("b_binding_fail = 2\nb_binding_fail_reason = order_differs\n"
                        "p03_long_body_complete_reason = the body stops after line 40\n"
                        "p03_long_body_complete = fail\np03_long_body_complete_reason = unreadable\n"
                        "b_binding_pass_reason = other\n")
    assert out["answers"] == {"b_binding_fail": 2, "b_binding_fail_reason": "order_differs",
                              "p03_long_body_complete": "fail", "p03_long_body_complete_reason": "unreadable"}
    assert out["rejected_lines"] == [3, 6]            # a sentence; a reason for a pass count (no such key)
    assert "the body stops" not in str(out)


def test_every_check_of_the_checklist_has_a_key():
    ids = {ident for _, ident, _ in answers.ITEMS.values()}
    assert ids == {"P-01", "P-02", "P-03", "P-04", "P-05", "P-06"}


def test_command_writes_json_without_a_repository_connection(tmp_path):
    source, target = tmp_path / "in.txt", tmp_path / "out.json"
    source.write_text("p01_flagged = 2\nnot a line\n", encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "odiapi.cli", "validation-answers", "--in", str(source),
                             "--out", str(target)], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0 and "1 answered" in result.stdout and "1 line(s) refused" in result.stdout
    assert json.loads(target.read_text())["answers"] == {"p01_flagged": 2}
