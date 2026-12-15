"""Uygulamanın izin verilen durum ve eylem geçişleri.

Bu modül arayüzden bağımsızdır. Geçiş tablosunun tek uygulama kaynağıdır;
tabloda bulunmayan geçişler InvalidTransition ile reddedilir.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class AppState(str, Enum):
    START = "BAŞLANGIÇ"
    LOADING_RULES = "KURALLAR_YÜKLENİYOR"
    SCANNING = "TARANIYOR"
    READY = "HAZIR"
    REPORTING = "RAPORLANIYOR"
    CONFIRMATION = "ONAY_PANELİ"
    PASSWORD = "ŞİFRE_DOĞRULAMA"
    RUNNING = "ÇALIŞTIRILIYOR"
    SUMMARY = "ÖZET"
    EXIT = "ÇIKIŞ"


class Event(str, Enum):
    LOCK_ACQUIRED = "kilit alındı"
    RULES_LOADED = "varsayılan kurallar geçerli"
    DEFAULT_RULES_INVALID = "varsayılan dosya bozuk"
    SCAN_FINISHED = "tarama bitti"
    SCAN_CANCELLED = "kullanıcı iptal etti"
    SELECTION_CHANGED = "seçim değişti"
    AGE_CHANGED = "yaş değişti"
    REPORT = "raporla"
    REPORT_CLOSED = "rapor panelini kapat"
    CLEAN = "temizle"
    RESCAN = "yeniden tara"
    CANCEL = "iptal"
    CONFIRM = "onayla"
    PASSWORD_CORRECT = "doğru şifre"
    PASSWORD_WRONG = "yanlış şifre"
    PASSWORD_CANCELLED = "şifre girişini iptal et"
    EXECUTION_FINISHED = "tüm eylemler bitti"
    EXECUTION_CANCELLED = "çalıştırmayı iptal et"
    LOG_FAILED = "günlük yazılamadı"
    UNDO = "geri al"
    EXIT = "çık"


class ActionState(str, Enum):
    PENDING = "BEKLİYOR"
    REVALIDATING = "YENİDEN_DOĞRULANIYOR"
    RUNNING = "ÇALIŞIYOR"
    DONE = "BİTTİ"
    SKIPPED = "ATLANDI"
    ERROR = "HATA"


class InvalidTransition(ValueError):
    """Geçerli durumdan istenen olay gerçekleştirilemez."""


@dataclass(frozen=True)
class Transition:
    previous: AppState
    event: Event
    current: AppState
    warning: str | None = None
    exclude_sudo: bool = False


@dataclass
class StateMachine:
    state: AppState = AppState.START
    password_attempts: int = 0
    max_password_attempts: int = 3
    sudo_excluded: bool = False

    def dispatch(
        self,
        event: Event,
        *,
        selected_count: int | None = None,
        needs_sudo: bool = False,
    ) -> Transition:
        """Bir olayı uygular. Seçim/şifre koşulları çağıran tarafından verilir."""
        before = self.state
        after = before
        warning = None
        exclude_sudo = False

        if before is AppState.START and event is Event.LOCK_ACQUIRED:
            after = AppState.LOADING_RULES
        elif before is AppState.LOADING_RULES and event is Event.RULES_LOADED:
            after = AppState.SCANNING
        elif before is AppState.LOADING_RULES and event is Event.DEFAULT_RULES_INVALID:
            after = AppState.EXIT
        elif before is AppState.SCANNING and event in (Event.SCAN_FINISHED, Event.SCAN_CANCELLED):
            after = AppState.READY
        elif before is AppState.READY and event in (Event.SELECTION_CHANGED, Event.AGE_CHANGED):
            after = AppState.READY
        elif before is AppState.READY and event is Event.REPORT:
            after = AppState.REPORTING
        elif before is AppState.REPORTING and event is Event.REPORT_CLOSED:
            after = AppState.READY
        elif before is AppState.READY and event is Event.CLEAN:
            if selected_count is None or selected_count <= 0:
                warning = "Temizlemek için en az bir kural seçmelisin."
            else:
                # Sudo dışlaması ve deneme sayısı yalnızca önceki çalışmaya aittir.
                self.sudo_excluded = False
                self.password_attempts = 0
                after = AppState.CONFIRMATION
        elif before is AppState.READY and event is Event.RESCAN:
            after = AppState.SCANNING
        elif before is AppState.CONFIRMATION and event is Event.CANCEL:
            after = AppState.READY
        elif before is AppState.CONFIRMATION and event is Event.CONFIRM:
            after = AppState.PASSWORD if needs_sudo else AppState.RUNNING
        elif before is AppState.PASSWORD and event is Event.PASSWORD_CORRECT:
            self.password_attempts = 0
            after = AppState.RUNNING
        elif before is AppState.PASSWORD and event is Event.PASSWORD_WRONG:
            self.password_attempts += 1
            if self.password_attempts >= self.max_password_attempts:
                self.password_attempts = 0
                self.sudo_excluded = True
                exclude_sudo = True
                after = AppState.CONFIRMATION
            else:
                warning = f"Şifre yanlış. Kalan deneme: {self.max_password_attempts - self.password_attempts}."
                after = AppState.PASSWORD
        elif before is AppState.PASSWORD and event is Event.PASSWORD_CANCELLED:
            self.password_attempts = 0
            self.sudo_excluded = True
            exclude_sudo = True
            after = AppState.CONFIRMATION
        elif before is AppState.RUNNING and event in (
            Event.EXECUTION_FINISHED, Event.EXECUTION_CANCELLED, Event.LOG_FAILED
        ):
            after = AppState.SUMMARY
        elif before is AppState.SUMMARY and event is Event.UNDO:
            after = AppState.SUMMARY
        elif before is AppState.SUMMARY and event is Event.RESCAN:
            self.sudo_excluded = False
            after = AppState.SCANNING
        elif before is AppState.SUMMARY and event is Event.EXIT:
            after = AppState.EXIT
        else:
            raise InvalidTransition(f"{before.value} durumunda '{event.value}' olayı geçersiz")

        self.state = after
        return Transition(before, event, after, warning, exclude_sudo)


_ACTION_NEXT = {
    ActionState.PENDING: {ActionState.REVALIDATING},
    ActionState.REVALIDATING: {ActionState.RUNNING, ActionState.SKIPPED, ActionState.ERROR},
    ActionState.RUNNING: {ActionState.DONE, ActionState.SKIPPED, ActionState.ERROR},
    ActionState.DONE: set(),
    ActionState.SKIPPED: set(),
    ActionState.ERROR: set(),
}


def transition_action(current: ActionState, target: ActionState) -> ActionState:
    """Eylem alt durumunu yalnızca tanımlı sıradaki duruma ilerletir."""
    if target not in _ACTION_NEXT[current]:
        raise InvalidTransition(
            f"{current.value} durumundan {target.value} durumuna geçilemez"
        )
    return target
