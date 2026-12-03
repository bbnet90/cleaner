import asyncio
from concurrent.futures import Future
from pathlib import Path

from supurge.app.state import AppState
from supurge.core.report import Report
from supurge.ui.app import SupurgeApp


class FakeOrchestrator:
    def __init__(self, home: Path):
        self.home = home
        self.state = AppState.START
        self.report = Report()
        self.closed = False

    def start(self, progress=None):
        future = Future()
        future.set_result([])
        return future

    def finish_scan(self):
        self.state = AppState.READY
        return self.report

    def close(self):
        self.closed = True


def test_textual_ana_ekran_tarama_sonrasi_hazir_durumuna_gelir(tmp_path):
    async def exercise():
        orchestrator = FakeOrchestrator(tmp_path)
        app = SupurgeApp(orchestrator)
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            assert orchestrator.state is AppState.READY
            assert app.query_one("#rules").display
            assert app.query_one("#clean").disabled
            await pilot.press("ctrl+c")
            assert orchestrator.closed

    asyncio.run(exercise())
