import os

import pytest

from supurge.core.safety import SafetyContext, glob_prefix

HOME = "/home/testuser"
CTX = SafetyContext.build(HOME)


@pytest.mark.parametrize("raw", [
    "", "   ", "/", "~", "/home", "/home/testuser", "~/*", "~/.config", "/etc/passwd",
    "~/../x", "~root/x", "/var/cache", "foo/bar", "~/.ssh", "~/.ssh/keys", "/usr/bin",
    "/*", "~/.config/Code", "~/.config/Code/User/settings", "/tmp/../etc", "~/.mozilla",
])
def test_tehlikeli_kural_yollari_reddedilir(raw):
    assert not CTX.validate_rule_path(raw)


@pytest.mark.parametrize("raw", [
    "~/.cache/pip", "/tmp", "/var/tmp", "~/.var/app/*/cache", "~/Downloads",
    "~/.cache/*", "~/.config/Code/Cache", "~/.local/share/Trash",
])
def test_guvenli_kural_yollari_kabul_edilir(raw):
    assert CTX.validate_rule_path(raw)


def test_none_ve_sayi_reddedilir():
    assert not CTX.validate_rule_path(None)
    assert not CTX.validate_rule_path(42)


def test_nul_karakteri_reddedilir():
    assert not CTX.validate_rule_path("~/.cache/a\x00b")


def test_glob_prefix():
    assert glob_prefix("/home/u/.var/app/*/cache") == "/home/u/.var/app"
    assert glob_prefix("/*") == "/"
    assert glob_prefix("/tmp") == "/tmp"


def test_never_touch_kural_yolunu_reddeder():
    ctx = SafetyContext.build(HOME, [f"{HOME}/.cache/pip"])
    assert not ctx.validate_rule_path("~/.cache/pip")
    assert not ctx.validate_rule_path("~/.cache/pip/wheels")
    assert not ctx.validate_rule_path("~/.cache/pip/..")  # '..' reddi
    assert ctx.validate_rule_path("~/.cache/other")


# ---- eylem öncesi doğrulama (gerçek dosya sistemi, tmp_path içinde) ----

@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    scope = home / ".cache"
    (scope / "app").mkdir(parents=True)
    (scope / "app" / "a.txt").write_text("x")
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id").write_text("k")
    (home / "Documents").mkdir()
    (home / "Documents" / "big.iso").write_text("x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    return home, scope, outside


def test_normal_dosyaya_izin_var(env):
    home, scope, _ = env
    ctx = SafetyContext.build(str(home))
    assert ctx.check_action_path(str(scope / "app" / "a.txt"), str(scope))


def test_kural_kokune_dokunulamaz(env):
    home, scope, _ = env
    ctx = SafetyContext.build(str(home))
    assert not ctx.check_action_path(str(scope), str(scope))


def test_ev_klasorune_dokunulamaz(env):
    home, scope, _ = env
    ctx = SafetyContext.build(str(home))
    assert not ctx.check_action_path(str(home), str(home))


def test_kapsam_disi_yol_reddedilir(env):
    home, scope, outside = env
    ctx = SafetyContext.build(str(home))
    assert not ctx.check_action_path(str(outside / "secret.txt"), str(scope))


def test_nokta_nokta_reddedilir(env):
    home, scope, _ = env
    ctx = SafetyContext.build(str(home))
    assert not ctx.check_action_path(f"{scope}/app/../../.ssh/id", str(scope))


def test_baglanti_kendisi_silinebilir(env):
    home, scope, outside = env
    link = scope / "link"
    os.symlink(outside / "secret.txt", link)
    ctx = SafetyContext.build(str(home))
    assert ctx.check_action_path(str(link), str(scope))


def test_baglanti_uzerinden_disari_cikilamaz(env):
    home, scope, outside = env
    os.symlink(outside, scope / "dirlink")
    ctx = SafetyContext.build(str(home))
    verdict = ctx.check_action_path(str(scope / "dirlink" / "secret.txt"), str(scope))
    assert not verdict
    assert "sembolik" in verdict.reason


def test_yerlesik_korumali_klasor(env):
    home, _, _ = env
    ctx = SafetyContext.build(str(home))
    assert not ctx.check_action_path(str(home / ".ssh" / "id"), str(home))
    assert ctx.check_action_path(str(home / "Documents" / "big.iso"), str(home))


def test_never_touch_eylemde_reddedilir(env):
    home, scope, _ = env
    keep = scope / "app"
    ctx = SafetyContext.build(str(home), [str(keep)])
    assert not ctx.check_action_path(str(keep / "a.txt"), str(scope))


def test_kapsam_izinli_koklerin_disinda(tmp_path):
    ctx = SafetyContext.build("/home/testuser")
    assert not ctx.check_action_path("/etc/hosts", "/etc")
    assert not ctx.check_action_path("/usr/bin/ls", "/usr/bin")
