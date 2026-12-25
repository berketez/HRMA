"""Köprü: iki oturum, dizinler, belirteç, bekçi.

HRMA süreci başına tek nesne (``hrma.ai_bridge.get_bridge``). İçe aktarma ve
kurma hiçbir süreç başlatmaz; ilk kullanıcı isteği başlatır.
"""
from __future__ import annotations

import atexit
import logging
import os
import secrets
import shutil
import tempfile
import threading
import time
import webbrowser
from typing import Any, Callable, Dict, List, Optional

from hrma.ai_bridge import executables, limits
from hrma.ai_bridge.claude_client import ClaudeSession
from hrma.ai_bridge.codex_client import CodexSession
from hrma.ai_bridge.executables import ProviderUnavailable
from hrma.ai_bridge.session import ProviderSession
from hrma.ai_bridge.textsafe import login_url_allowed
from hrma.utils.projects import projects_dir

log = logging.getLogger('hrma.ai_bridge')

#: macOS Finder'ın kendiliğinden bıraktığı dosya; dizini "dolu" saymaz.
_IGNORED_ENTRIES = frozenset({'.DS_Store'})


class Bridge:
    """``finder`` / ``opener`` / ``projects_root`` yalnız testler içindir.

    ``hrma_port``: MCP araçlarının bağlanacağı HRMA portu; verilmezse bu
    uçları sunan sunucunun kendi portu (üründe hep öyle).
    """

    def __init__(self, finder: Optional[Callable[[str], List[str]]] = None,
                 opener: Optional[Callable[[str], Any]] = None,
                 projects_root: Optional[str] = None,
                 hrma_port: Optional[int] = None):
        #: Açılışta üretilen tek oturumluk belirteç. Yalnız HRMA'nın kendi
        #: sayfasına verilir; adres satırına, günlüğe, diske YAZILMAZ.
        self.token = secrets.token_urlsafe(32)
        self._finder = finder or executables.find_executable
        self._opener = opener or webbrowser.open
        self._projects_root = projects_root
        self.hrma_port = hrma_port
        self._lock = threading.Lock()
        self._private: Optional[str] = None
        self._watchdog: Optional[threading.Thread] = None
        self._closed = threading.Event()
        self.last_poll = time.monotonic()
        self.sessions: Dict[str, ProviderSession] = {
            'codex': CodexSession(self), 'claude': ClaudeSession(self)}
        atexit.register(self.shutdown)

    # -- oturumların kullandığı hizmetler ----------------------------------
    def find_executable(self, provider: str) -> List[str]:
        return self._finder(provider)

    def projects_dir(self) -> str:
        return os.path.realpath(self._projects_root or projects_dir())

    def workspace(self) -> str:
        """Sağlayıcının çalışma dizini: proje klasöründe ayrı ve BOŞ.

        Dolu dizin reddedilir: sağlayıcılar çalışma dizinindeki yönerge ve
        yapılandırma dosyalarını (``AGENTS.md``, ``.mcp.json`` …) okuyabilir.
        """
        base = self.projects_dir()
        path = os.path.join(base, limits.WORKSPACE_DIRNAME)
        try:
            if os.path.islink(path):
                raise ProviderUnavailable('workspace_unsafe')
            os.makedirs(path, mode=0o700, exist_ok=True)
            if os.path.realpath(path) != path:
                raise ProviderUnavailable('workspace_unsafe')
            if set(os.listdir(path)) - _IGNORED_ENTRIES:
                raise ProviderUnavailable('workspace_not_empty')
        except OSError as exc:
            raise ProviderUnavailable('workspace_unavailable',
                                      exc.__class__.__name__) from None
        return path

    def private_dir(self) -> str:
        """Özel geçici dizin (0700): MCP yapılandırması ve onay biletleri."""
        with self._lock:
            if self._closed.is_set():
                raise ProviderUnavailable('shutdown')
            if self._private is None or not os.path.isdir(self._private):
                self._private = tempfile.mkdtemp(prefix='hrma-ai-')
                os.mkdir(os.path.join(self._private, 'tickets'), 0o700)
            return self._private

    def ticket_dir(self) -> str:
        return os.path.join(self.private_dir(), 'tickets')

    def write_private(self, name: str, text: str) -> str:
        path = os.path.join(self.private_dir(), name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0)
        with os.fdopen(os.open(path, flags, 0o600), 'w', encoding='utf-8') as fh:
            fh.write(text)
        return path

    def open_login_url(self, provider: str, url: str) -> bool:
        if not login_url_allowed(provider, url):
            log.warning('ai_bridge %s login address refused', provider)
            return False
        self._opener(url)
        return True

    def open_install_page(self, provider: str) -> None:
        self._opener(executables.INSTALL_PAGES[provider])

    # -- yaşam döngüsü -----------------------------------------------------
    def touch(self) -> None:
        """Panel yaşıyor (her yetkili istek)."""
        self.last_poll = time.monotonic()
        if self._watchdog is None:
            with self._lock:
                if self._watchdog is None and not self._closed.is_set():
                    self._watchdog = threading.Thread(
                        target=self._watch, name='hrma-ai-watchdog', daemon=True)
                    self._watchdog.start()

    def _watch(self) -> None:
        while not self._closed.wait(limits.WATCHDOG_PERIOD_S):
            for session in self.sessions.values():
                try:
                    session.tick(time.monotonic(), self.last_poll)
                except Exception as exc:  # bekçi ölürse sınırların hiçbiri kalmaz
                    log.error('ai_bridge watchdog: %s', exc.__class__.__name__)

    def shutdown(self) -> None:
        """Bütün alt süreç ağaçlarını bitirir; tekrar çağrılabilir."""
        self._closed.set()
        threads = [threading.Thread(target=s.shutdown, daemon=True)
                   for s in self.sessions.values()]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=4 * limits.STOP_GRACE_S)
        with self._lock:
            private, self._private = self._private, None
        if private is not None:
            shutil.rmtree(private, ignore_errors=True)
