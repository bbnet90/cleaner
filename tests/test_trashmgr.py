import errno
import os

import pytest

from supurge.core import trashmgr
from supurge.core.trashmgr import (
    TrashError, TrashManager, default_trash_dir, read_original_path,
)


@pytest.fixture
def mgr(tmp_path):
    return TrashManager(tmp_path / "Trash")


def make(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_dosya_cop_kutusuna_gider_ve_kayit_yazilir(tmp_path, mgr):
    f = make(tmp_path / "klasör" / "küçük dosya %1.txt")
    rec = mgr.trash(str(f), scope_root=str(tmp_path), now=1_800_000_000)
    assert not f.exists()
    assert os.path.exists(rec.trashed_path) and rec.trashed_name == "küçük dosya %1.txt"
    text = open(rec.info_path, encoding="utf-8").read()
    assert text.startswith("[Trash Info]\nPath=") and "DeletionDate=20" in text
    assert "%25" in text  # yüzde işareti kodlanmış
    assert read_original_path(rec.info_path) == str(f)
    assert rec.scope_root == str(tmp_path)


def test_klasor_tasima(tmp_path, mgr):
    d = tmp_path / "d"
    make(d / "ic" / "a.txt")
    rec = mgr.trash(str(d))
    assert not d.exists() and os.path.isfile(os.path.join(rec.trashed_path, "ic", "a.txt"))


def test_ad_cakismasi_cozulur(tmp_path, mgr):
    a = make(tmp_path / "x" / "a.txt", "1")
    b = make(tmp_path / "y" / "a.txt", "2")
    r1, r2 = mgr.trash(str(a)), mgr.trash(str(b))
    assert r1.trashed_name == "a.txt" and r2.trashed_name == "a.txt.2"
    assert open(r1.trashed_path).read() == "1" and open(r2.trashed_path).read() == "2"
    assert os.path.exists(r1.info_path) and os.path.exists(r2.info_path)


def test_geri_al_gidis_donus(tmp_path, mgr):
    f = make(tmp_path / "a" / "b.txt", "veri")
    rec = mgr.trash(str(f))
    assert mgr.restore(rec) == str(f)
    assert f.read_text() == "veri"
    assert not os.path.exists(rec.info_path) and not os.path.exists(rec.trashed_path)


def test_geri_al_hedef_doluysa_reddeder(tmp_path, mgr):
    f = make(tmp_path / "a.txt", "eski")
    rec = mgr.trash(str(f))
    make(f, "yeni")
    with pytest.raises(TrashError, match="hedef zaten var"):
        mgr.restore(rec)
    assert f.read_text() == "yeni" and os.path.exists(rec.trashed_path)


def test_geri_al_eksik_klasoru_yeniden_olusturur(tmp_path, mgr):
    f = make(tmp_path / "a" / "b" / "c.txt")
    rec = mgr.trash(str(f))
    os.rmdir(tmp_path / "a" / "b")
    mgr.restore(rec)
    assert f.exists()


def test_geri_al_cop_kutusunda_yoksa(tmp_path, mgr):
    f = make(tmp_path / "a.txt")
    rec = mgr.trash(str(f))
    mgr.restore(rec)
    with pytest.raises(TrashError, match="çöp kutusunda yok"):
        mgr.restore(rec)


def test_farkli_disk_kopyalamaz_ve_kayit_birakmaz(tmp_path, mgr, monkeypatch):
    f = make(tmp_path / "a.txt")

    def boom(src, dst):
        raise OSError(errno.EXDEV, "cross-device")

    monkeypatch.setattr(trashmgr.os, "rename", boom)
    with pytest.raises(TrashError) as ei:
        mgr.trash(str(f))
    assert ei.value.cross_device
    assert f.exists()
    assert os.listdir(mgr.info) == [] and os.listdir(mgr.files) == []


def test_olmayan_ve_gecersiz_oge(tmp_path, mgr):
    with pytest.raises(TrashError):
        mgr.trash(str(tmp_path / "yok"))
    with pytest.raises(TrashError):
        mgr.trash("/")


def test_snapshot(tmp_path, mgr):
    assert mgr.snapshot().names == frozenset()
    mgr.trash(str(make(tmp_path / "a")))
    mgr.trash(str(make(tmp_path / "b")))
    snap = mgr.snapshot(now=5.0)
    assert snap.names == frozenset({"a", "b"}) and snap.taken_at == 5.0 and snap.trash_dir == mgr.dir


def test_remove_entry_dosya_klasor_baglanti(tmp_path, mgr):
    outside = make(tmp_path / "disarida" / "kalsin.txt")
    d = tmp_path / "d"
    make(d / "ic" / "a")
    os.symlink(outside, d / "link")
    r1 = mgr.trash(str(make(tmp_path / "f")))
    r2 = mgr.trash(str(d))
    mgr.remove_entry(r1.trashed_name)
    mgr.remove_entry(r2.trashed_name)
    assert os.listdir(mgr.files) == [] and os.listdir(mgr.info) == []
    assert outside.exists()  # bağlantı takip edilmedi


def test_remove_entry_olmayan_sorun_degil(mgr):
    mgr.remove_entry("yok")


@pytest.mark.parametrize("name", ["", ".", "..", "../x", "a/b", "a\x00b"])
def test_remove_entry_gecersiz_ad_reddedilir(mgr, name):
    with pytest.raises(TrashError):
        mgr.remove_entry(name)


def test_default_trash_dir():
    assert default_trash_dir("/home/u") == "/home/u/.local/share/Trash"
