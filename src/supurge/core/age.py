"""Yaş hesabı.

Normal dosyada son değiştirilme tarihi, klasörde içindeki en yeni öğenin tarihi,
çöp kutusunda `.trashinfo` içindeki atılma tarihi kullanılır.
Tarih okunamıyorsa yaş None döner ve öğe silinmez.
"""

from __future__ import annotations

import os
import stat
import time
from datetime import datetime

SECONDS_PER_DAY = 86400


def newest_mtime(path: str) -> float | None:
    """Dosyanın ya da klasördeki en yeni öğenin değiştirilme zamanı. Okunamazsa None."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    newest = st.st_mtime
    if not stat.S_ISDIR(st.st_mode):
        return newest
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            it = os.scandir(current)
        except OSError:
            return None  # okunamayan alt klasör: güvenli tarafta kal
        with it:
            for entry in it:
                try:
                    s = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    return None
                newest = max(newest, s.st_mtime)
                if is_dir:
                    stack.append(entry.path)
    return newest


def age_days(path: str, now: float | None = None) -> float | None:
    m = newest_mtime(path)
    if m is None:
        return None
    now = time.time() if now is None else now
    return max(0.0, (now - m) / SECONDS_PER_DAY)


def is_older_than(path: str, days: float, now: float | None = None) -> bool:
    """Yaş, verilen günden büyük ya da eşitse True. Yaş bilinmiyorsa False."""
    a = age_days(path, now)
    return a is not None and a >= days


def parse_trashinfo(text: str) -> datetime | None:
    """`.trashinfo` içeriğinden atılma tarihini (yerel saat) okur."""
    in_section = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_section = line == "[Trash Info]"
            continue
        if in_section and line.startswith("DeletionDate="):
            try:
                return datetime.fromisoformat(line.split("=", 1)[1].strip())
            except ValueError:
                return None
    return None


def trash_age_days(info_path: str, now: float | None = None) -> float | None:
    """Çöp kutusundaki bir öğenin atılma tarihinden bu yana geçen gün."""
    try:
        with open(info_path, encoding="utf-8") as f:
            deleted = parse_trashinfo(f.read())
    except (OSError, UnicodeDecodeError):
        return None
    if deleted is None:
        return None
    now = time.time() if now is None else now
    return max(0.0, (now - deleted.timestamp()) / SECONDS_PER_DAY)
