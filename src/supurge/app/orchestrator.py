"""Uygulama orkestrasyonu: kilit, kural yükleme, arka plan tarama ve eylem kuyruğu.

Textual katmanı bu sınıfa olay/callback bağlar; core katmanı UI'yi bilmez.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from ..core.actions import build_plan, execute_plan, ItemStateFn
from ..core.lock import LockError, RunLock
from ..core.models import CLEANUP_AGES, Item, RunSummary, Settings
from ..core.openfiles import OpenFilesSnapshot, take_snapshot
from ..core.paths import lock_path, state_dir, user_rules_path
from ..core.report import Report, build_report
from ..core.rules import DefaultRulesError, LoadResult, load_rules
from ..core.runlog import RunLog, prune_runs
from ..core.safety import SafetyContext
from ..core.scanner import ProgressFn, scan_all, scan_bigfiles
from ..core.privilege import drop_privileges, verify_password
from .state import AppState, Event, StateMachine, Transition


class OrchestratorError(RuntimeError):
    """Uygulama akışı güvenli biçimde sürdürülemedi."""


class Orchestrator:
    """Tek çalışma oturumunu yöneten, arka plan taramalı iş kuyruğu."""

    def __init__(
        self,
        home: str | Path | None = None,
        *,
        rules_path: str | Path | None = None,
        scan_fn: Callable = scan_all,
        snapshot_fn: Callable[[], OpenFilesSnapshot] = take_snapshot,
        report_fn: Callable = build_report,
        executor: ThreadPoolExecutor | None = None,
    ) -> None:
        self.home = Path(home) if home is not None else Path.home()
        self.rules_path = Path(rules_path) if rules_path is not None else user_rules_path(self.home)
        self.state_dir = state_dir(self.home)
        self.scan_fn = scan_fn
        self.snapshot_fn = snapshot_fn
        self.report_fn = report_fn
        self.machine = StateMachine()
        self.lock = RunLock(lock_path(self.home))
        self._owns_executor = executor is None
        self.executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="supurge-scan")
        self._scan_cancel = threading.Event()
        self._execution_cancel = threading.Event()
        self._execution_done = threading.Event()
        self._execution_done.set()
        self._lifecycle_lock = threading.Lock()
        self._scan_future: Future | None = None
        self._lock_held = False
        self._closed = False
        self.loaded: LoadResult | None = None
        self.context: SafetyContext | None = None
        self.scan_results = []
        self.open_snapshot: OpenFilesSnapshot | None = None
        self.report: Report | None = None
        self.ages: dict[str, str] = {}
        self.selected: set[str] = set()
        self.bigfile_threshold_mb: int = 500
        self.bigfile_age: str = "all"
        self.bigfiles: list[Item] = []
        self.bigfile_selected: set[str] = set()
        self.summary: RunSummary | None = None
        self._sudo_authorized = False
        self.sudo_error = ""

    @property
    def state(self) -> AppState:
        return self.machine.state

    def start(self, progress: ProgressFn | None = None) -> Future:
        """Kilit alır, kuralları yükler ve taramayı arka planda başlatır."""
        if self.state is not AppState.START or self._closed:
            raise OrchestratorError("uygulama zaten başlatılmış veya kapatılmış")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            raise OrchestratorError("Süpürge root olarak başlatılamaz; normal kullanıcıyla çalıştır.")
        try:
            self.lock.acquire()
        except LockError:
            self.machine.state = AppState.EXIT
            raise
        self._lock_held = True
        self.machine.dispatch(Event.LOCK_ACQUIRED)
        try:
            self.loaded = load_rules(self.rules_path, str(self.home))
        except DefaultRulesError:
            self.machine.dispatch(Event.DEFAULT_RULES_INVALID)
            self._release_lock()
            raise
        self.context = SafetyContext.build(str(self.home), self.loaded.never_touch)
        self.machine.dispatch(Event.RULES_LOADED)
        self.selected = {rule.id for rule in self.loaded.rules if rule.default}
        return self._submit_scan(progress)

    def _submit_scan(self, progress: ProgressFn | None = None) -> Future:
        if self.loaded is None or self.context is None:
            raise OrchestratorError("kurallar yüklenmedi")
        self._scan_cancel = threading.Event()

        def combined_scan() -> tuple[list, list[Item]]:
            rule_results = list(self.scan_fn(
                self.loaded.rules,
                self.context,
                dict(self.ages),
                None,
                self._scan_cancel,
                progress,
            ))
            if self._scan_cancel.is_set():
                return rule_results, []
            bigfile_results = scan_bigfiles(
                str(self.home),
                self.bigfile_threshold_mb,
                self.bigfile_age,
                self._scan_cancel,
                lambda rid, n, b: progress(rid, n, b) if progress else None,
                self.context,
                time.time(),
            )
            return rule_results, bigfile_results

        self._scan_future = self.executor.submit(combined_scan)
        return self._scan_future

    def cancel_scan(self) -> None:
        if self.state is not AppState.SCANNING:
            raise OrchestratorError("tarama çalışmıyor")
        self._scan_cancel.set()

    def finish_scan(self) -> Report:
        """Tarama sonucunu toplar, açık dosya görüntüsünü alır ve HAZIR'a geçer."""
        if self.state is not AppState.SCANNING or self._scan_future is None:
            raise OrchestratorError("bekleyen tarama yok")
        try:
            self.scan_results, self.bigfiles = self._scan_future.result()
        except Exception as exc:
            raise OrchestratorError(f"tarama başarısız: {exc}") from exc
        self.open_snapshot = self.snapshot_fn()
        self.report = self._build_current_report()
        event = Event.SCAN_CANCELLED if self._scan_cancel.is_set() else Event.SCAN_FINISHED
        self.machine.dispatch(event)
        return self.report

    def _build_current_report(self) -> Report:
        assert self.loaded is not None
        return self.report_fn(
            self.loaded.rules,
            self.scan_results,
            set(self.selected),
            dict(self.ages),
            self.open_snapshot,
            bigfiles=self.bigfiles,
            bigfile_selected=self.bigfile_selected,
        )

    def set_selected(self, rule_id: str, selected: bool) -> Report:
        if self.state is not AppState.READY:
            raise OrchestratorError("seçim yalnızca HAZIR durumunda değiştirilebilir")
        known = {rule.id for rule in self.loaded.rules} if self.loaded else set()
        if rule_id not in known:
            raise KeyError(rule_id)
        if selected:
            self.selected.add(rule_id)
        else:
            self.selected.discard(rule_id)
        self.machine.dispatch(Event.SELECTION_CHANGED)
        self.report = self._build_current_report()
        return self.report

    def set_age(self, rule_id: str, choice: str) -> Report:
        if self.state is not AppState.READY:
            raise OrchestratorError("yaş seçimi yalnızca HAZIR durumunda değiştirilebilir")
        known = {rule.id for rule in self.loaded.rules if rule.age} if self.loaded else set()
        if rule_id not in known:
            raise KeyError(rule_id)
        if choice not in CLEANUP_AGES:
            raise ValueError(f"geçersiz yaş seçimi: {choice}")
        self.ages[rule_id] = choice
        self.machine.dispatch(Event.AGE_CHANGED)
        self.report = self._build_current_report()
        return self.report

    def set_bigfile_selected(self, path: str, selected: bool) -> Report:
        """Büyük dosya seçimini değiştirir."""
        if self.state is not AppState.READY:
            raise OrchestratorError("büyük dosya seçimi yalnızca HAZIR durumunda değiştirilebilir")
        known_paths = {item.path for item in self.bigfiles}
        if path not in known_paths:
            raise KeyError(path)
        if selected:
            self.bigfile_selected.add(path)
        else:
            self.bigfile_selected.discard(path)
        self.report = self._build_current_report()
        return self.report

    def toggle_bigfile_selected(self, path: str) -> Report:
        """Büyük dosya seçimini tersine çevirir."""
        if path in self.bigfile_selected:
            return self.set_bigfile_selected(path, False)
        return self.set_bigfile_selected(path, True)

    def show_report(self) -> None:
        if self.state is not AppState.READY:
            raise OrchestratorError("rapor yalnızca HAZIR durumunda açılabilir")
        self.machine.dispatch(Event.REPORT)

    def close_report(self) -> None:
        self.machine.dispatch(Event.REPORT_CLOSED)

    def begin_cleanup(self) -> Transition:
        if self.state is not AppState.READY or self.report is None:
            raise OrchestratorError("temizleme yalnızca HAZIR durumunda başlatılabilir")
        self._sudo_authorized = False
        self.sudo_error = ""
        selected_count = self.report.selected_rules + (1 if self.report.bigfile_selected else 0)
        return self.machine.dispatch(
            Event.CLEAN,
            selected_count=selected_count,
        )

    def confirm_cleanup(self) -> Transition:
        if self.state is not AppState.CONFIRMATION or self.report is None:
            raise OrchestratorError("onay paneli açık değil")
        return self.machine.dispatch(
            Event.CONFIRM,
            needs_sudo=self.report.needs_sudo and not self.machine.sudo_excluded,
        )

    def verify_sudo(self, password: bytearray) -> Transition | None:
        """Parolayı core katmanında doğrular; parolayı saklamaz veya günlüğe yazmaz."""
        if self.state is not AppState.PASSWORD:
            raise OrchestratorError("şifre doğrulama beklenmiyor")
        result = verify_password(password)
        with self._lifecycle_lock:
            # Kapanış parola doğrulamasıyla yarışırsa oluşan sudo timestamp'ini
            # hemen kapat ve durum makinesini kapanmış oturumda ilerletme.
            if self._closed or self.state is not AppState.PASSWORD:
                if result:
                    drop_privileges()
                return None
            if result:
                self._sudo_authorized = True
                self.sudo_error = ""
                self.machine.dispatch(Event.PASSWORD_CORRECT)
                return None
            self._sudo_authorized = False
            self.sudo_error = "Sudo parolası doğrulanamadı."
            return self.sudo_failed()

    def sudo_failed(self) -> Transition:
        self._sudo_authorized = False
        return self.machine.dispatch(Event.PASSWORD_WRONG)

    def sudo_cancelled(self) -> Transition:
        self._sudo_authorized = False
        return self.machine.dispatch(Event.PASSWORD_CANCELLED)

    def cancel_confirmation(self) -> None:
        self.machine.dispatch(Event.CANCEL)

    def cancel_execution(self) -> None:
        """Çalışan eylemi kesmeden kalan kuyruğun atlanmasını ister."""
        if self.state is not AppState.RUNNING:
            raise OrchestratorError("çalışan temizlik yok")
        self._execution_cancel.set()

    def execute(self, *, progress: ProgressFn | None = None, item_state: ItemStateFn | None = None) -> RunSummary:
        """Onaylanmış planı günlük ve taze açık-dosya snapshot'ı ile yürütür."""
        try:
            with self._lifecycle_lock:
                if self._closed or self.state is not AppState.RUNNING or self.report is None or self.context is None:
                    raise OrchestratorError("çalıştırılacak onaylanmış plan yok")
                plan = build_plan(self.report, exclude_sudo=self.machine.sudo_excluded)
                if any(action.needs_sudo for action in plan.actions) and not self._sudo_authorized:
                    raise OrchestratorError("sudo yetkisi doğrulanmadı; yetkili işlem başlatılamaz")
                self._execution_cancel.clear()
                self._execution_done.clear()
            try:
                try:
                    log = RunLog.create(self.state_dir)
                except Exception:
                    self.machine.dispatch(Event.LOG_FAILED)
                    raise
                try:
                    with log:
                        prune_runs(self.state_dir, keep=30)
                        fresh_snapshot = self.snapshot_fn()
                        self.summary = execute_plan(
                            plan,
                            self.context,
                            log,
                            open_snapshot=fresh_snapshot,
                            progress=progress,
                            item_state=item_state,
                            cancel=self._execution_cancel,
                            sudo_authorized=self._sudo_authorized,
                        )
                except Exception:
                    if self.state is AppState.RUNNING:
                        self.machine.dispatch(Event.LOG_FAILED)
                    raise
                self.machine.dispatch(
                    Event.EXECUTION_CANCELLED if self.summary.cancelled else Event.EXECUTION_FINISHED
                )
                return self.summary
            finally:
                if self._sudo_authorized:
                    drop_privileges()
                self._sudo_authorized = False
                self._execution_done.set()
        except Exception:
            # Plan kurma/ön kontrolleri de doğrulama sonrasında hata verebilir.
            if self._sudo_authorized:
                drop_privileges()
                self._sudo_authorized = False
            raise

    def undo(self, undo_fn: Callable | None = None):
        if self.state is not AppState.SUMMARY or not self.summary:
            raise OrchestratorError("geri alınacak tamamlanmış çalışma yok")
        if undo_fn is None:
            from ..core.actions import undo_run
            undo_fn = undo_run
        from ..core.paths import trash_dir
        from ..core.trashmgr import TrashManager
        return undo_fn(
            self.summary.log_path,
            self.context,
            TrashManager(trash_dir(self.home)),
        )

    def rescan(self, progress: ProgressFn | None = None) -> Future:
        if self._closed or self.state not in (AppState.READY, AppState.SUMMARY):
            raise OrchestratorError("yeniden tarama bu durumda yapılamaz")
        self.machine.dispatch(Event.RESCAN)
        self.summary = None
        return self._submit_scan(progress)

    def exit(self) -> None:
        if self.state is not AppState.SUMMARY:
            raise OrchestratorError("çıkış yalnızca ÖZET durumundan yapılabilir")
        self.machine.dispatch(Event.EXIT)
        self.close()

    def close(self) -> None:
        """Arayüz kapanırken devam eden işi iptal eder ve kilidi güvenle bırakır.

        Çalışan dosya eylemi kesilmez; mevcut eylem bitene kadar beklenir.
        """
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
        if self.state is AppState.SCANNING:
            self._scan_cancel.set()
            if self._scan_future is not None:
                try:
                    self._scan_future.result()
                except Exception:
                    pass
        if self.state is AppState.RUNNING:
            self._execution_cancel.set()
            self._execution_done.wait()
        # Doğrulama bittiği halde yürütme henüz başlamadıysa da timestamp kapatılır.
        if self._sudo_authorized:
            drop_privileges()
            self._sudo_authorized = False
        self._release_lock()
        if self._owns_executor:
            self.executor.shutdown(wait=True, cancel_futures=True)

    def _release_lock(self) -> None:
        if self._lock_held:
            self.lock.release()
            self._lock_held = False
