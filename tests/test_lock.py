"""Aşama 3: tek kopya kilidi testleri."""

import os
import stat

import pytest

from supurge.core.lock import LockError, RunLock


def test_kilit_dosyasi_ozel_izinlerle_olusturulur(tmp_path):
    path = tmp_path / "state" / "lock"

    lock = RunLock(path)
    lock.acquire()
    try:
        assert path.exists()
        assert path.read_text(encoding="ascii") == str(os.getpid())
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) & 0o077 == 0
    finally:
        lock.release()


def test_ikinci_kopya_kilidi_alamaz_ve_pid_gosterir(tmp_path):
    path = tmp_path / "state" / "lock"
    first = RunLock(path)
    second = RunLock(path)
    first.acquire()
    try:
        with pytest.raises(LockError, match=f"pid {os.getpid()}"):
            second.acquire()
    finally:
        first.release()
        second.release()


def test_kilit_serbest_birakilinca_tekrar_alinabilir(tmp_path):
    path = tmp_path / "state" / "lock"
    first = RunLock(path)
    second = RunLock(path)

    first.acquire()
    first.release()
    second.acquire()
    second.release()


def test_context_manager_hata_durumunda_da_kilidi_birakir(tmp_path):
    path = tmp_path / "state" / "lock"
    lock = RunLock(path)

    with pytest.raises(RuntimeError, match="test"):
        with lock:
            raise RuntimeError("test")

    with RunLock(path):
        pass


def test_release_tekrar_cagrilabilir(tmp_path):
    lock = RunLock(tmp_path / "state" / "lock")
    lock.acquire()

    lock.release()
    lock.release()

