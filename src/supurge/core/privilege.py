"""Sudo kimlik doğrulama ve yetki ömrü yönetimi.

Parola yalnızca doğrulama alt sürecinin stdin akışına gider. Komut satırı,
ortam, çıktı, hata metni ve günlüklerde tutulmaz.
"""
from __future__ import annotations

import subprocess

# Güvenli varsayılan: sudo timestamp doğrulaması + sonraki komutlarda sudo -n.
# Parolayı her komuta stdin ile verme yedeği bilerek kapalıdır.
SUDO_STDIN_FALLBACK_ENABLED = False


def verify_password(password: bytearray) -> bool:
    """Parolayı sudo -S üzerinden doğrular ve verilen bytearray'i daima sıfırlar."""
    try:
        if not isinstance(password, bytearray) or not password or any(
            value in password for value in (0, 10, 13)
        ):
            return False
        payload = bytearray(password)
        payload.append(10)
        try:
            result = subprocess.run(
                ["sudo", "-S", "-p", "", "-v"],
                input=bytes(payload),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
                shell=False,
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return False
        finally:
            for index in range(len(payload)):
                payload[index] = 0
    finally:
        if isinstance(password, bytearray):
            for index in range(len(password)):
                password[index] = 0


def drop_privileges() -> None:
    """Sudo kimlik doğrulama timestamp'ini kapatmayı dener."""
    try:
        subprocess.run(
            ["sudo", "-k"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
            shell=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        # Kapatma en iyi çabadır; hiçbir çıktı veya gizli veri yayılmaz.
        pass
