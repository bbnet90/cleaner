"""Açık dosya ve çalışan uygulama denetimi (psutil ile)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import psutil

from .models import Item


@dataclass(frozen=True)
class OpenFilesSnapshot:
    """Bir andaki açık dosyalar. `incomplete`: bazı süreçlere erişilemedi."""

    paths: frozenset[str]
    incomplete: bool
    taken_at: float


def take_snapshot() -> OpenFilesSnapshot:
    paths: set[str] = set()
    incomplete = False
    for proc in psutil.process_iter():
        try:
            for f in proc.open_files():
                paths.add(f.path)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except (psutil.AccessDenied, PermissionError, OSError):
            incomplete = True
    return OpenFilesSnapshot(frozenset(paths), incomplete, time.time())


def is_open(path: str, snapshot: OpenFilesSnapshot) -> bool:
    """Dosya açık mı? Bağlantının kendisi değil, bulunduğu gerçek konum kontrol edilir."""
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return real in snapshot.paths


def split_open(items: list[Item], snapshot: OpenFilesSnapshot) -> tuple[list[Item], list[Item]]:
    """Öğeleri (açık olmayanlar, açık olanlar) olarak ayırır."""
    free: list[Item] = []
    busy: list[Item] = []
    for item in items:
        (busy if is_open(item.path, snapshot) else free).append(item)
    return free, busy


def running_apps(names: tuple[str, ...] | list[str]) -> list[str]:
    """Verilen adlardan şu an çalışanları döndürür (örn. firefox, chrome)."""
    wanted = {n.lower(): n for n in names}
    if not wanted:
        return []
    running: set[str] = set()
    for proc in psutil.process_iter(["name"]):
        pname = (proc.info.get("name") or "").lower()
        for low, original in wanted.items():
            if pname == low or pname.startswith(low + "-"):
                running.add(original)
    return sorted(running)
