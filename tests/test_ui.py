import asyncio
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

from textual.widgets import Select

from supurge.app.state import AppState
from supurge.core.models import Method, Risk
from supurge.ui.app import SupurgeApp


class FakeOrchestrator:
    def __init__(self, home: Path):
        self.home = home
        self.state = AppState.START
        self.closed = False

    def close(self):
        self.closed = True


class ScanOrchestrator:
    def __init__(self, home: Path):
        self.home = home
        self.state = AppState.START
        self.closed = False
        self.ages = {"cache": "1m"}
        self.start_calls = 0
        self.set_age_calls = []

        rule = SimpleNamespace(
            id="cache",
            name="Önbellek",
            category="Test",
            method=Method.TRASH,
            risk=Risk.SAFE,
            reason="",
            age=True,
            default_age="1m",
        )
        rule_report = SimpleNamespace(
            rule=rule,
            selected=True,
            age_choice="1m",
            items=[],
            total_bytes=0,
            size_known=True,
            skipped_open=[],
            warnings=[],
        )
        self.report = SimpleNamespace(
            rules=[rule_report],
            selected_rules=1,
            selected_items=0,
            selected_bytes=0,
            unknown_size_rules=0,
            open_incomplete=False,
        )

    def start(self, progress=None):
        self.start_calls += 1
        self.state = AppState.SCANNING
        future = Future()
        future.set_result([])
        return future

    def finish_scan(self):
        self.state = AppState.READY
        return self.report

    def set_age(self, rule_id: str, choice: str):
        self.set_age_calls.append((rule_id, choice))
        self.ages[rule_id] = choice
        self.report.rules[0].age_choice = choice
        return self.report

    def close(self):
        self.closed = True


def test_textual_uygulama_olusturulur_ve_kapanis_temizligi_yapar(tmp_path):
    orchestrator = FakeOrchestrator(tmp_path)
    app = SupurgeApp(orchestrator)

    assert app.TITLE == "Süpürge"
    app._close_orchestrator()
    assert orchestrator.closed




def test_sudo_parola_alani_maskelidir_ve_gizli_deger_gostermez():
    import asyncio

    from textual.app import App
    from textual.widgets import Input
    from supurge.ui.app import SudoPasswordScreen

    class Harness(App):
        pass

    async def check_screen():
        app = Harness()
        received = []
        screen = SudoPasswordScreen(error="Sudo parolası doğrulanamadı.")
        async with app.run_test() as pilot:
            await pilot.app.push_screen(screen, callback=received.append)
            field = screen.query_one("#sudo-password", Input)
            assert field.password is True
            field.value = "secret-screen-test"
            screen._submit()
            await pilot.pause()
            assert field.value == ""
            assert received == [bytearray(b"secret-screen-test")]
            assert "secret-screen-test" not in str(screen.error)
            for index in range(len(received[0])):
                received[0][index] = 0

    asyncio.run(check_screen())



def test_age_select_refresh_same_value_and_real_change_scan_behavior(tmp_path, monkeypatch):
    async def check():
        orchestrator = ScanOrchestrator(tmp_path)
        app = SupurgeApp(orchestrator)

        async with app.run_test() as pilot:
            for _ in range(5):
                await pilot.pause(0.05)

            assert orchestrator.state is AppState.READY
            assert orchestrator.start_calls == 1

            scan_requests = []
            monkeypatch.setattr(
                app,
                "_start_scan",
                lambda **kwargs: scan_requests.append(kwargs),
            )

            # Yeniden çizim yeni Select örnekleri üretir; başlangıç değeri olayları
            # yeni bir tarama başlatmamalıdır.
            await app._refresh_rules()
            await pilot.pause(0.05)
            age_select = app.query_one("#age-cache", Select)
            assert age_select.value == "1m"
            assert scan_requests == []

            # Aynı değere ait Select.Changed olayı no-op olmalıdır.
            app.on_select_changed(Select.Changed(age_select, "1m"))
            assert orchestrator.set_age_calls == []
            assert scan_requests == []

            # Gerçek bir yaş değişikliği yalnızca bir tarama isteği üretmelidir.
            app.on_select_changed(Select.Changed(age_select, "3m"))
            assert orchestrator.set_age_calls == [("cache", "3m")]
            assert orchestrator.ages["cache"] == "3m"
            assert scan_requests == [{}]

    asyncio.run(check())
