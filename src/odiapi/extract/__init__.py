"""Declarative extractors: named, parameterized, paged, structure-checked reads.

See docs/adr/0005-declarative-extractors.md. Importing this package registers the built-in extractors.
"""
from odiapi.extract.base import (  # noqa: F401
    Extractor, ExtractorError, Page, Param, REGISTRY, availability, get, register, run, run_all,
)
from odiapi.extract import bodies, detail, exact, flow, odi_core, workflow  # noqa: F401  (registers built-ins)
