from pathlib import Path

from supurge.app.state import AppState
from supurge.ui.app import SupurgeApp


class FakeOrchestrator:
    def __init__(self, home: Path):
        self.home = home
        self.state = AppState.START
        self.closed = False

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
        async with app.run_test() as pilot:
            await pilot.app.push_screen(SudoPasswordScreen(error="Sudo parolası doğrulanamadı."))
            field = pilot.app.screen.query_one("#sudo-password", Input)
            assert field.password is True
            assert field.value == ""
            assert "secret" not in str(pilot.app.screen.error).lower()

    asyncio.run(check_screen())
