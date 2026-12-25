"""Hibrit motorun yeni çalışma alanı (Flask Blueprint).

Rotalar:
  GET /yeni/hibrit                    -> çalışma alanı
  GET /yeni/hibrit/form_kurallari.js  -> eski sayfanın form kuralları

TEK KAYNAK. Bu ekran ne alan tanımı ne de form kuralı yazar:

* ALANLAR ``/hybrid`` sayfasının ÜRETİLMİŞ HTML'inden kesilir
  (``form_html``): ad, birim, aralık, adım, varsayılan, seçenek, ipucu ve
  öğe kimliği aynı düğümlerdir. İstemci yalnız yerleştirir
  (``static/ui/js/hibrit/form.js``).
* KURALLAR (istek gövdesi, görünürlük, otomatik dolum, sınır denetimi, uyarı
  listesi, proje alanlarının yazılıp okunması) eski sayfanın kendi
  betiklerinden ADIYLA çekilir (``form_kurallari``): kök işlevler ve onların
  kullandığı üst düzey tanımlar, kaynaktaki sırayla ve değiştirilmeden.

Eski sayfada bir bant ya da kural değişirse yeni ekran aynı anda değişir;
gövde eşitliği bu yüzden yapıdan gelir, bekçisi
``tests/ui/test_ui_hibrit_govde.py``. Aranan işlev ya da bölüm bulunamazsa
``RuntimeError``: yarım kuralla form açılmaz.

Eski sayfa kaldırılacağı gün ``form_kurallari`` çıktısı bir kez dosyaya
yazılır ve kaynak o dosya olur (kanıt: V310/arayuz-hibrit/YAMALAR.md).
"""

import functools
import re
from pathlib import Path

from flask import Blueprint, Response, current_app, render_template

ui_hibrit = Blueprint('ui_hibrit', __name__)

_JS = Path(__file__).resolve().parent / 'static' / 'js'

# --------------------------------------------------------------- JS tarayıcı

#: Bu sözcüklerden sonra gelen ``/`` bölme değil düzenli ifadedir.
_IFADE_ONCESI = frozenset(
    'return typeof case in of delete void instanceof new do else throw yield '
    'await'.split())
_AD = re.compile(r'[A-Za-z_$][\w$]*')
_RAKAM = re.compile(r'\d[\w.]*')


def _dize_sonu(s, i):
    q, j = s[i], i + 1
    while s[j] != q:
        j += 2 if s[j] == '\\' else 1
    return j + 1


def _sablon_sonu(s, i):
    j = i + 1
    while s[j] != '`':
        if s[j] == '\\':
            j += 2
        elif s.startswith('${', j):
            j, derin = j + 2, 1
            while derin:
                if s[j] in '"\'':
                    j = _dize_sonu(s, j)
                    continue
                if s[j] == '`':
                    j = _sablon_sonu(s, j)
                    continue
                derin += (s[j] == '{') - (s[j] == '}')
                j += 1
        else:
            j += 1
    return j + 1


def _ifade_sonu(s, i):
    j, sinif = i + 1, False
    while s[j] != '/' or sinif:
        if s[j] == '\\':
            j += 1
        elif s[j] in '[]':
            sinif = s[j] == '['
        j += 1
    j += 1
    while s[j].isalpha():
        j += 1
    return j


def _jetonlar(s):
    """``(tür, metin, konum)``; tür: ad, noktalama, sabit. Yorumlar atlanır."""
    i, n, cikti = 0, len(s), []
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
            continue
        if s.startswith('//', i):
            j = s.find('\n', i)
            i = n if j < 0 else j
            continue
        if s.startswith('/*', i):
            i = s.index('*/', i) + 2
            continue
        tur = 'sabit'
        if c in '"\'':
            j = _dize_sonu(s, i)
        elif c == '`':
            tur, j = 'sablon', _sablon_sonu(s, i)
        elif c == '/' and (
                not cikti
                or (cikti[-1][0] == 'nokta' and cikti[-1][1] not in ')]}')
                or (cikti[-1][0] == 'ad' and cikti[-1][1] in _IFADE_ONCESI)):
            j = _ifade_sonu(s, i)
        elif _AD.match(s, i):
            tur, j = 'ad', _AD.match(s, i).end()
        elif _RAKAM.match(s, i):
            j = _RAKAM.match(s, i).end()
        else:
            tur, j = 'nokta', i + 1
        cikti.append((tur, s[i:j], i))
        i = j
    return cikti


def _cagrilar(parca):
    """``ad(`` biçiminde, nesne üyesi olmayan çağrılar."""
    return {b[1] for a, b, c in zip([('', '', 0)] + parca, parca, parca[1:])
            if b[0] == 'ad' and c[1] == '(' and a[1] not in ('.', 'function')}


def _ust_deyimler(s):
    """Üst düzey deyimler: ``(ad | None, metin, kullanılan, çağrılan)``."""
    t, cikti, i = _jetonlar(s), [], 0
    n = len(t)
    while i < n:
        bas, derin = i, 0
        islev = t[i][1] == 'function' or (
            t[i][1] == 'async' and i + 1 < n and t[i + 1][1] == 'function')
        blok = t[i][1] in ('if', 'for', 'try', 'while', 'switch')
        while i < n:
            if t[i][0] == 'nokta':
                derin += (t[i][1] in '([{') - (t[i][1] in ')]}')
                if derin == 0 and t[i][1] == '}' and (islev or (
                        blok and not (i + 1 < n and t[i + 1][1] in
                                      ('else', 'catch', 'finally')))):
                    break
                if derin == 0 and t[i][1] == ';' and not islev:
                    break
            i += 1
        i = min(i, n - 1)
        parca = t[bas:i + 1]
        ad = None
        if islev:
            ad = parca[2][1] if parca[0][1] == 'async' else parca[1][1]
        elif parca[0][1] in ('const', 'let', 'var'):
            ad = parca[1][1]
        kul = set()
        for tur, metin, _ in parca:
            if tur == 'ad':
                kul.add(metin)
            elif tur == 'sablon':
                kul.update(_AD.findall(metin))
        cikti.append((ad, s[parca[0][2]:t[i][2] + len(t[i][1])], kul,
                      _cagrilar(parca)))
        i += 1
    return cikti


def betikten_sec(kaynak, kokler, deyimler=(), haric=(), disaridan=()):
    """Kök adlar + imzası verilen deyimler + bunların kullandığı üst tanımlar.

    ``deyimler``: adsız üst düzey deyimlerin (olay bağlama, ilk kurulum)
    içinde geçen, kaynakta TEK deyime uyan metinler. ``haric``: çağıranın
    kendi karşılığını verdiği adlar (bildirim kutusu gibi); onlardan öteye
    gidilmez. ``disaridan``: başka bir betiğin kullandığı adlar; burada
    tanımlı olanlar da alınır. Dönen: ``(metin, burada tanımı olmayan
    çağrılar)``.
    """
    ust = _ust_deyimler(kaynak)
    tanim = {q[0]: q for q in ust if q[0]}
    eksik = [k for k in kokler if k not in tanim]
    secili = set()
    for im in deyimler:
        uyan = [i for i, (ad, metin, *_) in enumerate(ust)
                if ad is None and im in metin]
        if len(uyan) != 1:
            eksik.append('%r (%d eşleşme)' % (im, len(uyan)))
        secili.update(uyan)
    if eksik:
        raise RuntimeError('hybrid page script changed; not found: '
                           + ', '.join(eksik))
    yigin, cagrilan = list(kokler) + sorted(disaridan), set()
    for i in secili:
        yigin += ust[i][2]
        cagrilan |= ust[i][3]
    alinan = set()
    while yigin:
        ad = yigin.pop()
        if ad in alinan or ad in haric or ad not in tanim:
            continue
        alinan.add(ad)
        yigin += tanim[ad][2]
        cagrilan |= tanim[ad][3]
    return '\n'.join(metin for i, (ad, metin, *_) in enumerate(ust)
                     if ad in alinan or i in secili), cagrilan - set(tanim)


# ------------------------------------------------------------ eski sayfa

#: Sayfanın form kuralları: çağrılan kök işlevler.
SAYFA_KOKLERI = (
    'getFormData', 'validateFormData', 'updateSinglePressure',
    'updateFuelConfig', 'updateOxidizerProperties',
    'updateOxidizerDensityFromTemp', 'updateInjectorParams',
    'updatePintleHoleFields', 'markPressureCustom', 'validatePressures',
    'refreshDataSourceLines', 'toggleTrajectoryParams', 'findOptimumOF',
    # gerileme çözümlemesi ve dosya indirme (js/hibrit/regresyon.js, ek.js)
    'performRegressionAnalysis', 'exportRegressionData', 'downloadTableCsv',
    'triggerBlobDownload', 'disaAktarimMotorAdi',
    # 3B tasarım kipi (js/hibrit/cad3b.js)
    'formaYazDesign')

#: Sayfanın form bağlama deyimleri (her biri kaynakta tek deyim).
SAYFA_DEYIMLERI = (
    "I18N.mountSwitcher('#navLangMount')",       # dil değişince yenileme
    'window.switchEnvironmentTab = function',    # sekme geçişleri
    "getElementById('thrust_impulse')",          # impuls ⟷ itki/süre
    "sic.addEventListener('input', clearTankPressureFeed)",
    'applyOxidizerTempBand(_sonOksBandi',        # sıcaklık bandı notu
    "el.dataset.userEdited = '1'",               # viskozite sahipliği
    "el.dataset.hrmaSourceGate = '1'",           # tasarım alanı kökeni
    'window.I18N.onChange(malzemePaneliniYaz)',  # malzeme özellikleri
    "document.addEventListener('hrma:flight-vehicle'",
    "console.error('Trajectory vehicle sync failed:', e);\n                }"
    '\n                return cikti;',
    'bindOFDefaultNotice()',                     # O/F varsayılanı notu
    "if (!('airframe_mass' in f)",              # eski projenin toplam kütlesi
)
#: Sayfa sonundaki ilk kurulum çağrıları (kaynaktaki sırayla).
ILK_KURULUM = ('updateInjectorParams', 'updateFuelConfig',
               'updateOxidizerProperties', 'updateOxidizerDensityFromTemp',
               'updateSinglePressure')

#: Sonuç ekranının kullandığı app.js çizicileri: tasarım raporu metni ve eski
#: "Motor Tasarımı" tablosu aynı işlevlerden okunur (js/hibrit/rapor.js).
SONUC_KOKLERI = ('displayDesignReport', 'displayMotorTable',
                 'displayInjectorTable')

#: Yeni ekranın kendi karşılığını verdiği adlar.
SAYFA_HARIC = ('showMessage', 'currentResults', 'optimumOfEgrisiniCiz',
               'displayRegressionResults')
APP_HARIC = ('showError', 'showWarning', 'showMessage', 'hesapHatasiGoster',
             'invalidateStaleResults', 'currentResults',
             'displayCalculationResults', 'calculate')

_ON_SOZ = '''/* Üretilmiş dosya: hrma/ui_hibrit.py form_kurallari.
   Kaynak: /hybrid sayfasının kendi betiği, app.js, project_bar.js. */
var currentResults = null, hibritHatalari = [];
function showMessage(m, tur) { document.dispatchEvent(new CustomEvent('hibrit:ileti', { detail: { metin: String(m), tur: tur || 'bilgi' } })); }
function showError(m) { hibritHatalari.push(String(m)); }
function showWarning(m) { showMessage(m); }
function hesapHatasiGoster(f) { f(); }
function invalidateStaleResults() {}
function optimumOfEgrisiniCiz(y) { document.dispatchEvent(new CustomEvent('hibrit:of-egrisi', { detail: y })); }
function displayRegressionResults(y) { window.regressionResults = y; document.dispatchEvent(new CustomEvent('hibrit:gerileme', { detail: y })); }
window.displayCalculationResults = function () {};
'''
_APP_SON = '''
window.HibritKural = {
  dogrula: function (d) { hibritHatalari = []; validateInputs(d); return hibritHatalari.slice(); },
  uyarilar: collectResultWarnings, metin: warnToText, kritik: warnIsCritical,
  bilgi: warnIsInfo, ret: sunucuRetHatasi, ad: girdiEkranAdi
};
'''
#: Oksitleyici yoğunluğu ve viskozitesi forma sunucudan, sonradan dolar. Süren
#: istek bitmeden basılan Hesapla eski sayıyla giderdi; ekran bu sözü bekler
#: (js/hibrit/ekran.js hesapla). İstek yoksa null: hesap hemen başlar.
_BEKLEYEN = '''
(function () {
  var asil = updateOxidizerProperties, suren = null;
  updateOxidizerProperties = function () {
    var p = suren = Promise.resolve(asil.apply(this, arguments)).catch(function () {}).then(function () { if (suren === p) suren = null; });
    return p;
  };
  window.HibritKural.suren = function () { return suren; };
})();
'''
_PROJE_SAR = '''
(function () {
var motorType = 'hybrid', state = { restoring: false };
%s
window.HRMAProjectBar = { _state: state, isRestoring: function () { return state.restoring; } };
window.HibritProje = {
  alanlar: serializeFields, kokenler: serializeFieldSources, sekmeler: serializeUiState, ozet: serializeResultsSummary,
  yukle: function (g) { state.restoring = true; try { restoreUiState(g.ui_state); return restoreFields(g.fields, g.dynamic && g.dynamic.field_sources); } finally { state.restoring = false; } }
};
})();
'''


def _eski_sayfa():
    """``/hybrid`` sayfasının üretilmiş HTML'i (şablon değişkenleri dahil)."""
    return current_app.view_functions['hybrid']()


def _oge(html, imza):
    """``imza`` metniyle başlayan öğenin tamamı (aynı etiketler sayılır)."""
    bas = html.find(imza)
    if bas < 0 or html.find(imza, bas + 1) >= 0:
        raise RuntimeError('hybrid page markup changed: %r' % imza)
    etiket = re.match(r'<(\w+)', imza).group(1)
    derin = 0
    for m in re.finditer(r'<!--.*?-->|<(/?)%s\b' % etiket, html[bas:], re.S):
        if m.group(0).startswith('<!--'):
            continue
        derin += -1 if m.group(1) else 1
        if derin == 0:
            return html[bas:html.index('>', bas + m.start()) + 1]
    raise RuntimeError('hybrid page markup is not closed: %r' % imza)


def form_html(html):
    """Eski sayfanın form bölümleri, olduğu gibi (yorumlar ayıklanır).

    Hesaba giren üç bölüm: gövdedeki girdi panelleri, yörünge/araç sekmesi
    ve sonuçların altındaki tasarım yapılandırması.
    """
    bas = html.index('<!-- Motor Info Panel -->')
    son = html.index('id="analysis_panel"')
    govde = html[bas:html.rindex('<div', 0, son)]
    parca = [govde, _oge(html, '<div id="trajectory_tab"'),
             _oge(html, '<div id="designConfigPanel"')]
    metin = re.sub(r'<!--.*?-->', '', '\n'.join(parca), flags=re.S)
    return metin.replace('id="designConfigPanel" class="panel" '
                         'style="display: none;"',
                         'id="designConfigPanel" class="panel"')


def _sayfa_betigi(html):
    """Sayfanın ana satır içi betiği (en uzunu)."""
    b = re.findall(r'<script>(.*?)</script>', html, re.S)
    if not b:
        raise RuntimeError('hybrid page has no inline script')
    return max(b, key=len)


@functools.lru_cache(maxsize=2)
def _kurallar(sayfa_js, app_js, proje_js):
    satir = '\n'.join('%s();' % k for k in ILK_KURULUM)
    if re.sub(r'\s*//[^\n]*', '', sayfa_js).replace(' ', '').find(
            satir) < 0:
        raise RuntimeError('hybrid page initial setup calls changed')
    ic = proje_js[proje_js.index('(function () {') + len('(function () {'):
                  proje_js.rindex('})()')]
    sayfa, disari = betikten_sec(sayfa_js, SAYFA_KOKLERI, SAYFA_DEYIMLERI,
                                 SAYFA_HARIC)
    # Sayfa betiği app.js'in bazı işlevlerini de çağırır (tek genel kapsam)
    app, _ = betikten_sec(
        app_js, ('validateInputs', 'collectResultWarnings', 'warnToText',
                 'warnIsCritical', 'warnIsInfo', 'sunucuRetHatasi',
                 'girdiEkranAdi') + SONUC_KOKLERI, (), APP_HARIC, disari)
    proje, _ = betikten_sec(
        ic, ('serializeFields', 'serializeFieldSources', 'serializeUiState',
             'serializeResultsSummary', 'restoreUiState', 'restoreFields'),
        (), ('motorType', 'state'))
    # Analiz ekranı motoru ikinci kez hesaplarken aynı betiği aynı sayfaya bir
    # daha yükler; üst düzey ``const``/``let`` ikinci yüklemede "already been
    # declared" verip ekranı "Motor hesaplanıyor"da bırakıyordu.
    return re.sub(r'(?m)^(?:const|let) ', 'var ', '\n'.join(
        (_ON_SOZ, app, _APP_SON, sayfa, _BEKLEYEN, satir, _PROJE_SAR % proje)))


def form_kurallari(html):
    """Yeni ekranın yüklediği kural betiği."""
    return _kurallar(_sayfa_betigi(html),
                     (_JS / 'app.js').read_text(encoding='utf-8'),
                     (_JS / 'project_bar.js').read_text(encoding='utf-8'))


#: Eski sayfada karşılığı olmayan yeni girdiler: ad -> ``/calculate`` okuyor mu.
#: Okunmayan alan isteğe girmez, ekranda "hesaba girmiyor" yazar. Bekçi:
#: tests/ui/test_ui_hibrit_kayip.py değeri uç kaynağıyla karşılaştırır.
#: Cıvata sayısı, hat cidarı, vana süresi ve ateşleme penceresi buradan çıktı:
#: eski forma girdiler ve hesaba katılıyorlar (V310 HİBRİT-PLAKA).
EK_ALANLAR = {
    'grain_shape': True, 'grain_count': True,
    'grain_center_port_ratio': True, 'grain_fillet_radius_mm': True,
    'grain_points': True, 'grain_valley_ratio': True,
}


def _ucus_adresi():
    """Uçuş ekranı bu yapıda varsa adresi; yoksa eski sayfanın paneli."""
    kurallar = {k.rule for k in current_app.url_map.iter_rules()}
    return '/yeni/ucus' if '/yeni/ucus' in kurallar else '/hybrid'


@ui_hibrit.route('/yeni/hibrit')
def yeni_hibrit():
    from hrma import __version__
    html = _eski_sayfa()
    meta = re.search(r'<meta name="hrma-hybrid-input-limits"[^>]*>', html)
    if meta is None:
        raise RuntimeError('hybrid input limits are not published')
    return render_template('ui/hibrit.html', surum=__version__,
                           form=form_html(html), sinirlar=meta.group(0),
                           ucus=_ucus_adresi(),
                           ek_okunan=' '.join(k for k, v in
                                              EK_ALANLAR.items() if v))


@ui_hibrit.route('/yeni/hibrit/form_kurallari.js')
def yeni_hibrit_kurallari():
    return Response(form_kurallari(_eski_sayfa()),
                    mimetype='text/javascript')
