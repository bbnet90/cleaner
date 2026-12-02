import os
from types import SimpleNamespace

import psutil

from supurge.core import openfiles
from supurge.core.models import Item
from supurge.core.openfiles import (
    OpenFilesSnapshot, is_open, running_apps, split_open, take_snapshot,
)


def item(path):
    return Item(path=str(path), size=1, mtime=0.0, kind="file", rule_id="r")


def test_acik_dosya_yakalanir(tmp_path):
    f = tmp_path / "acik.txt"
    f.write_text("x")
    with open(f) as handle:  # noqa: F841
        snap = take_snapshot()
        assert is_open(str(f), snap)
    assert not is_open(str(f), take_snapshot())


def test_split_open(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("x")
    b.write_text("x")
    snap = OpenFilesSnapshot(frozenset({os.path.realpath(a)}), False, 0.0)
    free, busy = split_open([item(a), item(b)], snap)
    assert [i.path for i in busy] == [str(a)]
    assert [i.path for i in free] == [str(b)]


def test_baglanti_kendisi_acik_sayilmaz(tmp_path):
    target = tmp_path / "hedef"
    target.write_text("x")
    link = tmp_path / "baglanti"
    os.symlink(target, link)
    snap = OpenFilesSnapshot(frozenset({os.path.realpath(target)}), False, 0.0)
    assert not is_open(str(link), snap)
    assert is_open(str(target), snap)


def test_erisilemeyen_surec_eksik_isaretler(monkeypatch):
    class Boom:
        def open_files(self):
            raise psutil.AccessDenied(1)

    class Gone:
        def open_files(self):
            raise psutil.NoSuchProcess(2)

    monkeypatch.setattr(openfiles.psutil, "process_iter", lambda *a, **k: [Boom(), Gone()])
    snap = take_snapshot()
    assert snap.incomplete and snap.paths == frozenset()


def test_calisan_uygulamalar(monkeypatch):
    procs = [SimpleNamespace(info={"name": "Firefox"}), SimpleNamespace(info={"name": "firefox-bin"}),
             SimpleNamespace(info={"name": "python3"}), SimpleNamespace(info={"name": None})]
    monkeypatch.setattr(openfiles.psutil, "process_iter", lambda *a, **k: procs)
    assert running_apps(["firefox", "chrome"]) == ["firefox"]
    assert running_apps(["python"]) == []
    assert running_apps([]) == []


def test_kendi_surecimizi_buluruz():
    name = psutil.Process().name()
    assert running_apps([name]) == [name]
