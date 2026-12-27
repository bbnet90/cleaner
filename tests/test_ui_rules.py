"""Arayüzü gerçek Orchestrator ve paketle gelen kurallarla açar; hiçbir şey silinmez."""

import asyncio
from pathlib import Path
import tempfile

import pytest
from textual.widgets import Checkbox, Select

from supurge.app import orchestrator as orchestrator_module
from supurge.app.orchestrator import Orchestrator
from supurge.app.state import AppState
from supurge.core.models import Item, ScanResult
from supurge.core.openfiles import OpenFilesSnapshot
from supurge.ui.app import ID_CATEGORY_FILTER, ID_SEARCH_INPUT, SupurgeApp

BIG = "/x/Büyük dosya [1.2] (kopya).iso"


@pytest.fixture
def orchestrator(monkeypatch):
    big = Item(path=BIG, size=600 * 1024 * 1024, mtime=0, kind="file", rule_id="bigfiles")
    monkeypatch.setattr(orchestrator_module, "scan_bigfiles", lambda *args: [big])
    # /tmp korumalı sayıldığı için sahte ev klasörü gerçek evin altında açılır.
    with tempfile.TemporaryDirectory(prefix=".supurge-test-", dir=Path.home()) as home:
        orch = Orchestrator(
            home,
            scan_fn=lambda rules, *args: [ScanResult(rule_id=rule.id) for rule in rules],
            snapshot_fn=lambda: OpenFilesSnapshot(frozenset(), False, 0.0),
        )
        orch.scan_starts = 0
        submit = orch._submit_scan

        def counted(progress=None):
            orch.scan_starts += 1
            return submit(progress)

        orch._submit_scan = counted
        yield orch
        orch.close()


async def wait_until(pilot, condition):
    """Koşul sağlanana kadar bekler; sabit süre yavaş CI makinesinde yetmiyor."""
    for _ in range(500):
        await pilot.pause(0.02)
        if condition():
            await pilot.pause()
            return
    raise AssertionError("beklenen arayüz durumu oluşmadı")


def run(orchestrator, check):
    async def go():
        app = SupurgeApp(orchestrator)
        async with app.run_test(size=(120, 60)) as pilot:
            await wait_until(
                pilot,
                lambda: len(app.query(".rule-row")) == len(orchestrator.loaded.rules) and app.query(".bigfile-row"),
            )
            await check(app, pilot)

    asyncio.run(go())


def test_varsayilan_kurallar_listelenir_ve_kendiliginden_yeniden_taranmaz(orchestrator):
    async def check(app, pilot):
        rules = orchestrator.loaded.rules
        assert len(rules) > 5
        assert len(app.query(".rule-row")) == len(rules)
        assert len(app.query(".age-select")) == sum(rule.age for rule in rules)
        await pilot.pause(1.0)  # yaş değişimi gecikmesinden (0,3 sn) uzun
        assert orchestrator.state is AppState.READY
        assert orchestrator.scan_starts == 1

    run(orchestrator, check)


def test_yas_degisince_bir_kez_yeniden_taranir(orchestrator):
    async def check(app, pilot):
        rule = next(rule for rule in orchestrator.loaded.rules if rule.age)
        app.query_one(f"#age-{rule.id}", Select).value = "3m"
        await wait_until(pilot, lambda: orchestrator.scan_starts == 2 and orchestrator.state is AppState.READY)
        await pilot.pause(1.0)  # ikinci bir tarama başlamamalı
        assert orchestrator.ages == {rule.id: "3m"}
        assert orchestrator.scan_starts == 2
        assert app.query_one(f"#age-{rule.id}", Select).value == "3m"

    run(orchestrator, check)


def test_kategori_ve_arama_filtresi_kalici(orchestrator):
    async def check(app, pilot):
        rules = orchestrator.loaded.rules
        category = rules[0].category
        expected = sum(rule.category == category for rule in rules)
        app.query_one(f"#{ID_CATEGORY_FILTER}", Select).value = category
        await wait_until(pilot, lambda: len(app.query(".rule-row")) == expected)
        await pilot.pause(0.3)
        assert app.query_one(f"#{ID_CATEGORY_FILTER}", Select).value == category
        assert len(app.query(".rule-row")) == expected < len(rules)

        app.query_one(f"#{ID_CATEGORY_FILTER}", Select).value = "all"
        await wait_until(pilot, lambda: len(app.query(".rule-row")) == len(rules))
        app.query_one(f"#{ID_SEARCH_INPUT}").value = rules[0].name
        await wait_until(pilot, lambda: 0 < len(app.query(".rule-row")) < len(rules))
        assert app.query_one(f"#check-{rules[0].id}", Checkbox)

    run(orchestrator, check)


def test_ozel_karakterli_buyuk_dosya_secilir(orchestrator):
    async def check(app, pilot):
        box = app.query_one(".bigfile-check", Checkbox)
        assert BIG in str(box.label)
        box.value = True
        await wait_until(pilot, lambda: orchestrator.bigfile_selected == {BIG})
        app.action_show_report()
        await wait_until(pilot, lambda: len(app.screen_stack) == 2)

    run(orchestrator, check)
