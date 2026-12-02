"""Komut satırı yardımcıları. Aşama 2: hiçbir şey silmeyen `report` komutu."""

from __future__ import annotations

import sys
from pathlib import Path

from ..core.models import CLEANUP_AGES
from ..core.openfiles import running_apps, take_snapshot
from ..core.report import build_report, format_report
from ..core.rules import DefaultRulesError, load_rules
from ..core.safety import SafetyContext
from ..core.scanner import scan_all


def user_rules_path() -> Path:
    return Path.home() / ".config" / "supurge" / "user_rules.toml"


def run_report(select_all: bool = False, max_items: int = 10, age_args: list[str] | None = None,
               rules_path: str | None = None) -> int:
    """Tüm kuralları tarar ve raporu yazdırır. Dosyalara dokunmaz."""
    ages: dict[str, str] = {}
    for arg in age_args or []:
        rule_id, _, choice = arg.partition("=")
        if choice not in CLEANUP_AGES:
            print(f"Geçersiz yaş seçimi: {arg} (şunlardan biri olmalı: {', '.join(CLEANUP_AGES)})",
                  file=sys.stderr)
            return 2
        ages[rule_id] = choice

    home = str(Path.home())
    try:
        loaded = load_rules(rules_path or user_rules_path(), home)
    except DefaultRulesError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 2
    for w in loaded.warnings:
        print(f"Uyarı: {w}", file=sys.stderr)

    ctx = SafetyContext.build(home, loaded.never_touch)
    results = scan_all(loaded.rules, ctx, ages)
    try:
        snapshot = take_snapshot()
    except Exception as e:  # açık dosya denetimi başarısızsa rapor yine de üretilir
        print(f"Uyarı: açık dosya denetimi yapılamadı: {e}", file=sys.stderr)
        snapshot = None
    running = {r.id: running_apps(r.warn_if_running) for r in loaded.rules if r.warn_if_running}
    selected = {r.id for r in loaded.rules} if select_all else None
    report = build_report(loaded.rules, results, selected, ages, snapshot, running)
    print(format_report(report, home=home, max_items=max_items))
    return 0
