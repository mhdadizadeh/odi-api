"""Command line interface.

    python -m odiapi.cli list                         extractors and structure availability
    python -m odiapi.cli run mappings project_id=1    run an extractor
    python -m odiapi.cli check [saved-catalog.json]   structure drift against a saved catalog
    python -m odiapi.cli feedback [--out DIR]         feedback bundle for the developers (ADR 0015)
    python -m odiapi.cli exact-report                 how references resolve on the exact layer (counts only, ADR 0013)
    python -m odiapi.cli derive-report                how the rules cover the mappings (counts only, ADR 0018)
    python -m odiapi.cli errors --out DIR --instance N export the local error journal without content (ADR 0016)
    python -m odiapi.cli serve [--host H] [--port P]  API and UI
    python -m odiapi.cli user add|passwd|list [name]  local users (password is prompted, never an argument)
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from odiapi import extract, journal
from odiapi.auth import AuthError, AuthStore
from odiapi.catalog import SAVED_CATALOG
from odiapi.catalog.check import compare_catalogs
from odiapi.catalog.introspect import build_catalog
from odiapi.config import ROOT, RepositorySettings, get_setting
from odiapi.db.reader import RepositoryReader


def _json_default(o: Any) -> Any:
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    return str(o)


def _store() -> AuthStore:
    return AuthStore(get_setting("ODI_APP_DB", str(ROOT / "var" / "app.db")))


def _user_command(args: argparse.Namespace) -> int:
    store = _store()
    try:
        if args.action == "list":
            print("\n".join(store.list_users()) or "(no users)")
            return 0
        if not args.name:
            print("error: user name required", file=sys.stderr)
            return 2
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            print("error: passwords differ", file=sys.stderr)
            return 2
        (store.create_user if args.action == "add" else store.set_password)(args.name, password)
        print(f"user {args.name}: {'created' if args.action == 'add' else 'password changed'}")
        return 0
    except AuthError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    finally:
        store.close()


def _feedback_command(settings: RepositorySettings, out_dir: Path) -> int:
    from odiapi.feedback import LOCAL_DIR, BundleRejected, run_feedback

    with RepositoryReader(settings) as reader:
        try:
            result = run_feedback(reader, settings.database, out_dir)
        except BundleRejected as err:
            print(f"NOT WRITTEN: the bundle failed its own check: {err}", file=sys.stderr)
            return 3
    print(f"bundle (may be transferred after inspection): {result.bundle_path}")
    print(f"local report (real names, never transfer):    {result.local_report_path}")
    print(f"probes ok: {result.probes_ok}, not ok: {result.probes_failed}; tokens: {result.tokens}; "
          f"texts checked: {result.audit.texts_checked}; repository names checked: {result.audit.names_checked}")
    if result.audit.equal_to_system_text or result.audit.equal_to_vocabulary_word:
        print(f"note: {len(result.audit.equal_to_system_text)} repository name(s) equal a system text and "
              f"{len(result.audit.equal_to_vocabulary_word)} equal an ODI word; they are listed in the local report.")
    print(f"The bundle holds numbers, ODI words, tokens (t_...) and system information only. Never copy '{LOCAL_DIR}'.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run a command; an unexpected error is recorded in the local journal before it is reported."""
    arguments = sys.argv[1:] if argv is None else argv
    try:
        return _main(arguments)
    except Exception as err:  # noqa: BLE001
        command = arguments[0] if arguments and arguments[0].isalpha() else ""
        journal.record(f"cli {command}".strip(), err)
        print(f"unexpected error ({type(err).__name__}): {err}\nrecorded in {journal.path()}", file=sys.stderr)
        return 70


def _main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="odiapi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list extractors and whether the live structure satisfies them")
    run = sub.add_parser("run", help="run an extractor")
    run.add_argument("name")
    run.add_argument("params", nargs="*", help="key=value")
    run.add_argument("--limit", type=int, default=extract.base.DEFAULT_LIMIT)
    run.add_argument("--offset", type=int, default=0)
    chk = sub.add_parser("check", help="compare live structure with a saved catalog")
    chk.add_argument("catalog", nargs="?", default=str(SAVED_CATALOG))
    fbk = sub.add_parser("feedback", help="write the feedback bundle and the local report")
    fbk.add_argument("--out", default=str(ROOT / "var" / "feedback"), help="output directory")
    sub.add_parser("exact-report", help="counts of how datastore and column references resolve (no names)")
    sub.add_parser("derive-report", help="counts of derived column edges, rule coverage and completeness")
    vans = sub.add_parser("validation-answers", help="check the filled validation answers and write them as JSON")
    vans.add_argument("--in", dest="source", help="the filled answers file")
    vans.add_argument("--out", help="output JSON file")
    vans.add_argument("--template", action="store_true", help="print an empty answers file")
    uif = sub.add_parser("ui-feedback", help="export request statistics and browser reports as numbers and fixed words")
    uif.add_argument("--out", default=str(ROOT / "var" / "feedback"), help="output directory")
    uif.add_argument("--instance", default="stage", choices=["stage", "prod"])
    errs = sub.add_parser("errors", help="export the local error journal without repository content")
    errs.add_argument("--out", default=str(ROOT / "var" / "feedback"), help="output directory")
    errs.add_argument("--instance", default="default", help="label of this installation, e.g. stage or prod")
    srv = sub.add_parser("serve", help="run the API and UI")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8080)
    usr = sub.add_parser("user", help="manage local users")
    usr.add_argument("action", choices=["add", "passwd", "list"])
    usr.add_argument("name", nargs="?")
    args = ap.parse_args(argv)

    if args.cmd == "user":
        return _user_command(args)
    if args.cmd == "validation-answers":
        from odiapi.feedback import answers

        if args.template:
            print(answers.template(), end="")
            return 0
        if not args.source or not args.out:
            print("validation-answers needs --in and --out (or --template)", file=sys.stderr)
            return 2
        result = answers.convert(Path(args.source).read_text(encoding="utf-8", errors="replace"))
        Path(args.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        print(f"validation answers: {len(result['answers'])} answered, {len(result['unanswered'])} open, "
              f"{len(result['rejected_lines'])} line(s) refused")
        return 0
    if args.cmd == "ui-feedback":
        from odiapi.feedback.uifeedback import export_ui_feedback

        print(f"ui feedback export: {export_ui_feedback(Path(args.out), args.instance)}")
        return 0
    if args.cmd == "errors":
        from odiapi.feedback.errors import export_errors

        print(f"error export: {export_errors(Path(args.out), args.instance)}")
        return 0
    if args.cmd == "serve":
        import uvicorn

        from odiapi.api import create_app
        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info", access_log=False)
        return 0

    settings = RepositorySettings.load()
    if args.cmd == "feedback":
        return _feedback_command(settings, Path(args.out))
    with RepositoryReader(settings) as reader:
        if args.cmd == "derive-report":
            from odiapi.derive import derive_report

            print(json.dumps(derive_report(reader), indent=1))
            return 0
        if args.cmd == "exact-report":
            from odiapi.exact import resolution_report

            print(json.dumps(resolution_report(reader), indent=1))
            return 0
        if args.cmd == "run":
            params = dict(p.split("=", 1) for p in args.params)
            try:
                page = extract.run(extract.get(args.name), reader, params, args.limit, args.offset)
            except extract.ExtractorError as err:
                print(f"error: {err}", file=sys.stderr)
                return 2
            print(json.dumps({"extractor": page.extractor, "limit": page.limit, "offset": page.offset,
                              "has_more": page.has_more, "items": page.items},
                             default=_json_default, indent=1))
            return 0
        live = build_catalog(reader, settings.database)
    if args.cmd == "list":
        status = extract.availability(live)
        for name, e in extract.REGISTRY.items():
            reasons = status[name]
            params = ", ".join(f"{p.name}{'*' if p.required else ''}" for p in e.params) or "-"
            print(f"{name:22} {'ok' if not reasons else 'DISABLED: ' + '; '.join(reasons):12} params: {params}")
        return 0
    expected = json.loads(Path(args.catalog).read_text())
    drift = compare_catalogs(expected, live)
    print(json.dumps({"same_fingerprint": drift.same_fingerprint, "breaking": drift.breaking,
                      **{k: v for k, v in vars(drift).items() if k != "same_fingerprint"}}, indent=1))
    return 1 if drift.breaking else 0


if __name__ == "__main__":
    raise SystemExit(main())
