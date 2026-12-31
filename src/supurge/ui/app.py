"""Textual terminal arayüzü. İş mantığı Orchestrator üzerinden yürütülür."""

from __future__ import annotations

import asyncio

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button, Checkbox, Footer, Header, Input, Label, ProgressBar, Select, Static,
    )

from ..app.orchestrator import Orchestrator
from ..app.state import AppState
from ..core.models import Method, Risk
from ..core.report import AGE_LABELS, METHOD_LABELS, format_report, format_size

# Widget ID constants (avoid magic strings)
ID_CHECK = "check-"
ID_AGE = "age-"
ID_BIGFILE = "bigfile-"
ID_BTN_REPORT = "report"
ID_BTN_CLEAN = "clean"
ID_BTN_CANCEL_SCAN = "cancel-scan"
ID_BTN_CANCEL_EXEC = "cancel-execution"
ID_BTN_RESCAN = "rescan"
ID_BTN_UNDO = "undo"
ID_BTN_EXIT = "exit"
ID_BTN_CONFIRM = "confirm"
ID_BTN_CANCEL = "cancel"
ID_BTN_SUDO_CANCEL = "sudo-cancel"
ID_BTN_SUDO_VERIFY = "sudo-verify"
ID_BTN_CLOSE_REPORT = "close-report"
ID_SUDO_PASSWORD = "sudo-password"

# CSS query selector constants
Q_BTN_CLEAN = "#clean"
Q_BTN_RESCAN = "#rescan"
Q_BTN_EXIT = "#exit"
Q_BTN_UNDO = "#undo"
Q_SCAN_PROGRESS = "#scan-progress"

ID_SEARCH_INPUT = "search-input"
ID_CATEGORY_FILTER = "category-filter"
ID_FILTER_STATUS = "filter-status"
ID_FILTER_ROW = "filter-row"
ID_KEYBOARD_HINTS = "keyboard-hints"


class ConfirmScreen(ModalScreen[bool]):
    """Yıkıcı işlem öncesi açık onay."""

    AUTO_FOCUS = "*"
    BINDINGS = [("escape", "dismiss(False)", "Vazgeç")]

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

    AUTO_FOCUS = "*"
    BINDINGS = [("escape", "cancel_password", "İptal")]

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
            self.action_cancel_password()

    def action_cancel_password(self) -> None:
        self.query_one("#sudo-password", Input).value = ""
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "sudo-password":
            self._submit()


class ReportScreen(ModalScreen[None]):
    AUTO_FOCUS = "#report-scroll"
    BINDINGS = [("escape,q", "dismiss(None)", "Kapat")]
    DEFAULT_CSS = """
    ReportScreen { align: center middle; }
    ReportScreen > Vertical {
        width: 90%; height: 90%; border: round $primary;
        background: $surface; padding: 1 2;
    }
    ReportScreen #report-scroll { height: 1fr; }
    """

    def __init__(self, report_text: str) -> None:
        super().__init__()
        self.report_text = report_text

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Ayrıntılı rapor — salt okunur")
            with VerticalScroll(id="report-scroll"):
                yield Static(self.report_text, id="report-body", markup=False)
            yield Button("Kapat", variant="primary", id="close-report")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class SupurgeApp(App[None]):
    """Süpürge'nin ana Textual uygulaması."""

    TITLE = "Süpürge"
    SUB_TITLE = "Güvenli disk temizliği"
    # Arama kutusu açılışta odaklanırsa r, c ve q kısayol olmaz, kutuya yazılır.
    AUTO_FOCUS = ""
    BINDINGS = [
        ("r", "show_report", "Rapor"),
        ("c", "clean", "Temizle"),
        ("escape", "cancel_current", "İptal"),
        ("q", "quit", "Çıkış"),
        # Öncelikli olmazsa açık pencereler ctrl+c'yi metin kopyalama sayar.
        Binding("ctrl+c", "quit", "Çıkış", show=False, priority=True),
    ]
    CSS = """
    Screen { layout: vertical; }
    #intro { height: auto; padding: 0 1; }
    #status { height: auto; padding: 0 1; color: $text-muted; }
    #scan-progress { height: 1; margin: 0 1; }
    #totals { height: auto; padding: 1; border: round $primary; margin: 1; }
    #filter-row { height: auto; padding: 0 1; margin: 0 1; }
    #search-input { width: 30; margin: 0 1; }
    #category-filter { width: 22; margin: 0 1; }
    #filter-status { width: 1fr; color: $text-muted; text-align: right; margin: 0 1; }
    #rules { height: 1fr; border: round $surface; margin: 0 1; }
    #bigfiles { height: auto; border: round $surface; margin: 0 1; }
    .rule-row { height: auto; min-height: 3; padding: 0 1; border-bottom: solid $surface; }
    .rule-check { width: 34%; }
    .rule-detail { width: 1fr; }
    .age-select { width: 22; }
    .bigfile-row { height: auto; min-height: 1; padding: 0 1; border-bottom: solid $surface; }
    .bigfile-check { width: 34%; }
    .bigfile-detail { width: 1fr; }
    #actions { height: auto; padding: 1; align-horizontal: center; }
    #summary-panel { height: 1fr; padding: 1 2; }
    #summary-text { height: 1fr; }
    #footer-note { height: auto; padding: 0 1; color: $text-muted; }
    #keyboard-hints { height: auto; padding: 0 1; color: $text-muted; text-align: center; }
    """

    def __init__(self, orchestrator: Orchestrator | None = None) -> None:
        super().__init__()
        self.orchestrator = orchestrator or Orchestrator()
        self._closing = False
        self._stop_requested = False
        self._list_lock = asyncio.Lock()
        self._rule_rows: dict[str, object] = {}
        self._age_selects: dict[str, object] = {}
        self._bigfile_rows: dict[str, object] = {}
        self._bigfile_paths: dict[str, str] = {}
        self._pending_rescan = False
        self._rescan_timer: object | None = None
        self._search_text: str = ""
        self._category_filter: str | None = None
        self._all_categories: list[str] = []

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(
            "Önce tarama ve rapor. Sen onaylamadan temizlik başlamaz.",
            id="intro",
        )
        yield Static("Başlatılıyor…", id="status", markup=False)
        yield ProgressBar(total=None, show_eta=False, id="scan-progress")
        yield Static("Rapor hazırlanıyor…", id="totals")
        with Horizontal(id=ID_FILTER_ROW):
            yield Input(placeholder="Ara…", id=ID_SEARCH_INPUT)
            yield Select([("Tümü", "all")], value="all", id=ID_CATEGORY_FILTER, allow_blank=False)
            yield Static("", id="filter-status")
        yield VerticalScroll(id="rules")
        yield VerticalScroll(id="bigfiles")
        with Vertical(id="summary-panel"):
            yield Static("", id="summary-text")
        with Horizontal(id="actions"):
            yield Button("Rapor", id=ID_BTN_REPORT)
            yield Button("Temizle", variant="warning", id=ID_BTN_CLEAN, disabled=True)
            yield Button("Taramayı iptal et", id=ID_BTN_CANCEL_SCAN, disabled=True)
            yield Button("İşlemi durdur", id=ID_BTN_CANCEL_EXEC, disabled=True)
            yield Button("Yeniden tara", id=ID_BTN_RESCAN, disabled=True)
            yield Button("Geri al", id=ID_BTN_UNDO, disabled=True)
            yield Button("Çıkış", id=ID_BTN_EXIT)
        yield Static("Dry-run varsayılandır. Kullanıcı dosyaları kalıcı silinmez; çöp kutusuna taşınır.", id="footer-note")
        yield Static("r: Rapor · c: Temizle · esc: İptal · q: Çıkış", id=ID_KEYBOARD_HINTS)
        yield Footer()

    async def on_mount(self) -> None:
        self.query_one("#summary-panel").display = False
        self.query_one("#cancel-execution").display = False
        self.query_one("#cancel-scan").display = True
        self.query_one("#rules", VerticalScroll).display = False
        self.query_one("#bigfiles", VerticalScroll).display = False
        self._set_status("Kurallar yükleniyor ve tarama başlıyor…")
        self._start_scan(initial=True)

    def _set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)

    def _scan_progress(self, rule_id: str, count: int, size: int) -> None:
        try:
            self.call_from_thread(
                self._set_status,
                f"Taranıyor: {rule_id} — {count} öğe, {format_size(size)}",
            )
        except RuntimeError:
            pass

    def _start_scan(self, *, initial: bool = False) -> None:
        self.query_one(Q_BTN_CLEAN, Button).disabled = True
        self.query_one(Q_BTN_RESCAN, Button).disabled = True
        self.query_one("#cancel-scan", Button).disabled = False
        self.query_one(Q_SCAN_PROGRESS, ProgressBar).display = True
        self.query_one("#rules", VerticalScroll).display = False
        self.query_one("#bigfiles", VerticalScroll).display = False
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
            self.query_one(Q_SCAN_PROGRESS, ProgressBar).display = False
            self.query_one("#rules", VerticalScroll).display = True
            self.query_one("#bigfiles", VerticalScroll).display = True
            self.query_one("#exit", Button).disabled = False
            self.query_one(Q_BTN_CLEAN, Button).disabled = True
            self.query_one(Q_BTN_RESCAN, Button).disabled = False

    async def _build_rule_list(self) -> None:
        # Tarama işçisi ve filtre olayları listeyi aynı anda kurarsa kimlikler çakışır.
        async with self._list_lock:
            await self._rebuild_rules()

    async def _rebuild_rules(self) -> None:
        container = self.query_one("#rules", VerticalScroll)
        await container.remove_children()
        self._rule_rows.clear()
        self._age_selects.clear()
        report = self.orchestrator.report
        if report is None:
            return
        # Collect categories for filter dropdown
        categories = sorted({rr.rule.category for rr in report.rules})
        if self._category_filter not in (None, *categories):
            self._category_filter = None
        if categories != self._all_categories:
            self._all_categories = categories
            cat_select = self.query_one(f"#{ID_CATEGORY_FILTER}", Select)
            # set_options seçimi sıfırlar; kullanıcının seçimi korunur, olay üretilmez.
            with self.prevent(Select.Changed):
                cat_select.set_options([("Tümü", "all")] + [(c, c) for c in categories])
                cat_select.value = self._category_filter or "all"
        # Filter rules by search text and category
        filtered = []
        search = self._search_text.lower()
        for rr in report.rules:
            rule = rr.rule
            if search and search not in rule.name.lower() and search not in rule.category.lower():
                continue
            if self._category_filter and self._category_filter != "all" and rule.category != self._category_filter:
                continue
            filtered.append(rr)
        if not filtered:
            await container.mount(Label("Kural bulunamadı."))
            return
        previous_category = None
        for rr in filtered:
            rule = rr.rule
            if rule.category != previous_category:
                previous_category = rule.category
                await container.mount(Label(rule.category))
            row = self._make_rule_row(rule, rr)
            self._rule_rows[rule.id] = row
            await container.mount(row)

    async def _build_bigfile_list(self) -> None:
        container = self.query_one("#bigfiles", VerticalScroll)
        await container.remove_children()
        self._bigfile_rows.clear()
        self._bigfile_paths.clear()
        report = self.orchestrator.report
        if report is None or not report.bigfiles:
            await container.mount(Label("Büyük dosya bulunamadı."))
            return
        await container.mount(Label("Büyük Dosyalar (çöp kutusuna taşınacak):"))
        for index, item in enumerate(report.bigfiles):
            checked = item.path in report.bigfile_selected
            # Dosya yolu geçerli bir widget kimliği değildir ("/", "." ve boşluk içerir).
            check_id = f"{ID_BIGFILE}{index}"
            self._bigfile_paths[check_id] = item.path
            check = Checkbox(
                Text(f"{format_size(item.size)}  {item.path}"),
                value=checked,
                id=check_id,
                classes="bigfile-check",
            )
            detail = Static(f"Değiştirildi: {item.mtime:.0f}", classes="bigfile-detail")
            row = Horizontal(check, detail, classes="bigfile-row")
            self._bigfile_rows[item.path] = row
            await container.mount(row)

    def _make_rule_row(self, rule, rr) -> object:
        risk = " · RİSKLİ" if rule.risk is Risk.RISKY else ""
        check = Checkbox(
            f"{rule.name}{risk}",
            value=rr.selected,
            disabled=rule.method is Method.REPORT_ONLY,
            id=f"check-{rule.id}",
            classes="rule-check",
        )
        row_widgets = [check, Static(self._format_detail(rule, rr), classes="rule-detail", markup=False)]
        if rule.age:
            options = [
                (AGE_LABELS.get(age, age), age)
                for age in ("1w", "1m", "3m")
            ]
            age_select = Select(options, value=rr.age_choice or rule.default_age, allow_blank=False,
                                id=f"age-{rule.id}", classes="age-select")
            # Satır henüz ekranda değil, query_one ile aranamaz; referansı burada sakla.
            self._age_selects[rule.id] = age_select
            row_widgets.append(age_select)
        return Horizontal(*row_widgets, classes="rule-row")

    def _format_detail(self, rule, rr) -> str:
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
        return detail

    def _update_rule_widget(self, rule_id: str) -> None:
        report = self.orchestrator.report
        if report is None:
            return
        rr = next((r for r in report.rules if r.rule.id == rule_id), None)
        if rr is None:
            return
        rule = rr.rule
        row = self._rule_rows.get(rule_id)
        if row is None:
            return
        check = row.query_one(f"#check-{rule_id}", Checkbox)
        risk = " · RİSKLİ" if rule.risk is Risk.RISKY else ""
        check.label = f"{rule.name}{risk}"
        check.value = rr.selected
        check.disabled = rule.method is Method.REPORT_ONLY
        row.query_one(".rule-detail", Static).update(self._format_detail(rule, rr))
        if rule.age and rule_id in self._age_selects:
            self._age_selects[rule_id].value = rr.age_choice or rule.default_age

    async def _show_ready(self, report) -> None:
        self._set_status("Tarama tamamlandı. Seçimleri gözden geçir.")
        self.query_one("#cancel-scan", Button).disabled = True
        self.query_one(Q_SCAN_PROGRESS, ProgressBar).display = False
        self.query_one(Q_BTN_CLEAN, Button).disabled = report.selected_rules == 0 and not report.bigfile_selected
        self.query_one(Q_BTN_RESCAN, Button).disabled = False
        self.query_one("#rules", VerticalScroll).display = True
        self.query_one("#bigfiles", VerticalScroll).display = True
        await self._build_rule_list()
        await self._build_bigfile_list()
        self._update_totals()
        self._update_filter_status()

    def _update_totals(self) -> None:
        report = self.orchestrator.report
        if report is None:
            return
        size = format_size(report.selected_bytes)
        if report.unknown_size_rules:
            size += f" + {report.unknown_size_rules} kuralın boyutu bilinmiyor"
        bf_count = len(report.bigfile_selected)
        total_rules = report.selected_rules + (1 if bf_count else 0)
        total_items = report.selected_items + bf_count
        text = (
            f"Seçili: {report.selected_rules} kural · {total_items} öğe · {size}\n"
            f"Açık dosya denetimi: {'eksik' if report.open_incomplete else 'tamam'}"
        )
        self.query_one("#totals", Static).update(text)
        self.query_one(Q_BTN_CLEAN, Button).disabled = total_rules == 0

    def _update_filter_status(self) -> None:
        report = self.orchestrator.report
        if report is None:
            return
        search = self._search_text.lower()
        category = self._category_filter
        matching = 0
        for rr in report.rules:
            rule = rr.rule
            if search and search not in rule.name.lower() and search not in rule.category.lower():
                continue
            if category and category != "all" and rule.category != category:
                continue
            matching += 1
        total = len(report.rules)
        status_widget = self.query_one(f"#{ID_FILTER_STATUS}", Static)
        if category and category != "all":
            status_widget.update(f"Kategori: {category} · {matching}/{total} kural")
        elif search:
            status_widget.update(f"Arama: '{search}' · {matching}/{total} kural")
        else:
            status_widget.update(f"{total} kural")

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if self.orchestrator.state is not AppState.READY:
            return
        cid = event.checkbox.id
        if cid.startswith(ID_BIGFILE):
            path = self._bigfile_paths.get(cid)
            if path is None:
                return
            try:
                self.orchestrator.set_bigfile_selected(path, event.value)
                self._update_totals()
            except Exception as exc:
                self._set_status(f"Büyük dosya seçimi güncellenemedi: {exc}")
            return
        rule_id = cid.removeprefix("check-")
        try:
            self.orchestrator.set_selected(rule_id, event.value)
            self._update_totals()
        except Exception as exc:
            self._set_status(f"Seçim güncellenemedi: {exc}")

    async def on_input_changed(self, event: Input.Changed) -> None:
        if self.orchestrator.state is not AppState.READY:
            return
        if event.input.id == ID_SEARCH_INPUT:
            self._search_text = event.value or ""
            await self._build_rule_list()
            self._update_totals()
            self._update_filter_status()

    async def on_select_changed(self, event: Select.Changed) -> None:
        if self.orchestrator.state is not AppState.READY or event.value is Select.BLANK:
            return
        select_id = event.select.id
        if select_id == ID_CATEGORY_FILTER:
            self._category_filter = None if event.value == "all" else str(event.value)
            await self._build_rule_list()
            self._update_totals()
            self._update_filter_status()
            return
        rule_id = select_id.removeprefix(ID_AGE)
        # Select ekrana gelirken de Changed gönderir; değer aynıysa yeniden tarama yok.
        report = self.orchestrator.report
        rule_report = next((r for r in report.rules if r.rule.id == rule_id), None) if report else None
        if rule_report is not None and event.value == (rule_report.age_choice or rule_report.rule.default_age):
            return
        try:
            self.orchestrator.set_age(rule_id, str(event.value))
            self._update_totals()
            if self._rescan_timer is not None:
                self._rescan_timer.stop()
            self._pending_rescan = True
            self._rescan_timer = self.set_timer(0.3, self._debounced_rescan)
        except Exception as exc:
            self._set_status(f"Yaş filtresi güncellenemedi: {exc}")

    def _debounced_rescan(self) -> None:
        self._rescan_timer = None
        if not self._pending_rescan:
            return
        self._pending_rescan = False
        self._set_status("Yaş filtresi değişti; yeniden taranıyor…")
        self._start_scan()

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
        progress_bar = self.query_one(Q_SCAN_PROGRESS, ProgressBar)
        report = self.orchestrator.report
        progress_bar.total = report.selected_items if report else 0
        progress_bar.progress = 0
        progress_bar.display = True
        self.query_one(Q_BTN_CLEAN, Button).disabled = True
        self.query_one("#cancel-execution", Button).disabled = False
        self.query_one("#cancel-execution", Button).display = True
        self.run_worker(self._execute_worker(), name="execute", exclusive=True)

    def _execution_progress(self, rule_id: str, count: int, total: int) -> None:
        try:
            self.call_from_thread(
                self._set_status,
                f"İşleniyor: {rule_id} — {count}/{total}",
            )
            progress_bar = self.query_one(Q_SCAN_PROGRESS, ProgressBar)
            if total > 0:
                progress_bar.total = total
            progress_bar.progress = count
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
        self._stop_requested = False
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
        self.query_one(Q_SCAN_PROGRESS, ProgressBar).display = False
        self.query_one(Q_SCAN_PROGRESS, ProgressBar).progress = 0
        self.query_one("#totals", Static).display = False
        self.query_one("#summary-panel").display = True
        self.query_one("#cancel-execution", Button).disabled = True
        self.query_one("#cancel-execution", Button).display = False
        self.query_one(Q_BTN_RESCAN, Button).disabled = False
        self.query_one(Q_BTN_EXIT, Button).disabled = False
        if summary is None:
            body = f"Çalışma güvenli biçimde durdu.\n\nHata: {error or 'Bilinmeyen hata'}"
            self.query_one(Q_BTN_UNDO, Button).disabled = True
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
            self.query_one(Q_BTN_UNDO, Button).disabled = summary.moved_bytes <= 0
        self.query_one("#summary-text", Static).update(body)
        self._set_status("Özet")

    def action_cancel_current(self) -> None:
        if isinstance(self.focused, Input):
            self.set_focus(None)  # yazmayı bitir, kısayollar yeniden çalışsın
        if self.orchestrator.state is AppState.SCANNING:
            self.orchestrator.cancel_scan()
            self._set_status("Tarama iptal ediliyor…")
        elif self.orchestrator.state is AppState.RUNNING:
            self.orchestrator.cancel_execution()
            self._set_status("Mevcut öğe tamamlanacak, kalanlar atlanacak.")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == ID_BTN_REPORT:
            self.action_show_report()
        elif button_id == ID_BTN_CLEAN:
            self._begin_cleanup()
        elif button_id == ID_BTN_CANCEL_SCAN:
            self.action_cancel_current()
        elif button_id == ID_BTN_CANCEL_EXEC:
            self.action_cancel_current()
        elif button_id == ID_BTN_RESCAN:
            if self.orchestrator.state in (AppState.READY, AppState.SUMMARY):
                self.query_one("#totals", Static).display = True
                self._start_scan()
        elif button_id == ID_BTN_UNDO:
            self.run_worker(self._undo_worker(), name="undo", exclusive=True)
        elif button_id == ID_BTN_EXIT:
            self.action_quit()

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

    async def _exit_worker(self) -> None:
        try:
            await asyncio.to_thread(self.orchestrator.close)
        except Exception:
            pass
        self.exit()

    def action_quit(self) -> None:
        if self.orchestrator.state is AppState.RUNNING and not self._stop_requested:
            # Yanlış bir tuş temizliği özetsiz yarıda bırakmasın: önce durdur, özet gelsin.
            self._stop_requested = True
            self.action_cancel_current()
            self._set_status("Temizlik durduruluyor, özet gelecek. Hemen çıkmak için yeniden bas.")
            return
        self.run_worker(self._exit_worker(), name="exit", exclusive=True)


def run() -> None:
    SupurgeApp().run()
