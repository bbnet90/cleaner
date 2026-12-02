import os
import stat
from datetime import datetime

import pytest

from supurge.core.age import (
    age_days, is_older_than, newest_mtime, parse_trashinfo, trash_age_days,
)

NOW = 1_800_000_000.0
DAY = 86400


def touch(path, age_seconds):
    path.write_text("x") if not path.exists() else None
    os.utime(path, (NOW - age_seconds, NOW - age_seconds))


def test_dosya_yasi(tmp_path):
    f = tmp_path / "a"
    touch(f, 10 * DAY)
    assert age_days(str(f), NOW) == pytest.approx(10.0)


def test_sinir_tam_7_gun_eski_sayilir(tmp_path):
    f = tmp_path / "a"
    touch(f, 7 * DAY)
    assert is_older_than(str(f), 7, NOW)


def test_sinir_7_gun_eksi_bir_saniye_eski_degil(tmp_path):
    f = tmp_path / "a"
    touch(f, 7 * DAY - 1)
    assert not is_older_than(str(f), 7, NOW)


def test_klasor_icindeki_en_yeni_dosyaya_bakilir(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    old = d / "old"
    new = d / "sub" / "new"
    (d / "sub").mkdir()
    touch(old, 100 * DAY)
    touch(new, 1 * DAY)
    os.utime(d / "sub", (NOW - 200 * DAY, NOW - 200 * DAY))
    os.utime(d, (NOW - 300 * DAY, NOW - 300 * DAY))
    assert age_days(str(d), NOW) == pytest.approx(1.0)
    assert not is_older_than(str(d), 7, NOW)


def test_olmayan_yol_none_doner_ve_silinmez(tmp_path):
    p = str(tmp_path / "yok")
    assert newest_mtime(p) is None
    assert age_days(p, NOW) is None
    assert not is_older_than(p, 0, NOW)


@pytest.mark.skipif(os.geteuid() == 0, reason="root izin kısıtlarını aşar")
def test_okunamayan_alt_klasor_yasi_bilinmiyor(tmp_path):
    d = tmp_path / "d"
    sub = d / "locked"
    sub.mkdir(parents=True)
    sub.chmod(0)
    try:
        assert newest_mtime(str(d)) is None
    finally:
        sub.chmod(stat.S_IRWXU)


def test_trashinfo_ayristirma():
    text = "[Trash Info]\nPath=/x\nDeletionDate=2026-11-01T10:00:00\n"
    assert parse_trashinfo(text) == datetime(2026, 11, 1, 10, 0, 0)


@pytest.mark.parametrize("text", [
    "", "[Trash Info]\nPath=/x\n", "[Trash Info]\nDeletionDate=dün\n",
    "[Other]\nDeletionDate=2026-11-01T10:00:00\n",
])
def test_bozuk_trashinfo_none(text):
    assert parse_trashinfo(text) is None


def test_cop_kutusu_yasi_atilma_tarihinden(tmp_path):
    info = tmp_path / "a.trashinfo"
    info.write_text("[Trash Info]\nPath=/x\nDeletionDate=2026-11-01T10:00:00\n")
    now = datetime(2026, 12, 1, 10, 0, 0).timestamp()
    assert trash_age_days(str(info), now) == pytest.approx(30.0)


def test_cop_kutusu_eski_dosya_yeni_atilmis_ise_yeni(tmp_path):
    # Dosya 2 yıllık olsa bile dün atıldıysa yaşı 1 gündür.
    info = tmp_path / "a.trashinfo"
    info.write_text("[Trash Info]\nPath=/x\nDeletionDate=2026-11-30T10:00:00\n")
    now = datetime(2026, 12, 1, 10, 0, 0).timestamp()
    assert trash_age_days(str(info), now) == pytest.approx(1.0)


def test_trashinfo_yoksa_none(tmp_path):
    assert trash_age_days(str(tmp_path / "yok.trashinfo"), NOW) is None
