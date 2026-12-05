"""Testlerde uygulama normal kullanıcı olarak çalışır; root reddi ayrı test edilir."""
import os

import pytest


@pytest.fixture(autouse=True)
def pretend_non_root(monkeypatch):
    # CI/yerel testler root olarak çalıştırılsa bile normal kullanıcı davranışını
    # test et. Root güvenlik kontrolü özel testinde bu değer 0'a çevrilir.
    if hasattr(os, "geteuid"):
        monkeypatch.setattr(os, "geteuid", lambda: 1000)
