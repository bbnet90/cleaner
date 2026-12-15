"""Plan oluşturma, eylem yürütme ve geri alma.

Güvenlik:
- Plan sırası kesindir: doğrudan silmeler, çöpe taşımalar, komutlar, en son çöp kutusu temizliği.
- Her öğe, işlenmeden hemen önce yeniden doğrulanır: yol güvenliği, yaş, sahiplik, açık dosya.
- Bir öğenin hatası diğerlerini durdurmaz. İptal edilirse çalışan öğe biter, kalanlar atlanır.
- Çöp kutusu temizliği yalnızca çalışma başındaki TrashSnapshot listesine dokunur.
- Komutlar yalnızca izin listesindeki programlarla, argüman listesi olarak çalışır (kabuk yok).
"""

from __future__ import annotations

import os
import stat
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .age import age_days, trash_age_days
from .models import (
    AGE_DAYS, ALLOWED_COMMANDS, Action, ActionResult, ItemResult, ItemStatus,
    Method, Plan, RunSummary, TrashRecord,
)
from .openfiles import OpenFilesSnapshot, is_open
from .report import Report
from .runlog import RunLog, read_events, trash_records
from .safety import SafetyContext
from .scanner import disk_bytes, tree_bytes
from .trashmgr import TrashError, TrashManager, default_trash_dir

KIND_ORDER = {Method.DELETE: 0, Method.TRASH: 1, Method.COMMAND: 2, Method.EMPTY_TRASH: 3}

ProgressFn = Callable[[str, int, int], None]   # kural kimliği, işlenen, toplam
ItemStateFn = Callable[[str, str, str], None]  # kural, hedef, alt durum


class PlanError(ValueError):
    """Plan geçersiz. Hiçbir şey çalıştırılmadan reddedilir."""


@dataclass
class CommandOutcome:
    returncode: int
    output: str = ""


CommandRunner = Callable[[tuple[str, ...], bool], CommandOutcome]


def run_command(
    argv: tuple[str, ...], needs_sudo: bool, timeout: int = 900, *,
    sudo_authorized: bool = False,
) -> CommandOutcome:
    """İzinli komutu kabuksuz çalıştırır; sudo için önceden doğrulanmış yetki ister."""
    argv = tuple(argv)
    if not argv or argv[0] not in ALLOWED_COMMANDS or any("\x00" in arg for arg in argv):
        return CommandOutcome(126, "komuta izin yok")
    if needs_sudo and not sudo_authorized:
        return CommandOutcome(126, "sudo yetkisi doğrulanmadı")
    full = (["sudo", "-n"] if needs_sudo else []) + list(argv)
    try:
        p = subprocess.run(full, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout, check=False, shell=False)
    except FileNotFoundError:
        return CommandOutcome(127, "komut bulunamadı")
    except subprocess.TimeoutExpired:
        return CommandOutcome(124, "zaman aşımı")
    except OSError as e:
        return CommandOutcome(126, e.strerror or "komut başlatılamadı")
    return CommandOutcome(p.returncode, (p.stdout + p.stderr).strip()[-2000:])


# ---------------------------------------------------------------- plan

def build_plan(report: Report, exclude_sudo: bool = False) -> Plan:
    """Rapordaki seçili kurallardan sıralı bir plan üretir.

    Öğeler (kapsam, kök) bazında gruplanır. Yalnızca raporlanan kurallar plana girmez.
    `exclude_sudo`: sudo isteyen kuralları dışarıda bırakır (şifre adımı iptal edildiyse).
    Büyük dosyalar (report.bigfile_selected) çöp kutusuna taşıma eylenine eklenir.
    """
    actions: list[Action] = []
    for rr in report.rules:
        rule = rr.rule
        if not rr.selected or rule.method is Method.REPORT_ONLY:
            continue
        if rule.needs_sudo and exclude_sudo:
            continue
        min_age = float(AGE_DAYS[rr.age_choice]) if rr.age_choice else None
        if rule.method is Method.COMMAND:
            if rr.command_preview:
                actions.append(Action(Method.COMMAND, rule.id, command=rr.command_preview,
                                      needs_sudo=rule.needs_sudo))
            continue
        groups: dict[tuple[str, str], list[str]] = {}
        for item in rr.items:
            if not item.scope_root:
                raise PlanError(f"öğede kapsam kökü yok: {item.path}")
            groups.setdefault((item.scope_root, item.root), []).append(item.path)
        for (scope, root), paths in groups.items():
            actions.append(Action(
                rule.method, rule.id, targets=tuple(paths), scope_root=scope, root=root or None,
                min_age_days=min_age, own_files_only=rule.own_files_only,
                skip_open_files=rule.skip_open_files,
            ))

    # Büyük dosyalar: seçili olanları çöp kutusuna taşıma eyleni olarak ekle.
    if report.bigfile_selected:
        bf_items = [i for i in report.bigfiles if i.path in report.bigfile_selected]
        if bf_items:
            actions.append(Action(
                Method.TRASH, "bigfiles",
                targets=tuple(i.path for i in bf_items),
                scope_root=bf_items[0].scope_root if bf_items else "",
                root=bf_items[0].root if bf_items else None,
            ))

    actions.sort(key=lambda a: KIND_ORDER[a.kind])   # kararlı sıralama
    return Plan(tuple(actions))


def validate_plan(plan: Plan, *, sudo_authorized: bool = False) -> None:
    for a in plan.actions:
        if a.needs_sudo and not sudo_authorized:
            raise PlanError("sudo yetkisi doğrulanmadı")
        if a.kind is Method.COMMAND:
            if not a.command or a.command[0] not in ALLOWED_COMMANDS:
                raise PlanError(f"komuta izin yok: {a.command[:1]}")
        elif a.kind in (Method.DELETE, Method.TRASH, Method.EMPTY_TRASH):
            if not a.scope_root:
                raise PlanError(f"eylemde kapsam kökü yok: {a.rule_id}")
        else:
            raise PlanError(f"çalıştırılamayan eylem türü: {a.kind}")


# ---------------------------------------------------------------- yürütme

def _check_common(path: str, action: Action, ctx: SafetyContext, now: float,
                  open_snapshot: OpenFilesSnapshot | None) -> str | None:
    """Silme ve taşıma öncesi ortak denetimler. Sorun varsa atlama nedenini döner."""
    verdict = ctx.check_action_path(path, action.scope_root or "")
    if not verdict:
        return verdict.reason
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "yok"
    except OSError as e:
        return f"okunamadı: {e.strerror}"
    if action.own_files_only and st.st_uid != os.getuid():
        return "başka kullanıcıya ait"
    if action.min_age_days is not None:
        age = age_days(path, now)
        if age is None:
            return "yaş bilinmiyor"
        if age < action.min_age_days:
            return "tarama sonrası değişmiş"
    if action.skip_open_files and open_snapshot is not None and is_open(path, open_snapshot):
        return "açık"
    return None


def _prune_empty_dirs(deleted: list[str], action: Action, ctx: SafetyContext) -> None:
    """Silme sonrası boşalan alt klasörleri temizler. Kural kökünün kendisine dokunmaz."""
    if not action.root or not action.scope_root:
        return
    root = os.path.normpath(action.root)
    dirs: set[str] = set()
    for p in deleted:
        d = os.path.dirname(p)
        while d != root and d.startswith(root + os.sep):
            dirs.add(d)
            d = os.path.dirname(d)
    for d in sorted(dirs, key=lambda x: x.count(os.sep), reverse=True):
        if not ctx.check_action_path(d, action.scope_root):
            continue
        try:
            os.rmdir(d)
        except OSError:
            pass


def execute_plan(
    plan: Plan,
    ctx: SafetyContext,
    log: RunLog,
    *,
    trash: TrashManager | None = None,
    open_snapshot: OpenFilesSnapshot | None = None,
    command_runner: CommandRunner | None = None,
    cancel: threading.Event | None = None,
    progress: ProgressFn | None = None,
    item_state: ItemStateFn | None = None,
    now: float | None = None,
    sudo_authorized: bool = False,
) -> RunSummary:
    """Planı sırayla yürütür. Sudo eylemleri açıkça doğrulanmış yetki gerektirir."""
    validate_plan(plan, sudo_authorized=sudo_authorized)
    started = time.time() if now is None else now
    mgr = trash or TrashManager(default_trash_dir(ctx.home))
    snapshot = mgr.snapshot(started)           # çöp kutusu temizliği yalnızca bunlara dokunur
    runner = command_runner or run_command
    total = sum(len(a.targets) for a in plan.actions)
    processed = 0
    summary = RunSummary(started_at=started, log_path=str(log.path))
    log.write({"type": "run_start", "actions": len(plan.actions)}, sync=True)

    def cancelled() -> bool:
        return cancel is not None and cancel.is_set()

    def emit_state(rule_id: str, target: str, state: str) -> None:
        if item_state is not None:
            try:
                item_state(rule_id, target, state)
            except Exception:
                # Görsel ilerleme callback'i güvenli eylem kuyruğunu durduramaz.
                pass

    for action in plan.actions:
        res = ActionResult(action.rule_id, action.kind)
        summary.results.append(res)
        log.write({"type": "action_start", "rule_id": action.rule_id, "kind": action.kind.value,
                   "targets": len(action.targets), "command": list(action.command)})

        def skip(path: str, reason: str) -> None:
            if res.skip(path, reason):
                log.write({"type": "skip", "rule_id": action.rule_id, "path": path, "reason": reason})

        def fail(path: str, reason: str) -> None:
            if res.fail(path, reason):
                log.write({"type": "error", "rule_id": action.rule_id, "path": path, "reason": reason})

        if action.kind is Method.COMMAND:
            target = " ".join(action.command)
            emit_state(action.rule_id, target, "BEKLİYOR")
            emit_state(action.rule_id, target, "YENİDEN_DOĞRULANIYOR")
            if cancelled():
                skip(target, "iptal")
                emit_state(action.rule_id, target, "ATLANDI")
            else:
                emit_state(action.rule_id, target, "ÇALIŞIYOR")
                if command_runner is None:
                    outcome = run_command(
                        action.command, action.needs_sudo,
                        sudo_authorized=sudo_authorized,
                    )
                else:
                    outcome = runner(action.command, action.needs_sudo)
                res.returncode = outcome.returncode
                res.command_output = outcome.output
                if outcome.returncode == 0:
                    res.done += 1
                    emit_state(action.rule_id, target, "BİTTİ")
                else:
                    fail(target, f"çıkış kodu {outcome.returncode}: {outcome.output[-300:]}")
                    emit_state(action.rule_id, target, "HATA")
            log.write({"type": "action_end", "rule_id": action.rule_id, "returncode": res.returncode,
                       "done": res.done, "errors": res.error_count})
            continue

        deleted: list[str] = []
        for path in action.targets:
            emit_state(action.rule_id, path, "BEKLİYOR")
            if cancelled():
                skip(path, "iptal")
                emit_state(action.rule_id, path, "ATLANDI")
                processed += 1
                continue
            try:
                if action.kind is Method.DELETE:
                    reason = _check_common(path, action, ctx, started, open_snapshot)
                    if reason:
                        skip(path, reason)
                        emit_state(action.rule_id, path, "ATLANDI")
                    else:
                        emit_state(action.rule_id, path, "YENİDEN_DOĞRULANIYOR")
                        st = os.lstat(path)
                        if stat.S_ISDIR(st.st_mode):
                            skip(path, "klasör doğrudan silinmez")
                            emit_state(action.rule_id, path, "ATLANDI")
                        elif not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
                            skip(path, "özel dosya")
                            emit_state(action.rule_id, path, "ATLANDI")
                            emit_state(action.rule_id, path, "ATLANDI")
                        else:
                            emit_state(action.rule_id, path, "ÇALIŞIYOR")
                            os.unlink(path)
                            res.done += 1
                            res.freed_bytes += disk_bytes(st)
                            deleted.append(path)
                            emit_state(action.rule_id, path, "BİTTİ")
                elif action.kind is Method.TRASH:
                    reason = _check_common(path, action, ctx, started, open_snapshot)
                    if reason:
                        skip(path, reason)
                        emit_state(action.rule_id, path, "ATLANDI")
                    else:
                        emit_state(action.rule_id, path, "YENİDEN_DOĞRULANIYOR")
                        size = tree_bytes(path)
                        emit_state(action.rule_id, path, "ÇALIŞIYOR")
                        rec = mgr.trash(path, scope_root=action.scope_root or "", now=started)
                        res.done += 1
                        res.moved_bytes += size
                        res.trash_moves.append(rec)
                        emit_state(action.rule_id, path, "BİTTİ")
                        log.write({"type": "trash_move", "rule_id": action.rule_id,
                                   "original": rec.original_path, "trashed_name": rec.trashed_name,
                                   "trashed_path": rec.trashed_path, "info_path": rec.info_path,
                                   "scope_root": rec.scope_root, "bytes": size}, sync=True)
                else:  # EMPTY_TRASH
                    name = os.path.basename(path)
                    if os.path.normpath(os.path.dirname(path)) != mgr.files:
                        skip(path, "çöp kutusunun dışında")
                        emit_state(action.rule_id, path, "ATLANDI")
                    elif name not in snapshot.names:
                        skip(path, "çalışma başında çöp kutusunda değildi")
                        emit_state(action.rule_id, path, "ATLANDI")
                    elif not ctx.check_action_path(path, action.scope_root or ""):
                        skip(path, "güvenlik denetimi reddetti")
                        emit_state(action.rule_id, path, "ATLANDI")
                    else:
                        age = trash_age_days(os.path.join(mgr.info, name + ".trashinfo"), started)
                        emit_state(action.rule_id, path, "YENİDEN_DOĞRULANIYOR")
                        if action.min_age_days is not None and (age is None or age < action.min_age_days):
                            skip(path, "atılma tarihi yeterince eski değil ya da okunamadı")
                            emit_state(action.rule_id, path, "ATLANDI")
                        else:
                            emit_state(action.rule_id, path, "ÇALIŞIYOR")
                            size = tree_bytes(path)
                            mgr.remove_entry(name)
                            res.done += 1
                            res.freed_bytes += size
                            emit_state(action.rule_id, path, "BİTTİ")
                            log.write({"type": "trash_removed", "rule_id": action.rule_id,
                                       "name": name, "bytes": size})
            except TrashError as e:
                (skip if e.cross_device else fail)(path, str(e))
                emit_state(action.rule_id, path, "ATLANDI" if e.cross_device else "HATA")
            except OSError as e:
                fail(path, e.strerror or str(e))
                emit_state(action.rule_id, path, "HATA")
            processed += 1
            if progress is not None:
                progress(action.rule_id, processed, total)

        if action.kind is Method.DELETE and deleted:
            _prune_empty_dirs(deleted, action, ctx)
        log.write({"type": "action_end", "rule_id": action.rule_id, "done": res.done,
                   "freed_bytes": res.freed_bytes, "moved_bytes": res.moved_bytes,
                   "skipped": res.skipped_count, "errors": res.error_count})

    summary.finished_at = time.time()
    summary.cancelled = cancelled()
    log.write({"type": "run_end", "done": summary.done, "freed_bytes": summary.freed_bytes,
               "moved_bytes": summary.moved_bytes, "skipped": summary.skipped_count,
               "errors": summary.error_count, "cancelled": summary.cancelled}, sync=True)
    return summary


# ---------------------------------------------------------------- geri alma

@dataclass
class UndoSummary:
    restored: int = 0
    skipped: list[ItemResult] | None = None

    def __post_init__(self) -> None:
        if self.skipped is None:
            self.skipped = []


def undo_run(log_path: str, ctx: SafetyContext, trash: TrashManager | None = None) -> UndoSummary:
    """Bir çalışmada çöp kutusuna taşınanları özgün yerlerine geri koyar (yalnızca taşımalar)."""
    mgr = trash or TrashManager(default_trash_dir(ctx.home))
    out = UndoSummary()
    records: list[TrashRecord] = trash_records(read_events(log_path))
    for rec in reversed(records):
        if rec.scope_root and not ctx.check_action_path(rec.original_path, rec.scope_root):
            out.skipped.append(ItemResult(rec.original_path, ItemStatus.SKIPPED, "güvenlik denetimi reddetti"))
            continue
        try:
            mgr.restore(rec)
            out.restored += 1
        except TrashError as e:
            out.skipped.append(ItemResult(rec.original_path, ItemStatus.SKIPPED, str(e)))
    return out
