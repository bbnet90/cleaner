import subprocess

from supurge.core import sudo


def test_dogru_parola_stdin_ile_verilir_ve_cikti_toplanmaz(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(sudo.subprocess, "run", fake_run)
    result = sudo.verify_sudo_password("gizli-parola")

    assert result.authorized
    assert seen["argv"] == ["sudo", "-S", "-p", "", "-v"]
    assert seen["input"] == b"gizli-parola\n"
    assert seen["stdout"] is subprocess.DEVNULL
    assert seen["stderr"] is subprocess.DEVNULL
    assert "gizli-parola" not in repr(seen["argv"])


def test_yanlis_parola_reddedilir(monkeypatch):
    monkeypatch.setattr(
        sudo.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 1),
    )
    assert not sudo.verify_sudo_password("yanlis").authorized


def test_bos_ve_satir_kiricili_parola_subprocesse_gonderilmez(monkeypatch):
    called = []
    monkeypatch.setattr(sudo.subprocess, "run", lambda *a, **k: called.append(True))
    assert not sudo.verify_sudo_password("").authorized
    assert not sudo.verify_sudo_password("abc\nxyz").authorized
    assert not called


def test_sudo_bulunamazsa_guvenli_sonuc_doner(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(sudo.subprocess, "run", missing)
    result = sudo.verify_sudo_password("secret")
    assert not result.authorized
    assert "bulunamadı" in result.reason


def test_sudo_zaman_asimi_guvenli_sonuc_doner(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 10)

    monkeypatch.setattr(sudo.subprocess, "run", timeout)
    result = sudo.verify_sudo_password("secret")
    assert not result.authorized
    assert "zaman aşımı" in result.reason


def test_timestamp_kapatma_sudo_k_cagirir(monkeypatch):
    seen = []
    monkeypatch.setattr(sudo.subprocess, "run", lambda argv, **kwargs: seen.append((argv, kwargs)))
    sudo.revoke_sudo_timestamp()
    assert seen[0][0] == ["sudo", "-k"]
    assert seen[0][1]["stdin"] is subprocess.DEVNULL
