"""HRMA — "Yapay zekâ ile tasarla" köprüsü (V308 / AI-PANEL).

Kullanıcının KENDİ kurduğu, değiştirilmemiş iki komut satırı aracını arka
planda, görünmeden çalıştırır ve ikisini de tek bir sohbet paneline bağlar:

* Codex  → ``codex app-server`` (stdio, satır başına JSON);
* Claude → ``claude -p`` yapısal kipi (stream-json giriş/çıkış).

HRMA bu araçları paketlemez, indirmez; API anahtarı istemez; giriş bilgisi
okumaz, saklamaz, aktarmaz. Giriş sağlayıcının kendi tarayıcı sayfasında
tamamlanır. İki sağlayıcıya da yalnız HRMA'nın MCP araçları açılır.

Tehdit ⟷ önlem eşleşmesi: ``tests/ai_bridge/test_ai_bridge_guvenlik.py`` (T1–T8);
ters mutasyon ve bayrak ölçümü: ``docs/scofield/raw/OH/V308/ai-panel/``.

Bağlama (app.py, H1-b sonrası)::

    from hrma.ai_bridge import get_bridge, shutdown_all
    from hrma.ai_bridge.routes import create_blueprint
    app.register_blueprint(create_blueprint(get_bridge()))

Pencere kapanınca (``packaging/launcher.py``, ``os._exit`` ÖNCESİ)
:func:`shutdown_all` çağrılmalıdır: ``os._exit`` ``atexit``'i çalıştırmaz.
"""
from __future__ import annotations

import threading

__all__ = ['get_bridge', 'shutdown_all']

_bridge = None
_guard = threading.Lock()


def get_bridge():
    """Süreç başına tek :class:`~hrma.ai_bridge.manager.Bridge` (tembel)."""
    global _bridge
    with _guard:
        if _bridge is None:
            from hrma.ai_bridge.manager import Bridge
            _bridge = Bridge()
        return _bridge


def shutdown_all() -> None:
    """Köprünün başlattığı bütün alt süreçleri bitirir (tekrar çağrılabilir)."""
    with _guard:
        bridge = _bridge
    if bridge is not None:
        bridge.shutdown()
