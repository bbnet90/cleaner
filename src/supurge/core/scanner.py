"""Kural taraması. Salt okunurdur, hiçbir şeyi silmez ya da değiştirmez.

Kurallar:
- Sembolik bağlantılar takip edilmez, başka dosya sistemine (mount noktasına) geçilmez.
- Yalnızca normal dosyalar ve bağlantılar öğe sayılır (socket, pipe, aygıt dosyaları atlanır).
- Korumalı klasörler, `never_touch` ve kuralın `exclude` yolları atlanır.
- Boyutlar diskte kaplanan alandır (blok bazlı), bu yüzden `du` ile uyumludur.
- Okunamayan yollar uyarı olarak kaydedilir, tarama sürer.
"""

from __future__ import annotations

import glob
import os
import shutil
import stat
import threading
import time
from collections.abc import Callable, Iterator

from .age import SECONDS_PER_DAY, trash_age_days
from .models import AGE_DAYS, Item, Method, Rule, ScanResult
from .safety import SafetyContext, _within, glob_prefix

# (kural kimliği, bulunan öğe sayısı, toplam bayt)
ProgressFn = Callable[[str, int, int], None]

# Komut kurallarında boyut tahmini için bakılan klasörler (ilk komut kelimesine göre).
COMMAND_ESTIMATE_DIRS: dict[str, tuple[str, ...]] = {
    "dnf": ("/var/cache/libdnf5", "/var/cache/dnf"),
    "journalctl": ("/var/log/journal",),
}

_PROGRESS_EVERY = 500
_PROGRESS_MIN_INTERVAL = 0.25
_GLOB_CHARS = "*?["


def disk_bytes(st: os.stat_result) -> int:
    """Dosyanın diskte kapladığı alan."""
    blocks = getattr(st, "st_blocks", None)
    return blocks * 512 if blocks is not None else st.st_size


def render_command(rule: Rule, age_choice: str | None = None) -> tuple[str, ...]:
    """Komut kuralındaki `{days}` yer tutucusunu yaş seçimine göre doldurur."""
    days = AGE_DAYS[age_choice or rule.default_age or "1m"]
    return tuple(arg.replace("{days}", str(days)) for arg in rule.command)


def resolve_roots(rule: Rule) -> list[tuple[str, str]]:
    """Kuralın yollarından bilgisayarda var olanları bulur.

    Her eleman (kök, kapsam_kökü). Joker içeren yollarda kapsam kökü jokerden önceki
    klasördür, böylece kökün kendisi de eylem öncesi doğrulamada korunur.
    """
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for pattern in rule.paths:
        if any(c in pattern for c in _GLOB_CHARS):
            scope = glob_prefix(pattern)
            matches = sorted(glob.glob(pattern, include_hidden=True))
        else:
            scope = pattern
            matches = [pattern] if os.path.lexists(pattern) else []
        for m in matches:
            m = os.path.normpath(m)
            if m in seen:
                continue
            if any(_within(m, ex) for ex in rule.exclude):
                continue
            seen.add(m)
            found.append((m, scope))
    return found


def rule_available(rule: Rule) -> bool:
    """Kural bu bilgisayarda anlamlı mı? (klasör var mı, komut kurulu mu)"""
    if rule.method is Method.COMMAND:
        return shutil.which(rule.command[0]) is not None
    if rule.paths:
        return bool(resolve_roots(rule))
    return True


def _walk_files(
    root: str, dev: int, blocked: tuple[str, ...], warnings: list[str],
    cancel: threading.Event | None,
) -> Iterator[tuple[str, os.stat_result]]:
    """Kökün altındaki normal dosya ve bağlantıları verir. Bağlantıları takip etmez."""
    stack = [root]
    while stack:
        if cancel is not None and cancel.is_set():
            return
        current = stack.pop()
        try:
            it = os.scandir(current)
        except OSError as e:
            warnings.append(f"okunamadı: {current} ({e.strerror})")
            continue
        with it:
            for entry in it:
                path = entry.path
                if any(_within(path, b) for b in blocked):
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError as e:
                    warnings.append(f"okunamadı: {path} ({e.strerror})")
                    continue
                mode = st.st_mode
                if stat.S_ISDIR(mode):
                    if st.st_dev != dev:
                        warnings.append(f"başka dosya sistemi atlandı: {path}")
                        continue
                    stack.append(path)
                elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                    yield path, st


def tree_bytes(path: str) -> int:
    """Bir dosyanın ya da klasör ağacının diskte kapladığı toplam alan."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    total = disk_bytes(st)
    if stat.S_ISDIR(st.st_mode):
        for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
            for name in dirnames + filenames:
                try:
                    total += disk_bytes(os.lstat(os.path.join(dirpath, name)))
                except OSError:
                    pass
    return total


def _kind(st: os.stat_result) -> str:
    if stat.S_ISLNK(st.st_mode):
        return "link"
    return "dir" if stat.S_ISDIR(st.st_mode) else "file"


def _scan_paths(
    rule: Rule, ctx: SafetyContext, days: int | None, now: float, res: ScanResult,
    cancel: threading.Event | None, progress: ProgressFn | None,
) -> None:
    blocked = tuple(rule.exclude) + ctx.denied
    uid = os.getuid()
    foreign = 0
    count = 0
    last_progress = 0.0
    for root, scope in resolve_roots(rule):
        if any(_within(root, b) for b in blocked):
            continue
        try:
            rst = os.lstat(root)
        except OSError as e:
            res.warnings.append(f"okunamadı: {root} ({e.strerror})")
            continue
        if stat.S_ISLNK(rst.st_mode):
            res.warnings.append(f"kök bir sembolik bağlantı, atlandı: {root}")
            continue
        if stat.S_ISDIR(rst.st_mode):
            walker = _walk_files(root, rst.st_dev, blocked, res.warnings, cancel)
        elif stat.S_ISREG(rst.st_mode):
            walker = iter([(root, rst)])
        else:
            continue
        for path, st in walker:
            if rule.own_files_only and st.st_uid != uid:
                foreign += 1
                continue
            if days is not None and (now - st.st_mtime) / SECONDS_PER_DAY < days:
                continue
            size = disk_bytes(st)
            res.items.append(Item(
                path=path, size=size, mtime=st.st_mtime, kind=_kind(st),
                rule_id=rule.id, scope_root=scope, root=root,
            ))
            res.total_bytes += size
            count += 1
            if progress is not None and count % _PROGRESS_EVERY == 0:
                if _PROGRESS_MIN_INTERVAL <= 0 or time.time() - last_progress >= _PROGRESS_MIN_INTERVAL:
                    progress(rule.id, count, res.total_bytes)
                    last_progress = time.time()
        if cancel is not None and cancel.is_set():
            res.warnings.append("tarama iptal edildi, sonuç eksik olabilir")
            break
    if foreign:
        res.warnings.append(f"{foreign} dosya başka kullanıcıya ait olduğu için atlandı")


def _scan_trash(
    rule: Rule, days: int | None, now: float, res: ScanResult,
    cancel: threading.Event | None,
) -> None:
    unreadable = 0
    for trash, _scope in resolve_roots(rule):
        files_dir = os.path.join(trash, "files")
        info_dir = os.path.join(trash, "info")
        try:
            names = sorted(os.listdir(files_dir))
        except OSError:
            continue
        for name in names:
            if cancel is not None and cancel.is_set():
                res.warnings.append("tarama iptal edildi, sonuç eksik olabilir")
                return
            path = os.path.join(files_dir, name)
            info = os.path.join(info_dir, name + ".trashinfo")
            age = trash_age_days(info, now)
            if age is None:
                unreadable += 1
                continue
            if days is not None and age < days:
                continue
            try:
                st = os.lstat(path)
            except OSError:
                continue
            size = tree_bytes(path)
            res.items.append(Item(
                path=path, size=size, mtime=st.st_mtime, kind=_kind(st), rule_id=rule.id,
                tags=("çöp kutusu",), scope_root=trash, root=trash, trash_info=info,
            ))
            res.total_bytes += size
    if unreadable:
        res.warnings.append(f"{unreadable} öğenin atılma tarihi okunamadığı için atlandı")


def _scan_command(rule: Rule, days: int | None, age_choice: str | None, now: float, res: ScanResult) -> None:
    """Komut kurallarında dosya listesi çıkmaz, boyut yalnızca tahmin edilir."""
    res.command_preview = render_command(rule, age_choice)
    dirs = COMMAND_ESTIMATE_DIRS.get(rule.command[0], ())
    if not dirs:
        res.size_known = False
        res.notes.append("boyut önceden hesaplanamaz")
        return
    found = False
    unreadable = False
    for d in dirs:
        if not os.path.isdir(d):
            continue
        found = True
        warns: list[str] = []
        try:
            dev = os.lstat(d).st_dev
        except OSError:
            unreadable = True
            continue
        for _path, st in _walk_files(d, dev, (), warns, None):
            if days is not None and (now - st.st_mtime) / SECONDS_PER_DAY < days:
                continue
            res.total_bytes += disk_bytes(st)
        if warns:
            unreadable = True
    if not found or unreadable:
        res.size_known = False
        res.notes.append("boyut yetkiyle hesaplanır")
    else:
        res.notes.append("boyut tahminidir")


def scan_rule(
    rule: Rule, ctx: SafetyContext, age_choice: str | None = None, now: float | None = None,
    cancel: threading.Event | None = None, progress: ProgressFn | None = None,
) -> ScanResult:
    """Tek bir kuralı tarar."""
    now = time.time() if now is None else now
    res = ScanResult(rule_id=rule.id, scanned_at=now)
    days: int | None = None
    choice: str | None = None
    if rule.age:
        choice = age_choice or rule.default_age
        if choice not in AGE_DAYS:
            res.warnings.append(f"geçersiz yaş seçimi ({choice}), varsayılan kullanıldı")
            choice = rule.default_age
        days = AGE_DAYS[choice or "1m"]

    if rule.method is Method.COMMAND:
        _scan_command(rule, days, choice, now, res)
    elif rule.method is Method.EMPTY_TRASH:
        _scan_trash(rule, days, now, res, cancel)
    elif not rule.paths:
        res.size_known = False
        res.notes.append("boyut önceden hesaplanamaz")
    else:
        _scan_paths(rule, ctx, days, now, res, cancel, progress)
    return res


def scan_all(
    rules: list[Rule], ctx: SafetyContext, ages: dict[str, str] | None = None,
    now: float | None = None, cancel: threading.Event | None = None,
    progress: ProgressFn | None = None,
) -> list[ScanResult]:
    """Kuralları tek tek (sırayla) tarar. Bu bilgisayarda anlamsız olanları atlar."""
    ages = ages or {}
    results: list[ScanResult] = []
    for rule in rules:
        if cancel is not None and cancel.is_set():
            break
        if not rule_available(rule):
            continue
        results.append(scan_rule(rule, ctx, ages.get(rule.id), now, cancel, progress))
    return results


def scan_bigfiles(home: str, threshold_mb: int = 500, age: str = "all",
                  cancel: threading.Event | None = None,
                  progress: ProgressFn | None = None,
                  ctx: SafetyContext | None = None,
                  now: float | None = None) -> list[Item]:
    """Ev klasöründeki eşikten büyük dosyaları bulur.

    Sembolik bağlantılar takip edilmez, başka dosya sistemine geçilmez,
    korumalı klasörler ve never_touch listesi atlanır.
    """
    if ctx is None:
        ctx = SafetyContext.build(home)

    threshold_bytes = threshold_mb * 1024 * 1024
    days: int | None = None
    if age and age != "all":
        days = AGE_DAYS.get(age)

    now = time.time() if now is None else now
    items: list[Item] = []
    scanned = 0
    denied = ctx.denied
    home_dev = os.lstat(home).st_dev

    def is_denied(path: str) -> bool:
        return any(_within(path, d) for d in denied)

    stack = [home]
    while stack:
        current = stack.pop()
        if cancel is not None and cancel.is_set():
            break
        if is_denied(current):
            continue
        try:
            it = os.scandir(current)
        except OSError:
            continue
        with it:
            for entry in it:
                if cancel is not None and cancel.is_set():
                    break
                path = entry.path
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                mode = st.st_mode
                if stat.S_ISDIR(mode):
                    if st.st_dev != home_dev:
                        continue
                    if not is_denied(path):
                        stack.append(path)
                elif stat.S_ISREG(mode):
                    if st.st_size < threshold_bytes:
                        continue
                    if days is not None and (now - st.st_mtime) / SECONDS_PER_DAY < days:
                        continue
                    scanned += 1
                    size = disk_bytes(st)
                    items.append(Item(
                        path=path, size=size, mtime=st.st_mtime, kind="file",
                        rule_id="bigfiles", scope_root=home, root=home,
                        tags=("büyük dosya",),
                    ))
                    if progress is not None:
                        total = sum(i.size for i in items)
                        progress("bigfiles", scanned, total)

    items.sort(key=lambda i: i.size, reverse=True)
    return items
