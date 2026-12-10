"""Textual terminal arayüzü. İş mantığı Orchestrator üzerinden yürütülür."""

from __future__ import annotations

import asyncio
import time

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button, Checkbox, Footer, Header, Input, Label, ProgressBar, Select, Static,
    )

from ..app.orchestrator import Orchestrator
from ..app.state import AppState
from ..core.models import Method, Risk
from ..core.report import AGE_LABELS, METHOD_LABELS, format_report, format_size


class ConfirmScreen(ModalScreen[bool]):
    """Yıkıcı işlem öncesi açık onay."""

    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical {
        width: 72; max-width: 90%; height: auto;
        border: thick $warning; background: $surface; padding: 1 2;
    }
    ConfirmScreen #confirm-actions { height: auto; align-horizontal: right; }
    """

    def __init__(self, message: str, title: str = "Temizliği onayla") -> None:
        super().__init__()
        self.message = message
        self.title_text = title

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title_text)
            yield Static(self.message)
            with Horizontal(id="confirm-actions"):
                yield Button("Vazgeç", id="cancel")
                yield Button("Onayla", variant="warning", id="confirm")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")


class SudoPasswordScreen(ModalScreen[bytearray | None]):
    """Sudo parolasını maskeli alır; hiçbir yerde saklamaz."""

    DEFAULT_CSS = """
    SudoPasswordScreen { align: center middle; }
    SudoPasswordScreen > Vertical {
        width: 72; max-width: 90%; height: auto;
        border: thick $warning; background: $surface; padding: 1 2;
    }
    SudoPasswordScreen #sudo-password { margin: 1 0; }
    SudoPasswordScreen #sudo-password-actions { height: auto; align-horizontal: right; }
    """

    def __init__(self, attempts_left: int = 3, error: str = "") -> None:
        super().__init__()
        self.attempts_left = attempts_left
        self.error = error

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Yönetici izni gerekiyor")
            yield Static("Seçili kurallardan en az biri sistem yöneticisi izni istiyor.")
            if self.error:
                yield Static(self.error)
            yield Static(f"Kalan parola denemesi: {self.attempts_left}")
            yield Input(placeholder="Sudo parolası", password=True, id="sudo-password")
            with Horizontal(id="sudo-password-actions"):
                yield Button("İptal", id="sudo-cancel")
                yield Button("Doğrula", variant="warning", id="sudo-verify")

    def _submit(self) -> None:
        field = self.query_one("#sudo-password", Input)
        password = bytearray(field.value.encode("utf-8"))
        field.value = ""
        self.dismiss(password)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "sudo-verify":
            self._submit()
        elif event.button.id == "sudo-cancel":
            self.query_one("#sudo-password", Input).value = ""
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "sudo-password":
            self._submit()


class ReportScreen(ModalScreen[None]):
    DEFAULT_CSS = """
    ReportScreen { align: center middle; }
    ReportScreen > Vertical {
        width: 90%; height: 90%; border: round $primary;
        background: $surface; padding: 1 2;
    }
    ReportScreen #report-body { height: 1fr; }
    """

    def __init__(self, report_text: str) -> None:
        super().__init__()
        self.report_text = report_text

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Ayrıntılı rapor — salt okunur")
            yield Static(self.report_text, id="report-body")
            yield Button("Kapat", variant="primary", id="close-report")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class SupurgeApp(App[None]):
    """Süpürge'nin ana Textual uygulaması."""

    TITLE = "Süpürge"
    SUB_TITLE = "Güvenli disk temizliği"
    BINDINGS = [
        ("r", "show_report", "Rapor"),
        ("c", "clean", "Temizle"),
        ("escape", "cancel_current", "İptal"),
        ("ctrl+c", "quit", "Çıkış"),
    ]
    CSS = """
    Screen { layout: vertical; }
    #intro { height: auto; padding: 0 1; }
    #status { height: auto; padding: 0 1; color: $text-muted; }
    #scan-progress { height: 1; margin: 0 1; }
    #totals { height: auto; padding: 1; border: round $primary; margin: 1; }
    #rules { height: 1fr; border: round $surface; margin: 0 1; }
    .rule-row { height: auto; min-height: 3; padding: 0 1; border-bottom: solid $surface; }
    .rule-check { width: 34%; }
    .rule-detail { width: 1fr; }
    .age-select { width: 22; }
    #actions { height: auto; padding: 1; align-horizontal: center; }
    #summary-panel { height: 1fr; padding: 1 2; }
    #summary-text { height: 1fr; }
    #footer-note { height: auto; padding: 0 1; color: $text-muted; }
    """

    def __init__(self, orchestrator: Orchestrator | None = None) -> None:
        super().__init__()
        self.orchestrator = orchestrator or Orchestrator()
        self._closing = False
        self._rendering = False
        self._last_scan_progress: float | None = None
        self._last_execution_progress: float | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(
            "Önce tarama ve rapor. Sen onaylamadan temizlik başlamaz.",
            id="intro",
        )
        yield Static("Başlatılıyor…", id="status")
        yield ProgressBar(total=None, show_eta=False, id="scan-progress")
        yield Static("Rapor hazırlanıyor…", id="totals")
        yield VerticalScroll(id="rules")
        with Vertical(id="summary-panel"):
            yield Static("", id="summary-text")
        with Horizontal(id="actions"):
            yield Button("Rapor", id="report")
            yield Button("Temizle", variant="warning", id="clean", disabled=True)
            yield Button("Taramayı iptal et", id="cancel-scan", disabled=True)
            yield Button("İşlemi durdur", id="cancel-execution", disabled=True)
            yield Button("Yeniden tara", id="rescan", disabled=True)
            yield Button("Geri al", id="undo", disabled=True)
            yield Button("Çıkış", id="exit", disabled=True)
        yield Static("Dry-run varsayılandır. Kullanıcı dosyaları kalıcı silinmez; çöp kutusuna taşınır.", id="footer-note")
        yield Footer()

    async def on_mount(self) -> None:
        self.query_one("#summary-panel").display = False
        self.query_one("#cancel-execution").display = False
        self.query_one("#cancel-scan").display = True
        self._set_status("Kurallar yükleniyor ve tarama başlıyor…")
        self._start_scan(initial=True)

    def _set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)

    def _scan_progress(self, rule_id: str, count: int, size: int) -> None:
        now = time.monotonic()
        if self._last_scan_progress is not None and now - self._last_scan_progress < 1.0:
            return
        self._last_scan_progress = now
        try:
            self.call_from_thread(
                self._set_status,
                f"Taranıyor: {rule_id} — {count} öğe, {format_size(size)}",
            )
        except RuntimeError:
            pass

    def _start_scan(self, *, initial: bool = False) -> None:
        if self.orchestrator.state is AppState.SCANNING:
            return
        self.query_one("#clean", Button).disabled = True
        self.query_one("#rescan", Button).disabled = True
        self.query_one("#cancel-scan", Button).disabled = False
        self.query_one("#scan-progress", ProgressBar).display = True
        self.query_one("#rules", VerticalScroll).display = False
        self.query_one("#summary-panel").display = False
        self.run_worker(self._scan_worker(initial=initial), name="scan", exclusive=True)

    async def _scan_worker(self, *, initial: bool = False) -> None:
        try:
            future = self.orchestrator.start(self._scan_progress) if initial else self.orchestrator.rescan(self._scan_progress)
            await asyncio.wrap_future(future)
            if self._closing:
                return
            report = self.orchestrator.finish_scan()
            await self._show_ready(report)
        except Exception as exc:
            self._set_status(f"Tarama başlatılamadı: {exc}")
            self.query_one("#cancel-scan", Button).disabled = True
            self.query_one("#exit", Button).disabled = False

    async def _show_ready(self, report) -> None:
        self._set_status("Tarama tamamlandı. Seçimleri gözden geçir.")
        self.query_one("#cancel-scan", Button).disabled = True
        self.query_one("#scan-progress", ProgressBar).display = False
        self.query_one("#clean", Button).disabled = report.selected_rules == 0
        self.query_one("#rescan", Button).disabled = False
        self.query_one("#rules", VerticalScroll).display = True
        await self._refresh_rules()
        self._update_totals()

    async def _refresh_rules(self) -> None:
        container = self.query_one("#rules", VerticalScroll)
        self._rendering = True
        try:
            await container.remove_children()
            report = self.orchestrator.report
            if report is None:
                return
            previous_category = None
            for rr in report.rules:
                rule = rr.rule
                if rule.category != previous_category:
                    previous_category = rule.category
                    await container.mount(Label(rule.category))
                risk = " · RİSKLİ" if rule.risk is Risk.RISKY else ""
                check = Checkbox(
                    f"{rule.name}{risk}",
                    value=rr.selected,
                    disabled=rule.method is Method.REPORT_ONLY,
                    id=f"check-{rule.id}",
                    classes="rule-check",
                )
                detail = (
                    f"{METHOD_LABELS[rule.method]} · {len(rr.items)} öğe · "
                    f"{format_size(rr.total_bytes) if rr.size_known else 'boyut bilinmiyor'}"
                )
                if rr.skipped_open:
                    detail += f" · {len(rr.skipped_open)} açık dosya atlanacak"
                if rule.reason:
                    detail += f"\n{rule.reason}"
                if rr.warnings:
                    detail += f"\nUyarı: {rr.warnings[0]}"
                row_widgets = [check, Static(detail, classes="rule-detail")]
                if rule.age:
                    options = [
                        (AGE_LABELS.get(age, age), age)
                        for age in ("1w", "1m", "3m")
                    ]
                    row_widgets.append(
                        Select(options, value=rr.age_choice or rule.default_age, allow_blank=False,
                               id=f"age-{rule.id}", classes="age-select")
                    )
                await container.mount(Horizontal(*row_widgets, classes="rule-row"))
        finally:
            self._rendering = False

    def _update_totals(self) -> None:
        report = self.orchestrator.report
        if report is None:
            return
        size = format_size(report.selected_bytes)
        if report.unknown_size_rules:
            size += f" + {report.unknown_size_rules} kuralın boyutu bilinmiyor"
        text = (
            f"Seçili: {report.selected_rules} kural · {report.selected_items} öğe · {size}\n"
            f"Açık dosya denetimi: {'eksik' if report.open_incomplete else 'tamam'}"
        )
        self.query_one("#totals", Static).update(text)
        self.query_one("#clean", Button).disabled = report.selected_rules == 0

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if self.orchestrator.state is not AppState.READY:
            return
        rule_id = event.checkbox.id.removeprefix("check-")
        try:
            self.orchestrator.set_selected(rule_id, event.value)
            self._update_totals()
        except Exception as exc:
            self._set_status(f"Seçim güncellenemedi: {exc}")

    def on_select_changed(self, event: Select.Changed) -> None:
        if self._rendering:
            return
        if self.orchestrator.state is not AppState.READY or event.value is Select.BLANK:
            return
        rule_id = event.select.id.removeprefix("age-")
        try:
            current_age = self.orchestrator.ages.get(rule_id)
            if current_age is None and self.orchestrator.report is not None:
                current_age = next(
                    (
                        rr.age_choice or rr.rule.default_age
                        for rr in self.orchestrator.report.rules
                        if rr.rule.id == rule_id
                    ),
                    None,
                )
            if str(event.value) == current_age:
                return
            self.orchestrator.set_age(rule_id, str(event.value))
            # Yaş eşiği tarama sonucunu etkiler; eski sonuçları yeniden etiketlemek yerine
            # taramayı yeni eşikle baştan yap.
            self._set_status("Yaş filtresi değişti; yeniden taranıyor…")
            self._start_scan()
        except Exception as exc:
            self._set_status(f"Yaş filtresi güncellenemedi: {exc}")

    def action_show_report(self) -> None:
        if self.orchestrator.state is not AppState.READY or self.orchestrator.report is None:
            return
        self.orchestrator.show_report()
        self.push_screen(
            ReportScreen(format_report(self.orchestrator.report, home=str(self.orchestrator.home))),
            callback=lambda _: self.orchestrator.close_report(),
        )

    def action_clean(self) -> None:
        self._begin_cleanup()

    def _begin_cleanup(self) -> None:
        if self.orchestrator.state is not AppState.READY:
            return
        transition = self.orchestrator.begin_cleanup()
        if transition.warning:
            self._set_status(transition.warning)
            return
        report = self.orchestrator.report
        message = (
            f"{report.selected_rules} kural ve {report.selected_items} öğe seçili.\n"
            f"Boyut: {format_size(report.selected_bytes)}"
            f"{' (bazı kuralların boyutu bilinmiyor)' if report.unknown_size_rules else ''}\n\n"
            "Bu işlem seçili kuralları çalıştırır. Kullanıcı dosyaları çöp kutusuna taşınır. "
            "Devam etmek istiyor musun?"
        )
        self.push_screen(ConfirmScreen(message), callback=self._confirmation_result)

    def _confirmation_result(self, confirmed: bool) -> None:
        if not confirmed:
            self.orchestrator.cancel_confirmation()
            self._set_status("Temizlik iptal edildi.")
            return
        transition = self.orchestrator.confirm_cleanup()
        if transition.current is AppState.PASSWORD:
            self._show_sudo_password()
        elif transition.current is AppState.RUNNING:
            self._start_execution()

    def _show_sudo_password(self, error: str = "") -> None:
        attempts_left = self.orchestrator.machine.max_password_attempts - self.orchestrator.machine.password_attempts
        self.push_screen(
            SudoPasswordScreen(attempts_left=max(1, attempts_left), error=error),
            callback=self._sudo_password_result,
        )

    def _sudo_password_result(self, password: bytearray | None) -> None:
        if password is None:
            transition = self.orchestrator.sudo_cancelled()
            self._confirm_without_sudo(transition.warning)
            return
        self.run_worker(self._verify_sudo_worker(password), name="sudo-verify", exclusive=True)

    async def _verify_sudo_worker(self, password: bytearray) -> None:
        try:
            transition = await asyncio.to_thread(self.orchestrator.verify_sudo, password)
        finally:
            for index in range(len(password)):
                password[index] = 0
        if self._closing:
            return
        if self.orchestrator.state is AppState.PASSWORD:
            error = self.orchestrator.sudo_error or (transition.warning if transition else "Parola doğrulanamadı.")
            self._show_sudo_password(error)
        elif self.orchestrator.state is AppState.CONFIRMATION:
            self._confirm_without_sudo("Üç başarısız deneme nedeniyle sudo kuralları çıkarıldı.")
        elif self.orchestrator.state is AppState.RUNNING:
            self._start_execution()

    def _confirm_without_sudo(self, reason: str | None = None) -> None:
        message = (
            f"{reason or 'Sudo doğrulaması iptal edildi.'}\n\n"
            "Sudo isteyen kurallar bu çalışma için çıkarılacak. Kalan seçili kurallarla devam edilsin mi?"
        )
        self.push_screen(
            ConfirmScreen(message, title="Sudo kurallarını çıkar"),
            callback=self._sudo_exclusion_confirmation,
        )

    def _sudo_exclusion_confirmation(self, confirmed: bool) -> None:
        if not confirmed:
            self.orchestrator.cancel_confirmation()
            self._set_status("Temizlik iptal edildi.")
            return
        transition = self.orchestrator.confirm_cleanup()
        if transition.current is AppState.RUNNING:
            self._set_status("Sudo isteyen kurallar çıkarıldı; kalan işlemler başlıyor.")
            self._start_execution()

    def _start_execution(self) -> None:
        self._set_status("Temizlik çalışıyor…")
        self.query_one("#scan-progress", ProgressBar).display = True
        self.query_one("#clean", Button).disabled = True
        self.query_one("#cancel-execution", Button).disabled = False
        self.query_one("#cancel-execution", Button).display = True
        self.run_worker(self._execute_worker(), name="execute", exclusive=True)

    def _execution_progress(self, rule_id: str, count: int, total: int) -> None:
        now = time.monotonic()
        if self._last_execution_progress is not None and now - self._last_execution_progress < 1.0:
            return
        self._last_execution_progress = now
        try:
            self.call_from_thread(
                self._set_status,
                f"İşleniyor: {rule_id} — {count}/{total}",
            )
        except RuntimeError:
            pass

    def _item_state(self, rule_id: str, target: str, state: str) -> None:
        try:
            self.call_from_thread(
                self._set_status,
                f"{state}: {rule_id} — {target}",
            )
        except RuntimeError:
            pass

    async def _execute_worker(self) -> None:
        try:
            summary = await asyncio.to_thread(
                self.orchestrator.execute,
                progress=self._execution_progress,
                item_state=self._item_state,
            )
            if not self._closing:
                self._show_summary(summary)
        except Exception as exc:
            if not self._closing:
                self._show_summary(None, error=str(exc))

    def _show_summary(self, summary, error: str | None = None) -> None:
        self.query_one("#rules", VerticalScroll).display = False
        self.query_one("#scan-progress", ProgressBar).display = False
        self.query_one("#totals", Static).display = False
        self.query_one("#summary-panel").display = True
        self.query_one("#cancel-execution", Button).disabled = True
        self.query_one("#cancel-execution", Button).display = False
        self.query_one("#rescan", Button).disabled = False
        self.query_one("#exit", Button).disabled = False
        if summary is None:
            body = f"Çalışma güvenli biçimde durdu.\n\nHata: {error or 'Bilinmeyen hata'}"
            self.query_one("#undo", Button).disabled = True
        else:
            body = (
                f"Çalışma tamamlandı{' (iptal edildi)' if summary.cancelled else ''}.\n\n"
                f"Tamamlanan: {summary.done}\n"
                f"Atlanan: {summary.skipped_count}\n"
                f"Hatalı: {summary.error_count}\n"
                f"Kalıcı silmeyle açılan alan: {format_size(summary.freed_bytes)}\n"
                f"Çöp kutusuna taşınan: {format_size(summary.moved_bytes)}\n\n"
                f"Günlük: {summary.log_path}\n"
                "Geri alma yalnızca çöp kutusuna taşınan öğeleri geri getirir."
            )
            self.query_one("#undo", Button).disabled = summary.moved_bytes <= 0
        self.query_one("#summary-text", Static).update(body)
        self._set_status("Özet")

    def action_cancel_current(self) -> None:
        if self.orchestrator.state is AppState.SCANNING:
            self.orchestrator.cancel_scan()
            self._set_status("Tarama iptal ediliyor…")
        elif self.orchestrator.state is AppState.RUNNING:
            self.orchestrator.cancel_execution()
            self._set_status("Mevcut öğe tamamlanacak, kalanlar atlanacak.")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "report":
            self.action_show_report()
        elif button_id == "clean":
            self._begin_cleanup()
        elif button_id == "cancel-scan":
            self.action_cancel_current()
        elif button_id == "cancel-execution":
            self.action_cancel_current()
        elif button_id == "rescan":
            if self.orchestrator.state in (AppState.READY, AppState.SUMMARY):
                self.query_one("#totals", Static).display = True
                self._start_scan()
        elif button_id == "undo":
            self.run_worker(self._undo_worker(), name="undo", exclusive=True)
        elif button_id == "exit":
            if self.orchestrator.state is AppState.SUMMARY:
                self.orchestrator.exit()
            else:
                self._close_orchestrator()
            self.exit()

    async def _undo_worker(self) -> None:
        try:
            result = await asyncio.to_thread(self.orchestrator.undo)
            self._set_status(f"Geri alma tamamlandı: {result}")
            self.query_one("#undo", Button).disabled = True
        except Exception as exc:
            self._set_status(f"Geri alma başarısız: {exc}")

    def _close_orchestrator(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.orchestrator.close()
        except Exception:
            pass

    def action_quit(self) -> None:
        self._close_orchestrator()
        self.exit()


def run() -> None:
    SupurgeApp().run()
