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
