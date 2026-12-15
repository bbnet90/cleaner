from pathlib import Path

import pytest
from textual.containers import VerticalScroll

from supurge.app.state import AppState
from supurge.core.models import Item
from supurge.core.report import Report
from supurge.ui.app import (
    ID_BTN_CLEAN,
    ID_BTN_EXIT,
    ID_BTN_RESCAN,
    ID_BTN_UNDO,
    ID_CATEGORY_FILTER,
    ID_FILTER_ROW,
    ID_KEYBOARD_HINTS,
    ID_SEARCH_INPUT,
    SupurgeApp,
)


class FakeOrchestrator:
    def __init__(self, home: Path):
        self.home = home
        self.state = AppState.START
        self.closed = False
        self.report: Report | None = None
        self.bigfiles: list[Item] = []
        self.bigfile_selected: set[str] = set()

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


def test_filter_ve_klavye_ipuclari_gorunur(tmp_path):
    """Arama, kategori filtresi ve klavye ipuçları UI'da mevcut olmalı."""
    orchestrator = FakeOrchestrator(tmp_path)
    app = SupurgeApp(orchestrator)

    import asyncio

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one(f"#{ID_FILTER_ROW}") is not None
            assert app.query_one(f"#{ID_SEARCH_INPUT}") is not None
            assert app.query_one(f"#{ID_CATEGORY_FILTER}") is not None
            assert app.query_one(f"#{ID_KEYBOARD_HINTS}") is not None

    asyncio.run(run())


def test_bos_durum_kural_yoksa_gosterilir(tmp_path):
    """Hiç kural eşleşmediğinde 'Kural bulunamadı' mesajı gösterilmeli."""
    orchestrator = FakeOrchestrator(tmp_path)
    orchestrator.state = AppState.READY
    orchestrator.report = Report(
        rules=[],
        selected_rules=0,
        selected_items=0,
        selected_bytes=0,
        bigfiles=[],
        bigfile_selected=set(),
    )
    app = SupurgeApp(orchestrator)

    import asyncio

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            await app._show_ready(orchestrator.report)
            await pilot.pause()
            rules_container = app.query_one("#rules", VerticalScroll)
            labels = rules_container.query("Label")
            assert len(labels) == 1  # Only the empty state label

    asyncio.run(run())


def test_buton_durumlari_guncellenir(tmp_path):
    """Temizle butonu seçime göre etkinleştirilip devre dışı bırakılmalı."""
    orchestrator = FakeOrchestrator(tmp_path)
    orchestrator.state = AppState.READY
    orchestrator.report = Report(
        rules=[],
        selected_rules=0,
        selected_items=0,
        selected_bytes=0,
        bigfiles=[],
        bigfile_selected=set(),
    )
    app = SupurgeApp(orchestrator)

    import asyncio

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            await app._show_ready(orchestrator.report)
            await pilot.pause()
            assert app.query_one(f"#{ID_BTN_CLEAN}").disabled is True
            assert app.query_one(f"#{ID_BTN_RESCAN}").disabled is False
            assert app.query_one(f"#{ID_BTN_EXIT}").disabled is False

    asyncio.run(run())
