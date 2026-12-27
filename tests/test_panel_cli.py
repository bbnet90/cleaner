import json

from supurge import __version__
from supurge.__main__ import main


def test_panel_describe(capsys):
    assert main(["panel", "--describe"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {"format": 1, "id": "cleaner", "version": __version__, "kind": "command",
                    "title": "Süpürge", "panel": ["supurge", "panel"], "open": ["supurge", "ui"],
                    "list": ["supurge", "items"]}
    assert data["panel"][0] == data["open"][0] == data["list"][0] == "supurge"


def test_panel_is_bounded(monkeypatch, capsys):
    from supurge.app import cli
    class Report:
        selected_rules = 1
        selected_bytes = 0
        needs_sudo = True
        open_incomplete = True
    monkeypatch.setattr(cli, "_current_report", lambda: (Report(), "/tmp"))
    assert main(["panel"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["lines"]) <= 100


def test_items_is_bounded(monkeypatch, capsys):
    from types import SimpleNamespace
    from supurge.app import cli
    items = [SimpleNamespace(path=f"/tmp/{i}", size=500-i) for i in range(505)]
    report = SimpleNamespace(rules=[SimpleNamespace(items=items)], bigfiles=[])
    monkeypatch.setattr(cli, "_current_report", lambda: (report, "/tmp"))
    assert main(["items"]) == 0
    rows = json.loads(capsys.readouterr().out)["rows"]
    assert len(rows) == 499
    assert rows[-1]["text"] == "… ve 7 öğe daha"


def test_panel_json_is_ascii(monkeypatch, capsys):
    """UTF-8 olmayan bir terminalde de yazdırılabilmeli."""
    from types import SimpleNamespace
    from supurge.app import cli
    report = SimpleNamespace(selected_rules=1, selected_bytes=0, needs_sudo=True, open_incomplete=True,
                             rules=[SimpleNamespace(items=[SimpleNamespace(path="/tmp/ş", size=1)])])
    monkeypatch.setattr(cli, "_current_report", lambda: (report, "/home/x"))
    for args in (["panel", "--describe"], ["panel"], ["items"]):
        assert main(args) == 0
        assert capsys.readouterr().out.isascii()


def test_panel_prints_rule_warnings(monkeypatch, capsys):
    from types import SimpleNamespace
    from supurge.app import cli
    loaded = SimpleNamespace(rules=[], never_touch=[], warnings=["bozuk kural"])
    monkeypatch.setattr(cli, "load_rules", lambda *a: loaded)
    monkeypatch.setattr(cli, "take_snapshot", lambda: None)
    for args in (["panel"], ["items"]):
        assert main(args) == 0
        out = capsys.readouterr()
        json.loads(out.out)
        assert "bozuk kural" in out.err
