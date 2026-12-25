"""Güvenilmez metin temizliği ve giriş adresi denetimi.

Sağlayıcı çıktısı (model metni, CLI istemi, araç iletisi) GÜVENİLMEZDİR.
Sunucu tarafı kaçış dizilerini, denetim karakterlerini ve yön değiştiren
Unicode işaretlerini siler; arayüz tarafı metni yalnız ``textContent`` ile
basar (``hrma/static/js/ai_bridge_panel.js``).
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

#: CSI, OSC (BEL ya da ST ile biter), DCS/SOS/PM/APC ve iki baytlık kaçışlar.
_ESCAPE = re.compile(
    r'\x1b\[[0-?]*[ -/]*[@-~]'
    r'|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)'
    r'|\x1b[PX^_][^\x1b]*\x1b\\'
    r'|\x9b[0-?]*[ -/]*[@-~]'
    # İki baytlık kaçış; [ ] P X ^ _ ile başlayanlar yukarıdaki UZUN dizilerdir
    # (yarım gelmişlerse burada yutulmaz, StreamCleaner devamını bekler).
    r'|\x1b[ -/]+[0-~]'
    r'|\x1b[0-OQ-WYZ\\`-~]')
#: Metnin sonunda yarım kalmış kaçış dizisi (akış parçaları arasında).
_PARTIAL = re.compile(
    r'(?:\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?|[PX^_][^\x1b]*\x1b?|[ -/]*)?'
    r'|\x9b[0-?]*[ -/]*)$')
#: C0 (sekme ve satır sonu hariç), DEL, C1, yön ve görünmez biçim işaretleri.
_CONTROL = re.compile(
    '[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]')
_LONE_SURROGATE = re.compile('[\ud800-\udfff]')

#: Yarım dizi için bekletilen en çok karakter; aşılırsa dizi sayılmaz.
_MAX_PARTIAL = 512


def clean_text(value: Any, limit: int | None = None) -> str:
    """Tek parça metni temizler; ``limit`` aşılırsa AÇIK işaretle keser."""
    text = value if isinstance(value, str) else str(value)
    text = text.replace('\r\n', '\n')
    text = _ESCAPE.sub('', text)
    text = _CONTROL.sub('', text)
    text = _LONE_SURROGATE.sub('\ufffd', text)
    if limit is not None and len(text) > limit:
        text = text[:limit] + ' […]'
    return text


class StreamCleaner:
    """Parça parça gelen metin: iki parçaya bölünmüş kaçış dizisini de siler."""

    def __init__(self):
        self._tail = ''

    def feed(self, chunk: str) -> str:
        text = self._tail + chunk
        self._tail = ''
        text = _ESCAPE.sub('', text)
        match = _PARTIAL.search(text)
        if match and match.group(0) and len(match.group(0)) <= _MAX_PARTIAL:
            self._tail = match.group(0)
            text = text[:match.start()]
        return clean_text(text)

    def flush(self) -> str:
        tail, self._tail = self._tail, ''
        return clean_text(tail)


#: Onay kartında gösterilen en çok alan ya da öğe; fazlası sayısıyla bildirilir.
MAX_SHOWN_ITEMS = 40


def clean_args(value: Any, limit: int, depth: int = 0) -> Any:
    """Onay kartında gösterilecek argümanlar: metinler temizlenir ve kısaltılır."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return clean_text(value, limit)
    if depth >= 3:
        return '[…]'
    hidden = len(value) - MAX_SHOWN_ITEMS if isinstance(value, (dict, list, tuple)) else 0
    if isinstance(value, dict):
        out = {clean_text(k, 80): clean_args(v, limit, depth + 1)
               for k, v in list(value.items())[:MAX_SHOWN_ITEMS]}
        # Sessiz kesme yok: kullanıcı görmediği alanı onayladığını bilsin.
        return {**out, '[…]': f'+{hidden}'} if hidden > 0 else out
    if isinstance(value, (list, tuple)):
        out = [clean_args(v, limit, depth + 1) for v in list(value)[:MAX_SHOWN_ITEMS]]
        return [*out, f'[…] +{hidden}'] if hidden > 0 else out
    return clean_text(value, limit)


#: Girişin tamamlanabileceği adresler: TAM ana makine adı eşleşmesi.
LOGIN_HOSTS = {
    'codex': frozenset({'auth.openai.com', 'chatgpt.com'}),
    'claude': frozenset({'claude.ai', 'claude.com', 'platform.claude.com',
                         'console.anthropic.com'}),
}
#: RFC 3986 karakterleri; tırnak, ters bölü, boşluk ve denetim karakteri yok
#: (adres işletim sisteminin açma komutuna argüman olur).
_URL_CHARS = re.compile(r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]*)?")
_URL_IN_TEXT = re.compile(r"https://[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+")
MAX_URL_CHARS = 4096


def login_url_allowed(provider: str, url: Any) -> bool:
    """Adres https mi, kullanıcı bilgisi/port taşımıyor mu, ana makine beyaz listede mi?"""
    if not isinstance(url, str) or len(url) > MAX_URL_CHARS:
        return False
    if not _URL_CHARS.fullmatch(url):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme == 'https' and port is None
            and parts.username is None and parts.password is None
            and parts.hostname in LOGIN_HOSTS.get(provider, frozenset()))


def find_login_url(provider: str, text: str) -> str | None:
    """CLI metnindeki SON izinli giriş adresi."""
    found = [u for u in _URL_IN_TEXT.findall(text) if login_url_allowed(provider, u)]
    return found[-1] if found else None
