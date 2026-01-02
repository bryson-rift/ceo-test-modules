from __future__ import annotations

from pathlib import Path


def load_dotenv(*, path: Path | None = None, override: bool = False) -> None:
    """
    Minimal .env loader (KEY=VALUE lines) to avoid extra dependencies.

    - Ignores blank lines and comments (# ...)
    - Supports quoted values with single or double quotes
    """
    import os

    env_path = path or (Path.cwd() / ".env")
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]

        if not override and key in os.environ:
            continue
        os.environ[key] = value

