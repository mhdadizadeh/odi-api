"""Export the local error journal in a form that may leave production (ADR 0015, 0016).

Where the error happened, its class, its code and the call path in the code are information about the program and
are kept. The message can quote repository content, so it is cut into words: numbers and words of the shipped
vocabularies are kept, every other word becomes a token. The full text stays in the journal on the host.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

from odiapi import journal
from odiapi.catalog import load_saved_catalog
from odiapi.feedback.bundle import (
    BUNDLE_FORMAT, KEY_FILE, LOCAL_DIR, BundleRejected, _load_key, _system_texts, _version, audit_text, dump,
)
from odiapi.feedback.probes import REGISTRY
from odiapi.feedback.values import Count, SystemText, Tokenizer, to_plain
from odiapi.feedback.vocabulary import Vocabularies

FIELDS = frozenset({
    "bundle_format", "generated_at", "odiapi_version", "instance", "journal_records", "errors", "time", "where",
    "error_class", "error_code", "message", "frames", "file", "line", "function",
})
MAX_WORDS = 80
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


def sanitise_message(text: str, vocabularies: Vocabularies, tokenizer: Tokenizer) -> list[Any]:
    """The message as a list of vocabulary words, short numbers and tokens, in their order."""
    items: list[Any] = []
    for word in _WORD.findall(text)[:MAX_WORDS]:
        if word.isdigit():
            items.append(Count(int(word)) if len(word) <= 6 else tokenizer.token("error_text", word))
        else:
            items.append(vocabularies.find(word) or vocabularies.word("error_words", word.lower())
                         or tokenizer.token("error_text", word))
    return items


def export_errors(out_dir: Path, instance: str, now: dt.datetime | None = None) -> Path:
    """Write `odiapi-errors-<instance>.json` under `out_dir` from the journal of this installation."""
    out_dir = Path(out_dir)
    local_dir = out_dir / LOCAL_DIR
    local_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(local_dir, 0o700)
    now = now or dt.datetime.now(dt.timezone.utc)
    vocabularies = Vocabularies(load_saved_catalog(), REGISTRY)
    tokenizer = Tokenizer(_load_key(local_dir / KEY_FILE))
    entries = journal.read()
    tree = {
        "bundle_format": Count(BUNDLE_FORMAT),
        "generated_at": SystemText(now.strftime("%Y-%m-%dT%H:%M:%SZ")),
        "odiapi_version": SystemText.clean(_version()),
        "instance": SystemText.clean(instance),
        "journal_records": Count(len(entries)),
        "errors": [{
            "time": SystemText.clean(e.get("time")),
            "where": SystemText.clean(e.get("where")),
            "error_class": SystemText.clean(e.get("class")),
            "error_code": Count(e["code"]) if type(e.get("code")) is int else None,
            "message": sanitise_message(str(e.get("message") or ""), vocabularies, tokenizer),
            "frames": [{"file": SystemText.clean(f[0]), "line": Count(int(f[1])), "function": SystemText.clean(f[2])}
                       for f in e.get("frames") or []],
        } for e in entries],
    }
    text = dump(to_plain(tree, vocabularies, FIELDS))
    check = audit_text(text, vocabularies.all_words(), FIELDS, set(tokenizer.issued), _system_texts(tree))
    tokens_path = local_dir / f"odiapi-errors-tokens-{instance}.json"
    tokens_path.write_text(json.dumps(tokenizer.issued, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                           encoding="utf-8")
    os.chmod(tokens_path, 0o600)
    if not check.passed:
        raise BundleRejected(f"{len(check.violations)} violation(s) in the error export")
    target = out_dir / f"odiapi-errors-{instance}.json"
    target.write_text(text, encoding="ascii")
    return target
