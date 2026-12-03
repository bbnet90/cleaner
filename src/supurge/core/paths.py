"""Süpürge'nin dosya yolları (ev klasörüne göre sabit, karar günlüğüne uygun)."""

from __future__ import annotations

from pathlib import Path


def _home(home: str | Path | None) -> Path:
    return Path(home) if home is not None else Path.home()


def state_dir(home: str | Path | None = None) -> Path:
    return _home(home) / ".local" / "state" / "supurge"


def config_dir(home: str | Path | None = None) -> Path:
    return _home(home) / ".config" / "supurge"


def user_rules_path(home: str | Path | None = None) -> Path:
    return config_dir(home) / "user_rules.toml"


def lock_path(home: str | Path | None = None) -> Path:
    return state_dir(home) / "lock"


def trash_dir(home: str | Path | None = None) -> Path:
    return _home(home) / ".local" / "share" / "Trash"
