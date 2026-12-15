"""Dry-run raporu: neyin, ne kadar, hangi kuraldan silineceğini gösterir. Hiçbir şeye dokunmaz."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Item, Method, Risk, Rule, ScanResult
from .openfiles import OpenFilesSnapshot, split_open

AGE_LABELS = {"1w": "1 haftadan eski", "1m": "1 aydan eski", "3m": "3 aydan eski"}
METHOD_LABELS = {
    Method.DELETE: "siler",
    Method.TRASH: "çöp kutusuna taşır",
    Method.EMPTY_TRASH: "çöp kutusundan siler",
    Method.COMMAND: "komut çalıştırır",
    Method.REPORT_ONLY: "yalnızca raporlar",
}


@dataclass
class RuleReport:
    rule: Rule
    selected: bool
    age_choice: str | None
    items: list[Item]                 # işlem görecekler (açık dosyalar hariç)
    skipped_open: list[Item]          # açık olduğu için atlananlar
    total_bytes: int
    size_known: bool
    warnings: list[str]
    notes: list[str]
    command_preview: tuple[str, ...]
    running_apps: list[str]


@dataclass
class Report:
    rules: list[RuleReport] = field(default_factory=list)
    selected_bytes: int = 0
    selected_items: int = 0
    selected_rules: int = 0
    unknown_size_rules: int = 0       # seçili ama boyutu bilinmeyen kurallar
    needs_sudo: bool = False          # seçili bir sudo kuralı var mı
    open_incomplete: bool = False     # bazı süreçlere erişilemedi
    bigfiles: list[Item] = field(default_factory=list)    # büyük dosya öğeleri
    bigfile_selected: set[str] = field(default_factory=set)  # seçili büyük dosya yolları


def format_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"  # pragma: no cover


def build_report(
    rules: list[Rule],
    results: list[ScanResult],
    selected: set[str] | None = None,
    ages: dict[str, str] | None = None,
    open_snapshot: OpenFilesSnapshot | None = None,
    running: dict[str, list[str]] | None = None,
    bigfiles: list[Item] | None = None,
    bigfile_selected: set[str] | None = None,
) -> Report:
    """Tarama sonuçlarından rapor üretir.

    `selected`: seçili kural kimlikleri (None ise her kuralın varsayılanı).
    `running`: kural kimliği -> şu an çalışan uygulamalar (uyarı için).
    `bigfiles`: büyük dosya tarama sonuçları.
    `bigfile_selected`: seçili büyük dosya yolları.
    """
    by_id = {r.id: r for r in rules}
    ages = ages or {}
    running = running or {}
    report = Report()
    for res in results:
        rule = by_id.get(res.rule_id)
        if rule is None:
            continue
        is_selected = rule.default if selected is None else rule.id in selected
        items, skipped = list(res.items), []
        if open_snapshot is not None and rule.skip_open_files:
            items, skipped = split_open(items, open_snapshot)
        items.sort(key=lambda i: i.size, reverse=True)
        if skipped:
            total = sum(i.size for i in items)
        else:
            total = res.total_bytes
        rr = RuleReport(
            rule=rule, selected=is_selected,
            age_choice=(ages.get(rule.id) or rule.default_age) if rule.age else None,
            items=items, skipped_open=skipped, total_bytes=total,
            size_known=res.size_known, warnings=list(res.warnings), notes=list(res.notes),
            command_preview=res.command_preview, running_apps=running.get(rule.id, []),
        )
        report.rules.append(rr)
        if is_selected and rule.method is not Method.REPORT_ONLY:
            report.selected_rules += 1
            report.selected_bytes += total
            report.selected_items += len(items)
            if not res.size_known:
                report.unknown_size_rules += 1
            if rule.needs_sudo:
                report.needs_sudo = True

    report.bigfiles = list(bigfiles or [])
    report.bigfile_selected = set(bigfile_selected or [])
    report.selected_items += len(report.bigfile_selected)
    report.selected_bytes += sum(i.size for i in report.bigfiles if i.path in report.bigfile_selected)
    report.selected_rules += 1 if report.bigfile_selected else 0

    if open_snapshot is not None:
        report.open_incomplete = open_snapshot.incomplete
    return report


def _short(path: str, home: str | None) -> str:
    if home and (path == home or path.startswith(home + "/")):
        return "~" + path[len(home):]
    return path


def format_report(report: Report, home: str | None = None, max_items: int = 10) -> str:
    """Raporu düz metin olarak biçimlendirir."""
    lines = ["Süpürge raporu (hiçbir şey silinmedi)"]
    summary = f"Seçili: {report.selected_rules} kural, {format_size(report.selected_bytes)} açılabilir"
    if report.unknown_size_rules:
        summary += f" (+ boyutu bilinmeyen {report.unknown_size_rules} kural)"
    lines.append(summary)
    if report.needs_sudo:
        lines.append("Seçili kurallar arasında sudo isteyen var, silme başlamadan şifre sorulur.")
    if report.open_incomplete:
        lines.append("Uyarı: bazı süreçlere erişilemedi, açık dosya denetimi eksik olabilir.")

    category = None
    for rr in report.rules:
        rule = rr.rule
        if rule.category != category:
            category = rule.category
            lines += ["", f"== {category} =="]
        box = "[x]" if rr.selected else "[ ]"
        head = f"{box} {rule.name}"
        if rule.risk is Risk.RISKY:
            head += "  [RİSKLİ]"
        lines.append(head)
        detail = [METHOD_LABELS[rule.method]]
        if rr.age_choice:
            detail.append(AGE_LABELS.get(rr.age_choice, rr.age_choice))
        if rule.method is not Method.COMMAND:
            detail.append(f"{len(rr.items)} öğe")
        size = format_size(rr.total_bytes) if rr.size_known else (
            f"~{format_size(rr.total_bytes)}" if rr.total_bytes else "boyut bilinmiyor")
        detail.append(size)
        lines.append("    " + ", ".join(detail))
        if rule.reason:
            lines.append(f"    Not: {rule.reason}")
        if rr.command_preview:
            prefix = "sudo " if rule.needs_sudo else ""
            lines.append(f"    Komut: {prefix}{' '.join(rr.command_preview)}")
        for n in rr.notes:
            lines.append(f"    ({n})")
        if rr.running_apps:
            lines.append(f"    Uyarı: {', '.join(rr.running_apps)} açık, kapatırsan daha temiz olur")
        if rr.skipped_open:
            lines.append(f"    {len(rr.skipped_open)} dosya açık olduğu için atlanır")
        shown = rr.items[:max_items]
        for item in shown:
            lines.append(f"      {format_size(item.size):>9}  {_short(item.path, home)}")
        if len(rr.items) > len(shown):
            lines.append(f"      ... ve {len(rr.items) - len(shown)} öğe daha")
        for w in rr.warnings[:3]:
            lines.append(f"    ! {w}")
        if len(rr.warnings) > 3:
            lines.append(f"    ! ... ve {len(rr.warnings) - 3} uyarı daha")

    # Büyük dosyalar bölümü
    if report.bigfiles:
        lines += ["", "== Büyük Dosyalar =="]
        bf_selected = report.bigfile_selected
        for item in report.bigfiles:
            box = "[x]" if item.path in bf_selected else "[ ]"
            short = _short(item.path, home)
            lines.append(f"{box} {format_size(item.size):>9}  {short}")
        if len(report.bigfiles) > max_items:
            lines.append(f"    ... ve {len(report.bigfiles) - max_items} büyük dosya daha")

    return "\n".join(lines)
