"""Kurt's version, taken from VERSION.txt in a source checkout or from the installed package."""
from pathlib import Path


def _read_version():
    root = Path(__file__).resolve().parent
    try:
        if (root / "pyproject.toml").is_file():
            return (root / "VERSION.txt").read_text(encoding="utf-8").strip()
        from importlib.metadata import version
        return version("kurt")
    except Exception:
        return "0.0.0"


__version__ = _read_version()