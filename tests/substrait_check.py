"""Structural validation of a Substrait JSON plan against the pinned .proto files and function YAML (dev tests).

Parses the proto3 messages, enums and oneofs from text; checks that JSON keys are fields of the message (lowerCamel
or original name), values have the declared scalar or message type, oneof members are exclusive and enum names exist.
It does not replace a protobuf round trip; it catches wrong field names, wrong nesting and wrong types.
"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1] / "docs" / "standards" / "substrait-v0.104.0"
SCALARS = {"double": float, "float": float, "int32": int, "int64": int, "uint32": int, "uint64": int, "sint32": int,
           "sint64": int, "fixed32": int, "fixed64": int, "bool": bool, "string": str, "bytes": str}


def _tokens(text: str) -> list[str]:
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.findall(r'"[^"]*"|[A-Za-z_][\w.]*|-?\d+|[{}=;<>,\[\]()]', text)


class Proto:
    def __init__(self) -> None:
        self.messages: dict[str, dict] = {}
        self.enums: dict[str, set[str]] = {}
        for f in sorted((ROOT / "proto").rglob("*.proto")):
            self._file(_tokens(f.read_text()))

    def _skip(self, t, i):
        while t[i] != ";":
            if t[i] == "{":
                depth = 1
                i += 1
                while depth:
                    depth += (t[i] == "{") - (t[i] == "}")
                    i += 1
                continue
            i += 1
        return i + 1

    def _file(self, t):
        i, package = 0, ""
        while i < len(t):
            if t[i] == "package":
                package = t[i + 1]
                i = self._skip(t, i)
            elif t[i] == "message":
                i = self._message(t, i, package)
            elif t[i] == "enum":
                i = self._enum(t, i, package)
            else:
                i = self._skip(t, i)

    def _enum(self, t, i, scope):
        name = f"{scope}.{t[i + 1]}"
        i += 3
        values = set()
        while t[i] != "}":
            if t[i + 1] == "=":
                values.add(t[i])
            i = self._skip(t, i) if t[i] != "}" else i
        self.enums[name] = values
        return i + 1

    def _message(self, t, i, scope):
        name = f"{scope}.{t[i + 1]}"
        i += 3
        msg = {"fields": {}, "oneofs": {}}
        self.messages[name] = msg
        while t[i] != "}":
            tok = t[i]
            if tok == "message":
                i = self._message(t, i, name)
            elif tok == "enum":
                i = self._enum(t, i, name)
            elif tok in ("reserved", "option", "extensions"):
                i = self._skip(t, i)
            elif tok == "oneof":
                group = t[i + 1]
                i += 3
                while t[i] != "}":
                    if t[i] == "option":
                        i = self._skip(t, i)
                        continue
                    j = i
                    typ = t[j]
                    fname = t[j + 1]
                    msg["fields"][fname] = (typ, False)
                    msg["oneofs"][fname] = group
                    i = self._skip(t, i)
                i += 1
            else:
                repeated = tok == "repeated"
                if tok in ("repeated", "optional"):
                    i += 1
                if t[i] == "map":
                    msg["fields"][t[i + 6]] = ("map", True)
                else:
                    msg["fields"][t[i + 1]] = (t[i], repeated)
                i = self._skip(t, i)
        return i + 1

    def resolve(self, typ: str, scope: str):
        s = scope
        while True:
            cand = f"{s}.{typ}" if s else typ
            if cand in self.messages or cand in self.enums:
                return cand
            if not s:
                return None
            s = s.rpartition(".")[0]


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(p[:1].upper() + p[1:] for p in rest)


def validate_plan(plan: dict, proto: Proto | None = None) -> list[str]:
    proto = proto or Proto()
    return _check(plan, "substrait.Plan", proto, "$")


def _check(obj, msg_name, proto, path):
    errors = []
    msg = proto.messages[msg_name]
    by_json = {}
    for fname in msg["fields"]:
        by_json[fname] = fname
        by_json[_camel(fname)] = fname
    seen_groups: dict[str, str] = {}
    for key, value in obj.items():
        fname = by_json.get(key)
        if fname is None:
            errors.append(f"{path}: unknown field {key} in {msg_name}")
            continue
        group = msg["oneofs"].get(fname)
        if group:
            if group in seen_groups:
                errors.append(f"{path}: oneof {group} has {seen_groups[group]} and {key}")
            seen_groups[group] = key
        typ, repeated = msg["fields"][fname]
        values = value if repeated and isinstance(value, list) else [value]
        if repeated and not isinstance(value, (list, dict)):
            errors.append(f"{path}.{key}: expected list")
            continue
        for v in values:
            errors += _value(v, typ, msg_name, proto, f"{path}.{key}")
    return errors


def _value(v, typ, scope, proto, path):
    if typ == "map":
        return [] if isinstance(v, dict) else [f"{path}: expected object"]
    if typ in SCALARS:
        want = SCALARS[typ]
        if want is int and isinstance(v, str) and v.lstrip("-").isdigit():
            return []
        ok = isinstance(v, want) and not (want is int and isinstance(v, bool))
        if want is float and isinstance(v, int) and not isinstance(v, bool):
            ok = True
        return [] if ok else [f"{path}: expected {typ}"]
    if typ.startswith("google.protobuf"):
        return []
    target = proto.resolve(typ, scope)
    if target is None:
        return [f"{path}: unresolved type {typ}"]
    if target in proto.enums:
        return [] if (v in proto.enums[target] or isinstance(v, int)) else [f"{path}: {v} is not a {typ} value"]
    if not isinstance(v, dict):
        return [f"{path}: expected object for {typ}"]
    return _check(v, target, proto, path)


def known_signatures() -> set[str]:
    sigs = set()
    for f in (ROOT / "extensions").glob("functions_*.yaml"):
        doc = yaml.safe_load(f.read_text())
        urn = doc["urn"]
        for fn in doc.get("scalar_functions", []):
            for impl in fn["impls"]:
                args = [a["value"] for a in impl.get("args", []) if "value" in a]
                sigs.add(f"{urn}|{fn['name']}:{'_'.join(args)}")
    return sigs
