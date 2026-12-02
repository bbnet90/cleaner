"""Kural yükleme ve doğrulama.

Varsayılan kurallar paketle gelir (bozuksa uygulama başlamaz). Kullanıcı kuralları
`user_rules.toml` içinde olur: yeni kurallar, `never_touch` koruma listesi ve
`disable` (varsayılan kuralları gizleme). Geçersiz kullanıcı kuralı yalnızca uyarı üretir.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .models import ALLOWED_COMMANDS, AGE_DAYS, CLEANUP_AGES, Method, Risk, Rule
from .safety import SafetyContext, glob_prefix

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_PLACEHOLDER_RE = re.compile(r"\{[^}]*\}")
_KNOWN_KEYS = {
    "id", "name", "category", "method", "paths", "exclude", "risk", "reason", "age",
    "default_age", "command", "needs_sudo", "warn_if_running", "skip_open_files",
    "own_files_only", "default",
}
_PATH_METHODS = {Method.DELETE, Method.TRASH, Method.EMPTY_TRASH}


class RuleError(ValueError):
    """Tek bir kuralın geçersiz olduğunu belirtir."""


class DefaultRulesError(RuntimeError):
    """Paketle gelen varsayılan kurallar bozuk. Uygulama başlamamalı."""


@dataclass
class LoadResult:
    rules: list[Rule] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    never_touch: tuple[str, ...] = ()


def _get_str(raw: dict, key: str) -> str:
    v = raw.get(key)
    if not isinstance(v, str) or not v.strip():
        raise RuleError(f"'{key}' boş olmayan bir metin olmalı")
    return v.strip()


def _get_bool(raw: dict, key: str, default: bool = False) -> bool:
    v = raw.get(key, default)
    if not isinstance(v, bool):
        raise RuleError(f"'{key}' true ya da false olmalı")
    return v


def _get_list(raw: dict, key: str) -> tuple[str, ...]:
    v = raw.get(key, [])
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise RuleError(f"'{key}' bir metin listesi olmalı")
    return tuple(v)


def parse_rule(raw: dict, ctx: SafetyContext) -> tuple[Rule, list[str]]:
    """Ham sözlüğü doğrulayıp Rule üretir. Geçersizse RuleError fırlatır."""
    if not isinstance(raw, dict):
        raise RuleError("kural bir tablo olmalı")
    warnings: list[str] = []
    for key in sorted(set(raw) - _KNOWN_KEYS):
        warnings.append(f"bilinmeyen alan yok sayıldı: '{key}'")

    rule_id = _get_str(raw, "id")
    if not _ID_RE.match(rule_id):
        raise RuleError("'id' küçük harf, rakam ve tire içermeli")
    name = _get_str(raw, "name")
    category = _get_str(raw, "category")
    try:
        method = Method(raw.get("method"))
    except ValueError:
        raise RuleError(f"geçersiz 'method': {raw.get('method')!r}") from None
    try:
        risk = Risk(raw.get("risk", "safe"))
    except ValueError:
        raise RuleError(f"geçersiz 'risk': {raw.get('risk')!r}") from None

    paths = []
    for p in _get_list(raw, "paths"):
        verdict = ctx.validate_rule_path(p)
        if not verdict:
            raise RuleError(f"yol reddedildi ({p}): {verdict.reason}")
        paths.append(ctx.expand(p))
    excludes = []
    for p in _get_list(raw, "exclude"):
        verdict = ctx.validate_rule_path(p)
        if not verdict:
            raise RuleError(f"hariç tutulan yol reddedildi ({p}): {verdict.reason}")
        excludes.append(ctx.expand(p))

    if method in _PATH_METHODS and not paths:
        raise RuleError(f"'{method.value}' yöntemi için en az bir yol gerekli")
    if method is Method.COMMAND and paths:
        raise RuleError("komut kuralında yol olmaz")

    command = _get_list(raw, "command")
    needs_sudo = _get_bool(raw, "needs_sudo")
    age = _get_bool(raw, "age")
    if method is Method.COMMAND:
        if not command:
            raise RuleError("komut kuralı için 'command' gerekli")
        if command[0] not in ALLOWED_COMMANDS:
            raise RuleError(f"komuta izin yok: {command[0]!r}")
        uses_days = False
        for arg in command:
            if "\x00" in arg:
                raise RuleError("komut argümanında geçersiz karakter")
            for token in _PLACEHOLDER_RE.findall(arg):
                if token != "{days}":
                    raise RuleError(f"geçersiz yer tutucu: {token}")
                uses_days = True
        if uses_days and not age:
            raise RuleError("{days} kullanan komut için age = true olmalı")
    elif command:
        raise RuleError("'command' yalnızca komut kurallarında olur")
    if needs_sudo and method is not Method.COMMAND:
        raise RuleError("'needs_sudo' yalnızca komut kurallarında olur")

    default_age = raw.get("default_age")
    if age:
        if default_age is None:
            default_age = "1m"
        if default_age not in CLEANUP_AGES:
            raise RuleError(f"'default_age' şunlardan biri olmalı: {', '.join(CLEANUP_AGES)}")
    elif default_age is not None:
        warnings.append("'age' kapalıyken 'default_age' yok sayıldı")
        default_age = None
    assert default_age is None or default_age in AGE_DAYS

    default = _get_bool(raw, "default")
    if risk is Risk.RISKY and default:
        warnings.append("riskli kural varsayılan olarak kapalı yüklendi")
        default = False

    rule = Rule(
        id=rule_id, name=name, category=category, method=method,
        paths=tuple(paths), exclude=tuple(excludes), risk=risk,
        reason=str(raw.get("reason", "")), age=age, default_age=default_age,
        command=command, needs_sudo=needs_sudo,
        warn_if_running=_get_list(raw, "warn_if_running"),
        skip_open_files=_get_bool(raw, "skip_open_files"),
        own_files_only=_get_bool(raw, "own_files_only"),
        default=default,
    )
    return rule, [f"{rule_id}: {w}" for w in warnings]


def _read_default_rules() -> list[dict]:
    try:
        text = (resources.files("supurge") / "data" / "default_rules.toml").read_text(encoding="utf-8")
        data = tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise DefaultRulesError(f"varsayılan kural dosyası okunamadı: {e}") from e
    rules = data.get("rule", [])
    if not isinstance(rules, list) or not rules:
        raise DefaultRulesError("varsayılan kural dosyasında kural yok")
    return rules


def _conflicts_with_never_touch(rule: Rule, full: SafetyContext) -> bool:
    return any(not full.validate_rule_path(p) for p in rule.paths)


def load_rules(user_rules_path: str | Path | None = None, home: str | None = None) -> LoadResult:
    """Varsayılan ve kullanıcı kurallarını yükler."""
    home = home or str(Path.home())
    result = LoadResult()
    base = SafetyContext.build(home)

    user_data: dict = {}
    if user_rules_path is not None and Path(user_rules_path).is_file():
        try:
            user_data = tomllib.loads(Path(user_rules_path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
            result.warnings.append(f"kullanıcı kural dosyası okunamadı, yok sayıldı: {e}")

    never: list[str] = []
    raw_never = user_data.get("never_touch", [])
    if not isinstance(raw_never, list):
        result.warnings.append("'never_touch' bir liste olmalı, yok sayıldı")
        raw_never = []
    for p in raw_never:
        try:
            never.append(base.expand(p))
        except ValueError as e:
            result.warnings.append(f"koruma listesi girdisi atlandı ({p!r}): {e}")
    result.never_touch = tuple(never)
    full = SafetyContext.build(home, never)

    disabled = user_data.get("disable", [])
    if not isinstance(disabled, list):
        result.warnings.append("'disable' bir liste olmalı, yok sayıldı")
        disabled = []

    seen: set[str] = set()
    for raw in _read_default_rules():
        try:
            rule, warns = parse_rule(raw, base)
        except RuleError as e:
            raise DefaultRulesError(f"varsayılan kural geçersiz ({raw.get('id', '?')}): {e}") from e
        if rule.id in seen:
            raise DefaultRulesError(f"varsayılan kural kimliği tekrar ediyor: {rule.id}")
        seen.add(rule.id)
        result.warnings.extend(warns)
        if rule.id in disabled:
            continue
        if _conflicts_with_never_touch(rule, full):
            result.warnings.append(f"{rule.id}: koruma listesiyle çakıştığı için atlandı")
            continue
        result.rules.append(rule)

    user_rules = user_data.get("rule", [])
    if not isinstance(user_rules, list):
        result.warnings.append("'rule' tablo listesi olmalı, yok sayıldı")
        user_rules = []
    for raw in user_rules:
        label = raw.get("id", "?") if isinstance(raw, dict) else "?"
        try:
            rule, warns = parse_rule(raw, base)
        except RuleError as e:
            result.warnings.append(f"kullanıcı kuralı atlandı ({label}): {e}")
            continue
        if rule.id in seen:
            result.warnings.append(f"kullanıcı kuralı atlandı ({rule.id}): bu kimlik zaten var")
            continue
        if _conflicts_with_never_touch(rule, full):
            result.warnings.append(f"{rule.id}: koruma listesiyle çakıştığı için atlandı")
            continue
        seen.add(rule.id)
        result.warnings.extend(warns)
        result.rules.append(rule)
    return result
