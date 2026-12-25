"""Yapay zekâ köprüsünün yerel HTTP uçları (Flask blueprint).

Bu uçlar SÜREÇ BAŞLATIR; o yüzden her istek uygulamanın genel köken
kapısından (``hrma/security/origin_gate.py``) ayrı, kendi kapısından geçer:

1. bağlanan adres geri döngü mü ve bağlantı bu kullanıcının mı (aynı
   makinedeki başka kullanıcı başlıkların hepsini yazabilir, soketinin
   sahibini değiştiremez: ``hrma/security/peer_owner.py``);
2. ``Host`` geri döngü adı + sunucunun GERÇEK portu mu (DNS yeniden bağlama);
3. ``Origin`` varsa tam olarak HRMA'nın kendi kökeni mi; POST'ta ZORUNLU;
4. ``Sec-Fetch-Site`` varsa ``same-origin`` mi;
5. ``X-HRMA-AI-Token`` açılışta üretilen belirteçle eşit mi (sabit süreli).

İstek metni yalnız sağlayıcının stdin'ine VERİ olarak gider; argümana,
ortama, yola girmez. Port ``Host`` başlığından değil sunucudan okunur.
"""
from __future__ import annotations

import hmac
import html
import ipaddress
import json
import logging
import re
from typing import Any, Dict

from flask import Blueprint, current_app, jsonify, request

from hrma.ai_bridge import limits
from hrma.ai_bridge.session import SessionBusy
from hrma.security import peer_owner
from hrma.security.origin_gate import SELF_PORT_CONFIG_KEY

URL_PREFIX = '/api/ai-bridge'
TOKEN_HEADER = 'X-HRMA-AI-Token'
#: Panelin belirteci okuduğu ``<meta>`` adı (``ai_bridge_panel.js``).
TOKEN_META = 'hrma-ai-bridge-token'

_LOOPBACK_NAMES = ('127.0.0.1', 'localhost', '[::1]')
_HEX = re.compile(r'[0-9a-f]{16}')
log = logging.getLogger('hrma.ai_bridge')


class _Refused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def token_meta_tag(bridge) -> str:
    """Sayfa şablonuna konacak etiket. Sayfa ``Cache-Control: no-store`` olmalı."""
    return (f'<meta name="{TOKEN_META}" '
            f'content="{html.escape(bridge.token, quote=True)}">')


def _server_port() -> int:
    configured = current_app.config.get(SELF_PORT_CONFIG_KEY)
    try:
        return int(configured or request.environ.get('SERVER_PORT') or 0)
    except (TypeError, ValueError):
        return 0


def _guard(bridge) -> None:
    try:
        peer = ipaddress.ip_address((request.remote_addr or '').split('%')[0])
        loopback = peer.is_loopback or bool(
            getattr(peer, 'ipv4_mapped', None) and peer.ipv4_mapped.is_loopback)
    except ValueError:
        loopback = False
    if not loopback:
        raise _Refused(403, 'peer_not_loopback')
    stranger = peer_owner.rejection(request.environ)
    if stranger:
        raise _Refused(403, stranger)
    port = _server_port()
    if not port:
        raise _Refused(403, 'server_port_unknown')
    hosts = {f'{name}:{port}' for name in _LOOPBACK_NAMES}
    if port == 80:
        hosts.update(_LOOPBACK_NAMES)
    host = (request.headers.get('Host') or '').lower()
    if host not in hosts:
        raise _Refused(403, 'host_not_allowed')
    origin = request.headers.get('Origin')
    if origin is None:
        if request.method != 'GET':
            raise _Refused(403, 'origin_missing')
    elif origin.lower() != f'http://{host}':
        raise _Refused(403, 'origin_not_allowed')
    if request.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin':
        raise _Refused(403, 'cross_site')
    token = request.headers.get(TOKEN_HEADER) or ''
    if not hmac.compare_digest(token.encode('utf-8', 'replace'),
                               bridge.token.encode('ascii')):
        raise _Refused(403, 'token_invalid')


def _body(required: Dict[str, type], optional: Dict[str, type] = {}) -> Dict[str, Any]:
    """Tam şemalı JSON gövde: bilinmeyen alan, yanlış tür ve büyük gövde ret."""
    if request.mimetype != 'application/json':
        raise _Refused(415, 'json_required')
    if request.content_length is None:
        raise _Refused(411, 'length_required')
    if request.content_length > limits.MAX_BODY_BYTES:
        raise _Refused(413, 'body_too_large')
    try:
        doc = json.loads(request.get_data(cache=True).decode('utf-8'))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _Refused(400, 'json_invalid') from None
    if not isinstance(doc, dict) or set(doc) - set(required) - set(optional) \
            or set(required) - set(doc):
        raise _Refused(400, 'fields_invalid')
    for name, kind in {**optional, **required}.items():
        if name in doc and type(doc[name]) is not kind:
            raise _Refused(400, 'fields_invalid')
    return doc


def _known(provider: Any) -> str:
    """İstekteki ad yalnız KARŞILAŞTIRILIR; dönen değer HRMA'nın sabitidir."""
    for name in limits.PROVIDERS:
        if provider == name:
            return name
    raise _Refused(400, 'provider_unknown')


def create_blueprint(bridge) -> Blueprint:
    bp = Blueprint('ai_bridge', __name__, url_prefix=URL_PREFIX)

    @bp.before_request
    def _gate():
        _guard(bridge)
        bridge.touch()

    @bp.errorhandler(_Refused)
    def _refused(exc):
        return jsonify({'status': 'error', 'error': exc.code}), exc.status

    @bp.errorhandler(SessionBusy)
    def _busy(_exc):
        return jsonify({'status': 'error', 'error': 'busy'}), 409

    @bp.errorhandler(Exception)
    def _internal(exc):
        # İz ve ileti YAZILMAZ: içinde sohbet metni olabilir.
        log.error('ai_bridge route error: %s', exc.__class__.__name__)
        return jsonify({'status': 'error', 'error': 'internal_error'}), 500

    @bp.after_request
    def _headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    def session_from(required=None, optional=None):
        doc = _body({'provider': str, **(required or {})}, optional or {})
        return bridge.sessions[_known(doc['provider'])], doc

    def hrma_port() -> int:
        return bridge.hrma_port or _server_port()

    def done(ok: bool = True, **extra):
        return jsonify({'status': 'ok' if ok else 'ignored', **extra})

    @bp.get('/events')
    def events():
        session = bridge.sessions[_known(request.args.get('provider'))]
        after = request.args.get('after', '0')
        log_id = request.args.get('log', '')
        if not re.fullmatch(r'\d{1,12}', after) \
                or (log_id and not _HEX.fullmatch(log_id)):
            raise _Refused(400, 'fields_invalid')
        items, cursor, lost = session.log.since(int(after), log_id)
        return done(log=session.log.log_id, events=items, next=cursor, lost=lost,
                    state=session.snapshot())

    @bp.post('/check')
    def check():
        session, _ = session_from()
        return done(session.check(hrma_port()))

    @bp.post('/message')
    def message():
        session, doc = session_from({'text': str}, {'context': str})
        context = doc.get('context', '')
        if not doc['text'].strip():
            raise _Refused(400, 'text_empty')
        if len(doc['text']) + len(context) > limits.MAX_MESSAGE_CHARS:
            raise _Refused(413, 'text_too_long')
        return done(turn=session.send(doc['text'], hrma_port(), context))

    @bp.post('/interrupt')
    def interrupt():
        session, _ = session_from()
        return done(session.interrupt())

    @bp.post('/new')
    def new():
        session, _ = session_from()
        session.new_chat()
        return done(log=session.log.log_id)

    @bp.post('/approval')
    def approval():
        session, doc = session_from({'approval': str, 'approve': bool})
        if not _HEX.fullmatch(doc['approval']):
            raise _Refused(400, 'fields_invalid')
        return done(session.resolve_approval(doc['approval'], doc['approve']))

    @bp.post('/login/start')
    def login_start():
        session, _ = session_from()
        return done(session.login_start(hrma_port()))

    @bp.post('/login/input')
    def login_input():
        session, doc = session_from({'text': str})
        text = doc['text'].strip()
        if not text or len(text) > limits.MAX_LOGIN_INPUT_CHARS \
                or not re.fullmatch(r'[\x20-\x7e]+', text):
            raise _Refused(400, 'fields_invalid')
        return done(session.login_input(text))

    @bp.post('/login/open')
    def login_open():
        session, _ = session_from()
        return done(session.login_open())

    @bp.post('/login/cancel')
    def login_cancel():
        session, _ = session_from()
        return done(session.login_cancel())

    @bp.post('/install-page')
    def install_page():
        session, _ = session_from()
        bridge.open_install_page(session.provider)
        return done()

    return bp
