"""Süpürge veri modelleri ve sabitler (çekirdek katman)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Risk(str, Enum):
    SAFE = "safe"
    RISKY = "risky"


class Method(str, Enum):
    DELETE = "delete"            # doğrudan sil (kendini yenileyen alanlar)
    TRASH = "trash"              # çöp kutusuna taşı (kullanıcı dosyaları)
    COMMAND = "command"          # kuraldaki komutu çalıştır
    EMPTY_TRASH = "empty_trash"  # çöp kutusunu temizle (başlangıç listesine göre)
    REPORT_ONLY = "report_only"  # yalnızca raporla, hiçbir şey yapma


# Yaş seçenekleri ve gün karşılıkları. "1y" = 1 yıl.
AGE_DAYS: dict[str, int] = {"1w": 7, "1m": 30, "3m": 90, "6m": 180, "1y": 365}
CLEANUP_AGES = ("1w", "1m", "3m")   # temizlik kurallarında sunulan seçenekler
BIGFILE_AGES = ("3m", "6m", "1y")   # büyük dosya taramasında sunulan seçenekler

# Sudo ile çalışabilecek komutların izin listesi (karar: yalnızca bunlar).
ALLOWED_COMMANDS = frozenset({"dnf", "flatpak", "journalctl"})


@dataclass(frozen=True)
class Rule:
    """Kural dosyasındaki bir temizlik kuralı (yollar genişletilmiş, mutlaktır)."""

    id: str
    name: str
    category: str
    method: Method
    paths: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    risk: Risk = Risk.SAFE
    reason: str = ""
    age: bool = False
    default_age: str | None = None
    command: tuple[str, ...] = ()
    needs_sudo: bool = False
    warn_if_running: tuple[str, ...] = ()
    skip_open_files: bool = False
    own_files_only: bool = False
    default: bool = False


@dataclass
class Item:
    """Taramada bulunan tek bir dosya, klasör ya da bağlantı."""

    path: str
    size: int
    mtime: float
    kind: str                      # "file" | "dir" | "link"
    rule_id: str
    tags: tuple[str, ...] = ()
    note: str = ""
    scope_root: str = ""           # öğenin ait olduğu kural kökü (eylem öncesi doğrulama için)
    trash_info: str = ""           # çöp kutusu öğeleri için .trashinfo dosyasının yolu


@dataclass
class ScanResult:
    """Bir kuralın tarama sonucu. Boyutlar diskte kaplanan alandır (blok bazlı)."""

    rule_id: str
    items: list[Item] = field(default_factory=list)
    total_bytes: int = 0
    warnings: list[str] = field(default_factory=list)
    scanned_at: float = 0.0
    size_known: bool = True                      # sudo kurallarında boyut hesaplanamayabilir
    command_preview: tuple[str, ...] = ()        # komut kurallarında çalışacak komut
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Action:
    """Plandaki bir eylem. Sıra kuralı: delete, trash, command, empty_trash."""

    kind: Method
    rule_id: str
    targets: tuple[str, ...] = ()
    scope_root: str | None = None
    command: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    actions: tuple[Action, ...] = ()


@dataclass
class Settings:
    bigfile_threshold_mb: int = 500
    bigfile_age: str = "all"       # "all" | "3m" | "6m" | "1y"
    keep_runs: int = 30
