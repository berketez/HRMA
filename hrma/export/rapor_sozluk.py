"""Rapor metinlerinin EKRANLA ortak kaynağı — arayüz sözlükleri (tek yer).

V306/RAPOR-HATA (M-SIVI-13 / M-KATI-3 / M-SIVI-14). ÖLÇÜLDÜ (mühendis turu,
taban 686c34b98, ``docs/scofield/raw/OH/V306/rapor/once/*.txt``): indirilen
PDF'lerde çözücü uyarıları ``warn.solid.initial_mass_flux_high
(mass_flux_kg_m2s=2455; threshold_kg_m2s=1400)`` gibi HAM KOD + parametre
dökümü, bazıları doldurulmamış şablon (``n = {exponent}``) olarak
basılıyordu. Kök: rapor katmanının sözlüğü yoktu ("arka uç dilsizdir");
cümleyi ekranın sözlüğü (``hrma/static/js/i18n_*.js``) kurar ve rapor ona
erişemiyordu.

Bu modül o sözlükleri OKUR (yazmaz, kopyalamaz): aynı anahtar ekranda ve
belgede aynı metni verir; ekrandaki metin değişirse (ör. sıvı başlık Isp
adı) belge de değişir. Sözlük dosyalarının sözleşmesi (i18n_common.js
başlığı): dil bloğu ``en: {`` / ``tr: {``, satır başına bir çift, anahtar ve
değer TEK TIRNAK içinde, değer tek satırda.

Kural (doktrin 1): anahtar sözlükte yoksa METİN UYDURULMAZ; çağıran kaydın
kendi yedek cümlesine (``fallback``) düşer, o da yoksa None döner.
"""
import os
import re
from functools import lru_cache
from typing import Any, Dict, Mapping, Optional

from hrma.utils.input_guard import finite_number

#: Sözlük parçaları (ekranın yükleme sırasıyla; aynı anahtar iki dosyada
#: varsa ilk bulunan kullanılır).
RAPOR_SOZLUK_PARCALARI = ('i18n.js', 'i18n_common.js', 'i18n_pages.js',
                    'i18n_charts.js', 'i18n_advanced.js', 'i18n_shell.js',
                    'i18n_formulas.js', 'i18n_launch_site.js')

DILLER = ('en', 'tr')

_JS_DIZINI = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'static', 'js')

_CIFT = re.compile(r"^\s*'((?:[^'\\]|\\.)*)'\s*:\s*'((?:[^'\\]|\\.)*)'\s*,?\s*$",
                   re.M)
_KACIS = re.compile(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)",
                    re.S)
_YER = re.compile(r'\{(\w+)\}')


def _kacis_coz(metin: str) -> str:
    """JS tek tırnaklı dize kaçışlarını çözer (\\' \\n \\uXXXX ...)."""
    def _bir(m):
        k = m.group(1)
        if k.startswith('u{'):
            return chr(int(k[2:-1], 16))
        if k.startswith('u') and len(k) == 5:
            return chr(int(k[1:], 16))
        if k.startswith('x') and len(k) == 3:
            return chr(int(k[1:], 16))
        return {'n': '\n', 't': '\t', 'r': '\r', '0': '\0'}.get(k, k)
    return _KACIS.sub(_bir, metin)


def _blok(kaynak: str, dil: str) -> Optional[str]:
    """``<dil>: {`` bloğunun gövdesi (dize içindeki parantezler sayılmaz)."""
    m = re.search(r'^\s*%s\s*:\s*\{' % dil, kaynak, re.M)
    if not m:
        return None
    i = m.end()
    derinlik, tirnak = 1, None
    while i < len(kaynak):
        ch = kaynak[i]
        if tirnak:
            if ch == '\\':
                i += 2
                continue
            if ch == tirnak:
                tirnak = None
        elif ch in '\'"`':
            tirnak = ch
        elif ch == '/' and kaynak.startswith('/*', i):
            j = kaynak.find('*/', i + 2)
            i = len(kaynak) if j < 0 else j + 2
            continue
        elif ch == '/' and kaynak.startswith('//', i):
            j = kaynak.find('\n', i)
            i = len(kaynak) if j < 0 else j
            continue
        elif ch == '{':
            derinlik += 1
        elif ch == '}':
            derinlik -= 1
            if derinlik == 0:
                return kaynak[m.end():i]
        i += 1
    return None


@lru_cache(maxsize=None)
def sozluk(dil: str = 'en') -> Dict[str, str]:
    """Ekran sözlüğünün ``dil`` bloğu (bütün parçalar birleşik)."""
    if dil not in DILLER:
        raise ValueError('desteklenmeyen dil: %r' % (dil,))
    sonuc: Dict[str, str] = {}
    for ad in RAPOR_SOZLUK_PARCALARI:
        yol = os.path.join(_JS_DIZINI, ad)
        try:
            with open(yol, encoding='utf-8') as fh:
                kaynak = fh.read()
        except OSError:
            continue
        govde = _blok(kaynak, dil)
        if not govde:
            continue
        for anahtar, deger in _CIFT.findall(govde):
            sonuc.setdefault(_kacis_coz(anahtar), _kacis_coz(deger))
    return sonuc


#: Değeri yayımlanmamış (None) ya da kayıtta hiç olmayan yer tutucunun
#: yerine basılan işaret — ham ``{ad}`` ya da Python ``None`` basılmaz.
YAYIMLANMADI = '—'
_EVET_HAYIR = {'en': ('yes', 'no'), 'tr': ('evet', 'hayır')}


def _deger_metni(deger: Any, dil: str) -> str:
    """Yer tutucuya giren değer: sayı rapor kuralıyla, iç içe kayıt cümleyle."""
    if deger is None:
        return YAYIMLANMADI
    if isinstance(deger, bool):
        return _EVET_HAYIR[dil][0 if deger else 1]
    if isinstance(deger, int):
        return str(deger)
    if isinstance(deger, float):
        if finite_number(deger) is None:      # sonlu-sayı kararı merkezden
            return str(deger)
        kisa = float('%.6g' % deger)
        metin = repr(kisa)
        metin = metin[:-2] if metin.endswith('.0') else metin
        return metin.replace('.', ',') if dil == 'tr' else metin
    if isinstance(deger, Mapping):
        ic = uyari_cumlesi(deger, dil)
        if ic:
            return ic
        return '; '.join('%s: %s' % (k, _deger_metni(v, dil))
                         for k, v in deger.items())
    if isinstance(deger, (list, tuple)):
        return ', '.join(_deger_metni(v, dil) for v in deger)
    return str(deger)


def doldur(sablon: str, params: Optional[Mapping], dil: str = 'en') -> str:
    """``{ad}`` yer tutucularını ``params``tan doldurur (ekranın I18N.tf'si).

    Değeri olmayan yer tutucu OLDUĞU GİBİ kalır — çağıran bunu
    :func:`bos_yer_tutucu` ile denetler ve kaydı yedek cümleye çevirmez.
    """
    p = params if isinstance(params, Mapping) else {}
    return _YER.sub(lambda m: (_deger_metni(p[m.group(1)], dil)
                               if m.group(1) in p else m.group(0)), sablon)


def bos_yer_tutucu(metin: str) -> bool:
    """Metinde doldurulmamış ``{ad}`` kaldı mı?"""
    return bool(_YER.search(metin or ''))


def metin(anahtar: str, dil: str = 'en', params: Optional[Mapping] = None,
          yedek: Optional[str] = None) -> Optional[str]:
    """Sözlük metni (doldurulmuş). Anahtar yoksa ``yedek`` (doldurulmuş)."""
    sablon = sozluk(dil).get(anahtar)
    if sablon is None:
        sablon = yedek
    if sablon is None:
        return None
    return doldur(sablon, params, dil)


def uyari_cumlesi(kayit: Any, dil: str = 'en') -> Optional[str]:
    """Çözücü uyarı kaydının ``{code, params, fallback}`` OKUNUR cümlesi.

    Ekranın ``warnToText``ı ile aynı sıra: sözlükteki kod metni, yoksa
    kaydın kendi ``fallback`` cümlesi; ikisi de parametrelerle doldurulur.
    Hiçbir aday tam dolmazsa ilk aday kullanılır ve kayıtta olmayan yer
    tutucu :data:`YAYIMLANMADI` olur. Hiç aday yoksa None (ham kod basılmaz;
    çağıran adıyla beyan eder).
    """
    if not isinstance(kayit, Mapping):
        return None
    kod = kayit.get('code')
    params = kayit.get('params')
    adaylar = []
    if isinstance(kod, str) and kod:
        adaylar.append(sozluk(dil).get(kod))
    for alan in ('fallback', 'message', 'text'):
        deger = kayit.get(alan)
        if isinstance(deger, str) and deger.strip() and deger != kod:
            adaylar.append(deger)
    ilk = None
    for sablon in adaylar:
        if not sablon:
            continue
        dolu = doldur(sablon, params, dil)
        if not bos_yer_tutucu(dolu):
            return dolu
        if ilk is None:
            ilk = dolu
    if ilk is not None:
        # Hiçbir aday tam dolmadı: kayıtta olmayan yer tutucu ham basılmaz,
        # yayımlanmadı işaretiyle kalır (cümlenin geri kalanı kaybolmaz).
        return _YER.sub(YAYIMLANMADI, ilk)
    return None


# ===========================================================================
# V306/RAPOR-DİL — RAPORUN DİLİ (istek dili, sayı biçimi, metin çevirisi)
# ===========================================================================
#
# ÖLÇÜLEN KUSUR (RAPOR-HATA §5, taban 686c34b98; bu kulvarın ``once/``
# ölçümü): Türkçe arayüzden indirilen PDF TAMAMEN İngilizce iniyordu. İstek
# gövdesinde dil alanı yoktu ve üretici (``pdf_generator.py``) sabit
# İngilizce metin basıyordu; TR ve EN arayüzden inen belge içerikçe aynıydı.
#
# MEKANİZMA (ekranın ``I18N.chartText`` / ``I18N.serverText`` sözleşmesinin
# Python karşılığı; ``i18n_charts.js`` başlığı "ANAHTAR = İNGİLİZCE METNİN
# KENDİSİ"): üretici İngilizce metni KAYNAK olarak basmaya devam eder; belge
# kurulurken her metin parçası etkin dilin karşılığına çevrilir. Karşılık
# TEK yerden gelir: ekranın sözlükleri + raporun kendi sözlüğü
# (``i18n_report.js``, ``report.*``). Ekranda aynı İngilizcenin karşılığı
# varsa ONUNKİ kullanılır (aynı İngilizceye iki Türkçe yok); rapor sözlüğü
# yalnız ekranda olmayan metinleri taşır.
#
# Sıra (ekranın ``translateSegment`` / ``sunucuCevir`` sırası):
#   1. sözlükte birebir (normalize edilmiş) karşılık;
#   2. yer tutuculu sözlük metinleri ({ad}) DESEN olarak (yakalanan değer
#      kendisi de çevrilir, sayı TR ondalığına geçer);
#   3. ekranın sunucu ve grafik desenleri (``i18n_charts.js`` MSG_PATTERNS +
#      PATTERNS — dosyadan OKUNUR, kopyalanmaz; işlev gövdeli kurallar
#      dosyadaki işlevin kendisiyle, küçük ES5 yorumlayıcısında koşar) ve
#      sonradan eklenen kuyruk cümleleri (KUYRUK_DESENLERI), hat önekleri;
#   4. yapı kuralları: "Etiket: değer", "Etiket — değer", "Taban (ek)",
#      madde imi; cümle cümle bölme;
#   5. sayı/birim parçası: yalnız ondalık ayracı (TR virgül; binlik ayracı
#      YOK — ekranın ``I18N.number`` kuralı).
# Hiçbiri tutmazsa metin AYNEN kalır (asla anahtar, asla boş) ve
# "çevrilemeyen" kaydına girer: ölçüm ve bekçi o kayıttan sayar; çözücünün
# karşılığı olmayan İngilizce cümleleri DEVİR DİL-SUNUCU listesine gider.
#
# Dil 'en' ise HİÇBİR metne dokunulmaz (EN belge bit-aynı metin).

import contextvars
import html as _html
from contextlib import contextmanager
from xml.sax.saxutils import escape as _xml_kacis

#: Raporun kendi sözlük dosyası (ekran sayfaları YÜKLEMEZ; yalnız bu modül
#: okur). Ekran parçalarından SONRA okunur: ekran metni önceliklidir.
RAPOR_SOZLUK_DOSYASI = 'i18n_report.js'
RAPOR_SOZLUK_PARCALARI = RAPOR_SOZLUK_PARCALARI + (RAPOR_SOZLUK_DOSYASI,)

#: İstek gövdesinde ``lang`` yoksa kullanılan dil (beyanlı varsayılan; API
#: notu ``/api/export-pdf`` ucunda).
VARSAYILAN_DIL = 'en'

_ETKIN_DIL = contextvars.ContextVar('hrma_rapor_dili', default=VARSAYILAN_DIL)
_CEVRILMEYEN = contextvars.ContextVar('hrma_rapor_cevrilmeyen', default=None)


def etkin_dil() -> str:
    """Belge kurulurken etkin olan dil (bağlam dışında 'en')."""
    return _ETKIN_DIL.get()


@contextmanager
def dil_baglami(dil: str):
    """``with dil_baglami('tr'):`` — bloğun içinde kurulan belge metinleri."""
    if dil not in DILLER:
        raise ValueError('desteklenmeyen rapor dili: %r' % (dil,))
    jeton = _ETKIN_DIL.set(dil)
    try:
        yield dil
    finally:
        _ETKIN_DIL.reset(jeton)


@contextmanager
def cevrilmeyen_kaydi():
    """Bloğun içinde ÇEVRİLEMEYEN metin parçalarını toplar (ölçüm/bekçi)."""
    liste: list = []
    jeton = _CEVRILMEYEN.set(liste)
    try:
        yield liste
    finally:
        _CEVRILMEYEN.reset(jeton)


_DESEN_KAYDI = contextvars.ContextVar('hrma_rapor_desen_kaydi', default=None)


@contextmanager
def desen_kaydi():
    """Bloğun içinde EKRANIN sunucu/grafik desenlerinin (i18n_charts.js)
    ürettiği çevirileri toplar: bu metinlerin içeriği ekran sözlüğünündür
    (bekçi, içlerindeki adları bu kulvarın metni saymaz)."""
    liste: list = []
    jeton = _DESEN_KAYDI.set(liste)
    try:
        yield liste
    finally:
        _DESEN_KAYDI.reset(jeton)


def _kaydet(parca: str) -> None:
    liste = _CEVRILMEYEN.get()
    if liste is not None:
        liste.append(parca)


def normalize(metin: str) -> str:
    """Kırpma + çoklu boşluğu teke indirme (ekranın ``normalize``u)."""
    return ' '.join(str(metin).split())


# --- sayı biçimi ------------------------------------------------------------
#: Ekranın ``I18N.decimalText`` kapsamı: BAŞTAN SONA sayı ve ondalık kesirli
#: metin (sürüm '2.6.27', tarih, birimli metin DEĞİŞMEZ).
_SAF_ONDALIK = re.compile(r'^[+-]?\d+\.\d+(?:[eE][+-]?\d+)?$')
#: Cümle/ölçü içindeki ondalık sayı: önünde/arkasında harf, rakam, nokta ya
#: da alt çizgi yoksa (sürüm 'v3.0.5', 'eq. 2.3a', alan adı 'x_1.2' dokunulmaz).
_ICTEKI_ONDALIK = re.compile(
    r'(?<![\w.])([+-]?\d+)\.(\d+(?:[eE][+-]?\d+)?)(?![\w.])')
_YUZDE = re.compile(r'^([+-]?\d+(?:[.,]\d+)?)\s?%$')


def ondalik_metni(metin: str, dil: Optional[str] = None) -> str:
    """Önceden biçimlenmiş SAF sayı metninin ayracı (ekranın decimalText'i)."""
    dil = dil or etkin_dil()
    if dil != 'tr' or not isinstance(metin, str):
        return metin
    if _SAF_ONDALIK.match(metin):
        return metin.replace('.', ',', 1)
    return metin


def yakalanan_metni(deger: str, dil: Optional[str] = None) -> str:
    """Desenden yakalanan değer (ekranın ``YAKALANAN``ı): saf ondalık → TR
    ayracı; 'sayı%' → TDK yazımı '%sayı'. Tanınmayan biçim DEĞİŞMEZ."""
    dil = dil or etkin_dil()
    if dil != 'tr' or not isinstance(deger, str) or not deger:
        return deger
    d = ondalik_metni(deger, dil)
    if d != deger:
        return d
    m = _YUZDE.match(deger)
    if m:
        return '%' + m.group(1).replace('.', ',')
    return deger


def olcu_metni(metin: str, dil: Optional[str] = None) -> str:
    """Sayı + birim parçasında YALNIZ ondalık ayracı (ekranın I18N_OLCU'su)."""
    dil = dil or etkin_dil()
    if dil != 'tr' or not isinstance(metin, str):
        return metin
    return _ICTEKI_ONDALIK.sub(r'\1,\2', metin)


def bicimli_sayi(metin: str, dil: Optional[str] = None) -> str:
    """Raporun ``_fmt`` çıktısı: saf ondalık ya da 'sayı%' etkin dilde."""
    return yakalanan_metni(metin, dil)


# --- ters sözlük ve şablonlar ----------------------------------------------
_TR_HARFI = re.compile('[çğıöşüÇĞİÖŞÜ]')
#: Biçim işareti taşıyan sözlük değeri ('<b>', '</sub>', '<br/>'): belge
#: parçası olarak eşleşmez ('SF < 1' gibi düz '<' işareti eşleşir).
_ISARETLI = re.compile(r'<[A-Za-z/!]')
_HARF = re.compile(r'[A-Za-z]')


#: Birleştirilen cümle PARÇALARININ anahtar öneki: bunlar yalnız anahtarla
#: (``metin``) çağrılır; ters aramaya ve şablonlara GİRMEZ ('with the {p1}'
#: gibi bir parça şablonu başka metinleri yutardı).
PARCA_ONEKI = 'report.part.'
#: Excel kitabının anahtarları (tek sözcüklük etiket ve kod adları: 'type',
#: 'gas'): ters aramaya girerse belge cümlelerindeki aynı sözcüğü yutar.
EXCEL_ONEKI = 'xls.'


@lru_cache(maxsize=None)
def sunucu_metinleri(dil: str) -> Dict[str, str]:
    """Sunucunun İngilizce beyan metinleri → ``dil`` (``i18n_common.js``
    ``SUNUCU_METNI_TR``: ekran ve belge aynı tabloyu okur). Anahtar İngilizce
    şablonun kendisidir; ``{1}`` yer tutucudur."""
    if dil != 'tr':
        return {}
    try:
        with open(os.path.join(_JS_DIZINI, 'i18n_common.js'),
                  encoding='utf-8') as fh:
            return _js_nesne(fh.read(), 'SUNUCU_METNI_TR')
    except OSError:
        return {}


@lru_cache(maxsize=None)
def ters_sozluk(dil: str) -> Dict[str, str]:
    """Normalize İngilizce metin → ``dil`` karşılığı (ekran önce, rapor sonra).

    Değerinde yer tutucu ya da biçim işareti ('<') olan kayıtlar birebir
    sözlüğe girmez (yer tutucular :func:`_sablonlar`a gider).
    """
    en, hedef = sozluk('en'), sozluk(dil)
    sonuc: Dict[str, str] = {}
    for anahtar, deger in en.items():
        karsilik = hedef.get(anahtar)
        if karsilik is None or _ISARETLI.search(deger) or _YER.search(deger) \
                or anahtar.startswith((PARCA_ONEKI, EXCEL_ONEKI)):
            continue
        sonuc.setdefault(normalize(deger), karsilik)
    for deger, karsilik in sunucu_metinleri(dil).items():
        if not _YER.search(deger):
            sonuc.setdefault(normalize(deger), karsilik.strip())
    return sonuc


@lru_cache(maxsize=None)
def _sablonlar(dil: str):
    """Yer tutuculu sözlük metinleri → derlenmiş desen listesi.

    Yalnız en az iki sabit sözcüğü olan şablonlar alınır ('{a} ({b})' gibi
    yalnız yer tutucudan oluşan kalıp her metni yutardı).
    """
    en, hedef = sozluk('en'), sozluk(dil)
    sonuc = []
    gorulen = set()
    ciftler = [(a, d, hedef.get(a)) for a, d in en.items()] + [
        ('', d.strip(), k.strip()) for d, k in sunucu_metinleri(dil).items()]
    for anahtar, deger, karsilik in ciftler:
        if karsilik is None or _ISARETLI.search(deger) or not _YER.search(deger) \
                or anahtar.startswith((PARCA_ONEKI, EXCEL_ONEKI)):
            continue
        sabit = _YER.sub(' ', deger)
        # Ekran şablonu en az iki sabit sözcük ister ('{a} ({b})' gibi kalıp
        # her metni yutardı); rapor sözlüğünün şablonları bu belge için
        # yazıldığından tek sözcük yeter ('Reference: {p1}', 'Chart {p1}').
        en_az = 1 if anahtar.startswith('report.') or not anahtar else 2
        if len(re.findall(r'[A-Za-z]{2,}', sabit)) < en_az:
            continue
        norm = normalize(deger)
        if norm in gorulen:
            continue
        gorulen.add(norm)
        adlar = []
        desen = ''
        son = 0
        for m in _YER.finditer(norm):
            desen += re.escape(norm[son:m.start()])
            # Yakalama cümle sınırını ('. B') aşmaz: şablon sonraki cümleyi
            # yutmasın (sayıdaki nokta '69.0' sınır değildir).
            desen += r'((?:(?!\. [A-Z]).)+?)'
            adlar.append(m.group(1))
            son = m.end()
        desen += re.escape(norm[son:])
        try:
            derli = re.compile('^' + desen + '$', re.S)
        except re.error:
            continue
        parcalar = [p.strip() for p in _YER.split(norm)[::2] if p.strip()]
        en_uzun = max(parcalar, key=len) if parcalar else ''
        sonuc.append((en_uzun, derli, adlar, karsilik))
    # Uzun sabitli şablon önce (daha özgül olan kazanır).
    sonuc.sort(key=lambda s: -len(s[0]))
    return tuple(sonuc)


# --- ekranın desen tabloları (i18n_charts.js) -------------------------------
def _js_dize_oku(kaynak: str, i: int):
    """``i``deki tırnaktan başlayan JS dizesi → (çözülmüş metin, son konum)."""
    tirnak = kaynak[i]
    j = i + 1
    while j < len(kaynak):
        if kaynak[j] == '\\':
            j += 2
            continue
        if kaynak[j] == tirnak:
            return _kacis_coz(kaynak[i + 1:j]), j + 1
        j += 1
    raise ValueError('kapanmayan dize')


def _js_regex_oku(kaynak: str, i: int):
    """``i``deki '/' ile başlayan regex sabiti → (kaynak, bayraklar, son)."""
    j = i + 1
    sinif = False
    while j < len(kaynak):
        ch = kaynak[j]
        if ch == '\\':
            j += 2
            continue
        if ch == '[':
            sinif = True
        elif ch == ']':
            sinif = False
        elif ch == '/' and not sinif:
            k = j + 1
            while k < len(kaynak) and kaynak[k].isalpha():
                k += 1
            return kaynak[i + 1:j], kaynak[j + 1:k], k
        j += 1
    raise ValueError('kapanmayan regex')


def _bosluk_atla(kaynak: str, i: int) -> int:
    while i < len(kaynak):
        if kaynak[i].isspace():
            i += 1
        elif kaynak.startswith('/*', i):
            j = kaynak.find('*/', i + 2)
            i = len(kaynak) if j < 0 else j + 2
        elif kaynak.startswith('//', i):
            j = kaynak.find('\n', i)
            i = len(kaynak) if j < 0 else j
        else:
            break
    return i


def _blok_sonu(kaynak: str, i: int, ac: str, kapa: str) -> int:
    """``i``deki ``ac`` ile açılan bloğun kapanışından sonraki konum
    (dize, yorum ve regex sabitleri sayılmaz)."""
    derinlik = 0
    onceki = ''
    while i < len(kaynak):
        ch = kaynak[i]
        if ch in '\'"`':
            _m, i = _js_dize_oku(kaynak, i)
            onceki = 'x'
            continue
        if kaynak.startswith('/*', i) or kaynak.startswith('//', i):
            i = _bosluk_atla(kaynak, i)
            continue
        if ch == '/' and onceki in ('(', ',', '=', ':', '[', '!', '&',
                                    '|', '?', '{', '}', ';', '+', ''):
            _r, _b, i = _js_regex_oku(kaynak, i)
            onceki = 'x'
            continue
        if ch == ac:
            derinlik += 1
        elif ch == kapa:
            derinlik -= 1
            if derinlik == 0:
                return i + 1
        if not ch.isspace():
            onceki = ch
        i += 1
    raise ValueError('kapanmayan blok')


# --- işlev gövdeli desenler: ekranın KENDİ işlevi, küçük ES5 yorumlayıcısıyla ---
#
# ÖLÇÜLDÜ (23 Ara 2026, taban c4230eb91): ``i18n_charts.js``teki desenlerin
# 82'si karşılığını bir JS işleviyle kurar (sayı biçimi, iç içe sözlük,
# koşullu cümle). Rapor bunları ATLIYORDU; o cümleler Türkçe PDF'te İngilizce
# kalıyordu. İşlevler Python'a kopyalanmaz (iki kopya zamanla ayrışır):
# dosyadan okunur ve burada yürütülür. Kapsam bu dosyanın kullandığı ES5
# alt kümesidir; tanınmayan yapı hata verir, desen "atlanan" sayılır ve
# bekçi kırmızı olur. Yalnız programla gelen sözlük dosyası yürütülür.

class _Tanimsiz:
    """JS ``undefined``."""
    __slots__ = ()

    def __bool__(self):
        return False


_TANIMSIZ = _Tanimsiz()


class _JsHata(Exception):
    """Desteklenmeyen yapı ya da çözülemeyen ad."""


class _JsRegex:
    __slots__ = ('derli', 'kuresel')

    def __init__(self, kaynak: str, bayrak: str):
        self.derli = _js_regex_derle(kaynak, bayrak)
        self.kuresel = 'g' in bayrak


def _js_regex_derle(kaynak: str, bayrak: str):
    pdesen = kaynak.replace('(?<', '(?P<').replace('(?P<=', '(?<=') \
        .replace('(?P<!', '(?<!').replace('[^]', r'[\s\S]')
    return re.compile(pdesen, (re.I if 'i' in bayrak else 0)
                      | (re.M if 'm' in bayrak else 0))


_JS_ISLECLER = ('===', '!==', '==', '!=', '<=', '>=', '&&', '||', '+=', '-=',
                '++', '--', '{', '}', '(', ')', '[', ']', ';', ',', '<', '>',
                '+', '-', '*', '/', '%', '!', '?', ':', '=', '.')
_JS_AD = re.compile(r'[A-Za-z_$][\w$]*')
_JS_SAYI = re.compile(r'0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')


class _JsAyristirici:
    """Kaynağın verilen konumundan ifade/işlev okuyan ayrıştırıcı."""

    def __init__(self, kaynak: str, konum: int = 0):
        self.k, self.i, self.onceki = kaynak, konum, None
        self._oku()

    # -- sözcük
    def _oku(self):
        k, i = self.k, _bosluk_atla(self.k, self.i)
        self.bas = i
        if i >= len(k):
            self.t = ('son', None)
            return
        ch = k[i]
        if ch in '\'"':
            metni, self.i = _js_dize_oku(k, i)
            self.t = ('dize', metni)
            return
        if ch == '/' and not (self.onceki in ('ad', 'sayi', 'dize')
                              or self.onceki in (')', ']')):
            rk, bayrak, self.i = _js_regex_oku(k, i)
            self.t = ('regex', _JsRegex(rk, bayrak))
            return
        m = _JS_AD.match(k, i)
        if m:
            self.i = m.end()
            self.t = ('ad', m.group(0))
            return
        m = _JS_SAYI.match(k, i)
        if m:
            self.i = m.end()
            s = m.group(0)
            self.t = ('sayi', int(s, 0) if s[:2] in ('0x', '0X') else
                      (int(s) if s.isdigit() else float(s)))
            return
        for op in _JS_ISLECLER:
            if k.startswith(op, i):
                self.i = i + len(op)
                self.t = ('op', op)
                return
        raise _JsHata('sözcük: %r' % k[i:i + 20])

    def ileri(self):
        t = self.t
        self.onceki = t[1] if t[0] == 'op' else \
            ('op' if t[0] == 'ad' and t[1] in ('return', 'typeof') else t[0])
        self._oku()
        return t

    def var_mi(self, op):
        return self.t[0] in ('op', 'ad') and self.t[1] == op

    def al(self, op):
        if not self.var_mi(op):
            raise _JsHata('%r bekleniyordu, %r geldi' % (op, self.t))
        return self.ileri()

    def varsa(self, op):
        if self.var_mi(op):
            self.ileri()
            return True
        return False

    # -- deyim
    def blok(self):
        self.al('{')
        liste = []
        while not self.var_mi('}'):
            liste.append(self.deyim())
        self.ileri()
        return ('blok', liste)

    def deyim(self):
        if self.varsa(';'):
            return ('blok', [])
        if self.var_mi('{'):
            return self.blok()
        if self.t[0] == 'ad':
            ad = self.t[1]
            if ad == 'var':
                d = self.tanim()
                self.varsa(';')
                return d
            if ad == 'function':
                f = self.islev()
                return ('var', [(f[1], f)])
            if ad == 'return':
                self.ileri()
                d = ('sabit', _TANIMSIZ) if self.var_mi(';') or \
                    self.var_mi('}') else self.ifade()
                self.varsa(';')
                return ('don', d)
            if ad == 'if':
                self.ileri()
                self.al('(')
                kosul = self.ifade()
                self.al(')')
                evet = self.deyim()
                return ('eger', kosul, evet,
                        self.deyim() if self.varsa('else') else None)
            if ad == 'for':
                self.ileri()
                self.al('(')
                bas = None if self.var_mi(';') else (
                    self.tanim() if self.var_mi('var')
                    else ('ifade', self.ifade()))
                self.al(';')
                kosul = None if self.var_mi(';') else self.ifade()
                self.al(';')
                adim = None if self.var_mi(')') else self.ifade()
                self.al(')')
                return ('dongu', bas, kosul, adim, self.deyim())
            if ad in ('break', 'continue'):
                self.ileri()
                self.varsa(';')
                return (ad,)
        d = ('ifade', self.ifade())
        self.varsa(';')
        return d

    def tanim(self):
        self.al('var')
        liste = []
        while True:
            ad = self.ileri()[1]
            liste.append((ad, self.atama() if self.varsa('=') else None))
            if not self.varsa(','):
                return ('var', liste)

    # -- ifade (öncelik tırmanışı)
    def ifade(self):
        d = self.atama()
        while self.varsa(','):
            d = ('sira', d, self.atama())
        return d

    def atama(self):
        sol = self.kosullu()
        for op in ('=', '+=', '-='):
            if self.var_mi(op):
                self.ileri()
                return ('ata', op, sol, self.atama())
        return sol

    def kosullu(self):
        k = self.ikili(0)
        if self.varsa('?'):
            a = self.atama()
            self.al(':')
            return ('kosul', k, a, self.atama())
        return k

    _DUZEY = (('||',), ('&&',), ('===', '!==', '==', '!='),
              ('<', '>', '<=', '>='), ('+', '-'), ('*', '/', '%'))

    def ikili(self, n):
        if n == len(self._DUZEY):
            return self.tekli()
        sol = self.ikili(n + 1)
        while self.t[0] == 'op' and self.t[1] in self._DUZEY[n]:
            op = self.ileri()[1]
            sol = ('ikili', op, sol, self.ikili(n + 1))
        return sol

    def tekli(self):
        if self.t[0] == 'op' and self.t[1] in ('!', '-', '+'):
            op = self.ileri()[1]
            return ('tekli', op, self.tekli())
        if self.var_mi('typeof'):
            self.ileri()
            return ('tekli', 'typeof', self.tekli())
        if self.t[0] == 'op' and self.t[1] in ('++', '--'):
            op = self.ileri()[1]
            return ('ata', op[0] + '=', self.tekli(), ('sabit', 1))
        d = self.birincil()
        while True:
            if self.varsa('.'):
                d = ('uye', d, ('sabit', self.ileri()[1]))
            elif self.varsa('['):
                d = ('uye', d, self.ifade())
                self.al(']')
            elif self.varsa('('):
                arg = []
                while not self.var_mi(')'):
                    arg.append(self.atama())
                    self.varsa(',')
                self.ileri()
                d = ('cagir', d, arg)
            elif self.t[0] == 'op' and self.t[1] in ('++', '--'):
                op = self.ileri()[1]
                d = ('sonra', op[0] + '=', d)
            else:
                return d

    def birincil(self):
        tur, deger = self.t
        if tur in ('dize', 'sayi', 'regex'):
            self.ileri()
            return ('sabit', deger)
        if tur == 'ad':
            if deger == 'function':
                return self.islev()
            self.ileri()
            sabit = {'null': None, 'undefined': _TANIMSIZ, 'true': True,
                     'false': False}
            return ('sabit', sabit[deger]) if deger in sabit else ('ad', deger)
        if self.varsa('('):
            d = self.ifade()
            self.al(')')
            return d
        if self.varsa('['):
            oge = []
            while not self.var_mi(']'):
                oge.append(self.atama())
                self.varsa(',')
            self.ileri()
            return ('dizi', oge)
        if self.varsa('{'):
            cift = []
            while not self.var_mi('}'):
                ad = self.ileri()[1]
                self.al(':')
                cift.append((ad, self.atama()))
                self.varsa(',')
            self.ileri()
            return ('nesne', cift)
        raise _JsHata('ifade: %r' % (self.t,))

    def islev(self):
        self.al('function')
        ad = self.ileri()[1] if self.t[0] == 'ad' else ''
        self.al('(')
        prm = []
        while not self.var_mi(')'):
            prm.append(self.ileri()[1])
            self.varsa(',')
        self.ileri()
        return ('islev', ad, prm, self.blok())


class _Don(Exception):
    def __init__(self, deger):
        self.deger = deger


class _Kir(Exception):
    pass


class _Devam(Exception):
    pass


def _js_metin(d) -> str:
    """JS ``String(d)``."""
    if d is None:
        return 'null'
    if d is _TANIMSIZ:
        return 'undefined'
    if isinstance(d, bool):
        return 'true' if d else 'false'
    if isinstance(d, float):
        return str(int(d)) if d == int(d) and abs(d) < 1e21 else repr(d)
    if isinstance(d, list):
        return ','.join('' if x is None or x is _TANIMSIZ else _js_metin(x)
                        for x in d)
    return str(d)


def _js_sayi(d):
    if isinstance(d, bool):
        return int(d)
    if isinstance(d, (int, float)):
        return d
    try:
        s = _js_metin(d).strip()
        return (int(s) if re.fullmatch(r'[+-]?\d+', s) else float(s)) if s else 0
    except ValueError:
        return float('nan')


class _JsEslesme(list):
    """``exec``/``match`` sonucu: dizi + ``index``."""
    index = 0


def _js_eslesme(m):
    if m is None:
        return None
    e = _JsEslesme([m.group(0)] + [_TANIMSIZ if g is None else g
                                   for g in m.groups()])
    e.index = m.start()
    return e


def _js_degistir(metin: str, neyi, neyle) -> str:
    def _bir(m):
        if callable(neyle):
            return _js_metin(neyle(m.group(0), *[
                _TANIMSIZ if g is None else g for g in m.groups()],
                m.start(), metin))
        return re.sub(r'\$(\d|&)', lambda s: m.group(0) if s.group(1) == '&'
                      else (m.group(int(s.group(1))) or ''), neyle)
    if isinstance(neyi, _JsRegex):
        return neyi.derli.sub(_bir, metin, count=0 if neyi.kuresel else 1)
    return re.compile(re.escape(_js_metin(neyi))).sub(_bir, metin, count=1)


class _JsOrtam:
    """Bir dil için dosyanın üst düzey adlarını tembel çözen yürütücü."""

    def __init__(self, kaynak: str, dil: str):
        self.kaynak, self.dil = kaynak, dil
        ekran = {'t': lambda k, *a: metin(k, dil) or _js_metin(k),
                 'has': lambda k: k in sozluk(dil), 'lang': dil,
                 'decimalText': lambda x: ondalik_metni(x, dil)
                 if isinstance(x, str) else x,
                 'chartText': self._ic, 'serverText': self._ic}
        self.kok = {
            'global': {'I18N': ekran}, 'String': _js_metin, 'Number': _js_sayi,
            'parseFloat': _js_sayi, 'isFinite': lambda x: finite_number(
                _js_sayi(x)) is not None,
            'Math': {'max': max, 'min': min, 'abs': abs},
            'Array': {'isArray': lambda x: isinstance(x, list)},
            'Object': {'prototype': {'hasOwnProperty': {
                'call': lambda n, k: isinstance(n, dict) and k in n}},
                'keys': lambda n: list(n)},
            # Dosyanın çeviri çekirdeği yerine raporunki: aynı sözlük + rapor.
            'lookup': lambda t, d=None: ters_sozluk(dil).get(t),
            'currentLang': lambda: dil,
            'normalize': lambda t: normalize(_js_metin(t)),
            'serverText': self._ic, 'chartText': self._ic,
            'translateSegment': lambda t, d=None: self._ic(t),
            'sunucuCevir': lambda t, d=None: _cekirdek(
                normalize(t), dil, 2, kayit=False),
            'I18N_SAYI': lambda x: ondalik_metni(x, dil)
            if isinstance(x, str) else x,
        }

    def _ic(self, deger, *_a):
        if not isinstance(deger, str):
            return deger
        c = _cekirdek(normalize(deger), self.dil, 2, kayit=False)
        return deger if c is None else c

    def ad(self, ad: str):
        if ad in self.kok:
            return self.kok[ad]
        m = re.search(r'^    (?:function %s\(|var %s = )' % (
            re.escape(ad), re.escape(ad)), self.kaynak, re.M)
        if not m:
            raise _JsHata('tanınmayan ad: ' + ad)
        dugum = _JsAyristirici(self.kaynak, m.start()).deyim()
        self.calis(dugum, self.kok)
        return self.kok[ad]

    # -- yürütme
    def calis(self, d, o):
        tur = d[0]
        if tur == 'blok':
            for x in d[1]:
                self.calis(x, o)
        elif tur == 'var':
            for ad, ifade in d[1]:
                o[ad] = _TANIMSIZ if ifade is None else self.deger(ifade, o)
        elif tur == 'don':
            raise _Don(self.deger(d[1], o))
        elif tur == 'eger':
            if self.dogru(self.deger(d[1], o)):
                self.calis(d[2], o)
            elif d[3] is not None:
                self.calis(d[3], o)
        elif tur == 'dongu':
            if d[1] is not None:
                self.calis(d[1], o)
            while d[2] is None or self.dogru(self.deger(d[2], o)):
                try:
                    self.calis(d[4], o)
                except _Kir:
                    break
                except _Devam:
                    pass
                if d[3] is not None:
                    self.deger(d[3], o)
        elif tur == 'break':
            raise _Kir()
        elif tur == 'continue':
            raise _Devam()
        else:
            self.deger(d[1], o)

    @staticmethod
    def dogru(d) -> bool:
        if isinstance(d, (list, dict)) or callable(d):
            return True
        return bool(d) and d == d

    def _kapsam(self, ad, o):
        while o is not None:
            if ad in o:
                return o
            o = o.get('\0ust')
        return None

    def deger(self, d, o):
        tur = d[0]
        if tur == 'sabit':
            return d[1]
        if tur == 'ad':
            k = self._kapsam(d[1], o)
            return k[d[1]] if k is not None else self.ad(d[1])
        if tur == 'ikili':
            return self._ikili(d, o)
        if tur == 'cagir':
            return self._cagir(d, o)
        if tur == 'uye':
            return self._uye(self.deger(d[1], o), self.deger(d[2], o))
        if tur == 'kosul':
            return self.deger(d[2] if self.dogru(self.deger(d[1], o))
                              else d[3], o)
        if tur == 'dizi':
            return [self.deger(x, o) for x in d[1]]
        if tur == 'nesne':
            return {ad: self.deger(x, o) for ad, x in d[1]}
        if tur == 'islev':
            return self._islev(d, o)
        if tur == 'tekli':
            if d[1] == 'typeof':
                try:
                    v = self.deger(d[2], o)
                except _JsHata:
                    return 'undefined'
                if callable(v):
                    return 'function'
                if isinstance(v, bool):
                    return 'boolean'
                return ('undefined' if v is _TANIMSIZ else 'string'
                        if isinstance(v, str) else 'number'
                        if isinstance(v, (int, float)) else 'object')
            v = self.deger(d[2], o)
            return (not self.dogru(v)) if d[1] == '!' else \
                (-_js_sayi(v) if d[1] == '-' else _js_sayi(v))
        if tur in ('ata', 'sonra'):
            hedef = d[2]
            eski = None if d[1] == '=' else self.deger(hedef, o)
            yeni = self.deger(d[3], o) if tur == 'ata' else 1
            if d[1] == '+=':
                yeni = self._topla(eski, yeni)
            elif d[1] == '-=':
                yeni = _js_sayi(eski) - _js_sayi(yeni)
            if hedef[0] == 'ad':
                k = self._kapsam(hedef[1], o)
                (o if k is None else k)[hedef[1]] = yeni
            else:
                kap, anahtar = self.deger(hedef[1], o), self.deger(hedef[2], o)
                if isinstance(kap, list):
                    while len(kap) <= anahtar:
                        kap.append(_TANIMSIZ)
                kap[anahtar] = yeni
            return eski if tur == 'sonra' else yeni
        if tur == 'sira':
            self.deger(d[1], o)
            return self.deger(d[2], o)
        raise _JsHata('düğüm: ' + tur)

    @staticmethod
    def _topla(a, b):
        if isinstance(a, (str, list)) or isinstance(b, (str, list)):
            return _js_metin(a) + _js_metin(b)
        return _js_sayi(a) + _js_sayi(b)

    def _ikili(self, d, o):
        op = d[1]
        a = self.deger(d[2], o)
        if op == '||':
            return a if self.dogru(a) else self.deger(d[3], o)
        if op == '&&':
            return self.deger(d[3], o) if self.dogru(a) else a
        b = self.deger(d[3], o)
        if op == '+':
            return self._topla(a, b)
        if op in ('===', '!==', '==', '!='):
            bos = (None, _TANIMSIZ)
            if a in bos or b in bos:
                esit = (a is b) if len(op) == 3 else (a in bos and b in bos)
            else:
                esit = a is b if isinstance(a, (list, dict)) else a == b
            return esit if op[0] == '=' else not esit
        if not (isinstance(a, str) and isinstance(b, str)):
            a, b = _js_sayi(a), _js_sayi(b)
        if op in ('<', '>', '<=', '>='):
            return {'<': a < b, '>': a > b, '<=': a <= b, '>=': a >= b}[op]
        a, b = _js_sayi(a), _js_sayi(b)
        return a - b if op == '-' else a * b if op == '*' else \
            a / b if op == '/' else a % b

    def _islev(self, d, dis):
        _tur, _ad, prm, govde = d

        def _cagrilan(*arg):
            o = {'\0ust': dis, 'arguments': list(arg)}
            for n, p in enumerate(prm):
                o[p] = arg[n] if n < len(arg) else _TANIMSIZ
            try:
                self.calis(govde, o)
            except _Don as s:
                return s.deger
            return _TANIMSIZ
        return _cagrilan

    def _uye(self, n, ad):
        if isinstance(n, dict):
            return n.get(ad, _TANIMSIZ)
        if isinstance(n, (str, list)):
            if ad == 'length':
                return len(n)
            if ad == 'index' and isinstance(n, _JsEslesme):
                return n.index
            if isinstance(ad, (int, float)) and not isinstance(ad, bool):
                return n[int(ad)] if 0 <= int(ad) < len(n) else _TANIMSIZ
        y = self._yontem(n, ad)
        if y is None:
            raise _JsHata('üye: %s' % (ad,))
        return y

    def _cagir(self, d, o):
        f = self.deger(d[1], o)
        if not callable(f):
            raise _JsHata('çağrılamaz: %r' % (d[1],))
        return f(*[self.deger(x, o) for x in d[2]])

    def _yontem(self, n, ad):
        if callable(n):
            return {'apply': lambda _bu, a: n(*a),
                    'call': lambda _bu, *a: n(*a)}.get(ad)
        if isinstance(n, _JsRegex):
            return {'test': lambda t: n.derli.search(_js_metin(t)) is not None,
                    'exec': lambda t: _js_eslesme(
                        n.derli.search(_js_metin(t)))}.get(ad)
        if isinstance(n, str):
            return {
                'split': lambda s: (n.split(s) if isinstance(s, str) and s
                                    else [p for p in s.derli.split(n)]
                                    if isinstance(s, _JsRegex) else list(n)),
                'replace': lambda a, b: _js_degistir(n, a, b),
                'match': lambda r: _js_eslesme(r.derli.search(n)),
                'indexOf': lambda x: n.find(x),
                'slice': lambda a, b=None: n[int(a):None if b is None
                                             else int(b)],
                'charAt': lambda i: n[int(i):int(i) + 1],
                'trim': n.strip, 'toString': lambda: n,
                'toLowerCase': n.lower, 'toUpperCase': n.upper,
                'toLocaleUpperCase': lambda *_a: _tr_buyuk(n)
                if self.dil == 'tr' else n.upper(),
                'toLocaleLowerCase': lambda *_a: _tr_kucuk(n)
                if self.dil == 'tr' else n.lower(),
            }.get(ad)
        if isinstance(n, list):
            return {
                'map': lambda f: [f(x, i) if self._cok(f) else f(x)
                                  for i, x in enumerate(n)],
                'forEach': lambda f: [f(x) for x in n] and _TANIMSIZ,
                'filter': lambda f: [x for x in n if self.dogru(f(x))],
                'join': lambda s=',': _js_metin(s).join(
                    '' if x is None or x is _TANIMSIZ else _js_metin(x)
                    for x in n),
                'push': lambda *a: (n.extend(a), len(n))[1],
                'indexOf': lambda x: next(
                    (i for i, y in enumerate(n) if y is x or (
                        type(y) is type(x) and y == x)), -1),
                'slice': lambda a=0, b=None: n[int(a):None if b is None
                                               else int(b)],
                'concat': lambda x: n + x,
                'every': lambda f: all(self.dogru(f(x)) for x in n),
                'some': lambda f: any(self.dogru(f(x)) for x in n),
            }.get(ad)
        if isinstance(n, (int, float)):
            return {'toFixed': lambda b=0: '%.*f' % (int(b), n),
                    'toString': lambda: _js_metin(n)}.get(ad)
        return None

    @staticmethod
    def _cok(f) -> bool:
        """``map``e dizin de geçilsin mi (yalnız yorumlanan işlevlere)."""
        return getattr(f, '__name__', '') == '_cagrilan'


@lru_cache(maxsize=None)
def _js_kaynagi() -> str:
    try:
        with open(os.path.join(_JS_DIZINI, 'i18n_charts.js'),
                  encoding='utf-8') as fh:
            return fh.read()
    except OSError:
        return ''


@lru_cache(maxsize=None)
def _js_ortami(dil: str) -> _JsOrtam:
    return _JsOrtam(_js_kaynagi(), dil)


def _js_islev_uygula(dugum, m, dil: str) -> Optional[str]:
    """İşlev gövdeli kural: ``metin.replace(re, işlev)`` sonucu; yürütme
    hatasında None (metin çevrilmemiş sayılır ve kayda girer)."""
    ortam = _js_ortami(dil)
    try:
        f = ortam.deger(dugum, ortam.kok)
        tum = m.string
        return tum[:m.start()] + _js_metin(f(m.group(0), *[
            _TANIMSIZ if g is None else g for g in m.groups()],
            m.start(), tum)) + tum[m.end():]
    except (_JsHata, _Kir, _Devam, TypeError, IndexError, KeyError,
            ValueError):
        return None


def _js_kurallar(kaynak: str, ad: str):
    """``var <ad> = [ ... ]`` dizisindeki kurallar.

    Dönüş: ``(kurallar, atlanan_sayisi)``; kural ``(derlenmiş regex, karşılık,
    çevrilecek grup listesi, küresel mi)``. Karşılık bir ŞABLON (dize) ya da
    işlev düğümüdür (:func:`_js_islev_uygula`). Okunamayan kural SAYILIR;
    bekçi sayının 0 olduğunu denetler.
    """
    m = re.search(r'var %s = \[' % re.escape(ad), kaynak)
    if not m:
        return [], 0
    i = m.end()
    son = _blok_sonu(kaynak, m.end() - 1, '[', ']') - 1
    kurallar, atlanan = [], 0
    while True:
        i = _bosluk_atla(kaynak, i)
        if i >= son or kaynak[i] != '[':
            break
        giris_sonu = _blok_sonu(kaynak, i, '[', ']')
        try:
            j = _bosluk_atla(kaynak, i + 1)
            rkaynak, bayrak, j = _js_regex_oku(kaynak, j)
            oku = _JsAyristirici(kaynak, j)
            oku.al(',')
            karsilik = oku.atama()
            if karsilik[0] != 'islev':
                ortam = _js_ortami('tr')
                karsilik = ortam.deger(karsilik, ortam.kok)
                if not isinstance(karsilik, str):
                    raise _JsHata('karşılık dize değil')
            gruplar = []
            if oku.varsa(','):
                if oku.var_mi('['):
                    gruplar = [x[1] for x in oku.atama()[1]]
            kurallar.append((_js_regex_derle(rkaynak, bayrak), karsilik,
                             gruplar, 'g' in bayrak))
        except (_JsHata, ValueError, IndexError, re.error):
            atlanan += 1
        i = _bosluk_atla(kaynak, giris_sonu)
        if i < len(kaynak) and kaynak[i] == ',':
            i += 1
    return kurallar, atlanan


def _js_nesne(kaynak: str, ad: str) -> Dict[str, str]:
    """``var <ad> = { 'a': 'b', ... }`` düz eşleme nesnesi."""
    m = re.search(r'var %s = \{' % re.escape(ad), kaynak)
    if not m:
        return {}
    son = _blok_sonu(kaynak, m.end() - 1, '{', '}')
    govde = kaynak[m.end():son - 1]
    return {_kacis_coz(a): _kacis_coz(b) for a, b in re.findall(
        r"'((?:[^'\\]|\\.)*)'\s*:\s*'((?:[^'\\]|\\.)*)'", govde)}


@lru_cache(maxsize=None)
def ekran_desenleri():
    """``i18n_charts.js``in desen tabloları (dosyadan okunur, kopyalanmaz)."""
    yol = os.path.join(_JS_DIZINI, 'i18n_charts.js')
    try:
        with open(yol, encoding='utf-8') as fh:
            kaynak = fh.read()
    except OSError:
        return {'MSG_PATTERNS': [], 'PATTERNS': [], 'KUYRUK_DESENLERI': [],
                'UNIT_WORDS': [], 'HAT_ONEKLERI': {}, 'islevli': {}}
    sonuc = {'islevli': {}}
    for ad in ('MSG_PATTERNS', 'PATTERNS', 'KUYRUK_DESENLERI', 'UNIT_WORDS'):
        kurallar, islevli = _js_kurallar(kaynak, ad)
        sonuc[ad] = kurallar
        sonuc['islevli'][ad] = islevli
    sonuc['HAT_ONEKLERI'] = _js_nesne(kaynak, 'HAT_ONEKLERI')
    return sonuc


def _yerlestir(sablon: str, parcalar, dil: str) -> str:
    def _bir(m):
        n = int(m.group(1))
        p = parcalar[n - 1] if 0 < n <= len(parcalar) else None
        return '' if p is None else yakalanan_metni(str(p), dil)
    return re.sub(r'\$(\d)', _bir, sablon)


def _desen_uygula(metin: str, kurallar, dil: str,
                  tam: bool = False) -> Optional[str]:
    """Ekranın ``applyPatterns``ı (dize şablonlu ve işlevli kurallar).

    ``tam``: yalnız metnin BÜTÜNÜNÜ kapsayan eşleşme (çok cümleli metinde
    çapasız bir desen tek sözcüğü çevirip kalanı İngilizce bırakmasın).
    """
    for derli, sablon, gruplar, _kuresel in kurallar:
        m = derli.search(metin)
        if not m or (tam and m.span() != (0, len(metin))):
            continue
        if not isinstance(sablon, str):      # ekranın kendi işlevi
            return _js_islev_uygula(sablon, m, dil)
        parcalar = list(m.groups())
        if not gruplar:
            return derli.sub(lambda mm: _yerlestir(
                sablon, list(mm.groups()), dil), metin, count=1)
        for g in gruplar:
            if 0 < g <= len(parcalar) and parcalar[g - 1] is not None:
                karsilik = ters_sozluk(dil).get(normalize(parcalar[g - 1]))
                if karsilik is not None:
                    parcalar[g - 1] = karsilik
        return _yerlestir(sablon, parcalar, dil)
    return None


def _kuyruga_ayir(metin: str, dil: str):
    """Ekranın ``kuyrugaAyir``ı: sonradan eklenen sonuç cümlelerini ayırır."""
    govde, kuyruk = metin, ''
    kurallar = ekran_desenleri()['KUYRUK_DESENLERI']
    for _tur in range(len(kurallar)):
        soyuldu = False
        for derli, sablon, _g, _k in kurallar:
            m = derli.search(govde)
            if not m:
                continue
            if isinstance(sablon, str):
                parca_tr = _yerlestir(sablon, list(m.groups()), dil)
            else:
                parca_tr = _js_islev_uygula(sablon, m, dil)
                if parca_tr is None:
                    continue
                parca_tr = parca_tr[m.start():]
            kuyruk = parca_tr + govde[m.end():] + kuyruk
            govde = govde[:m.start()]
            soyuldu = True
            break
        if not soyuldu:
            break
    return govde, kuyruk


# --- çeviri merdiveni ---------------------------------------------------
_BAS_NOKTALAMA = re.compile(r'^(?:[—–:;,]\s+|• |- |· )')
#: Birim simgesi: harf dizileri en çok 4 harf, toplam en çok 12 karakter
#: ('K', 'bar', 'm/s', 'kg/kmol', 'N⋅s', 'MPa', 'kg/m3', 'N/A').
_BIRIM = re.compile(r'^[A-Za-zµμΩ°%·⋅/²³0-9^()\-.]{1,12}$')


def _birim_mi(metin: str) -> bool:
    if not _BIRIM.match(metin):
        return False
    return all(len(s) <= 4 for s in re.findall(r'[A-Za-zµμΩ]+', metin))


def _tr_buyuk(metin: str) -> str:
    return metin.replace('i', 'İ').replace('ı', 'I').upper()


def _tr_kucuk(metin: str) -> str:
    return metin.replace('I', 'ı').replace('İ', 'i').lower()


def _simge_ile_baslar(metin: str) -> bool:
    """İlk sözcük bir büyüklük simgesi mi ('τ seçimi', 'k katsayısı')?

    Simge cümle başında da büyütülmez: τ (zaman gecikmesi) 'Τ' yazılınca
    Latin T gibi okunuyordu. 'o' Türkçede sözcüktür."""
    ilk = metin.split(None, 1)[0] if metin.strip() else ''
    return bool(re.match('[α-ωϑϕ]', ilk)) or (len(ilk) == 1 and ilk != 'o')


def _harf_uydur(en_metin: str, karsilik: str) -> str:
    """Büyük/küçük harf duyarsız eşleşmede karşılığın harf biçimi
    İngilizce metne uydurulur (başlık 'Performance' → 'Performans', rozet
    'PERFORMANS' değil). Türkçe İ/ı kuralıyla."""
    if not karsilik:
        return karsilik
    if en_metin.isupper():
        return _tr_buyuk(karsilik)
    if en_metin == en_metin.lower() and re.search('[a-z]', en_metin):
        return _tr_kucuk(karsilik)          # 'burn time' → 'yanma süresi'
    if karsilik.isupper() and len(karsilik) > 1:
        kucuk = _tr_kucuk(karsilik)
        return (_tr_buyuk(kucuk[0]) + kucuk[1:]) if en_metin[0].isupper() \
            else kucuk
    if en_metin[0].isupper() and karsilik[0].islower() \
            and not _simge_ile_baslar(karsilik):
        return _tr_buyuk(karsilik[0]) + karsilik[1:]
    if en_metin[0].islower() and karsilik[0].isupper() \
            and not karsilik[:2].isupper():
        return _tr_kucuk(karsilik[0]) + karsilik[1:]
    return karsilik


@lru_cache(maxsize=None)
def ters_sozluk_kucuk(dil: str) -> Dict[str, str]:
    """Büyük/küçük harf duyarsız ters sözlük (birebir arama tutmazsa)."""
    sonuc: Dict[str, str] = {}
    for en_metin, karsilik in ters_sozluk(dil).items():
        sonuc.setdefault(en_metin.casefold(), karsilik)
    return sonuc


_BIRIM_SOZCUGU = re.compile(r'[A-Za-zµμΩ]+')
#: Etiket tarafının üst boyu (ekranın 'Etiket: değer' kuralı 60; rapor
#: etiketleri daha uzun olabiliyor).
_ETIKET_AZAMI = 90
_CUMLE_SINIRI = re.compile(r'(?<=[.;])\s+(?=[A-Z(\'"“])')


def _ara(metin: str, dil: str) -> Optional[str]:
    """Birebir, yoksa büyük/küçük harf duyarsız sözlük karşılığı."""
    hit = ters_sozluk(dil).get(metin)
    if hit is not None:
        # Ekran rozeti BÜYÜK harfle yazılmış olabilir ('not evaluated' →
        # 'DEĞERLENDİRİLMEDİ'); belge cümlesinde İngilizcenin harf biçimi
        # izlenir (dar tablo sütununda sözcük ortasından kırılma da önlenir).
        if hit.isupper() and len(hit) > 3 and not metin.isupper():
            return _harf_uydur(metin, hit)
        return hit
    hit = ters_sozluk_kucuk(dil).get(metin.casefold())
    return None if hit is None else _harf_uydur(metin, hit)


#: Makine adının (alan / sınıf / değer) okunur İngilizcesini taşıyan rapor
#: sözlüğü önekleri (sırayla).
OKUNUR_AD_ONEKLERI = ('report.value.', 'report.safety.value.',
                      'report.field.', 'report.safety.field.')


def okunur_ad(ad: str) -> Optional[str]:
    """Makine adının rapor sözlüğündeki okunur İngilizcesi; yoksa None."""
    en = sozluk('en')
    for onek in OKUNUR_AD_ONEKLERI:
        if onek + ad in en:
            return en[onek + ad]
    return None


def _nesir_mi(metin: str) -> bool:
    """Çevrilmemiş parça bir CÜMLE mi (en az üç sözcük)? Ad, sayı, künye
    ve kısa değerler çeviri kaydına girmez."""
    return len(re.findall(r'(?:^|\s)[A-Za-z][A-Za-z\'’-]+', metin or '')) >= 3


def _parantez_disi_bol(metin: str, ayrac: str):
    """``ayrac`` ile böler; parantez içindeki ayracı bölmez."""
    parcalar, derin, bas, i = [], 0, 0, 0
    while i < len(metin):
        ch = metin[i]
        if ch in '([':
            derin += 1
        elif ch in ')]':
            derin = max(0, derin - 1)
        elif derin == 0 and metin.startswith(ayrac, i):
            parcalar.append(metin[bas:i])
            i += len(ayrac)
            bas = i
            continue
        i += 1
    parcalar.append(metin[bas:])
    return parcalar


def _degersel(metin: str) -> bool:
    """Sayı/birim parçası mı? (rakam var, hiçbir harf dizisi 5'ten uzun değil)"""
    if not re.search(r'\d', metin):
        return False
    return all(len(s) <= 5 for s in _BIRIM_SOZCUGU.findall(metin))


def _sablon_cevir(metin: str, dil: str, derinlik: int,
                  kati: bool = False) -> Optional[str]:
    """``kati``: yakalanan parçalardan biri çevrilemeyen bir CÜMLEYSE şablon
    uygulanmaz (daha dar pencere aransın)."""
    hit = _sablon_cevir_tam(metin, dil, derinlik, kati)
    if hit is None and len(metin) > 1 and metin[-1] in ':.' \
            and not _CUMLE_SINIRI.search(metin):
        ic = _sablon_cevir_tam(metin[:-1].rstrip(), dil, derinlik, kati)
        if ic is not None:
            return ic + metin[-1]
    return hit


def _yakalanan(deger: str, dil: str, derinlik: int) -> Optional[str]:
    """Yakalanan parça; tırnak içindeki ad tırnağıyla birlikte çevrilir."""
    if len(deger) > 2 and deger[0] == deger[-1] and deger[0] in '\'"':
        ic = _cekirdek(deger[1:-1], dil, derinlik, kayit=False)
        return deger[0] + (deger[1:-1] if ic is None else ic) + deger[-1]
    return _cekirdek(deger, dil, derinlik, kayit=False)


def _sablon_cevir_tam(metin: str, dil: str, derinlik: int,
                      kati: bool = False) -> Optional[str]:
    for en_uzun, derli, adlar, karsilik in _sablonlar(dil):
        if en_uzun and en_uzun not in metin:
            continue
        m = derli.match(metin)
        if not m:
            continue
        degerler = {}
        icler = [_yakalanan(g.strip(), dil, derinlik + 1)
                 for g in m.groups()]
        if kati and any(ic is None and _nesir_mi(g)
                        for ic, g in zip(icler, m.groups())):
            continue
        for ad, deger, ic in zip(adlar, m.groups(), icler):
            if ic is None and _nesir_mi(deger):
                _kaydet(deger.strip())       # yakalanan çözücü cümlesi
            if ic is not None and deger.strip():
                # Yakalamanın çevresindeki boşluk korunur (' (4)' → ' (4)').
                ic = deger[:len(deger) - len(deger.lstrip())] + ic \
                    + deger[len(deger.rstrip()):]
            degerler.setdefault(ad, deger if ic is None else ic)
        return _YER.sub(lambda mm: degerler.get(mm.group(1), mm.group(0)),
                        karsilik)
    return None


def _ekran_deseni(metin: str, dil: str) -> Optional[str]:
    """Ekranın sunucu ve grafik desenleri; eşleşme yoksa None. Çok cümleli
    metinde desen metnin bütününü kapsamalıdır."""
    tam = bool(_CUMLE_SINIRI.search(metin))
    desen = ekran_desenleri()
    for tablo in ('MSG_PATTERNS', 'PATTERNS'):
        hit = _desen_uygula(metin, desen[tablo], dil, tam)
        if hit is not None and hit != metin:
            liste = _DESEN_KAYDI.get()
            if liste is not None:
                liste.append(hit)
            return hit
    return None


_ETIKETLI = re.compile(r'^([^:;]{1,60}): (?=\S)')


def _butun_cevir(metin: str, dil: str, derinlik: int) -> Optional[str]:
    """Metnin BÜTÜNÜNÜN sözlük, şablon ya da desen karşılığı; yoksa None.
    'Etiket: metin' biçiminde etiket ayrı çevrilir (Türkçe etiket aynen)."""
    ic = _ara(metin, dil) or _sablon_cevir(metin, dil, derinlik, kati=True) \
        or _ekran_deseni(metin, dil)
    if ic is not None:
        return ic
    m = _ETIKETLI.match(metin)
    if not m:
        return None
    etiket = m.group(1) if _TR_HARFI.search(m.group(1)) \
        else _ara(m.group(1), dil)
    if etiket is None:
        return None
    govde = metin[m.end():]
    ic = _ara(govde, dil) or _sablon_cevir(govde, dil, derinlik, kati=True) \
        or _ekran_deseni(govde, dil)
    return None if ic is None else etiket + ': ' + ic


def _pencere_ara(parcalar, i: int, dil: str, derinlik: int, ayrac: str = ' '):
    """``i``den başlayan ve birden çok parçayı kapsayan metin: ``(çeviri,
    bitiş)``; yoksa ``(None, i)``. Uzun pencere önce."""
    for j in range(len(parcalar), i + 1, -1):
        ic = _butun_cevir(ayrac.join(parcalar[i:j]), dil, derinlik)
        if ic is not None:
            return ic, j
    return None, i


@lru_cache(maxsize=None)
def _hedef_metinleri(dil: str) -> frozenset:
    """``dil`` sözlüğünün bütün karşılıkları (küçük harfle)."""
    return frozenset(normalize(v).casefold() for v in
                     list(sozluk(dil).values())
                     + list(sunucu_metinleri(dil).values()))


def _turkce_icerikli(metin: str, dil: str, derinlik: int,
                     kayit: bool) -> str:
    """Türkçe harf taşıyan metin: Türkçe parçalar aynen, İngilizce parçalar
    (etiket, '; ' listesi öğesi, cümle) çevrilir. Hiçbir zaman None
    dönmez (Türkçe metin 'çevrilemedi' sayılmaz)."""
    if derinlik > 8:
        return metin

    def _ic(parca):
        if not parca.strip():
            return parca
        c = _cekirdek(parca.strip(), dil, derinlik + 1, kayit)
        if c is None:
            # Türkçe harf taşımayan Türkçe karşılık ('motor toplam impulsu')
            # çevrilmemiş sayılmaz.
            if kayit and _nesir_mi(parca) and normalize(
                    parca).casefold() not in _hedef_metinleri(dil):
                _kaydet(parca.strip())
            return parca
        return parca[:len(parca) - len(parca.lstrip())] + c \
            + parca[len(parca.rstrip()):]

    hit = _sablon_cevir(metin, dil, derinlik)   # Türkçe yakalamalı şablon
    if hit is not None:
        return hit
    for ayrac in (': ', ' — '):
        if ayrac in metin:
            sol, sag = metin.split(ayrac, 1)
            if sol and len(sol) <= _ETIKET_AZAMI and not _TR_HARFI.search(sol) \
                    and '. ' not in sol:
                etiket = _ara(sol, dil)
                if etiket is not None:
                    return etiket + ayrac + _ic(sag)
    ogeler = _parantez_disi_bol(metin, '; ')
    if len(ogeler) > 1:
        cikti, i = [], 0
        while i < len(ogeler):
            ic, j = _pencere_ara(ogeler, i, dil, derinlik, '; ')
            cikti.append(_ic(ogeler[i]) if ic is None else ic)
            i = i + 1 if ic is None else j
        return '; '.join(cikti)
    cumleler = _CUMLE_SINIRI.split(metin)
    if len(cumleler) > 1:
        cikti, i = [], 0
        while i < len(cumleler):
            ic, j = _pencere_ara(cumleler, i, dil, derinlik)
            cikti.append(_ic(cumleler[i]) if ic is None else ic)
            i = i + 1 if ic is None else j
        return ' '.join(cikti)
    # Türkçe etiket + İngilizce değer: değer çevrilir, çevrilemezse KAYDA
    # girer (Türkçe etiketin arkasındaki İngilizce cümle sessiz kalmasın).
    m = _ETIKETLI.match(metin)
    if m and m.end() < len(metin):
        return metin[:m.end()] + _ic(metin[m.end():])
    return metin


def _cekirdek(metin: str, dil: str, derinlik: int = 0,
              kayit: bool = True) -> Optional[str]:
    """Normalize metnin karşılığı; çevrilemezse None."""
    if not metin:
        return metin
    if not _HARF.search(metin):
        return olcu_metni(metin, dil)
    if _TR_HARFI.search(metin):
        # Türkçe parça içeren metin (kurulurken çevrilmiş uyarı cümlesi gibi):
        # Türkçe kısım AYNEN kalır, yanındaki İngilizce parçalar yapı
        # kurallarıyla çevrilir.
        return _turkce_icerikli(metin, dil, derinlik, kayit)
    ters = ters_sozluk(dil)
    hit = _ara(metin, dil)
    if hit is not None:
        return hit
    if _birim_mi(metin):
        return metin                         # birim simgesi (iki dilde aynı)
    # Makine değeri: BÜYÜK_HARF hüküm sabiti ('NOT_EVALUATED') ve küçük harf
    # sınıf/alan adı ('unlike_impinging') — sözlüğün okunur adıyla.
    if re.fullmatch(r'[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+', metin):
        return _ara(metin.replace('_', ' '), dil)
    if re.fullmatch(r'[a-z][a-z0-9]*(?:_[a-z0-9]+)+', metin):
        okunur = okunur_ad(metin)
        return _ara(okunur, dil) if okunur else None
    if re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+', metin):
        return metin                         # yanıt yolu künyesi (makine adı)
    # Baştaki noktalama / madde imi ayrılıp çekirdek yeniden çevrilir
    # (ör. '</b> — açıklama.' parçası).
    bas = _BAS_NOKTALAMA.match(metin)
    if bas and bas.end() < len(metin):
        ic = _cekirdek(metin[bas.end():], dil, derinlik, kayit)
        return None if ic is None else metin[:bas.end()] + ic
    # Sondaki noktalama: önce birebir ('Etiket:' hücresi).
    if metin[-1] in ':.;,' and len(metin) > 1:
        ic = _ara(metin[:-1].rstrip(), dil)
        if ic is not None:
            return ic + metin[-1]
    if derinlik > 8:
        return None
    hit = _sablon_cevir(metin, dil, derinlik)
    if hit is not None:
        return hit
    desen = ekran_desenleri()
    hit = _ekran_deseni(metin, dil)
    if hit is not None:
        return hit
    onek = re.match(r'^\[([^\]]+)\]\s+(.+)$', metin, re.S)
    if onek and onek.group(1) in desen['HAT_ONEKLERI']:
        ic = _cekirdek(onek.group(2), dil, derinlik + 1, kayit)
        if ic is not None:
            return '[%s] %s' % (desen['HAT_ONEKLERI'][onek.group(1)], ic)
    govde, kuyruk = _kuyruga_ayir(metin, dil)
    if kuyruk:
        ic = _cekirdek(govde.strip(), dil, derinlik + 1, kayit=False)
        if ic is not None:
            return ic + kuyruk
    # "Etiket: değer" / "Etiket — değer"
    for ayrac in (': ', ' — ', ' - '):
        if ayrac not in metin:
            continue
        sol, sag = metin.split(ayrac, 1)
        if not sol or len(sol) > _ETIKET_AZAMI or '. ' in sol:
            continue
        etiket = _ara(sol, dil) or _sablon_cevir(sol, dil, derinlik)
        if etiket is None:
            continue
        deger = _cekirdek(sag.strip(), dil, derinlik + 1, kayit)
        if deger is None and kayit and _nesir_mi(sag):
            _kaydet(sag.strip())
        return etiket + ayrac + (sag if deger is None else deger)
    # Satır içi madde imleri ('... include: • A: x • B: y'): her madde ayrı.
    if ' • ' in metin:
        parcalar = metin.split(' • ')
        cikti, kalan = [], []
        for n, p in enumerate(parcalar):
            ic = _cekirdek(p.strip(), dil, derinlik + 1, kayit=False)
            if ic is None:
                kalan.append(p)
            cikti.append(p if ic is None else ic)
        if len(kalan) < len(parcalar):
            if kayit:
                for p in kalan:
                    _kaydet(p)
            return ' • '.join(cikti)
    # Etiket zinciri ('Emergency response › Explosion response › …').
    if ' › ' in metin:
        halkalar = [_ara(h.strip(), dil) for h in metin.split(' › ')]
        if all(h is not None for h in halkalar):
            return ' › '.join(halkalar)
    # 'A and B' / 'A, B and C': bütün öğeler çevrilirse ', ' ve ' ve '.
    if ' and ' in metin and '. ' not in metin:
        bas_kisim, son_oge = metin.rsplit(' and ', 1)
        ogeler = _parantez_disi_bol(bas_kisim, ', ') + [son_oge]
        if len(ogeler) <= 6:
            cevrilen = [_ara(o.strip(), dil) for o in ogeler]
            if all(c is not None for c in cevrilen):
                return ', '.join(cevrilen[:-1]) + ' ve ' + cevrilen[-1]
    # Liste ('burn time, chamber diameter, ...' ya da '; ' ile): öğeler
    # bağımsız çevrilir; en az yarısı çevrilirse birleştirilir.
    for ayrac in ('; ', ', '):
        if ayrac not in metin or (ayrac == ', ' and '. ' in metin):
            continue
        ogeler = _parantez_disi_bol(metin, ayrac)
        if ayrac == '; ' and len(ogeler) > 2:
            # Kendi içinde ';' taşıyan bilinen cümle tek öğe sayılır.
            birlesik, i = [], 0
            while i < len(ogeler):
                ic, j = _pencere_ara(ogeler, i, dil, derinlik, '; ')
                birlesik.append(ogeler[i] if ic is None else ic)
                i = i + 1 if ic is None else j
            if len(birlesik) < len(ogeler):
                return _turkce_icerikli('; '.join(birlesik), dil, derinlik,
                                        kayit)
        if len(ogeler) > 1 and all(0 < len(o) <= 160 for o in ogeler):
            cikti, kalan = [], []
            for o in ogeler:
                ic = _cekirdek(o.strip(), dil, derinlik + 1, kayit=False)
                if ic is None:
                    kalan.append(o)
                cikti.append(o if ic is None else ic)
            if (not kalan) if ayrac == ', ' else (2 * len(kalan) <= len(ogeler)):
                if kayit:
                    for o in kalan:
                        _kaydet(o)
                return ayrac.join(cikti)
    # "Taban (ek)"
    par = re.match(r'^(.+?)\s*\(([^()]*)\)$', metin)
    if par:
        taban = _ara(par.group(1), dil)
        if taban is not None:
            ek = _cekirdek(par.group(2), dil, derinlik + 1, kayit)
            if ek is None and kayit and _nesir_mi(par.group(2)):
                _kaydet(par.group(2))
            return '%s (%s)' % (taban, par.group(2) if ek is None else ek)
    # "Taban 12" (sondaki sayı korunur).
    sayili = re.match(r'^(.+?)\s+([-+]?\d[\d.,]*\s*\S{0,6})$', metin)
    if sayili:
        bas_ad = _ara(sayili.group(1), dil)
        if bas_ad is not None:
            return bas_ad + ' ' + olcu_metni(sayili.group(2), dil)
    if _degersel(metin):
        return olcu_metni(metin, dil)
    # Sondaki noktalama ayrılmış hâliyle tam merdiven (tek cümlelik metin).
    if metin[-1] in ':.;,' and len(metin) > 1 and derinlik <= 8 \
            and not _CUMLE_SINIRI.search(metin):
        ic = _cekirdek(metin[:-1].rstrip(), dil, derinlik + 1, kayit=False)
        if ic is not None:
            return ic + metin[-1]
    # Cümle cümle (en az biri çevrilirse birleştirilir; çevrilemeyen cümle
    # AYNEN kalır ve kendi adıyla kayda girer).
    cumleler = _CUMLE_SINIRI.split(metin)
    if len(cumleler) > 1:
        cikti, kalan = [], []
        i = 0
        while i < len(cumleler):
            # Önce birden çok cümleyi kapsayan sözlük metni/şablonu aranır
            # (şablonun kendi içinde cümle sınırı olabilir).
            ic, j = _pencere_ara(cumleler, i, dil, derinlik)
            if ic is not None:
                cikti.append(ic)
                i = j
                continue
            c = cumleler[i]
            ic = _cekirdek(c, dil, derinlik + 1, kayit=False)
            if ic is None:
                kalan.append(c)
                cikti.append(c)
            else:
                cikti.append(ic)
            i += 1
        if len(kalan) < len(cumleler):
            if kayit:
                for c in kalan:
                    _kaydet(c)
            return ' '.join(cikti)
    return None


#: Motor ve dosya adı ('HRMA_LIQUID', 'HRMA-SOLID'): çevrilecek metin değil.
_KIMLIK_ADI = re.compile(r'^[A-Z][A-Za-z0-9]*(?:[_-][A-Za-z0-9]+)+$')


#: Türkçe cümlede kalan istek alanı adı → formdaki adı.
_ALAN_ADLARI_TR = (('propellant_type', 'itici türü'),
                   ('motor_type', 'motor tipi'))


def cevir(metin: Any, dil: Optional[str] = None) -> Any:
    """Bir DÜZ metin parçasını etkin dile çevirir (biçim işareti yok).

    Dil 'en' ise ya da metin dize değilse AYNEN döner. Çevrilemeyen parça
    AYNEN döner ve :func:`cevrilmeyen_kaydi` listesine girer.
    """
    dil = dil or etkin_dil()
    if dil == 'en' or not isinstance(metin, str) or not metin.strip():
        return metin
    bas = metin[:len(metin) - len(metin.lstrip())]
    son = metin[len(metin.rstrip()):]
    norm = normalize(metin)
    sonuc = _cekirdek(norm, dil)
    if sonuc is None:
        if not _KIMLIK_ADI.match(norm):
            _kaydet(norm)
        return metin
    if dil == 'tr' and _TR_HARFI.search(sonuc):
        for ad, okunur in _ALAN_ADLARI_TR:
            sonuc = re.sub(r'(?<![\w.])%s(?![\w.]*[(=])' % ad, okunur, sonuc)
    return bas + sonuc + son


_ISARET = re.compile(r'(<[^<>]*>)')


def cevir_isaretli(metin: Any, dil: Optional[str] = None) -> Any:
    """ReportLab paragraf işaretli metni: etiketler KORUNUR, aradaki her
    metin parçası :func:`cevir` ile çevrilir (varlıklar çözülüp yeniden
    kaçırılır; değişmeyen parça bayt bayt aynen kalır)."""
    dil = dil or etkin_dil()
    if dil == 'en' or not isinstance(metin, str):
        return metin
    cikti = []
    for parca in _ISARET.split(metin):
        if not parca or (parca.startswith('<') and parca.endswith('>')) \
                or not parca.strip():
            cikti.append(parca)
            continue
        duz = _html.unescape(parca)
        cev = cevir(duz, dil)
        cikti.append(parca if cev == duz else _xml_kacis(cev))
    return ''.join(cikti)


def parca(anahtar: str, **params) -> str:
    """Birleştirilen cümlenin anahtarlı PARÇASI, etkin dilde doldurulmuş.

    Anahtar sözlükte yoksa ``KeyError`` (parça metni uydurulmaz; bekçi
    bütün ``report.part.*`` anahtarlarının iki dilde olduğunu denetler).
    """
    sonuc = metin(anahtar, etkin_dil(), params)
    if sonuc is None:
        raise KeyError(anahtar)
    return sonuc

