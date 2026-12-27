"""Komut satırı yardımcıları. Aşama 2: hiçbir şey silmeyen `report` komutu."""

from __future__ import annotations

import sys
import json
from pathlib import Path

from ..core.models import CLEANUP_AGES
from ..core.openfiles import running_apps, take_snapshot
from ..core.report import _short, build_report, format_report, format_size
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


def _current_report():
    home = str(Path.home())
    loaded = load_rules(user_rules_path(), home)
    for w in loaded.warnings:
        print(f"Uyarı: {w}", file=sys.stderr)
    ctx = SafetyContext.build(home, loaded.never_touch)
    results = scan_all(loaded.rules, ctx, {})
    try:
        snapshot = take_snapshot()
    except Exception:
        snapshot = None
    running = {r.id: running_apps(r.warn_if_running) for r in loaded.rules if r.warn_if_running}
    return build_report(loaded.rules, results, None, {}, snapshot, running), home


def run_panel() -> int:
    try:
        report, _ = _current_report()
    except DefaultRulesError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 2
    lines = [f"Seçili: {report.selected_rules} kural, {format_size(report.selected_bytes)} açılabilir"]
    if report.needs_sudo:
        lines.append("Seçili kurallar arasında sudo isteyen var, silme başlamadan şifre sorulur.")
    if report.open_incomplete:
        lines.append("Uyarı: bazı süreçlere erişilemedi, açık dosya denetimi eksik olabilir.")
    print(json.dumps({"title": "Süpürge", "lines": lines, "open": ["supurge", "ui"]}))
    return 0


def run_items() -> int:
    try:
        report, home = _current_report()
    except DefaultRulesError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 2
    items = [item for rr in report.rules for item in rr.items]
    items.sort(key=lambda item: item.size, reverse=True)
    if len(items) > 499:
        rows = [{"text": _short(item.path, home), "value": format_size(item.size)} for item in items[:498]]
        rows.append({"text": f"… ve {len(items) - 498} öğe daha"})
    else:
        rows = [{"text": _short(item.path, home), "value": format_size(item.size)} for item in items]
    print(json.dumps({"rows": rows}))
    return 0
