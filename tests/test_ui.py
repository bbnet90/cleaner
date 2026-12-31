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


def _hazir_uygulama(tmp_path):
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
    return SupurgeApp(orchestrator), orchestrator


def _ekran(ad):
    from supurge.ui.app import ConfirmScreen, ReportScreen, SudoPasswordScreen

    return {
        "ana": lambda: None,
        "rapor": lambda: ReportScreen("rapor\n" * 200),
        "onay": lambda: ConfirmScreen("Emin misin?"),
        "parola": lambda: SudoPasswordScreen(),
    }[ad]()


async def _kapandi_mi(app, pilot):
    for _ in range(40):
        if app._exit:
            return True
        await pilot.pause(0.05)
    return False


@pytest.mark.parametrize("ekran", ["ana", "rapor", "onay", "parola"])
def test_ctrl_c_her_ekrandan_cikar(tmp_path, ekran):
    import asyncio

    async def run():
        app, orchestrator = _hazir_uygulama(tmp_path)
        async with app.run_test() as pilot:
            await pilot.pause()
            screen = _ekran(ekran)
            if screen is not None:
                await app.push_screen(screen)
            await pilot.press("ctrl+c")
            assert await _kapandi_mi(app, pilot)
            assert orchestrator.closed

    asyncio.run(run())


def test_q_acilista_ve_rapor_hazirken_cikar(tmp_path):
    import asyncio

    async def run():
        app, _ = _hazir_uygulama(tmp_path)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one(f"#{ID_BTN_EXIT}").disabled is False
            await pilot.press("q")
            assert await _kapandi_mi(app, pilot)

    asyncio.run(run())


def test_aramada_q_yazilir_esc_kisayollari_geri_getirir(tmp_path):
    import asyncio

    async def run():
        app, _ = _hazir_uygulama(tmp_path)
        async with app.run_test() as pilot:
            await pilot.pause()
            field = app.query_one(f"#{ID_SEARCH_INPUT}")
            field.focus()
            await pilot.pause()
            await pilot.press("q")
            await pilot.pause()
            assert field.value == "q" and not app._exit
            await pilot.press("escape")
            await pilot.press("q")
            assert await _kapandi_mi(app, pilot)

    asyncio.run(run())


@pytest.mark.parametrize("ekran, sonuc", [("rapor", None), ("onay", False), ("parola", None)])
def test_esc_pencereyi_onaylamadan_kapatir(tmp_path, ekran, sonuc):
    import asyncio

    async def run():
        app, _ = _hazir_uygulama(tmp_path)
        async with app.run_test() as pilot:
            await pilot.pause()
            received = []
            await app.push_screen(_ekran(ekran), callback=received.append)
            await pilot.press("escape")
            await pilot.pause()
            assert received == [sonuc]
            assert not app._exit

    asyncio.run(run())


@pytest.mark.parametrize("tus", ["q", "ctrl+c"])
def test_temizlik_surerken_ilk_basis_durdurur_ikincisi_cikar(tmp_path, tus):
    import asyncio

    async def run():
        app, orchestrator = _hazir_uygulama(tmp_path)
        iptaller = []
        orchestrator.cancel_execution = lambda: iptaller.append(1)
        async with app.run_test() as pilot:
            await pilot.pause()
            orchestrator.state = AppState.RUNNING
            await pilot.press(tus)
            await pilot.pause(0.2)
            assert iptaller == [1] and not app._exit
            await pilot.press(tus)
            assert await _kapandi_mi(app, pilot)

    asyncio.run(run())
