"""Çalışma günlüğü ve geri alma kaydı.

Her çalışma `runs/<zaman>-<pid>.jsonl` dosyasına yazılır (JSON satırları).
Günlük oluşturulamıyorsa silme başlamaz. Çöp kutusuna taşımalar (geri alma kaydı)
her yazımda diske zorlanır. Düz silmelerde öğe öğe değil, eylem özeti yazılır.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .models import TrashRecord


class RunLogError(RuntimeError):
    """Günlük yazılamıyor. Bu durumda silme başlamaz."""


class RunLog:
    def __init__(self, path: Path, fd: int):
        self.path = path
        self._fd = fd

    @classmethod
    def create(cls, state_dir: str | Path, now: float | None = None) -> "RunLog":
        runs = Path(state_dir) / "runs"
        try:
            runs.mkdir(parents=True, exist_ok=True, mode=0o700)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() if now is None else now))
            for n in range(100):
                name = f"{stamp}-{os.getpid()}" + (f"-{n}" if n else "") + ".jsonl"
                try:
                    fd = os.open(runs / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
                    break
                except FileExistsError:
                    continue
            else:
                raise RunLogError("günlük dosyası oluşturulamadı")
        except OSError as e:
            raise RunLogError(f"günlük yazılamıyor: {e.strerror}") from e
        log = cls(runs / name, fd)
        log.write({"type": "log_start"}, sync=True)
        return log

    def write(self, event: dict, sync: bool = False) -> None:
        event = {"t": round(time.time(), 3), **event}
        try:
            os.write(self._fd, (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            if sync:
                os.fsync(self._fd)
        except OSError as e:
            raise RunLogError(f"günlük yazılamıyor: {e.strerror}") from e

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def __enter__(self) -> "RunLog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def list_runs(state_dir: str | Path) -> list[Path]:
    """Çalışma günlüklerini eskiden yeniye sıralı verir."""
    runs = Path(state_dir) / "runs"
    try:
        return sorted(p for p in runs.iterdir() if p.suffix == ".jsonl")
    except OSError:
        return []


def prune_runs(state_dir: str | Path, keep: int = 30) -> int:
    """En yeni `keep` günlük dışındakileri siler. Silinen sayısını döner."""
    removed = 0
    for p in list_runs(state_dir)[:-keep] if keep > 0 else list_runs(state_dir):
        try:
            p.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def read_events(path: str | Path) -> list[dict]:
    events: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return events


def trash_records(events: list[dict]) -> list[TrashRecord]:
    """Günlükteki çöp kutusu taşımalarını geri alma kaydı olarak okur."""
    out: list[TrashRecord] = []
    for e in events:
        if e.get("type") == "trash_move":
            out.append(TrashRecord(
                original_path=e["original"], trashed_name=e["trashed_name"],
                trashed_path=e["trashed_path"], info_path=e["info_path"],
                scope_root=e.get("scope_root", ""),
            ))
    return out
