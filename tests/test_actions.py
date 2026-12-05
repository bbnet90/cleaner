"""Aşama 3: plan ve güvenli eylem yürütme testleri."""

import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from supurge.core import actions
from supurge.core.actions import (
    CommandOutcome,
    PlanError,
    build_plan,
    execute_plan,
    run_command,
    undo_run,
    validate_plan,
)
from supurge.core.models import (
    Action,
    Item,
    Method,
    Plan,
    Rule,
)
from supurge.core.openfiles import OpenFilesSnapshot
from supurge.core.report import Report, RuleReport
from supurge.core.runlog import RunLog, RunLogError, read_events
from supurge.core.safety import SafetyContext
from supurge.core.trashmgr import TrashError, TrashManager


def make_rule(rule_id="r", method=Method.TRASH, **kwargs):
    return Rule(
        id=rule_id,
        name=rule_id,
        category="test",
        method=method,
        **kwargs,
    )


def make_item(path, scope, *, root=None, size=1, kind="file", rule_id="r"):
    return Item(
        path=str(path),
        size=size,
        mtime=0.0,
        kind=kind,
        rule_id=rule_id,
        scope_root=str(scope),
        root=str(root if root is not None else scope),
    )


def make_rule_report(rule, *, selected=True, items=None, age_choice=None, command=()):
    items = list(items or [])
    return RuleReport(
        rule=rule,
        selected=selected,
        age_choice=age_choice,
        items=items,
        skipped_open=[],
        total_bytes=sum(item.size for item in items),
        size_known=True,
        warnings=[],
        notes=[],
        command_preview=tuple(command),
        running_apps=[],
    )


def make_log(tmp_path):
    return RunLog.create(tmp_path / "state", now=1_800_000_000)


def make_file(path, content="data"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_plan_secilmemis_ve_sadece_raporlanan_kurallari_atlar(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    item = make_item(root / "a", root)
    selected = make_rule_report(make_rule("selected"), items=[item])
    not_selected = make_rule_report(make_rule("off"), selected=False, items=[item])
    report_only = make_rule_report(
        make_rule("report", Method.REPORT_ONLY), items=[item]
    )

    plan = build_plan(Report(rules=[selected, not_selected, report_only]))

    assert len(plan.actions) == 1
    assert plan.actions[0].rule_id == "selected"


def test_plan_ayni_kapsam_ve_kökü_gruplar(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    a = make_item(root / "a", root, size=2)
    b = make_item(root / "b", root, size=3)

    plan = build_plan(Report(rules=[make_rule_report(make_rule(), items=[a, b])]))

    assert len(plan.actions) == 1
    assert plan.actions[0].targets == (str(root / "a"), str(root / "b"))


def test_plan_farkli_kokleri_ayri_tutar(tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    items = [make_item(first / "a", tmp_path, root=first),
             make_item(second / "b", tmp_path, root=second)]

    plan = build_plan(Report(rules=[make_rule_report(make_rule(), items=items)]))

    assert len(plan.actions) == 2
    assert {action.root for action in plan.actions} == {str(first), str(second)}


def test_plan_eylem_sirasi_sabit(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    rules = [
        make_rule_report(
            make_rule("empty", Method.EMPTY_TRASH),
            items=[make_item(root / "empty", root, rule_id="empty")],
        ),
        make_rule_report(
            make_rule("command", Method.COMMAND),
            command=("dnf", "clean", "all"),
        ),
        make_rule_report(
            make_rule("trash", Method.TRASH),
            items=[make_item(root / "trash", root, rule_id="trash")],
        ),
        make_rule_report(
            make_rule("delete", Method.DELETE),
            items=[make_item(root / "delete", root, rule_id="delete")],
        ),
    ]

    plan = build_plan(Report(rules=rules))

    assert [action.kind for action in plan.actions] == [
        Method.DELETE, Method.TRASH, Method.COMMAND, Method.EMPTY_TRASH
    ]


def test_plan_yas_esigini_gune_cevirir(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    item = make_item(root / "a", root)
    rr = make_rule_report(make_rule(age=True), items=[item], age_choice="3m")

    plan = build_plan(Report(rules=[rr]))

    assert plan.actions[0].min_age_days == 90.0


def test_plan_sudo_kurallarini_istege_bagli_dislar():
    rule = make_rule("system", Method.COMMAND, needs_sudo=True)
    rr = make_rule_report(rule, command=("dnf", "clean", "all"))

    assert build_plan(Report(rules=[rr])).actions
    assert build_plan(Report(rules=[rr]), exclude_sudo=True).actions == ()


def test_plan_komut_onizlemesi_yoksa_komut_eklemez():
    rr = make_rule_report(make_rule("command", Method.COMMAND, needs_sudo=True))

    assert build_plan(Report(rules=[rr])).actions == ()


def test_plan_kapsam_koku_olmayan_oge_reddedilir(tmp_path):
    item = Item(str(tmp_path / "a"), 1, 0.0, "file", "r")

    with pytest.raises(PlanError, match="kapsam kökü"):
        build_plan(Report(rules=[make_rule_report(make_rule(), items=[item])]))


@pytest.mark.parametrize(
    "action, message",
    [
        (Action(Method.COMMAND, "bad", command=("bash", "-c", "rm -rf /")), "komuta izin yok"),
        (Action(Method.COMMAND, "empty", command=()), "komuta izin yok"),
        (Action(Method.TRASH, "no-scope", targets=("/tmp/a",)), "kapsam kökü"),
        (Action(Method.REPORT_ONLY, "report"), "çalıştırılamayan"),
    ],
)
def test_gecersiz_plan_eylemleri_reddedilir(action, message):
    with pytest.raises(PlanError, match=message):
        validate_plan(Plan((action,)))


def test_run_command_kabuksuz_ve_sudo_n_kullanir(monkeypatch):
    called = {}

    def fake_run(argv, **kwargs):
        called["argv"] = argv
        called.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="çıktı", stderr="")

    monkeypatch.setattr(actions.subprocess, "run", fake_run)

    result = run_command(("dnf", "clean", "all"), needs_sudo=True, sudo_authorized=True)

    assert result == CommandOutcome(0, "çıktı")
    assert called["argv"] == ["sudo", "-n", "dnf", "clean", "all"]
    assert called["stdin"] is actions.subprocess.DEVNULL
    assert called["capture_output"] is True
    assert called["text"] is True
    assert called["check"] is False
    assert called["shell"] is False
    assert isinstance(called["argv"], tuple)


@pytest.mark.parametrize(
    "error, expected",
    [
        (FileNotFoundError(), 127),
        (actions.subprocess.TimeoutExpired(["dnf"], 1), 124),
        (OSError("işletim sistemi hatası"), 126),
    ],
)
def test_run_command_hatalari_sonuca_donusturur(monkeypatch, error, expected):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(actions.subprocess, "run", fail)

    assert run_command(("dnf", "clean"), False).returncode == expected


def test_execute_delete_dosyayi_siler_ve_bos_alt_klasoru_temizler(tmp_path):
    root = tmp_path / "cache"
    file = make_file(root / "nested" / "a.txt")
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.DELETE, "r", (str(file),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)
        log_path = log.path

    assert summary.done == 1
    assert summary.freed_bytes > 0
    assert not file.exists()
    assert not (root / "nested").exists()
    assert root.exists()
    assert [e["type"] for e in read_events(log_path)][-1] == "run_end"


def test_execute_delete_sembolik_baglantinin_kendisini_siler(tmp_path):
    root = tmp_path / "cache"
    root.mkdir()
    outside = make_file(tmp_path / "outside.txt")
    link = root / "link"
    link.symlink_to(outside)
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.DELETE, "r", (str(link),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)

    assert summary.done == 1
    assert not link.is_symlink()
    assert outside.read_text(encoding="utf-8") == "data"


def test_execute_delete_klasoru_dogrudan_silmez(tmp_path):
    root = tmp_path / "cache"
    directory = root / "nested"
    directory.mkdir(parents=True)
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.DELETE, "r", (str(directory),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)

    assert summary.done == 0
    assert summary.skipped_count == 1
    assert directory.is_dir()


def test_execute_delete_ozel_dosyayi_atlar(tmp_path):
    root = tmp_path / "cache"
    root.mkdir()
    fifo = root / "pipe"
    os.mkfifo(fifo)
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.DELETE, "r", (str(fifo),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)

    assert summary.skipped_count == 1
    assert fifo.exists()


def test_execute_delete_olmayan_dosyayi_atlar(tmp_path):
    root = tmp_path / "cache"
    root.mkdir()
    missing = root / "missing"
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.DELETE, "r", (str(missing),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)

    assert summary.skipped_count == 1
    assert summary.results[0].skipped[0].reason == "yok"


def test_execute_delete_kapsam_disindaki_yolu_atlar(tmp_path):
    root = tmp_path / "cache"
    root.mkdir()
    outside = make_file(tmp_path / "outside.txt")
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.DELETE, "r", (str(outside),), str(root), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)

    assert summary.skipped_count == 1
    assert outside.exists()


def test_execute_delete_acik_dosyayi_atlar(tmp_path):
    root = tmp_path / "cache"
    file = make_file(root / "open.txt")
    ctx = SafetyContext.build(str(tmp_path))
    snapshot = OpenFilesSnapshot(frozenset({str(file.resolve())}), False, 1.0)
    action = Action(
        Method.DELETE, "r", (str(file),), str(tmp_path), str(root), skip_open_files=True
    )

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), ctx, log, open_snapshot=snapshot, now=1_800_000_000
        )

    assert summary.skipped_count == 1
    assert summary.results[0].skipped[0].reason == "açık"
    assert file.exists()


def test_execute_delete_yasi_yeterli_olmayan_dosyayi_atlar(tmp_path):
    root = tmp_path / "cache"
    file = make_file(root / "new.txt")
    now = 1_800_000_000
    os.utime(file, (now, now))
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(
        Method.DELETE, "r", (str(file),), str(tmp_path), str(root), min_age_days=7
    )

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=now)

    assert summary.skipped_count == 1
    assert summary.results[0].skipped[0].reason == "tarama sonrası değişmiş"
    assert file.exists()


def test_execute_delete_baska_kullaniciya_ait_dosyayi_atlar(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    file = make_file(root / "owned.txt")
    real_uid = os.stat(file).st_uid
    monkeypatch.setattr(actions.os, "getuid", lambda: real_uid + 1)
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(
        Method.DELETE, "r", (str(file),), str(tmp_path), str(root), own_files_only=True
    )

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, now=1_800_000_000)

    assert summary.skipped_count == 1
    assert summary.results[0].skipped[0].reason == "başka kullanıcıya ait"
    assert file.exists()


def test_execute_trash_tasima_ve_geri_alma(tmp_path):
    root = tmp_path / "source"
    file = make_file(root / "a.txt")
    mgr = TrashManager(tmp_path / "Trash")
    ctx = SafetyContext.build(str(tmp_path))
    action = Action(Method.TRASH, "r", (str(file),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), ctx, log, trash=mgr, now=1_800_000_000)
        log_path = log.path

    assert summary.done == 1
    assert summary.moved_bytes > 0
    assert not file.exists()
    assert len(summary.results[0].trash_moves) == 1
    undo = undo_run(str(log_path), ctx, mgr)
    assert undo.restored == 1
    assert file.read_text(encoding="utf-8") == "data"


def test_execute_trash_farkli_disk_hatasini_atlar(tmp_path, monkeypatch):
    root = tmp_path / "source"
    file = make_file(root / "a.txt")
    mgr = TrashManager(tmp_path / "Trash")

    def cross_device(*args, **kwargs):
        raise TrashError("farklı disk", cross_device=True)

    monkeypatch.setattr(mgr, "trash", cross_device)
    action = Action(Method.TRASH, "r", (str(file),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            trash=mgr, now=1_800_000_000
        )

    assert summary.skipped_count == 1
    assert summary.error_count == 0
    assert file.exists()


def test_execute_trash_diger_hatalari_hata_sayar(tmp_path, monkeypatch):
    root = tmp_path / "source"
    file = make_file(root / "a.txt")
    mgr = TrashManager(tmp_path / "Trash")

    def fail(*args, **kwargs):
        raise TrashError("izin yok")

    monkeypatch.setattr(mgr, "trash", fail)
    action = Action(Method.TRASH, "r", (str(file),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            trash=mgr, now=1_800_000_000
        )

    assert summary.error_count == 1
    assert file.exists()


def test_execute_empty_trash_yalnizca_baslangic_snapshotini_siler(tmp_path, monkeypatch):
    mgr = TrashManager(tmp_path / "Trash")
    first = make_file(tmp_path / "first.txt")
    record = mgr.trash(str(first), scope_root=str(tmp_path), now=1_800_000_000)
    old_path = Path(record.trashed_path)
    late_path = Path(mgr.files) / "late.txt"
    original_snapshot = mgr.snapshot

    def snapshot_then_add(now=None):
        snapshot = original_snapshot(now)
        late_path.write_text("sonradan geldi", encoding="utf-8")
        return snapshot

    monkeypatch.setattr(mgr, "snapshot", snapshot_then_add)
    action = Action(
        Method.EMPTY_TRASH,
        "empty",
        (str(old_path), str(late_path)),
        str(tmp_path),
        str(tmp_path),
    )

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            trash=mgr, now=1_800_000_000
        )

    assert summary.done == 1
    assert summary.skipped_count == 1
    assert not old_path.exists()
    assert late_path.exists()
    assert summary.results[0].skipped[0].reason == "çalışma başında çöp kutusunda değildi"


def test_execute_command_sahte_calistirici_ile_calistirir(tmp_path):
    calls = []

    def runner(argv, needs_sudo):
        calls.append((argv, needs_sudo))
        return CommandOutcome(0, "ok")

    action = Action(Method.COMMAND, "dnf", command=("dnf", "clean", "all"), needs_sudo=True)

    with make_log(tmp_path) as log:
        summary = execute_plan(Plan((action,)), SafetyContext.build(str(tmp_path)), log,
                               command_runner=runner, now=1_800_000_000, sudo_authorized=True)

    assert calls == [(("dnf", "clean", "all"), True)]
    assert summary.done == 1
    assert summary.error_count == 0


def test_execute_command_basarisiz_sonucu_hata_sayar(tmp_path):
    action = Action(Method.COMMAND, "dnf", command=("dnf", "clean", "all"))

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            command_runner=lambda *_: CommandOutcome(1, "başarısız"), now=1_800_000_000
        )

    assert summary.error_count == 1
    assert "çıkış kodu 1" in summary.results[0].errors[0].reason


def test_execute_cancel_isaretlenmisse_komut_calistirilmaz(tmp_path):
    cancel = threading.Event()
    cancel.set()
    called = []
    action = Action(Method.COMMAND, "dnf", command=("dnf", "clean"))

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            command_runner=lambda *_: called.append(True) or CommandOutcome(0),
            cancel=cancel, now=1_800_000_000
        )

    assert called == []
    assert summary.cancelled
    assert summary.skipped_count == 1


def test_execute_cancel_kalan_dosyalari_atlar(tmp_path):
    root = tmp_path / "cache"
    first = make_file(root / "a")
    second = make_file(root / "b")
    cancel = threading.Event()
    cancel.set()
    action = Action(
        Method.DELETE, "r", (str(first), str(second)), str(tmp_path), str(root)
    )

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            cancel=cancel, now=1_800_000_000
        )

    assert summary.skipped_count == 2
    assert first.exists() and second.exists()


def test_execute_progress_sirali_ilerler(tmp_path):
    root = tmp_path / "cache"
    first = make_file(root / "a")
    second = make_file(root / "b")
    seen = []
    action = Action(
        Method.DELETE, "r", (str(first), str(second)), str(tmp_path), str(root)
    )

    with make_log(tmp_path) as log:
        execute_plan(
            Plan((action,)), SafetyContext.build(str(tmp_path)), log,
            progress=lambda rule_id, processed, total: seen.append((rule_id, processed, total)),
            now=1_800_000_000
        )

    assert seen == [("r", 1, 2), ("r", 2, 2)]


def test_execute_bos_plan_gunlukte_baslangic_ve_bitis_yazar(tmp_path):
    with make_log(tmp_path) as log:
        path = log.path
        summary = execute_plan(
            Plan(), SafetyContext.build(str(tmp_path)), log, now=1_800_000_000
        )

    assert summary.done == 0
    events = read_events(path)
    assert events[1]["type"] == "run_start"
    assert events[-1]["type"] == "run_end"


def test_execute_gunluk_hatasi_yukariya_iletilir(tmp_path):
    class BrokenLog:
        path = tmp_path / "broken.jsonl"

        def write(self, event, sync=False):
            raise RunLogError("disk dolu")

    with pytest.raises(RunLogError, match="disk dolu"):
        execute_plan(Plan(), SafetyContext.build(str(tmp_path)), BrokenLog(),
                     now=1_800_000_000)


def test_eylem_alt_durumlari_yurutme_sirasinda_bildirilir(tmp_path):
    root = tmp_path / "cache"
    file = make_file(root / "a.txt")
    states = []
    action = Action(Method.DELETE, "r", (str(file),), str(tmp_path), str(root))

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)),
            SafetyContext.build(str(tmp_path)),
            log,
            item_state=lambda rule_id, target, state: states.append((rule_id, target, state)),
            now=1_800_000_000,
        )

    assert summary.done == 1
    assert [state for _, _, state in states] == [
        "BEKLİYOR", "YENİDEN_DOĞRULANIYOR", "ÇALIŞIYOR", "BİTTİ"
    ]


def test_eylem_durum_callback_hatasi_temizligi_durdurmaz(tmp_path):
    root = tmp_path / "cache"
    file = make_file(root / "a.txt")
    action = Action(Method.DELETE, "r", (str(file),), str(tmp_path), str(root))

    def broken_callback(*args):
        raise RuntimeError("arayüz kapandı")

    with make_log(tmp_path) as log:
        summary = execute_plan(
            Plan((action,)),
            SafetyContext.build(str(tmp_path)),
            log,
            item_state=broken_callback,
            now=1_800_000_000,
        )

    assert summary.done == 1
    assert not file.exists()



def test_run_command_sudo_yetkisi_olmadan_subprocess_cagirilmaz(monkeypatch):
    called = []
    monkeypatch.setattr(actions.subprocess, "run", lambda *a, **k: called.append(True))
    result = run_command(("dnf", "clean", "all"), needs_sudo=True)
    assert result.returncode == 126
    assert called == []


def test_sudo_eylemi_yetki_olmadan_plan_yurutulamaz(tmp_path):
    action = Action(Method.COMMAND, "dnf", command=("dnf", "clean", "all"), needs_sudo=True)
    with make_log(tmp_path) as log:
        with pytest.raises(PlanError, match="sudo yetkisi"):
            execute_plan(Plan((action,)), SafetyContext.build(str(tmp_path)), log)



def test_sudo_izin_listesi_yalnizca_uc_programdir():
    from supurge.core.models import ALLOWED_COMMANDS

    assert ALLOWED_COMMANDS == frozenset({"dnf", "flatpak", "journalctl"})


@pytest.mark.parametrize("program", ["bash", "sh", "python", "sudo", "rm", "curl"])
def test_izin_listesi_disindaki_programlar_reddedilir(monkeypatch, program):
    called = []
    monkeypatch.setattr(actions.subprocess, "run", lambda *a, **k: called.append((a, k)))
    result = run_command((program, "--version"), needs_sudo=False)
    assert result.returncode == 126
    assert called == []
