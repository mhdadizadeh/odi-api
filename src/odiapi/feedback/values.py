"""Value types of the feedback bundle (ADR 0015).

A bundle is a tree of dict (field names fixed in code), list and the value types below. There is no free string
type: text is a word of a shipped vocabulary, a keyed token, or system information. `to_plain` refuses
everything else, so content of the repository cannot be written by accident.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

TOKEN = re.compile(r"^t_[0-9a-f]{16}$")
SYSTEM_TEXT = re.compile(r"^[A-Za-z0-9 ._+:/()~,-]{0,80}$")


class BundleTypeError(TypeError):
    """A value that is not one of the bundle types reached the writer."""


@dataclass(frozen=True)
class Count:
    value: int

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, int):
            raise BundleTypeError(f"Count needs an integer, got {type(self.value).__name__}")


@dataclass(frozen=True)
class Flag:
    value: bool

    def __post_init__(self) -> None:
        if not isinstance(self.value, bool):
            raise BundleTypeError(f"Flag needs a boolean, got {type(self.value).__name__}")


@dataclass(frozen=True)
class Word:
    """A value of a shipped vocabulary; membership is checked again when the bundle is written."""
    vocabulary: str
    value: str


@dataclass(frozen=True)
class Token:
    """Stands for a value that is not in a vocabulary. Only a `Tokenizer` makes one."""
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not TOKEN.match(self.value):
            raise BundleTypeError("malformed token")


@dataclass(frozen=True)
class SystemText:
    """Information about the host or the software (versions, platform), never about the repository content."""
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not SYSTEM_TEXT.match(self.value):
            raise BundleTypeError("system text has characters outside the allowed set or is too long")

    @classmethod
    def clean(cls, raw: object) -> "SystemText":
        text = re.sub(r"[^A-Za-z0-9 ._+:/()~,-]", "", str(raw if raw is not None else ""))
        return cls(text[:80])


class Tokenizer:
    """HMAC-SHA-256 with a key that stays on production: a token cannot be reversed or guessed without it."""

    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("token key must be at least 32 bytes")
        self._key = key
        self.issued: dict[str, dict[str, str]] = {}   # token -> what it stands for (local report only)

    def token(self, kind: str, value: str) -> Token:
        digest = hmac.new(self._key, f"{kind}\x00{value}".encode("utf-8"), hashlib.sha256).hexdigest()
        text = "t_" + digest[:16]
        self.issued[text] = {"kind": kind, "value": value}
        return Token(text)


def to_plain(node: Any, vocabularies: Any, field_names: Collection[str], path: str = "$") -> Any:
    """Convert a typed tree to JSON data, refusing any value or field name that is not allowed."""
    if node is None:
        return None
    if isinstance(node, (Count, Flag, Token, SystemText)):
        return node.value
    if isinstance(node, Word):
        if not vocabularies.contains(node.vocabulary, node.value):
            raise BundleTypeError(f"{path}: value is not in vocabulary {node.vocabulary}")
        return node.value
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if type(key) is not str or key not in field_names:
                raise BundleTypeError(f"{path}: field name is not declared")
            out[key] = to_plain(value, vocabularies, field_names, f"{path}.{key}")
        return out
    if isinstance(node, (list, tuple)):
        return [to_plain(v, vocabularies, field_names, f"{path}[{i}]") for i, v in enumerate(node)]
    raise BundleTypeError(f"{path}: {type(node).__name__} is not a bundle type")
