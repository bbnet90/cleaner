"""Sudo parola doğrulaması ve yetki ömrü yönetimi.

Parola yalnızca sudo doğrulama sürecinin stdin'ine verilir; argv, ortam,
çıktı veya günlüklerde tutulmaz. Yetki doğrulaması sonrası komutlar sudo -n
ile çalıştırılır ve çalışma bitince timestamp geçersiz kılınır.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class SudoVerification:
    authorized: bool
    reason: str = ""


def verify_sudo_password(password: str, timeout: int = 10) -> SudoVerification:
    """Parolayı stdin üzerinden doğrular. Hiçbir çıktı veya parola kaydetmez."""
    if not password or "\x00" in password or "\n" in password or "\r" in password:
        return SudoVerification(False, "Geçersiz parola girdisi.")
    try:
        secret = bytearray(password, "utf-8")
    except UnicodeError:
        return SudoVerification(False, "Geçersiz parola kodlaması.")
    secret.append(10)
    try:
        result = subprocess.run(
            ["sudo", "-S", "-p", "", "-v"],
            input=bytes(secret),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        return SudoVerification(result.returncode == 0, "" if result.returncode == 0 else "Sudo parolası doğrulanamadı.")
    except FileNotFoundError:
        return SudoVerification(False, "sudo komutu bulunamadı.")
    except subprocess.TimeoutExpired:
        return SudoVerification(False, "Sudo doğrulaması zaman aşımına uğradı.")
    except OSError:
        return SudoVerification(False, "Sudo doğrulaması başlatılamadı.")
    finally:
        for index in range(len(secret)):
            secret[index] = 0


def revoke_sudo_timestamp(timeout: int = 5) -> None:
    """Bu kullanıcıya ait sudo kimlik doğrulama timestamp'ini geçersiz kılar."""
    try:
        subprocess.run(
            ["sudo", "-k"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        # Yetkiyi kapatma denemesi best-effort'tür; parola veya çıktı sızdırılmaz.
        pass
