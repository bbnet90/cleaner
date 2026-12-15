from pathlib import Path

import pytest

from supurge.app.orchestrator import Orchestrator, OrchestratorError
from supurge.app.state import AppState, Event
from supurge.core.lock import RunLock
from supurge.core.models import Item, Method, Rule, RunSummary
from supurge.core.openfiles import OpenFilesSnapshot
from supurge.core.report import Report, RuleReport
from supurge.core.rules import DefaultRulesError, LoadResult


def fake_loaded():
    rule = Rule(
        id="sample", name="Örnek", category="test", method=Method.TRASH,
        paths=("/tmp/supurge-test",), default=True,
    )
    return LoadResult(rules=[rule])


def fake_sudo_loaded():
    rule = Rule(
        id="system", name="Sistem temizliği", category="system", method=Method.COMMAND,
        paths=(), default=True, needs_sudo=True,
    )
    return LoadResult(rules=[rule])


def fake_report(rules, results, selected, ages, snapshot, **kwargs):
    rule = rules[0]
    is_selected = rule.id in selected
    rr = RuleReport(
        rule=rule, selected=is_selected, age_choice=None, items=[],
        skipped_open=[], total_bytes=0, size_known=True, warnings=[], notes=[],
        command_preview=("dnf", "clean", "all") if rule.method is Method.COMMAND else (), running_apps=[],
    )
    return Report(
        rules=[rr],
        selected_rules=1 if is_selected else 0,
        needs_sudo=False,
    )


def test_orkestrator_kilit_tarama_rapor_eylem_ve_cikis_sirasi(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_loaded())
    snapshots = []

    def take_snapshot():
        snap = OpenFilesSnapshot(frozenset(), False, float(len(snapshots) + 1))
        snapshots.append(snap)
        return snap

    app = Orchestrator(
        tmp_path,
        scan_fn=lambda *args: [],
        snapshot_fn=take_snapshot,
        report_fn=fake_report,
    )
    try:
        future = app.start()
        future.result(timeout=5)  # taramanın bitmesini bekle
        assert app.state is AppState.SCANNING
        report = app.finish_scan()
        assert app.state is AppState.READY
        assert report.selected_rules == 1
        assert len(snapshots) == 1

        app.begin_cleanup()
        app.confirm_cleanup()
        summary = app.execute()
        assert app.state is AppState.SUMMARY
        assert summary.done == 0
        assert len(snapshots) == 2
        assert app.open_snapshot.taken_at == 1.0  # tarama snapshot'ı ayrı tutuldu

        lock = RunLock(tmp_path / ".local/state/supurge/lock")
        with pytest.raises(Exception):
            lock.acquire()
        app.exit()
        assert app.state is AppState.EXIT
        lock.acquire()
        lock.release()
    finally:
        if app.state is not AppState.EXIT:
            if app.state is AppState.SUMMARY:
                app.exit()
            else:
                app._release_lock()


def test_varsayilan_kural_hatasi_kilidi_birakir(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(
        module, "load_rules",
        lambda *args: (_ for _ in ()).throw(DefaultRulesError("bozuk varsayılan")),
    )
    app = Orchestrator(tmp_path, scan_fn=lambda *args: [])
    with pytest.raises(DefaultRulesError):
        app.start()
    assert app.state is AppState.EXIT
    lock = RunLock(tmp_path / ".local/state/supurge/lock")
    lock.acquire()
    lock.release()
    app.executor.shutdown(wait=True)


def test_kilit_alinamazsa_ikinci_uygulama_cikisa_gider(tmp_path):
    path = tmp_path / ".local/state/supurge/lock"
    held = RunLock(path)
    held.acquire()
    app = Orchestrator(tmp_path, scan_fn=lambda *args: [])
    try:
        with pytest.raises(Exception):
            app.start()
        assert app.state is AppState.EXIT
    finally:
        held.release()
        app.executor.shutdown(wait=True)


def test_taze_snapshot_eylem_oncesi_alinir(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_loaded())
    seen = []

    def snapshot():
        result = OpenFilesSnapshot(frozenset(), False, float(len(seen) + 1))
        seen.append(result)
        return result

    app = Orchestrator(
        tmp_path, scan_fn=lambda *args: [], snapshot_fn=snapshot, report_fn=fake_report
    )
    try:
        app.start().result()
        app.finish_scan()
        app.begin_cleanup()
        app.confirm_cleanup()
        app.execute()
        assert [item.taken_at for item in seen] == [1.0, 2.0]
    finally:
        if app.state is AppState.SUMMARY:
            app.exit()
        else:
            app._release_lock()


def test_sudo_uc_yanlis_sonrasi_onayda_sudo_istegi_kalkar(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_sudo_loaded())

    def sudo_report(rules, results, selected, ages, snapshot, **kwargs):
        report = fake_report(rules, results, selected, ages, snapshot)
        report.needs_sudo = True
        return report

    app = Orchestrator(
        tmp_path, scan_fn=lambda *args: [], snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 1),
        report_fn=sudo_report,
    )
    try:
        app.start().result()
        app.finish_scan()
        app.begin_cleanup()
        app.confirm_cleanup()
        assert app.state is AppState.PASSWORD
        app.sudo_failed()
        app.sudo_failed()
        app.sudo_failed()
        assert app.state is AppState.CONFIRMATION
        app.confirm_cleanup()
        assert app.state is AppState.RUNNING
        summary = app.execute()
        assert summary.done == 0
        assert app.state is AppState.SUMMARY
    finally:
        app._release_lock()
        app.executor.shutdown(wait=True)



def test_close_tarama_sirasinda_iptal_eder_ve_kilidi_birakir(monkeypatch, tmp_path):
    import threading
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_loaded())
    started = threading.Event()

    def slow_scan(rules, context, ages, now, cancel, progress):
        started.set()
        while not cancel.is_set():
            cancel.wait(0.01)
        return []

    app = Orchestrator(tmp_path, scan_fn=slow_scan)
    app.start()
    assert started.wait(1)
    app.close()
    assert not app._lock_held

    second = RunLock(tmp_path / ".local/state/supurge/lock")
    second.acquire()
    second.release()
    assert app.executor._shutdown



def test_sudo_parolasi_dogrulaninca_yurutmeye_gecer_ve_timestamp_kapatilir(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module
    

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_sudo_loaded())
    def fake_verify(password):
        for index in range(len(password)):
            password[index] = 0
        return True

    monkeypatch.setattr(module, "verify_password", fake_verify)
    revoked = []
    monkeypatch.setattr(module, "drop_privileges", lambda: revoked.append(True))
    monkeypatch.setattr(module, "execute_plan", lambda *args, **kwargs: RunSummary())

    def sudo_report(rules, results, selected, ages, snapshot, **kwargs):
        report = fake_report(rules, results, selected, ages, snapshot)
        report.needs_sudo = True
        return report

    app = Orchestrator(
        tmp_path, scan_fn=lambda *args: [],
        snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 1),
        report_fn=sudo_report,
    )
    try:
        app.start().result()
        app.finish_scan()
        app.begin_cleanup()
        app.confirm_cleanup()
        assert app.state is AppState.PASSWORD
        password = bytearray(b"not-stored")
        assert app.verify_sudo(password) is None
        assert password == bytearray(len(password))
        assert app.state is AppState.RUNNING
        assert app._sudo_authorized
        summary = app.execute()
        assert app.state is AppState.SUMMARY
        assert summary.error_count == 0
        assert revoked == [True]
        assert not app._sudo_authorized
        log_text = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / ".local/state/supurge/runs").glob("*.jsonl"))
        assert "not-stored" not in log_text
    finally:
        app._release_lock()
        app.executor.shutdown(wait=True)



def test_uygulama_root_olarak_baslatilamaz(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    app = Orchestrator(tmp_path, scan_fn=lambda *args: [])
    try:
        with pytest.raises(OrchestratorError, match="root olarak başlatılamaz"):
            app.start()
        assert not app._lock_held
    finally:
        app.executor.shutdown(wait=True)



def test_parola_dogrulandiktan_sonra_yurutme_baslamadan_kapanirsa_timestamp_kapatilir(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module
    

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_sudo_loaded())
    monkeypatch.setattr(module, "verify_password", lambda password: True)
    revoked = []
    monkeypatch.setattr(module, "drop_privileges", lambda: revoked.append(True))

    def sudo_report(rules, results, selected, ages, snapshot, **kwargs):
        report = fake_report(rules, results, selected, ages, snapshot)
        report.needs_sudo = True
        return report

    app = Orchestrator(
        tmp_path, scan_fn=lambda *args: [],
        snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 1),
        report_fn=sudo_report,
    )
    app.start().result()
    app.finish_scan()
    app.begin_cleanup()
    app.confirm_cleanup()
    app.verify_sudo(bytearray(b"test-password"))
    assert app._sudo_authorized
    app.close()
    assert revoked == [True]
    assert not app._sudo_authorized
    assert not app._lock_held



def test_plan_on_kontrol_hatasi_sudo_timestampini_kapatir(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module
    

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_sudo_loaded())
    monkeypatch.setattr(module, "verify_password", lambda password: True)
    revoked = []
    monkeypatch.setattr(module, "drop_privileges", lambda: revoked.append(True))
    monkeypatch.setattr(
        module, "build_plan",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("invalid plan")),
    )

    def sudo_report(rules, results, selected, ages, snapshot, **kwargs):
        report = fake_report(rules, results, selected, ages, snapshot)
        report.needs_sudo = True
        return report

    app = Orchestrator(
        tmp_path, scan_fn=lambda *args: [],
        snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 1),
        report_fn=sudo_report,
    )
    try:
        app.start().result()
        app.finish_scan()
        app.begin_cleanup()
        app.confirm_cleanup()
        app.verify_sudo(bytearray(b"test-password"))
        with pytest.raises(ValueError, match="invalid plan"):
            app.execute()
        assert revoked == [True]
        assert not app._sudo_authorized
    finally:
        app.close()


def test_sudo_iptalinde_plan_disi_kalir(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_sudo_loaded())

    def sudo_report(rules, results, selected, ages, snapshot, **kwargs):
        report = fake_report(rules, results, selected, ages, snapshot)
        report.needs_sudo = True
        return report

    app = Orchestrator(
        tmp_path, scan_fn=lambda *args: [],
        snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 1),
        report_fn=sudo_report,
    )
    try:
        app.start().result()
        app.finish_scan()
        app.begin_cleanup()
        app.confirm_cleanup()
        assert app.state is AppState.PASSWORD
        transition = app.sudo_cancelled()
        assert transition.exclude_sudo
        assert app.machine.sudo_excluded
        app.confirm_cleanup()
        assert app.state is AppState.RUNNING
        summary = app.execute()
        assert summary.done == 0
        assert app.state is AppState.SUMMARY
    finally:
        app.close()


def test_bigfile_selection_and_cleanup(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_loaded())

    def take_snapshot():
        return OpenFilesSnapshot(frozenset(), False, 1.0)

    def fake_report_with_bigfiles(rules, results, selected, ages, snapshot, **kwargs):
        report = fake_report(rules, results, selected, ages, snapshot)
        report.bigfiles = [
            Item(path="/home/user/big1.iso", size=2_000_000_000, mtime=1.0, kind="file",
                 rule_id="bigfiles", scope_root="/home/user", root="/home/user", tags=("büyük dosya",)),
            Item(path="/home/user/big2.iso", size=1_000_000_000, mtime=2.0, kind="file",
                 rule_id="bigfiles", scope_root="/home/user", root="/home/user", tags=("büyük dosya",)),
        ]
        report.bigfile_selected = {"/home/user/big1.iso"}
        return report

    app = Orchestrator(
        tmp_path,
        scan_fn=lambda *args: ([], []),
        snapshot_fn=take_snapshot,
        report_fn=fake_report_with_bigfiles,
    )
    try:
        app.start().result()
        app.finish_scan()
        app.bigfiles = app.report.bigfiles
        app.bigfile_selected = set(app.report.bigfile_selected)
        # Bigfile selection works (must be in READY state)
        app.set_bigfile_selected("/home/user/big2.iso", True)
        assert "/home/user/big2.iso" in app.bigfile_selected
        assert "/home/user/big1.iso" in app.bigfile_selected
        # Toggle off big1
        app.set_bigfile_selected("/home/user/big1.iso", False)
        assert "/home/user/big1.iso" not in app.bigfile_selected
        assert "/home/user/big2.iso" in app.bigfile_selected
        # begin_cleanup includes bigfiles in selected_count (> 0 even with 0 rules)
        transition = app.begin_cleanup()
        assert transition.current is AppState.CONFIRMATION
        assert app.state is AppState.CONFIRMATION
    finally:
        app.close()


def test_bigfile_selection_unknown_path_rejected(monkeypatch, tmp_path):
    import supurge.app.orchestrator as module

    monkeypatch.setattr(module, "load_rules", lambda *args: fake_loaded())

    app = Orchestrator(
        tmp_path,
        scan_fn=lambda *args: ([], []),
        snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 1.0),
        report_fn=fake_report,
    )
    try:
        app.start().result()
        app.finish_scan()
        with pytest.raises(KeyError):
            app.set_bigfile_selected("/nonexistent/path", True)
    finally:
        app.close()
