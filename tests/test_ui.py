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
    from textual.widgets import Input, Label, Static
    from supurge.ui.app import SudoPasswordScreen

    screen = SudoPasswordScreen(error="Sudo parolası doğrulanamadı.")
    widgets = list(screen.compose())
    password_input = next(widget for widget in widgets if isinstance(widget, Input))
    assert password_input.password is True
    assert password_input.value == ""
    visible_text = " ".join(
        str(getattr(widget, "renderable", "")) for widget in widgets
        if isinstance(widget, (Label, Static))
    )
    assert "secret" not in visible_text.lower()
