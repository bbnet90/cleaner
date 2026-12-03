from pathlib import Path

from textual.widgets import ProgressBar, Static

from supurge.app.state import AppState
from supurge.ui.app import SupurgeApp


class FakeOrchestrator:
    def __init__(self, home: Path):
        self.home = home
        self.state = AppState.START
        self.closed = False

    def close(self):
        self.closed = True


def test_textual_ana_ekran_bilesenleri_olusturulur(tmp_path):
    orchestrator = FakeOrchestrator(tmp_path)
    app = SupurgeApp(orchestrator)

    widgets = list(app.compose())

    assert any(isinstance(widget, ProgressBar) for widget in widgets)
    assert any(isinstance(widget, Static) and widget.id == "status" for widget in widgets)

    app._close_orchestrator()
    assert orchestrator.closed
