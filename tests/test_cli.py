import shutil
import tempfile
from pathlib import Path

import pytest

from supurge.__main__ import main


@pytest.fixture
def home_disinda_tmp():
    """Ev klasörü /tmp altında olamaz (kural yolu /tmp, korumalı klasörleri kapsar).
    Bu yüzden sahte ev, gerçek ev klasörünün altında geçici olarak oluşturulur."""
    d = Path(tempfile.mkdtemp(dir=Path.home(), prefix=".supurge-test-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_report_komutu_calisir_ve_dosyalara_dokunmaz(home_disinda_tmp, monkeypatch, capsys):
    home = home_disinda_tmp / "home"
    cache = home / ".cache" / "pip"
    cache.mkdir(parents=True)
    f = cache / "paket.whl"
    f.write_bytes(b"x" * 20000)
    monkeypatch.setenv("HOME", str(home))
    assert main(["report", "--max-items", "5", "--rules", str(home_disinda_tmp / "yok.toml")]) == 0
    out = capsys.readouterr().out
    assert "hiçbir şey silinmedi" in out
    assert "pip önbelleği" in out and "~/.cache/pip/paket.whl" in out
    assert f.exists()


def test_gecersiz_yas_secimi(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["report", "--age", "tmp=5y"]) == 2
    assert "Geçersiz yaş" in capsys.readouterr().err


def test_komutsuz_calisinca_arayuzu_acar(monkeypatch):
    from supurge.ui import app

    calls = []
    monkeypatch.setattr(app, "run", lambda: calls.append(True))
    assert main([]) == 0
    assert calls == [True]


def test_ui_alt_komutu_arayuzu_acar(monkeypatch):
    from supurge.ui import app

    calls = []
    monkeypatch.setattr(app, "run", lambda: calls.append(True))
    assert main(["ui"]) == 0
    assert calls == [True]
