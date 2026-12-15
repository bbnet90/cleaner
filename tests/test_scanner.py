import os
import threading
from datetime import datetime

import pytest

from supurge.core import scanner
from supurge.core.models import Method, Rule
from supurge.core.safety import SafetyContext
from supurge.core.scanner import (
    render_command, resolve_roots, rule_available, scan_all, scan_bigfiles, scan_rule,
)

NOW = 1_800_000_000.0
DAY = 86400


def rule(**kw):
    base = dict(id="r", name="r", category="c", method=Method.DELETE)
    base.update(kw)
    return Rule(**base)


def write(path, size=100, age_days=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    t = NOW - age_days * DAY
    os.utime(path, (t, t))
    return path


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def ctx_for(home, never=()):
    return SafetyContext.build(str(home), never)


def test_dosyalar_ve_boyut_bulunur(home):
    root = home / ".cache" / "app"
    write(root / "a.bin", 5000)
    write(root / "sub" / "b.bin", 3000)
    r = rule(paths=(str(root),))
    res = scan_rule(r, ctx_for(home), now=NOW)
    assert sorted(os.path.basename(i.path) for i in res.items) == ["a.bin", "b.bin"]
    assert res.total_bytes == sum(i.size for i in res.items) >= 8000
    assert all(i.scope_root == str(root) and i.rule_id == "r" for i in res.items)


def test_yas_filtresi(home):
    root = home / "c"
    write(root / "eski", age_days=40)
    write(root / "orta", age_days=10)
    write(root / "yeni", age_days=1)
    r = rule(paths=(str(root),), age=True, default_age="1m")
    names = lambda res: sorted(os.path.basename(i.path) for i in res.items)
    assert names(scan_rule(r, ctx_for(home), now=NOW)) == ["eski"]
    assert names(scan_rule(r, ctx_for(home), age_choice="1w", now=NOW)) == ["eski", "orta"]
    assert names(scan_rule(r, ctx_for(home), age_choice="3m", now=NOW)) == []


def test_yas_kapaliysa_secim_yok_sayilir(home):
    root = home / "c"
    write(root / "yeni", age_days=0)
    res = scan_rule(rule(paths=(str(root),)), ctx_for(home), age_choice="3m", now=NOW)
    assert len(res.items) == 1


def test_gecersiz_yas_secimi_uyari_verir(home):
    root = home / "c"
    write(root / "eski", age_days=40)
    r = rule(paths=(str(root),), age=True, default_age="1m")
    res = scan_rule(r, ctx_for(home), age_choice="9x", now=NOW)
    assert any("geçersiz yaş" in w for w in res.warnings)
    assert len(res.items) == 1


def test_sembolik_baglantilar_takip_edilmez(home, tmp_path):
    outside = tmp_path / "outside"
    write(outside / "buyuk.bin", 100000)
    root = home / "c"
    write(root / "a")
    os.symlink(outside / "buyuk.bin", root / "dosya_link")
    os.symlink(outside, root / "klasor_link")
    res = scan_rule(rule(paths=(str(root),)), ctx_for(home), now=NOW)
    kinds = {os.path.basename(i.path): i.kind for i in res.items}
    assert kinds == {"a": "file", "dosya_link": "link", "klasor_link": "link"}
    assert res.total_bytes < 50000


def test_kok_sembolik_baglanti_atlanir(home, tmp_path):
    real = tmp_path / "gercek"
    write(real / "a")
    os.symlink(real, home / "kok")
    res = scan_rule(rule(paths=(str(home / "kok"),)), ctx_for(home), now=NOW)
    assert res.items == []
    assert any("sembolik" in w for w in res.warnings)


def test_exclude_ve_joker(home):
    base = home / ".cache"
    write(base / "a" / "x")
    write(base / "b" / "y")
    write(base / "mozilla" / "z")
    write(base / ".gizli" / "h")
    r = rule(paths=(str(base / "*"),), exclude=(str(base / "mozilla"),))
    res = scan_rule(r, ctx_for(home), now=NOW)
    assert sorted(os.path.basename(i.path) for i in res.items) == ["h", "x", "y"]
    assert all(i.scope_root == str(base) for i in res.items)


def test_joker_ortada(home):
    write(home / ".var" / "app" / "com.a" / "cache" / "x")
    write(home / ".var" / "app" / "com.a" / "data" / "kalsin")
    write(home / ".var" / "app" / "com.b" / "cache" / "y")
    r = rule(paths=(str(home / ".var" / "app" / "*" / "cache"),))
    res = scan_rule(r, ctx_for(home), now=NOW)
    assert sorted(os.path.basename(i.path) for i in res.items) == ["x", "y"]


def test_never_touch_atlanir(home):
    root = home / "c"
    write(root / "a")
    write(root / "keep" / "b")
    res = scan_rule(rule(paths=(str(root),)), ctx_for(home, [str(root / "keep")]), now=NOW)
    assert [os.path.basename(i.path) for i in res.items] == ["a"]


def test_yerlesik_korumali_klasor_atlanir(home):
    root = home / ".config"
    write(root / "Code" / "User" / "settings.json")
    write(root / "baska" / "x")
    res = scan_rule(rule(paths=(str(root),)), ctx_for(home), now=NOW)
    assert [os.path.basename(i.path) for i in res.items] == ["x"]


def test_ozel_dosyalar_atlanir(home):
    root = home / "c"
    write(root / "a")
    os.mkfifo(root / "boru")
    res = scan_rule(rule(paths=(str(root),)), ctx_for(home), now=NOW)
    assert [os.path.basename(i.path) for i in res.items] == ["a"]


def test_baska_kullanicinin_dosyalari_atlanir(home, monkeypatch):
    root = home / "c"
    write(root / "a")
    gercek_uid = os.getuid()
    monkeypatch.setattr(scanner.os, "getuid", lambda: gercek_uid + 12345)
    r = rule(paths=(str(root),), own_files_only=True)
    res = scan_rule(r, ctx_for(home), now=NOW)
    assert res.items == []
    assert any("başka kullanıcıya" in w for w in res.warnings)


def test_olmayan_yol_kullanilamaz_sayilir(home):
    r = rule(paths=(str(home / "yok"),))
    assert resolve_roots(r) == []
    assert not rule_available(r)
    assert scan_rule(r, ctx_for(home), now=NOW).items == []


def test_iptal(home):
    root = home / "c"
    write(root / "a")
    ev = threading.Event()
    ev.set()
    res = scan_rule(rule(paths=(str(root),)), ctx_for(home), now=NOW, cancel=ev)
    assert res.items == []
    assert any("iptal" in w for w in res.warnings)


def test_ilerleme_geri_cagrisi(home, monkeypatch):
    monkeypatch.setattr(scanner, "_PROGRESS_EVERY", 2)
    monkeypatch.setattr(scanner, "_PROGRESS_MIN_INTERVAL", 0)
    root = home / "c"
    for n in range(5):
        write(root / f"f{n}")
    calls = []
    scan_rule(rule(paths=(str(root),)), ctx_for(home), now=NOW,
              progress=lambda rid, n, b: calls.append((rid, n)))
    assert calls == [("r", 2), ("r", 4)]


# ---- çöp kutusu ----

def make_trash(home):
    trash = home / ".local" / "share" / "Trash"
    (trash / "files").mkdir(parents=True)
    (trash / "info").mkdir()
    return trash


def add_trash_item(trash, name, deleted, size=1000, as_dir=False):
    if as_dir:
        write(trash / "files" / name / "ic" / "dosya", size)
    else:
        write(trash / "files" / name, size)
    (trash / "info" / f"{name}.trashinfo").write_text(
        f"[Trash Info]\nPath=/x/{name}\nDeletionDate={deleted}\n")


def test_cop_kutusu_atilma_tarihine_gore(home):
    trash = make_trash(home)
    add_trash_item(trash, "eski", "2026-08-01T10:00:00")
    add_trash_item(trash, "yeni", "2026-11-25T10:00:00")
    add_trash_item(trash, "klasor", "2026-07-01T10:00:00", size=4000, as_dir=True)
    write(trash / "files" / "bilgisiz")  # .trashinfo yok
    now = datetime(2026, 12, 1, 10, 0).timestamp()
    r = rule(id="trash", method=Method.EMPTY_TRASH, paths=(str(trash),), age=True, default_age="3m")
    res = scan_rule(r, ctx_for(home), now=now)
    names = sorted(os.path.basename(i.path) for i in res.items)
    assert names == ["eski", "klasor"]
    klasor = next(i for i in res.items if i.path.endswith("klasor"))
    assert klasor.kind == "dir" and klasor.size >= 4000
    assert klasor.trash_info.endswith("klasor.trashinfo")
    assert klasor.scope_root == str(trash)
    assert any("atılma tarihi okunamadığı" in w for w in res.warnings)


def test_cop_kutusu_eski_dosya_yeni_atildiysa_alinmaz(home):
    trash = make_trash(home)
    add_trash_item(trash, "dun", "2026-11-30T10:00:00")
    os.utime(trash / "files" / "dun", (NOW - 900 * DAY, NOW - 900 * DAY))  # dosya çok eski
    now = datetime(2026, 12, 1, 10, 0).timestamp()
    r = rule(id="trash", method=Method.EMPTY_TRASH, paths=(str(trash),), age=True, default_age="3m")
    assert scan_rule(r, ctx_for(home), now=now).items == []


# ---- komut kuralları ----

def journal_rule():
    return rule(id="journal", method=Method.COMMAND, command=("journalctl", "--vacuum-time={days}d"),
                needs_sudo=True, age=True, default_age="1m")


def test_komut_onizlemesi_yasa_gore():
    r = journal_rule()
    assert render_command(r) == ("journalctl", "--vacuum-time=30d")
    assert render_command(r, "1w") == ("journalctl", "--vacuum-time=7d")
    assert render_command(r, "3m") == ("journalctl", "--vacuum-time=90d")


def test_komut_kurali_komut_yoksa_kullanilamaz(monkeypatch):
    monkeypatch.setattr(scanner.shutil, "which", lambda name: None)
    assert not rule_available(journal_rule())
    monkeypatch.setattr(scanner.shutil, "which", lambda name: "/usr/bin/" + name)
    assert rule_available(journal_rule())


def test_komut_boyut_tahmini(home, monkeypatch, tmp_path):
    d = tmp_path / "journal"
    write(d / "eski.journal", 8000, age_days=60)
    write(d / "yeni.journal", 8000, age_days=1)
    monkeypatch.setitem(scanner.COMMAND_ESTIMATE_DIRS, "journalctl", (str(d),))
    res = scan_rule(journal_rule(), ctx_for(home), now=NOW)
    assert res.command_preview == ("journalctl", "--vacuum-time=30d")
    assert res.size_known and 8000 <= res.total_bytes < 16000
    assert res.items == []


def test_komut_boyut_bilinmiyorsa_isaretlenir(home, monkeypatch, tmp_path):
    monkeypatch.setitem(scanner.COMMAND_ESTIMATE_DIRS, "journalctl", (str(tmp_path / "yok"),))
    res = scan_rule(journal_rule(), ctx_for(home), now=NOW)
    assert not res.size_known
    flat = rule(id="fp", method=Method.COMMAND, command=("flatpak", "uninstall", "--unused"))
    assert not scan_rule(flat, ctx_for(home), now=NOW).size_known


def test_yolsuz_rapor_kurali_boyut_bilinmiyor(home):
    r = rule(id="crash", method=Method.REPORT_ONLY)
    res = scan_rule(r, ctx_for(home), now=NOW)
    assert not res.size_known and res.items == []


def test_scan_all_kullanilamayanlari_atlar(home, monkeypatch):
    monkeypatch.setattr(scanner.shutil, "which", lambda name: None)
    root = home / "c"
    write(root / "a")
    rules = [rule(id="var", paths=(str(root),)), rule(id="yok", paths=(str(home / "yok"),)), journal_rule()]
    results = scan_all(rules, ctx_for(home), now=NOW)
    assert [r.rule_id for r in results] == ["var"]


def test_scan_all_yas_secimini_uygular(home):
    root = home / "c"
    write(root / "orta", age_days=10)
    r = rule(id="a", paths=(str(root),), age=True, default_age="1m")
    assert scan_all([r], ctx_for(home), now=NOW)[0].items == []
    assert len(scan_all([r], ctx_for(home), ages={"a": "1w"}, now=NOW)[0].items) == 1


# ---- büyük dosya taraması ----

def test_bigfile_bulunur(home):
    root = home / "b"
    root.mkdir()
    write(root / "buyuk.bin", size=2 * 1024 * 1024)  # 2 MB
    write(root / "kucuk.bin", size=100)               # 100 bytes
    items = scan_bigfiles(str(home), threshold_mb=1, ctx=ctx_for(home), now=NOW)
    paths = {i.path for i in items}
    assert str(root / "buyuk.bin") in paths
    assert str(root / "kucuk.bin") not in paths


def test_bigfile_esik_asaginda_atlanir(home):
    root = home / "b"
    root.mkdir()
    write(root / "kucuk.bin", size=100)
    items = scan_bigfiles(str(home), threshold_mb=1, ctx=ctx_for(home), now=NOW)
    assert items == []


def test_bigfile_yas_filtresi(home):
    root = home / "b"
    root.mkdir()
    write(root / "eski.bin", size=2 * 1024 * 1024, age_days=100)
    write(root / "yeni.bin", size=2 * 1024 * 1024, age_days=1)
    # 3m = 90 gün: yeni atlanir, eski kalir
    items = scan_bigfiles(str(home), threshold_mb=1, age="3m", ctx=ctx_for(home), now=NOW)
    assert len(items) == 1
    assert items[0].path == str(root / "eski.bin")


def test_bigfile_korumali_klasor_atlanir(home):
    root = home / "b"
    root.mkdir()
    write(root / "buyuk.bin", size=2 * 1024 * 1024)
    # .ssh korumali klasoru
    ssh = home / ".ssh"
    ssh.mkdir()
    write(ssh / "buyuk_key.bin", size=2 * 1024 * 1024)
    items = scan_bigfiles(str(home), threshold_mb=1, ctx=ctx_for(home), now=NOW)
    paths = {i.path for i in items}
    assert str(root / "buyuk.bin") in paths
    assert str(ssh / "buyuk_key.bin") not in paths


def test_bigfile_sembol_baglanti_takip_etmez(home):
    root = home / "b"
    root.mkdir()
    write(root / "buyuk.bin", size=2 * 1024 * 1024)
    link = home / "link.bin"
    os.symlink(str(root / "buyuk.bin"), str(link))
    items = scan_bigfiles(str(home), threshold_mb=1, ctx=ctx_for(home), now=NOW)
    paths = {i.path for i in items}
    assert str(root / "buyuk.bin") in paths
    assert str(link) not in paths


def test_bigfile_progress_geri_cagrisi(home, monkeypatch):
    monkeypatch.setattr(scanner, "_PROGRESS_EVERY", 1)
    root = home / "b"
    root.mkdir()
    write(root / "a.bin", size=2 * 1024 * 1024)
    write(root / "b.bin", size=2 * 1024 * 1024)
    calls = []
    scan_bigfiles(str(home), threshold_mb=1, ctx=ctx_for(home), now=NOW,
                  progress=lambda rid, n, b: calls.append((rid, n)))
    assert calls[0][0] == "bigfiles"
    assert calls[0][1] >= 1
