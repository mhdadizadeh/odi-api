"""Settings from environment variables, falling back to the project's .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

def _root() -> Path:
    """Where `.env` and `var/` live: ODIAPI_HOME, else the source checkout, else the working directory."""
    home = os.environ.get("ODIAPI_HOME")
    if home:
        return Path(home)
    checkout = Path(__file__).resolve().parents[2]
    return checkout if (checkout / "pyproject.toml").is_file() else Path.cwd()


ROOT = _root()


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def get_setting(name: str, default: str | None = None) -> str | None:
    """Environment variable first, then the project .env file."""
    return os.environ.get(name, _load_env_file(ROOT / ".env").get(name, default))


@dataclass(frozen=True)
class RepositorySettings:
    """Connection settings for the ODI repository. Always a SELECT-only account."""

    host: str
    port: int
    database: str
    user: str
    password: str
    query_timeout_s: int = 30
    max_rows: int = 50_000

    @classmethod
    def load(cls) -> "RepositorySettings":
        file_values = _load_env_file(ROOT / ".env")

        def get(name: str, default: str | None = None) -> str:
            value = os.environ.get(name, file_values.get(name, default))
            if value is None:
                raise RuntimeError(f"missing setting: {name}")
            return value

        return cls(
            host=get("MYSQL_HOST", "127.0.0.1"),
            port=int(get("MYSQL_PORT", "3306")),
            database=get("MYSQL_DATABASE"),
            user=get("ODI_RO_USER"),
            password=get("ODI_RO_PASSWORD"),
            query_timeout_s=int(get("ODI_QUERY_TIMEOUT_S", "30")),
            max_rows=int(get("ODI_MAX_ROWS", "50000")),
        )
