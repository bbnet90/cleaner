import os
import stat

import pytest

from supurge.core.models import TrashRecord
from supurge.core.runlog import (
    RunLog, RunLogError, list_runs, prune_runs, read_events, trash_records,
)


def test_olusturma_ve_yazma(tmp_path):
    with RunLog.create(tmp_path / "state") as log:
        log.write({"type": "deneme", "x": 1}, sync=True)
        path = log.path
    assert path.parent == tmp_path / "state" / "runs" and path.suffix == ".jsonl"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    events = read_events(path)
    assert [e["type"] for e in events] == ["log_start", "deneme"]
    assert events[1]["x"] == 1 and "t" in events[1]


def test_yazilamayan_gunluk_hata_verir(tmp_path):
    bir_dosya = tmp_path / "dosya"
    bir_dosya.write_text("x")
    with pytest.raises(RunLogError):
        RunLog.create(bir_dosya)


def test_ayni_saniyede_iki_gunluk_cakismaz(tmp_path):
    a = RunLog.create(tmp_path, now=1_800_000_000)
    b = RunLog.create(tmp_path, now=1_800_000_000)
    assert a.path != b.path
    a.close()
    b.close()


def test_eski_gunlukler_temizlenir(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    for n in range(1, 6):
        (runs / f"2026010{n}-000000-1.jsonl").write_text("{}\n")
    (runs / "baska.txt").write_text("x")
    assert prune_runs(tmp_path, keep=2) == 3
    assert [p.name for p in list_runs(tmp_path)] == ["20260104-000000-1.jsonl", "20260105-000000-1.jsonl"]
    assert (runs / "baska.txt").exists()


def test_list_ve_prune_olmayan_klasor(tmp_path):
    assert list_runs(tmp_path / "yok") == []
    assert prune_runs(tmp_path / "yok") == 0


def test_bozuk_satirlar_atlanir(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_text('{"type": "a"}\nBOZUK\n{"type": "b"}\n')
    assert [e["type"] for e in read_events(p)] == ["a", "b"]
    assert read_events(tmp_path / "yok.jsonl") == []


def test_trash_kayitlari_okunur():
    events = [
        {"type": "skip", "path": "/x"},
        {"type": "trash_move", "original": "/h/a", "trashed_name": "a", "trashed_path": "/t/files/a",
         "info_path": "/t/info/a.trashinfo", "scope_root": "/h"},
    ]
    assert trash_records(events) == [TrashRecord("/h/a", "a", "/t/files/a", "/t/info/a.trashinfo", "/h")]
