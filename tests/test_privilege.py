import subprocess

from supurge.core import privilege


def test_dogru_parola_stdin_ile_gider_ve_bytearray_sifirlanir(monkeypatch):
    seen = {}
    password = bytearray(b"secret")
    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(privilege.subprocess, "run", fake_run)
    assert privilege.verify_password(password)
    assert password == bytearray(len(password))
    assert seen["argv"] == ["sudo", "-S", "-p", "", "-v"]
    assert seen["input"] == b"secret\n"
    assert seen["stdout"] is subprocess.DEVNULL
    assert seen["stderr"] is subprocess.DEVNULL
    assert seen["shell"] is False
    assert b"secret" not in repr(seen["argv"]).encode()


def test_yanlis_parola_false_ve_sifirlanir(monkeypatch):
    password = bytearray(b"wrong")
    monkeypatch.setattr(privilege.subprocess, "run",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1))
    assert not privilege.verify_password(password)
    assert password == bytearray(len(password))


def test_gecersiz_parola_subprocesse_gitmez(monkeypatch):
    calls = []
    monkeypatch.setattr(privilege.subprocess, "run", lambda *a, **k: calls.append(True))
    for value in (bytearray(), bytearray(b"a\n"), bytearray(b"a\x00"), bytearray(b"a\r")):
        assert not privilege.verify_password(value)
        assert not any(value)
    assert calls == []


def test_hata_mesajina_ve_ciktilara_parola_girmez(monkeypatch):
    password = bytearray(b"private")
    def fail(*args, **kwargs):
        raise OSError("private")
    monkeypatch.setattr(privilege.subprocess, "run", fail)
    assert not privilege.verify_password(password)
    assert password == bytearray(len(password))


def test_sudo_k_cagrilir(monkeypatch):
    calls = []
    monkeypatch.setattr(privilege.subprocess, "run", lambda argv, **kwargs:
        calls.append((argv, kwargs)))
    privilege.drop_privileges()
    assert calls[0][0] == ["sudo", "-k"]
    assert calls[0][1]["shell"] is False
