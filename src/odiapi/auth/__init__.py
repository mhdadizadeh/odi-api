"""Local username/password authentication with its own store (ADR 0007). Never touches the repository."""
from odiapi.auth.store import AuthError, AuthStore, hash_password, verify_password  # noqa: F401
