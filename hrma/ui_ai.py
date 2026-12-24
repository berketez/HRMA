"""Yeni arayüzün yapay zekâ paneli: köprünün ürüne kaydı (Flask Blueprint).

Rotalar:
  POST /api/ui/ai/anahtar  -> panelin köprü uçlarında kullanacağı belirteç
  /api/ai-bridge/*         -> ``hrma/ai_bridge/routes.py`` (olduğu gibi)

Köprü kullanıcının KENDİ kurduğu Codex ya da Claude komut satırı aracını
kullanır; API anahtarı istemez. İçe aktarma hiçbir süreç başlatmaz.

BELİRTEÇ. Eski tasarımda belirteç sayfanın ``<meta>`` etiketinde gelirdi; üç
motor ekranının şablonu ayrı ayrı değişmesin diye buradan verilir. Uç, köprü
uçlarının bütün kapılarından geçer (geri döngü eşi, gerçek portlu ``Host``,
POST'ta zorunlu ve tam ``Origin``, ``Sec-Fetch-Site``) ve ayrıca özel başlık
ister: başka kökenden gelen istek ön denetime (CORS preflight) takılır.
Yanıt ``no-store``dur; belirteç adrese, belgeye ve tarayıcı deposuna yazılmaz
(``static/ui/js/ai/ai.js``).

``packaging/launcher.py`` pencere kapanırken ``hrma.ai_bridge.shutdown_all()``
çağırmalıdır (``os._exit`` ``atexit``'i çalıştırmaz); yaması kanıt dizininde.
"""

from flask import Blueprint, jsonify, request

from hrma.ai_bridge import get_bridge
from hrma.ai_bridge.routes import _guard, _Refused, create_blueprint

ui_ai = Blueprint('ui_ai', __name__)

#: Panelin eklediği özel başlık (değeri önemsiz, varlığı zorunlu).
ISTEK_BASLIGI = 'X-HRMA-UI'


def _kapidan_gecer(kopru):
    """Köprünün kapısı, belirteç denetimi dışında aynen uygulanır.

    ``_guard`` belirteci EN SON denetler: ``token_invalid`` öteki kapıların
    hepsinin geçildiği anlamına gelir. Sıra ``tests/ui/test_ui_ai.py``de
    kilitlidir.
    """
    if not request.headers.get(ISTEK_BASLIGI):
        raise _Refused(403, 'header_missing')
    try:
        _guard(kopru)
    except _Refused as ret:
        if ret.code != 'token_invalid':
            raise


@ui_ai.post('/api/ui/ai/anahtar')
def ai_anahtari():
    kopru = get_bridge()
    try:
        _kapidan_gecer(kopru)
        yanit = jsonify({'status': 'ok', 'anahtar': kopru.token})
    except _Refused as ret:
        yanit = jsonify({'status': 'error', 'error': ret.code})
        yanit.status_code = ret.status
    yanit.headers['Cache-Control'] = 'no-store'
    yanit.headers['X-Content-Type-Options'] = 'nosniff'
    return yanit


def kaydet(app):
    """Panel ucunu ve köprü uçlarını uygulamaya ekler."""
    app.register_blueprint(ui_ai)
    app.register_blueprint(create_blueprint(get_bridge()))
