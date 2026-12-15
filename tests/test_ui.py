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
