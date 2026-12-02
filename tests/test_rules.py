import pytest

from supurge.core.models import Method, Risk
from supurge.core.rules import DefaultRulesError, load_rules, parse_rule, RuleError
from supurge.core.safety import SafetyContext

HOME = "/home/testuser"


def write(tmp_path, text):
    p = tmp_path / "user_rules.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_varsayilan_kurallar_uyarisiz_yuklenir():
    r = load_rules(home=HOME)
    assert r.warnings == []
    ids = [x.id for x in r.rules]
    assert len(ids) == len(set(ids)) >= 15


def test_riskli_kurallar_varsayilan_kapali():
    for rule in load_rules(home=HOME).rules:
        if rule.risk is Risk.RISKY:
            assert rule.default is False, rule.id


def test_komut_kurallari_izinli_komutlarla_baslar():
    cmds = [r for r in load_rules(home=HOME).rules if r.method is Method.COMMAND]
    assert {c.id for c in cmds} >= {"dnf-cache", "journal", "flatpak-unused"}
    assert all(c.command[0] in {"dnf", "flatpak", "journalctl"} for c in cmds)
    assert next(c for c in cmds if c.id == "dnf-cache").needs_sudo


def test_yaslı_kurallarin_varsayilan_yasi_gecerli():
    for rule in load_rules(home=HOME).rules:
        if rule.age:
            assert rule.default_age in {"1w", "1m", "3m"}


def test_yollar_genisletilir():
    rule = next(r for r in load_rules(home=HOME).rules if r.id == "pip-cache")
    assert rule.paths == ("/home/testuser/.cache/pip",)


def test_kullanici_kurali_eklenir(tmp_path):
    p = write(tmp_path, '''
[[rule]]
id = "my-cache"
name = "Benim önbellek"
category = "Önbellek"
paths = ["~/.cache/mine"]
method = "delete"
default = true
''')
    r = load_rules(p, HOME)
    assert "my-cache" in [x.id for x in r.rules]
    assert r.warnings == []


def test_varsayilan_kimlik_yeniden_tanimlanamaz(tmp_path):
    p = write(tmp_path, '''
[[rule]]
id = "tmp"
name = "Kötü"
category = "x"
paths = ["~/.cache/z"]
method = "delete"
''')
    r = load_rules(p, HOME)
    assert sum(1 for x in r.rules if x.id == "tmp") == 1
    assert any("zaten var" in w for w in r.warnings)


def test_tehlikeli_yollu_kullanici_kurali_atlanir_digerleri_yuklenir(tmp_path):
    p = write(tmp_path, '''
[[rule]]
id = "kotu"
name = "Kötü"
category = "x"
paths = ["~"]
method = "delete"

[[rule]]
id = "iyi"
name = "İyi"
category = "x"
paths = ["~/.cache/iyi"]
method = "delete"
''')
    r = load_rules(p, HOME)
    ids = [x.id for x in r.rules]
    assert "kotu" not in ids and "iyi" in ids
    assert any("kotu" in w and "reddedildi" in w for w in r.warnings)


def test_izinsiz_komut_reddedilir(tmp_path):
    p = write(tmp_path, '''
[[rule]]
id = "rmrf"
name = "x"
category = "x"
method = "command"
command = ["rm", "-rf", "/"]
''')
    r = load_rules(p, HOME)
    assert "rmrf" not in [x.id for x in r.rules]
    assert any("komuta izin yok" in w for w in r.warnings)


def test_days_yer_tutucusu_age_ister():
    ctx = SafetyContext.build(HOME)
    raw = {"id": "j", "name": "j", "category": "c", "method": "command",
           "command": ["journalctl", "--vacuum-time={days}d"]}
    with pytest.raises(RuleError):
        parse_rule(raw, ctx)
    rule, _ = parse_rule({**raw, "age": True}, ctx)
    assert rule.default_age == "1m"


def test_bilinmeyen_yer_tutucu_reddedilir():
    ctx = SafetyContext.build(HOME)
    raw = {"id": "j", "name": "j", "category": "c", "method": "command",
           "command": ["dnf", "{evil}"], "age": True}
    with pytest.raises(RuleError):
        parse_rule(raw, ctx)


def test_riskli_kural_varsayilan_true_ise_kapatilir():
    ctx = SafetyContext.build(HOME)
    raw = {"id": "r", "name": "r", "category": "c", "method": "delete",
           "paths": ["~/.cache/x"], "risk": "risky", "default": True}
    rule, warns = parse_rule(raw, ctx)
    assert rule.default is False and warns


def test_bilinmeyen_alan_uyari_uretir():
    ctx = SafetyContext.build(HOME)
    raw = {"id": "r", "name": "r", "category": "c", "method": "delete",
           "paths": ["~/.cache/x"], "pathz": []}
    _, warns = parse_rule(raw, ctx)
    assert any("pathz" in w for w in warns)


def test_yolsuz_delete_kurali_reddedilir():
    ctx = SafetyContext.build(HOME)
    with pytest.raises(RuleError):
        parse_rule({"id": "r", "name": "r", "category": "c", "method": "delete"}, ctx)


def test_needs_sudo_yalniz_komut_kuralinda():
    ctx = SafetyContext.build(HOME)
    raw = {"id": "r", "name": "r", "category": "c", "method": "delete",
           "paths": ["~/.cache/x"], "needs_sudo": True}
    with pytest.raises(RuleError):
        parse_rule(raw, ctx)


def test_never_touch_kurali_dusurur(tmp_path):
    p = write(tmp_path, 'never_touch = ["~/.cache/pip"]\n')
    r = load_rules(p, HOME)
    assert "pip-cache" not in [x.id for x in r.rules]
    assert any("pip-cache" in w and "koruma" in w for w in r.warnings)
    assert r.never_touch == ("/home/testuser/.cache/pip",)


def test_disable_varsayilani_gizler(tmp_path):
    p = write(tmp_path, 'disable = ["npm-cache"]\n')
    assert "npm-cache" not in [x.id for x in load_rules(p, HOME).rules]


def test_bozuk_toml_uyari_verir_varsayilanlar_yuklenir(tmp_path):
    p = write(tmp_path, "bu = [ gecersiz toml")
    r = load_rules(p, HOME)
    assert len(r.rules) >= 15
    assert any("okunamadı" in w for w in r.warnings)


def test_olmayan_kullanici_dosyasi_sorun_degil(tmp_path):
    r = load_rules(tmp_path / "yok.toml", HOME)
    assert r.warnings == []


def test_bozuk_never_touch_girdisi_uyari(tmp_path):
    p = write(tmp_path, 'never_touch = ["goreli/yol", "~/.cache/ok"]\n')
    r = load_rules(p, HOME)
    assert r.never_touch == ("/home/testuser/.cache/ok",)
    assert any("goreli/yol" in w for w in r.warnings)


def test_bozuk_varsayilan_dosya_hata_firlatir(monkeypatch):
    from supurge.core import rules as rules_mod
    monkeypatch.setattr(rules_mod, "_read_default_rules",
                        lambda: [{"id": "x", "name": "x", "category": "c", "method": "delete"}])
    with pytest.raises(DefaultRulesError):
        load_rules(home=HOME)
