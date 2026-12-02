"""Güvenlik denetimleri: izin verilen kökler, çıplak yol reddi, sembolik bağlantı kuralı.

Şüphe halinde her zaman reddeder. Bu modül hiçbir aşamada gevşetilmez.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# Ev klasörünün dışında kural yazılabilen kökler.
SYSTEM_ROOTS = ("/tmp", "/var/tmp", "/var/cache")

# Kendisi bir kural kökü ya da silme hedefi olamayacak yollar.
FORBIDDEN_EXACT = frozenset({
    "/", "/var", "/var/cache", "/usr", "/etc", "/home", "/root", "/boot", "/opt",
    "/srv", "/mnt", "/media", "/bin", "/sbin", "/lib", "/lib64", "/dev", "/proc",
    "/sys", "/run",
})

# Ev klasörü altında her zaman korunan yollar (göreli).
BUILTIN_DENIED_REL = (
    ".ssh", ".gnupg", ".password-store", ".local/share/keyrings",
    ".mozilla", ".thunderbird", ".config/google-chrome", ".config/chromium",
    ".config/Code/User",
)

_GLOB_CHARS = "*?["


@dataclass(frozen=True)
class SafetyVerdict:
    ok: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.ok


def _within(child: str, parent: str) -> bool:
    """child, parent'in kendisi ya da altında mı? (yollar normalleştirilmiş olmalı)"""
    if parent == "/":
        return True
    return child == parent or child.startswith(parent + "/")


def glob_prefix(path: str) -> str:
    """Yolun ilk joker karakterinden önceki kısmı."""
    out: list[str] = []
    for part in path.split("/"):
        if any(c in part for c in _GLOB_CHARS):
            break
        out.append(part)
    return "/".join(out) or "/"


def _deny(reason: str) -> SafetyVerdict:
    return SafetyVerdict(False, reason)


@dataclass(frozen=True)
class SafetyContext:
    home: str
    never_touch: tuple[str, ...] = ()

    @classmethod
    def build(cls, home: str, never_touch: tuple[str, ...] | list[str] = ()) -> "SafetyContext":
        return cls(os.path.normpath(home), tuple(os.path.normpath(p) for p in never_touch))

    @property
    def allowed_roots(self) -> tuple[str, ...]:
        return (self.home,) + SYSTEM_ROOTS

    @property
    def denied(self) -> tuple[str, ...]:
        builtin = tuple(os.path.join(self.home, rel) for rel in BUILTIN_DENIED_REL)
        return builtin + self.never_touch

    def expand(self, raw: str) -> str:
        """`~` açar, yolu normalleştirir. Geçersizse ValueError fırlatır."""
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("boş yol")
        if "\x00" in raw:
            raise ValueError("geçersiz karakter")
        if raw == "~":
            p = self.home
        elif raw.startswith("~/"):
            p = os.path.join(self.home, raw[2:])
        elif raw.startswith("~"):
            raise ValueError("~kullanıcı biçimi desteklenmez")
        elif raw.startswith("/"):
            p = raw
        else:
            raise ValueError("yol mutlak olmalı ya da ~ ile başlamalı")
        if ".." in p.split("/"):
            raise ValueError("'..' içeren yol")
        p = os.path.normpath(p)
        if p.startswith("//"):
            p = "/" + p.lstrip("/")
        return p

    def validate_rule_path(self, raw: str) -> SafetyVerdict:
        """Kural dosyasındaki bir yolun yüklenmeye uygun olup olmadığı."""
        try:
            p = self.expand(raw)
        except ValueError as e:
            return _deny(str(e))
        prefix = glob_prefix(p)
        if prefix in FORBIDDEN_EXACT or prefix == self.home:
            return _deny("yol çok geniş")
        if not any(_within(prefix, r) for r in self.allowed_roots):
            return _deny("izin verilen köklerin dışında")
        for d in self.denied:
            if _within(prefix, d):
                return _deny("korumalı bir klasörün içinde")
            if _within(d, prefix):
                return _deny("korumalı bir klasörü kapsıyor")
        return SafetyVerdict(True)

    def check_action_path(self, path: str, scope_root: str) -> SafetyVerdict:
        """Bir eylemden hemen önce hedef yolu yeniden doğrular.

        `scope_root`: öğenin ait olduğu kural kökü (ya da büyük dosya tarama kökü).
        Sembolik bağlantının kendisi işlenebilir, ama bağlantı üzerinden dışarı çıkılamaz.
        """
        if not isinstance(path, str) or not path.startswith("/") or "\x00" in path:
            return _deny("geçersiz yol")
        if ".." in path.split("/"):
            return _deny("'..' içeren yol")
        path = os.path.normpath(path)
        scope = os.path.normpath(scope_root)
        if not any(_within(scope, r) for r in self.allowed_roots):
            return _deny("kapsam izin verilen köklerin dışında")
        if path == scope:
            return _deny("kural kök klasörüne dokunulamaz")
        if not _within(path, scope):
            return _deny("yol kapsamın dışında")

        real_parent = os.path.realpath(os.path.dirname(path))
        real_scope = os.path.realpath(scope)
        if not _within(real_parent, real_scope):
            return _deny("sembolik bağlantı kapsam dışına çıkıyor")

        target = os.path.join(real_parent, os.path.basename(path))
        real_roots = [os.path.realpath(r) for r in self.allowed_roots]
        if target in FORBIDDEN_EXACT or target in real_roots:
            return _deny("izin verilen bir kökün kendisi silinemez")
        if not any(_within(target, r) for r in real_roots):
            return _deny("izin verilen köklerin dışında")
        for d in self.denied:
            if _within(path, d) or _within(target, os.path.realpath(d)):
                return _deny("korumalı klasör")
        return SafetyVerdict(True)
