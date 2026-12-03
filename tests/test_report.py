from supurge.core.models import Item, Method, Risk, Rule, ScanResult
from supurge.core.openfiles import OpenFilesSnapshot
from supurge.core.report import build_report, format_report, format_size

MB = 1024 * 1024


def rule(rid, **kw):
    base = dict(id=rid, name=rid.upper(), category="Önbellek", method=Method.DELETE, default=True)
    base.update(kw)
    return Rule(**base)


def result(rid, sizes, **kw):
    items = [Item(path=f"/home/u/.cache/{rid}/f{n}", size=s, mtime=0.0, kind="file", rule_id=rid)
             for n, s in enumerate(sizes)]
    return ScanResult(rule_id=rid, items=items, total_bytes=sum(sizes), **kw)


def test_format_size():
    assert format_size(0) == "0 B"
    assert format_size(1536) == "1.5 KB"
    assert format_size(5 * 1024 ** 3) == "5.0 GB"
    assert format_size(10 * MB) == "10.0 MB"


def test_secim_ve_toplam():
    rules = [rule("a"), rule("b", default=False), rule("c", risk=Risk.RISKY)]
    results = [result("a", [MB, 2 * MB]), result("b", [4 * MB]), result("c", [8 * MB])]
    rep = build_report(rules, results)
    assert rep.selected_rules == 2 and rep.selected_bytes == 11 * MB and rep.selected_items == 3
    rep = build_report(rules, results, selected={"a", "b"})
    assert rep.selected_bytes == 7 * MB
    assert [r.selected for r in rep.rules] == [True, True, False]


def test_oge_boyuta_gore_siralanir():
    rep = build_report([rule("a")], [result("a", [MB, 5 * MB, 2 * MB])])
    assert [i.size for i in rep.rules[0].items] == [5 * MB, 2 * MB, MB]


def test_acik_dosyalar_toplamdan_dusulur():
    r = rule("tmp", skip_open_files=True)
    res = result("tmp", [MB, 2 * MB])
    snap = OpenFilesSnapshot(frozenset({res.items[1].path}), True, 0.0)
    rep = build_report([r], [res], open_snapshot=snap)
    rr = rep.rules[0]
    assert len(rr.items) == 1 and len(rr.skipped_open) == 1
    assert rr.total_bytes == MB and rep.selected_bytes == MB
    assert rep.open_incomplete


def test_acik_dosya_denetimi_yalniz_isteyen_kurala_uygulanir():
    r = rule("a", skip_open_files=False)
    res = result("a", [MB])
    snap = OpenFilesSnapshot(frozenset({res.items[0].path}), False, 0.0)
    assert len(build_report([r], [res], open_snapshot=snap).rules[0].items) == 1


def test_sudo_ve_bilinmeyen_boyut():
    r = rule("journal", method=Method.COMMAND, needs_sudo=True, command=("journalctl", "x"))
    res = ScanResult(rule_id="journal", size_known=False, command_preview=("journalctl", "--vacuum-time=30d"))
    rep = build_report([r], [res])
    assert rep.needs_sudo and rep.unknown_size_rules == 1


def test_yalnizca_rapor_kurali_toplama_girmez():
    r = rule("ollama", method=Method.REPORT_ONLY, default=True)
    rep = build_report([r], [result("ollama", [9 * MB])])
    assert rep.selected_bytes == 0 and rep.selected_rules == 0


def test_bilinmeyen_kural_sonucu_yok_sayilir():
    rep = build_report([rule("a")], [result("zzz", [MB])])
    assert rep.rules == []


def test_metin_raporu():
    rules = [
        rule("a", name="Tarayıcı önbelleği"),
        rule("h", name="HuggingFace", category="Dikkat", risk=Risk.RISKY, default=False,
             reason="Modelleri tekrar indirmek uzun sürer"),
        rule("j", name="Journal", category="Sistem", method=Method.COMMAND, needs_sudo=True,
             command=("journalctl", "x"), age=True, default_age="1m"),
    ]
    results = [
        result("a", [MB] * 12),
        result("h", [3 * MB]),
        ScanResult(rule_id="j", size_known=True, total_bytes=2 * MB,
                   command_preview=("journalctl", "--vacuum-time=30d"), notes=["boyut tahminidir"]),
    ]
    rep = build_report(rules, results, running={"a": ["firefox"]})
    text = format_report(rep, home="/home/u", max_items=3)
    assert "hiçbir şey silinmedi" in text
    assert "[x] Tarayıcı önbelleği" in text and "[ ] HuggingFace  [RİSKLİ]" in text
    assert "~/.cache/a/f0" in text and "ve 9 öğe daha" in text
    assert "Uyarı: firefox açık" in text
    assert "Komut: sudo journalctl --vacuum-time=30d" in text
    assert "1 aydan eski" in text and "Not: Modelleri tekrar" in text
    assert "sudo isteyen var" in text
    assert "== Önbellek ==" in text and "== Dikkat ==" in text and "== Sistem ==" in text


def test_cok_uyari_kisaltilir():
    res = result("a", [MB], warnings=[f"w{n}" for n in range(6)])
    text = format_report(build_report([rule("a")], [res]))
    assert "! w0" in text and "! w2" in text and "! w3" not in text and "ve 3 uyarı daha" in text
