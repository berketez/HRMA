"""Merkezî uç-yükü kataloğu — her POST ucu için ÖLÇÜLMÜŞ taban yük.

Neden bu dosya var
------------------
``tools/wiring_map`` ve ``tests/support/shake`` bu kod tabanının en güçlü
ölçüm altyapısı: bir ucu taban yüküyle çağırır, her girdiyi tek tek sarsar ve
"hangi girdi hangi çıktıyı oynatıyor" matrisini çıkarır. Matristen iki hata
sınıfı doğrudan okunur: **ölü girdi** (satır hiç değişmiyor) ve **uydurma
sabit** (sütun hiçbir girdiyle değişmiyor).

Bu altyapı v2.6.27'ye kadar ürünün **3 ucunda** koştu (``/calculate``,
``/calculate_solid``, ``/calculate_liquid``); üründe **80 POST ucu** var.
Kalan 77 ucun ölü-girdi / uydurma-sabit bekçisi YOKTU (kampanya kalemi
P10B4-16). Engelin kökü tek bir eksiklikti ve dört dalga boyunca aynı cümleyle
yazıldı: **ölçüm gövdesi her uç için GEÇERLİ bir taban yük ister ve ağaçta
merkezî bir uç-yükü kataloğu yoktu** — yükler 450 test dosyasına dağılmıştı,
çoğu bilerek GEÇERSİZ (fail-closed sınayan 400/422 yükleri).

Bu dosya o kataloğu tek yere toplar.

Yükler nereden geliyor
----------------------
Elle uydurulmadı, ÖLÇÜLDÜ. İki kaynaktan hasat edildi ve her biri canlı
``test_client`` ile **HTTP 200 verdiği doğrulanarak** kataloğa girdi:

1. ``tests/**`` içindeki ``client.post(yol, json={...})`` çağrılarının AST
   hasadı (literal yükler),
2. hedefli bir pytest koşumunda ``FlaskClient.post`` kaydı (fikstürlerden
   üretilen, literal olmayan yükler).

Kanıt: ``docs/scofield/raw/OH/D23/altyapi/a1/`` (once/sonra JSON + rapor).

Fail-closed sözleşme
--------------------
Katalog ürünün POST uçlarının **tamamını** taşımak zorundadır. Ölçülemeyen uç
sessizce atlanmaz; ADIYLA ve GEREKÇESİYLE bir sınıfa yazılır:

``olculebilir``      taban yükü var, sarsım matrisi koşabilir
``yan_etkili``       çağırmak makinede kalıcı iş yapar (indirme, kurulum,
                     dosya silme/yazma, tarayıcı açma) — ölçüm için çağrılmaz
``dosya_yuklemeli``  gövde multipart dosyadır, JSON sarsımı konusu değil
``govdesiz``         JSON gövdesi yok (sorgu dizgesi/boş gövde) — sarsılacak
                     alan yok
``kataloglanmadi``   HENÜZ geçerli taban yük ölçülemedi (gerekçe ZORUNLU)

``kapsam_raporu()`` katalog ile ``app.url_map`` arasındaki farkı verir;
``tests/test_d23_altyapi_a1.py`` bu farkın BOŞ olmasını kilitler. Yeni bir POST
ucu eklendiğinde bekçi kırmızıya döner ve ucu kataloglamaya zorlar — kapsamın
sessizce çürümesi bu şekilde imkânsızlaşır.
"""

from __future__ import annotations

import copy
import json
import pathlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

ROOT = pathlib.Path(__file__).resolve().parents[2]

#: Geçerli sınıf adları. ``olculebilir`` dışındaki her sınıf GEREKÇE ister.
SINIFLAR: Tuple[str, ...] = (
    'olculebilir', 'yan_etkili', 'dosya_yuklemeli', 'govdesiz',
    'kataloglanmadi',
)

#: Bir ucun 200 verebilmesi için kurulu olması gereken İSTEĞE BAĞLI paketler.
#: Paket yokken uç kendi aile ret kodunu döner (ör. export-step 501
#: ``step_backend_unavailable``); bu ürün davranışıdır, katalog bayatlığı
#: değildir. Ana CI işinde build123d BİLEREK kurulmaz (tests.yml), bu yüzden
#: o uçların canlı taban-yük düğümü ``step-export`` işinde koşar.
ARKA_UCLAR: Tuple[str, ...] = ('build123d',)

#: Sarsım matrisi koşulurken gönderilen başlık (shake.HEADERS ile aynı olmalı;
#: tek kaynak orasıdır, burada yalnız içe aktarılır).
def headers() -> Dict[str, str]:
    from tests.support import shake
    return dict(shake.HEADERS)


@dataclass(frozen=True)
class UcKaydi:
    """Bir POST ucunun katalog kaydı.

    ``yol``        Flask kuralı (``app.url_map`` ile birebir eşleşir).
    ``istek_yolu`` Gerçekte çağrılan yol; değişkenli kurallarda somut örnek
                   (``/api/detailed-cad/<motor_type>`` -> ``.../solid``).
    ``sinif``      ``SINIFLAR`` içinden biri.
    ``gerekce``    ``olculebilir`` değilse ZORUNLU: neden ölçülmüyor.
    ``kaynak``     Yükün nereden ölçüldüğü (dosya:satır ya da üretici adı).
    ``yuk``        Ölçülmüş taban yük (200 döndüğü doğrulanmış).
    ``uretici``    Yük dinamik üretiliyorsa üretici anahtarı; ``yuk`` ile
                   birlikte kullanılmaz (tek kaynak).
    ``arka_uc``    200 için gereken isteğe bağlı paket (``ARKA_UCLAR``);
                   ``None`` = her ortamda 200. İstisna ``/api/export-stl``:
                   build123d yokken adlı 422 (beklenti ``test_d23_altyapi_a1.py``
                   ``CEKIRDEKSIZ_RET``; düğüm atlanmaz, iddia eder).
    """
    yol: str
    sinif: str
    gerekce: str = ''
    kaynak: str = ''
    yuk: Optional[Dict[str, Any]] = None
    uretici: Optional[str] = None
    istek_yolu: Optional[str] = None
    #: Sarsımda atlanacak anahtarlar (ör. dosya adı, proje adı gibi kimlikler).
    sarsilmaz: Tuple[str, ...] = ()
    arka_uc: Optional[str] = None

    def __post_init__(self):
        if self.sinif not in SINIFLAR:
            raise ValueError(f'{self.yol}: bilinmeyen sinif {self.sinif!r}')
        if self.arka_uc is not None and self.arka_uc not in ARKA_UCLAR:
            raise ValueError(f'{self.yol}: bilinmeyen arka uc {self.arka_uc!r}')
        if self.sinif == 'olculebilir':
            if self.yuk is None and self.uretici is None:
                raise ValueError(f'{self.yol}: olculebilir kayit yuksuz olamaz')
            if self.yuk is not None and self.uretici is not None:
                raise ValueError(f'{self.yol}: yuk ve uretici birlikte olmaz')
        else:
            if not self.gerekce:
                raise ValueError(f'{self.yol}: {self.sinif} kaydi gerekcesiz '
                                 'olamaz (fail-closed)')

    @property
    def cagri_yolu(self) -> str:
        return self.istek_yolu or self.yol


# ---------------------------------------------------------------------------
# Dinamik yük üreticileri — TEK KAYNAK.
#
# Üç motor sayfasının taban yükü ağaçta ZATEN var; kataloğa kopyalanmaz,
# oradan okunur. Kopyalasaydık iki gerçek olurdu ve biri bayatlardı.
# ---------------------------------------------------------------------------

#: ``/calculate_solid`` ve ``/calculate_liquid`` taban yükünün geldiği örnek
#: projeler (``tools/wiring_map.EXAMPLE_FOR`` ile aynı dosyalar).
ORNEK_PROJE = {
    '/calculate_solid': 'Example Solid KNDX BATES 75mm.hrma',
    '/calculate_liquid': 'Example Liquid LOX-RP1 25kN.hrma',
}


def _ornek_projeden(yol: str) -> Dict[str, Any]:
    ornek = ROOT / 'examples' / ORNEK_PROJE[yol]
    if not ornek.is_file():
        raise FileNotFoundError(f'ornek proje yok: {ornek}')
    with ornek.open(encoding='utf-8') as fh:
        proje = json.load(fh)
    alanlar = dict((proje.get('inputs') or {}).get('fields') or {})
    if not alanlar:
        raise ValueError(f'{ornek} icinde inputs.fields yok')
    return alanlar


def _hibrit_taban() -> Dict[str, Any]:
    # Katman B bekçisinin taban yükü; harita da onu ödünç alıyor.
    import importlib
    mod = importlib.import_module('tests.test_field_wiring_layer_b')
    return dict(mod.HYBRID_BASE)


def _kati_plan() -> Dict[str, Any]:
    """Çizim uçlarının gövdesi: örnek katı motorun canlı yanıtı."""
    from hrma.app import app
    yanit = app.test_client().post(
        '/calculate_solid', json=_ornek_projeden('/calculate_solid'))
    if yanit.status_code != 200:
        raise ValueError(f'örnek katı motor çözülemedi: {yanit.status_code}')
    return {'motor_type': 'solid', 'results': yanit.get_json()}


def _sivi_yanit() -> Dict[str, Any]:
    """Turbopompa ucunun gövdesi: örnek sıvı motorun canlı yanıtı."""
    from hrma.app import app
    yanit = app.test_client().post(
        '/calculate_liquid', json=_ornek_projeden('/calculate_liquid'))
    if yanit.status_code != 200:
        raise ValueError(f'örnek sıvı motor çözülemedi: {yanit.status_code}')
    return {'motor_type': 'liquid', 'motor_data': yanit.get_json()}


URETICILER = {
    'hibrit': _hibrit_taban,
    'sivi_yanit': _sivi_yanit,
    'kati_plan': _kati_plan,
    'kati': lambda: _ornek_projeden('/calculate_solid'),
    'sivi': lambda: _ornek_projeden('/calculate_liquid'),
}


# ---------------------------------------------------------------------------
# Katalog API'si
# ---------------------------------------------------------------------------

def kayitlar() -> Dict[str, UcKaydi]:
    """Yol -> kayıt eşlemesi (kopya değil, kayıtlar dondurulmuş)."""
    return dict(KAYITLAR)


def kayit(yol: str) -> UcKaydi:
    try:
        return KAYITLAR[yol]
    except KeyError:
        raise KeyError(f'{yol} katalogda yok — yeni uc kataloglanmali '
                       '(fail-closed: sessiz atlama yok)') from None


def olculebilir_uclar() -> List[str]:
    """Sarsım matrisi koşulabilen uçların yolları (sıralı)."""
    return sorted(y for y, k in KAYITLAR.items() if k.sinif == 'olculebilir')


def sinif_dagilimi() -> Dict[str, int]:
    d: Dict[str, int] = {}
    for k in KAYITLAR.values():
        d[k.sinif] = d.get(k.sinif, 0) + 1
    return dict(sorted(d.items()))


def taban_yuk(yol: str) -> Dict[str, Any]:
    """Ucun ölçülmüş taban yükünün DERİN kopyası.

    Fail-closed: ölçülemeyen sınıflar için sessiz boş sözlük DÖNMEZ, gerekçeli
    hata yükseltir. "Yükü yoksa boş gönder" davranışı ucu yalancı-ölü
    gösterirdi (taban 400 dönerse sarsım da 400 döner ve her alan
    'ölçülemedi' olurdu) — tam olarak bu kalemin kovaladığı sınıf.
    """
    k = kayit(yol)
    if k.sinif != 'olculebilir':
        raise ValueError(f'{yol}: sinif={k.sinif}, taban yuk yok — {k.gerekce}')
    if k.uretici:
        return dict(URETICILER[k.uretici]())
    return copy.deepcopy(k.yuk or {})


def post_uclari(app) -> List[str]:
    """Uygulamanın POST kabul eden uçları (static hariç, sıralı)."""
    uclar = []
    for r in app.url_map.iter_rules():
        if r.endpoint == 'static':
            continue
        if 'POST' in (r.methods or set()):
            uclar.append(str(r.rule))
    return sorted(uclar)


def kapsam_raporu(app) -> Dict[str, Any]:
    """Katalog ile uygulamanın POST uçları arasındaki fark.

    ``eksik``  üründe var, katalogda yok  -> yeni uç kataloglanmalı
    ``fazla``  katalogda var, üründe yok  -> uç kaldırılmış, katalog bayat
    """
    urun = set(post_uclari(app))
    katalog = set(KAYITLAR)
    return {
        'urun_post_sayisi': len(urun),
        'katalog_kayit_sayisi': len(katalog),
        'eksik': sorted(urun - katalog),
        'fazla': sorted(katalog - urun),
        'sinif_dagilimi': sinif_dagilimi(),
        'olculebilir_sayisi': len(olculebilir_uclar()),
    }


def alan_speclari(yol: str):
    """Taban yükten sarsım şartnamelerini (``shake.FieldSpec``) türetir.

    Şablonu olan üç motor sayfasının aksine API uçlarının HTML formu yoktur;
    alan tipi ve bandı taban yükün KENDİ değerinden okunur:

    * ``bool``   -> ikili alan (çevrilir),
    * sayı       -> ``number`` (shake ×1,5 / ×0,5 dener),
    * metin      -> seçenek listesi bilinmediği için sarsılamaz; shake bunu
      ``unmeasurable`` olarak ADIYLA bildirir (sessiz atlama yok),
    * ``dict``/``list`` -> iç anahtarlar bu katmanda sarsılmaz; sayıları
      ``ic_anahtarlar()`` ile BEYAN edilir.
    """
    from tests.support import shake
    yuk = taban_yuk(yol)
    atla = set(kayit(yol).sarsilmaz)
    specs = []
    for ad in sorted(yuk):
        if ad in atla:
            continue
        deger = yuk[ad]
        if isinstance(deger, bool):
            specs.append(shake.FieldSpec(name=ad, kind='bool'))
        elif isinstance(deger, (int, float)):
            specs.append(shake.FieldSpec(name=ad, kind='number'))
        elif isinstance(deger, str):
            specs.append(shake.FieldSpec(name=ad, kind='choice', options=()))
    return specs


def ic_anahtarlar(yol: str) -> Dict[str, int]:
    """Bu katmanda SARSILMAYAN iç (sözlük/dizi) anahtarların sayımı.

    Kapsam beyanı: harita bunu yayımlar ki "ölçüldü" hükmü ölçüm gücünü
    saklamasın. Sıfır değilse o uçta iç anahtarların ölü/uydurma taraması
    henüz YAPILMAMIŞTIR (yapıldı gibi gösterilmez).
    """
    yuk = taban_yuk(yol)
    return {ad: (len(deger) if hasattr(deger, '__len__') else 1)
            for ad, deger in sorted(yuk.items())
            if isinstance(deger, (dict, list))}


# ---------------------------------------------------------------------------
# ÖLÇÜLMÜŞ TABAN YÜKLER
#
# Yüklerin kendisi ``uc_yukleri.json`` içindedir (ölçüm verisi; elle
# yazılmaz, hasat edilir ve 200 verdiği doğrulanır). Sınıflandırma ve
# GEREKÇELER burada, kodda durur — inceleme konusu onlardır.
# ---------------------------------------------------------------------------

YUK_DOSYASI = pathlib.Path(__file__).with_name('uc_yukleri.json')


def _yukleri_oku() -> Dict[str, Dict[str, Any]]:
    with YUK_DOSYASI.open(encoding='utf-8') as fh:
        return json.load(fh)


_YUKLER = _yukleri_oku()


#: Ürünün BÜTÜN POST uçları. Eksiği bekçi kırmızıya döndürür.
KAYITLAR: Dict[str, UcKaydi] = {
    '/analyze_safety': UcKaydi(
        yol='/analyze_safety',
        sinif='olculebilir',
        kaynak='tests/test_wave3_contract.py (canli kayit)',
        yuk=_YUKLER['/analyze_safety'],
    ),
    '/analyze_structural_safety': UcKaydi(
        yol='/analyze_structural_safety',
        sinif='olculebilir',
        kaynak='tests/test_d21_yapisal_sistem_a1.py:391 (AST hasadi)',
        yuk=_YUKLER['/analyze_structural_safety'],
    ),
    '/analyze_thermal_safety': UcKaydi(
        yol='/analyze_thermal_safety',
        sinif='olculebilir',
        kaynak='tests/test_wave3_contract.py (canli kayit)',
        yuk=_YUKLER['/analyze_thermal_safety'],
    ),
    '/api/advanced-analysis': UcKaydi(
        yol='/api/advanced-analysis',
        sinif='olculebilir',
        kaynak='tests/test_d15_fea_viz_a2.py:219 (AST hasadi)',
        yuk=_YUKLER['/api/advanced-analysis'],
    ),
    '/api/advanced-performance-analysis': UcKaydi(
        yol='/api/advanced-performance-analysis',
        sinif='olculebilir',
        kaynak='tests/test_d15_fea_viz_a2.py:586 (AST hasadi)',
        yuk=_YUKLER['/api/advanced-performance-analysis'],
    ),
    '/api/altitude-to-pressure': UcKaydi(
        yol='/api/altitude-to-pressure',
        sinif='olculebilir',
        kaynak='tests/test_export_injection_guard.py:185 (AST hasadi)',
        yuk=_YUKLER['/api/altitude-to-pressure'],
    ),
    '/api/analysis/combustion-stability': UcKaydi(
        yol='/api/analysis/combustion-stability',
        sinif='olculebilir',
        kaynak='tests/test_wave4a_contract.py (canli kayit)',
        yuk=_YUKLER['/api/analysis/combustion-stability'],
    ),
    # OH D30 / app-api-uc a1 · OH-D29-13 (+ P7B1-22): '/api/analysis/
    # thermal-protection' takma yolu SILINDI (urun tarafinda 0 esleme,
    # yanit kardes yolla bit-ayniydi). Kardes yol '/api/thermal-protection'
    # asagida durur ve envanteri o tasir.
    '/api/analysis/wall-profile': UcKaydi(
        yol='/api/analysis/wall-profile',
        sinif='olculebilir',
        kaynak='tests/test_wave4b_contract.py (canli kayit)',
        yuk=_YUKLER['/api/analysis/wall-profile'],
    ),
    '/api/bolted-joint': UcKaydi(
        yol='/api/bolted-joint',
        sinif='olculebilir',
        kaynak='tests/test_wave3_contract.py (canli kayit)',
        yuk=_YUKLER['/api/bolted-joint'],
    ),
    '/api/burn-rate/resolve': UcKaydi(
        yol='/api/burn-rate/resolve',
        sinif='olculebilir',
        kaynak='tests/test_burn_rate_resolve.py:63 (AST hasadi)',
        yuk=_YUKLER['/api/burn-rate/resolve'],
    ),
    '/api/cfd-analysis': UcKaydi(
        yol='/api/cfd-analysis',
        sinif='kataloglanmadi',
        gerekce='uc 501 Not Implemented donduruyor (halef /api/cfd/nozzle); 200 veren taban yuk YOK',
    ),
    '/api/cfd/nozzle': UcKaydi(
        yol='/api/cfd/nozzle',
        sinif='olculebilir',
        kaynak='tests/test_d16_fea_cfd_a1.py (canli kayit)',
        yuk=_YUKLER['/api/cfd/nozzle'],
    ),
    '/api/chemical-species': UcKaydi(
        yol='/api/chemical-species',
        sinif='olculebilir',
        kaynak='tests/test_d21_app_api_a1.py:370 (AST hasadi)',
        yuk=_YUKLER['/api/chemical-species'],
    ),
    '/api/combustion-stability': UcKaydi(
        yol='/api/combustion-stability',
        sinif='olculebilir',
        kaynak='kardes /api/analysis/combustion-stability yuku (200 dogrulandi)',
        yuk=_YUKLER['/api/combustion-stability'],
    ),
    '/api/comparative-analysis': UcKaydi(
        yol='/api/comparative-analysis',
        sinif='olculebilir',
        kaynak='tests/test_wave4a_contract.py (canli kayit)',
        yuk=_YUKLER['/api/comparative-analysis'],
    ),
    '/api/correlation-report': UcKaydi(
        yol='/api/correlation-report',
        sinif='olculebilir',
        kaynak='tests/test_correlation_endpoint.py:48 (AST hasadi)',
        yuk=_YUKLER['/api/correlation-report'],
    ),
    '/api/export-cad': UcKaydi(
        yol='/api/export-cad',
        sinif='olculebilir',
        kaynak='tests/test_z5s_govde_kapisi.py:242 (AST hasadi)',
        yuk=_YUKLER['/api/export-cad'],
    ),
    '/api/export-chart-pdf': UcKaydi(
        yol='/api/export-chart-pdf',
        sinif='olculebilir',
        kaynak='D23 a1 olcumu (Plotly JSON, 200 dogrulandi)',
        yuk=_YUKLER['/api/export-chart-pdf'],
    ),
    '/api/export-complete-zip': UcKaydi(
        yol='/api/export-complete-zip',
        sinif='olculebilir',
        kaynak='tests/test_d16_ihracat_a1.py (canli kayit)',
        yuk=_YUKLER['/api/export-complete-zip'],
    ),
    '/api/export-drawings-pdf': UcKaydi(
        yol='/api/export-drawings-pdf',
        sinif='olculebilir',
        kaynak='tests/test_faz5_app_export.py:486 (AST hasadi)',
        yuk=_YUKLER['/api/export-drawings-pdf'],
    ),
    '/api/export-dxf': UcKaydi(
        yol='/api/export-dxf',
        sinif='olculebilir',
        kaynak='tests/test_faz5_app_export.py:463 (AST hasadi)',
        yuk=_YUKLER['/api/export-dxf'],
    ),
    '/api/export-eng': UcKaydi(
        yol='/api/export-eng',
        sinif='olculebilir',
        kaynak='tests/test_d16_ihracat_a1.py (canli kayit)',
        yuk=_YUKLER['/api/export-eng'],
    ),
    '/api/export-openrocket': UcKaydi(
        yol='/api/export-openrocket',
        sinif='olculebilir',
        kaynak='tests/test_z5s_ihracat_kapisi.py (canli kayit)',
        yuk=_YUKLER['/api/export-openrocket'],
    ),
    '/api/export-pdf/<report_type>': UcKaydi(
        yol='/api/export-pdf/<report_type>',
        sinif='olculebilir',
        kaynak='tests/test_pdf_analysis.py:216 (AST hasadi)',
        istek_yolu='/api/export-pdf/complete',
        yuk=_YUKLER['/api/export-pdf/<report_type>'],
    ),
    '/api/export-simulation': UcKaydi(
        yol='/api/export-simulation',
        sinif='olculebilir',
        kaynak='tests/test_z5s_ihracat_kapisi.py (canli kayit)',
        yuk=_YUKLER['/api/export-simulation'],
    ),
    '/api/export-step': UcKaydi(
        yol='/api/export-step',
        sinif='olculebilir',
        kaynak='tests/test_faz4_app_export.py (canli kayit)',
        yuk=_YUKLER['/api/export-step'],
        arka_uc='build123d',
    ),
    '/api/export-stl': UcKaydi(
        yol='/api/export-stl',
        sinif='olculebilir',
        kaynak='tests/test_d16_ihracat_a1.py (canli kayit)',
        yuk=_YUKLER['/api/export-stl'],
    ),
    '/api/export-stl-zip': UcKaydi(
        yol='/api/export-stl-zip',
        sinif='olculebilir',
        kaynak='tests/test_faz4_app_export.py (canli kayit)',
        yuk=_YUKLER['/api/export-stl-zip'],
    ),
    '/api/export-xlsx': UcKaydi(
        yol='/api/export-xlsx',
        sinif='olculebilir',
        kaynak='tests/test_export_injection_guard.py:122 (AST hasadi)',
        yuk=_YUKLER['/api/export-xlsx'],
    ),
    '/api/fea/planar-grain': UcKaydi(
        yol='/api/fea/planar-grain',
        sinif='olculebilir',
        kaynak='tests/test_d18_arayuz_a1.py (canli kayit)',
        yuk=_YUKLER['/api/fea/planar-grain'],
    ),
    '/api/fea/structural': UcKaydi(
        yol='/api/fea/structural',
        sinif='olculebilir',
        kaynak='tests/test_d18_arayuz_a1.py (canli kayit, motor_results skalarlara budandi: 274 KB -> 5,3 KB, 200 dogrulandi)',
        yuk=_YUKLER['/api/fea/structural'],
    ),
    '/api/fea/thermal': UcKaydi(
        yol='/api/fea/thermal',
        sinif='kataloglanmadi',
        gerekce='olculdu: kardes /api/fea/structural yuku 422 not_modelled veriyor — uc TERMAL MODELLENMIS bir motor sonucu ister; boyle bir taban yuk bu turda olculemedi',
    ),
    '/api/find-optimum-of': UcKaydi(
        yol='/api/find-optimum-of',
        sinif='olculebilir',
        kaynak='tests/test_d21_app_api_a2.py:303 (AST hasadi)',
        yuk=_YUKLER['/api/find-optimum-of'],
    ),
    '/api/flight-vehicle': UcKaydi(
        yol='/api/flight-vehicle',
        sinif='olculebilir',
        kaynak='tests/test_d20_electron_a1.py:385 (AST hasadi)',
        yuk=_YUKLER['/api/flight-vehicle'],
    ),
    '/api/flow-analysis': UcKaydi(
        yol='/api/flow-analysis',
        sinif='olculebilir',
        kaynak='tests/test_wave4a_contract.py (canli kayit)',
        yuk=_YUKLER['/api/flow-analysis'],
    ),
    '/api/generate-3d': UcKaydi(
        yol='/api/generate-3d',
        sinif='olculebilir',
        kaynak='tests/test_d21_app_api_a2.py (canli kayit)',
        yuk=_YUKLER['/api/generate-3d'],
    ),
    '/api/generate-complete-package': UcKaydi(
        yol='/api/generate-complete-package',
        sinif='olculebilir',
        kaynak='tests/test_z5s_ihracat_kapisi.py:281 (AST hasadi)',
        yuk=_YUKLER['/api/generate-complete-package'],
    ),
    '/api/get-fuel-properties': UcKaydi(
        yol='/api/get-fuel-properties',
        sinif='olculebilir',
        kaynak='tests/test_d21_app_api_a1.py:384 (AST hasadi)',
        yuk=_YUKLER['/api/get-fuel-properties'],
    ),
    '/api/get-propellant-properties': UcKaydi(
        yol='/api/get-propellant-properties',
        sinif='olculebilir',
        kaynak='tests/test_d16_ihracat_a2.py (canli kayit)',
        yuk=_YUKLER['/api/get-propellant-properties'],
    ),
    '/api/gimbal-mount': UcKaydi(
        yol='/api/gimbal-mount',
        sinif='olculebilir',
        kaynak='tests/test_gimbal_baglama.py (canli kayit)',
        yuk=_YUKLER['/api/gimbal-mount'],
    ),
    '/api/import/motor-file': UcKaydi(
        yol='/api/import/motor-file',
        sinif='olculebilir',
        kaynak='tests/test_wave4a_contract.py (canli kayit)',
        yuk=_YUKLER['/api/import/motor-file'],
    ),
    '/api/import/ork': UcKaydi(
        yol='/api/import/ork',
        sinif='olculebilir',
        kaynak='tests/test_d16_ihracat_a2.py (canli kayit)',
        yuk=_YUKLER['/api/import/ork'],
    ),
    '/api/import/step': UcKaydi(
        yol='/api/import/step',
        sinif='dosya_yuklemeli',
        gerekce='gövde multipart STEP dosyasidir (request.files); JSON alan sarsimi konusu degil',
    ),
    '/api/injector-design': UcKaydi(
        yol='/api/injector-design',
        sinif='olculebilir',
        kaynak='tests/test_z5s_ham_500.py (canli kayit)',
        yuk=_YUKLER['/api/injector-design'],
    ),
    '/api/kinetic-analysis': UcKaydi(
        yol='/api/kinetic-analysis',
        sinif='kataloglanmadi',
        gerekce='uc 501 Not Implemented donduruyor (halef /api/kinetic-efficiency); 200 veren taban yuk YOK',
    ),
    '/api/kinetic-efficiency': UcKaydi(
        yol='/api/kinetic-efficiency',
        sinif='olculebilir',
        kaynak='tests/test_wave4a_contract.py (canli kayit)',
        yuk=_YUKLER['/api/kinetic-efficiency'],
    ),
    '/api/launch-site/resolve': UcKaydi(
        yol='/api/launch-site/resolve',
        sinif='olculebilir',
        kaynak='tests/test_d19_termo_ucus_a1.py:180 (AST hasadi)',
        yuk=_YUKLER['/api/launch-site/resolve'],
    ),
    # V307/FS-HARİTA-VERİ (6878ff9e1) — gerekçe ana modelin ölçüm kaydı
    # docs/scofield/raw/OH/D31/fix34/a/post_uclari.json::v307_fs_harita_veri_farki.
    '/api/map-packs/<pack_id>/cancel': UcKaydi(
        yol='/api/map-packs/<pack_id>/cancel',
        sinif='govdesiz',
        gerekce=('V307/FS-HARİTA-VERİ: gövde okunmaz, paket kimliği yolda; '
                 'yalnız süren bir harita paketi indirmesini iptal eder ve '
                 'yarım dosyayı siler (indirme yokken adlı 409 '
                 'not_downloading) — sarsılacak alan yok; bekçisi '
                 'tests/test_v307_harita_paket.py'),
    ),
    '/api/map-packs/<pack_id>/download': UcKaydi(
        yol='/api/map-packs/<pack_id>/download',
        sinif='yan_etkili',
        gerekce=('V307/FS-HARİTA-VERİ: kullanıcı onayıyla ({"consent": true}) '
                 'harita paketini AĞDAN İNDİRİR ve diske yazar; ölçüm uğruna '
                 'çağrılmaz. Onaysız gövde adlı 400 consent_required, ağa '
                 'istek çıkmaz; bekçisi tests/test_v307_harita_paket.py'),
    ),
    '/api/oxidizer-properties': UcKaydi(
        yol='/api/oxidizer-properties',
        sinif='olculebilir',
        kaynak='tests/test_d16_arayuz_a1.py (canli kayit)',
        yuk=_YUKLER['/api/oxidizer-properties'],
    ),
    '/api/pressurant-sizing': UcKaydi(
        yol='/api/pressurant-sizing',
        sinif='olculebilir',
        kaynak='tests/test_wave4b_contract.py (canli kayit)',
        yuk=_YUKLER['/api/pressurant-sizing'],
    ),
    '/api/pressure-vessel-analysis': UcKaydi(
        yol='/api/pressure-vessel-analysis',
        sinif='olculebilir',
        kaynak='tests/test_wave3_contract.py (canli kayit)',
        yuk=_YUKLER['/api/pressure-vessel-analysis'],
    ),
    '/api/professional-analysis': UcKaydi(
        yol='/api/professional-analysis',
        sinif='kataloglanmadi',
        gerekce='uc 501 Not Implemented donduruyor (halef uclara yonlendirme beyani); 200 veren taban yuk YOK',
    ),
    '/api/projects/delete': UcKaydi(
        yol='/api/projects/delete',
        sinif='yan_etkili',
        gerekce='kayitli projeyi .trash dizinine TASIR (kalici is); sarsim olcumu kullanici verisini oynatir',
    ),
    '/api/projects/save': UcKaydi(
        yol='/api/projects/save',
        sinif='yan_etkili',
        gerekce='kullanicinin proje dizinine DOSYA YAZAR; sarsim matrisi her alan icin yeni bir kayit birakirdi',
    ),
    '/api/ai-bridge/approval': UcKaydi(
        yol='/api/ai-bridge/approval',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/check': UcKaydi(
        yol='/api/ai-bridge/check',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/install-page': UcKaydi(
        yol='/api/ai-bridge/install-page',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/interrupt': UcKaydi(
        yol='/api/ai-bridge/interrupt',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/login/cancel': UcKaydi(
        yol='/api/ai-bridge/login/cancel',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/login/input': UcKaydi(
        yol='/api/ai-bridge/login/input',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/login/open': UcKaydi(
        yol='/api/ai-bridge/login/open',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/login/start': UcKaydi(
        yol='/api/ai-bridge/login/start',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/message': UcKaydi(
        yol='/api/ai-bridge/message',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ai-bridge/new': UcKaydi(
        yol='/api/ai-bridge/new',
        sinif='yan_etkili',
        gerekce=('kullanicinin Codex / Claude surecini acar ya da yonetir (abonelik '
                 'kotasi); sahte saglayiciyla sinanir: tests/ai_bridge, tests/ui/test_ui_ai.py'),
    ),
    '/api/ui/ai/anahtar': UcKaydi(
        yol='/api/ui/ai/anahtar',
        sinif='yan_etkili',
        gerekce=('panelin oturum belirteci; koprunun kapisindan gecmeyen istek 403 '
                 '(bekcisi tests/ui/test_ui_ai.py), sarsilacak alan yok'),
    ),
    '/api/quick-geometry': UcKaydi(
        yol='/api/quick-geometry',
        sinif='olculebilir',
        kaynak='tests/test_d21_app_api_a1.py (canli kayit)',
        yuk=_YUKLER['/api/quick-geometry'],
    ),
    '/api/regen-cooling': UcKaydi(
        yol='/api/regen-cooling',
        sinif='olculebilir',
        kaynak='tests/test_wave4b_contract.py (canli kayit)',
        yuk=_YUKLER['/api/regen-cooling'],
    ),
    '/api/regression-analysis': UcKaydi(
        yol='/api/regression-analysis',
        sinif='olculebilir',
        kaynak='tests/test_d22_yapisal_sistem_a1.py:349 (AST hasadi)',
        yuk=_YUKLER['/api/regression-analysis'],
    ),
    '/api/six-dof-analysis': UcKaydi(
        yol='/api/six-dof-analysis',
        sinif='olculebilir',
        kaynak='tests/test_faz5_app_analiz.py (canli kayit)',
        yuk=_YUKLER['/api/six-dof-analysis'],
    ),
    '/api/slosh-analysis': UcKaydi(
        yol='/api/slosh-analysis',
        sinif='olculebilir',
        kaynak='tests/test_wave4b_contract.py (canli kayit)',
        yuk=_YUKLER['/api/slosh-analysis'],
    ),
    # V307/ÇALKANTI-ARAYÜZ (9ca7e43b2) — gerekçe ana modelin ölçüm kaydı
    # docs/scofield/raw/OH/D31/fix34/a/post_uclari.json::v307_calkanti_arayuz_farki.
    '/api/slosh-analysis/export': UcKaydi(
        yol='/api/slosh-analysis/export',
        sinif='kataloglanmadi',
        gerekce=('V307/ÇALKANTI-ARAYÜZ: taban yük tam bir ÇÖZÜLMÜŞ motor '
                 'sonucu (tank_modeli.motor_sonucu) ister ve yanıt JSON sonuç '
                 'değil dosya ekidir (CSV/JSON, Content-Disposition); sarsım '
                 'matrisi yanıt yapraklarını ölçer. Saldırgan girdi kapsamı '
                 'tests/test_calkanti_arayuz.py adlı testlerinde '
                 '(TestDisaAktarim: bilinmeyen biçim/tablosuz tank adlı 400)'),
    ),
    '/api/slosh-analysis/tank-geometry': UcKaydi(
        yol='/api/slosh-analysis/tank-geometry',
        sinif='dosya_yuklemeli',
        gerekce=('V307/ÇALKANTI-ARAYÜZ: gövde multipart tank geometrisi '
                 'dosyasıdır (request.files; CSV/.xyz/PLY/STL/STEP, birim '
                 'zorunlu); JSON alan sarsımı konusu değil. Kapıları '
                 'tests/test_calkanti_arayuz.py adlı testlerinde (400/413/'
                 '422, yol geçişi, geçici dizin silinmesi)'),
    ),
    # V306/HIZ (M-KATI-35): yükün n_samples'ı 8 → 20. Motor bandı
    # (SOLID_MC_SAMPLE_BAND = 20..2000) 8'i SESSİZCE 20'ye çıkarıyordu; uç
    # artık bant dışını 422 ile reddediyor. 20, eski yükün fiilen koşulan
    # örnek sayısıdır (yanıtın n_samples alanı 20'ydi) — ölçülen davranış
    # değişmedi, yalnız istek gerçeğe çekildi.
    '/api/solid-monte-carlo': UcKaydi(
        yol='/api/solid-monte-carlo',
        sinif='olculebilir',
        kaynak='tests/test_d18_app_api_a1.py (canli kayit)',
        yuk=_YUKLER['/api/solid-monte-carlo'],
    ),
    '/api/thermal-protection': UcKaydi(
        yol='/api/thermal-protection',
        sinif='olculebilir',
        kaynak='tests/test_d16_arayuz_a1.py (canli kayit)',
        yuk=_YUKLER['/api/thermal-protection'],
    ),
    '/api/tile/cache/clear': UcKaydi(
        yol='/api/tile/cache/clear',
        sinif='yan_etkili',
        gerekce='disk uzerindeki karo onbellegini SILER; olcum ugruna cagrilmaz',
    ),
    '/api/trajectory-analysis': UcKaydi(
        yol='/api/trajectory-analysis',
        sinif='olculebilir',
        kaynak='tests/test_z5s_ham_500.py (canli kayit)',
        yuk=_YUKLER['/api/trajectory-analysis'],
    ),
    '/api/transient-analysis': UcKaydi(
        yol='/api/transient-analysis',
        sinif='olculebilir',
        kaynak='tests/test_wave3_contract.py (canli kayit)',
        yuk=_YUKLER['/api/transient-analysis'],
    ),
    '/api/uncertainty-analysis': UcKaydi(
        yol='/api/uncertainty-analysis',
        sinif='olculebilir',
        kaynak='tests/test_d15_yapisal_sistem_a1.py:239 (AST hasadi)',
        yuk=_YUKLER['/api/uncertainty-analysis'],
    ),
    # 3.1.0 (E7, 23 Ara 2026): gövde ``/calculate`` ailesinin gövdesidir.
    '/api/n2o-tank-check': UcKaydi(
        yol='/api/n2o-tank-check',
        sinif='olculebilir',
        kaynak=('/api/transient-analysis kaydının motoru + ağız yüksekliği; '
                'canlı 200 test_taban_yuk_200_veriyor ile ölçüldü'),
        yuk=_YUKLER['/api/n2o-tank-check'],
    ),
    # 3.1.0 (A8, 23 Ara 2026)
    '/api/liner-life': UcKaydi(
        yol='/api/liner-life',
        sinif='kataloglanmadi',
        gerekce=('taban yük tam bir ÇÖZÜLMÜŞ sıvı motor sonucu (motor_data) '
                 'ister ve tek çağrı saniyeler süren elastoplastik çözümdür. '
                 'Geçersiz girdi yolları (motor_data yok, sıfır ya da metin '
                 'çevrim girdisi) tests/test_v310_liner_life_ucu.py içinde'),
    ),
    '/api/analysis-jobs': UcKaydi(
        yol='/api/analysis-jobs',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (CFD, FEA, 3B akış). Taşıdığı gövde '
                '/api/cfd/nozzle, /api/fea/structural ve /api/fea/thermal '
                'kayıtlarında ölçülür; yanıtın o uçlarla aynı olduğunu '
                'tests/test_v310_api_akis.py kilitler.',
    ),
    '/api/combustion-jobs': UcKaydi(
        yol='/api/combustion-jobs',
        sinif='yan_etkili',
        gerekce='Dakikalar süren ayrı süreç başlatır (yanmalı akış). Girdi '
                'kapısı, sonuç ve iptal tests/test_v310_api_yanma.py ile '
                'kilitlidir.',
    ),
    '/api/turbopump-design': UcKaydi(
        yol='/api/turbopump-design',
        sinif='olculebilir',
        kaynak='uretici: sivi_yanit (örnek sıvı motorun canlı yanıtı)',
        uretici='sivi_yanit',
    ),
    '/api/cycle-graph': UcKaydi(
        yol='/api/cycle-graph',
        sinif='olculebilir',
        kaynak='uretici: sivi_yanit (örnek sıvı motorun canlı yanıtı)',
        uretici='sivi_yanit',
    ),
    '/api/turbopump-design/jobs': UcKaydi(
        yol='/api/turbopump-design/jobs',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (besleme hattının yolu, gerilmesi, '
                'frekansı). Girdi kapısı /api/turbopump-design ile aynıdır; '
                'sonuç ve iptal tests/test_v310_api_turbopompa.py ile '
                'kilitlidir.',
    ),
    '/api/turbopump-design/jobs/<job_id>/cancel': UcKaydi(
        yol='/api/turbopump-design/jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/plume-jobs': UcKaydi(
        yol='/api/plume-jobs',
        sinif='yan_etkili',
        gerekce='Dakikalar süren ayrı süreç başlatır (3B jet ve nozul demeti). '
                'Girdi kapısı, CAD dudağı, sonuç ve iptal '
                'tests/test_v310_api_jet3b.py ile kilitlidir.',
    ),
    '/api/plume-jobs/estimate': UcKaydi(
        yol='/api/plume-jobs/estimate',
        sinif='yan_etkili',
        gerekce='Ayrı süreçte ağı kurar ve çağrı süresini ölçer; süre makineye '
                'bağlıdır. Hücre sayısının koşununkiyle aynı olduğunu '
                'tests/test_v310_api_jet3b.py kilitler.',
    ),
    '/api/plume-jobs/<job_id>/cancel': UcKaydi(
        yol='/api/plume-jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/combustion-jobs/<job_id>/cancel': UcKaydi(
        yol='/api/combustion-jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/chamber-flow-jobs': UcKaydi(
        yol='/api/chamber-flow-jobs',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (oda içi akış). Girdi kapısı, sonucun '
                'modülün doğrudan çağrısıyla aynılığı ve iptal '
                'tests/test_v310_api_oda.py ile kilitlidir.',
    ),
    '/api/chamber-flow-jobs/<job_id>/cancel': UcKaydi(
        yol='/api/chamber-flow-jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/stability-jobs': UcKaydi(
        yol='/api/stability-jobs',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (yanma kararsızlığı, başlatma, kısma, '
                'yeniden ateşleme). Girdi kapısı, modülle aynılık, iptal ve '
                'sayaç tests/test_v310_api_kararlilik.py ile kilitlidir.',
    ),
    '/api/stability-jobs/<job_id>/cancel': UcKaydi(
        yol='/api/stability-jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/hybrid-grain': UcKaydi(
        yol='/api/hybrid-grain',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (hibrit port düzeni, artık duvar, imalat, '
                'STEP) ve gövdesi tam bir /calculate yanıtı ister. Girdi '
                'kapısı, sonuç = modül eşitliği ve iptal '
                'tests/test_v310_api_hibrit_tane.py ile kilitlidir.',
    ),
    '/api/hybrid-grain/<job_id>/cancel': UcKaydi(
        yol='/api/hybrid-grain/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/analysis-jobs/<job_id>/cancel': UcKaydi(
        yol='/api/analysis-jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/cad/assembly': UcKaydi(
        yol='/api/cad/assembly',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (tam motor montajı) ve iş kimliği döner; '
                'tests/test_v310_api_cad.py ve tests/test_cv7_glb.py ölçer.',
    ),
    '/api/cad/assembly/<job_id>/cancel': UcKaydi(
        yol='/api/cad/assembly/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/stress-jobs': UcKaydi(
        yol='/api/stress-jobs',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (3B gerilme, titreşim) ve sonucu dosyaya '
                'yazar. Gövdenin her girdisi ve ret yolları '
                'tests/test_v310_api_gerilme.py ile kilitlidir.',
    ),
    '/api/stress-jobs/parts': UcKaydi(
        yol='/api/stress-jobs/parts',
        sinif='olculebilir',
        kaynak='uretici: kati_plan (örnek katı motorun canlı yanıtı)',
        uretici='kati_plan',
    ),
    '/api/stress-jobs/<job_id>/cancel': UcKaydi(
        yol='/api/stress-jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/cae-transfer': UcKaydi(
        yol='/api/cae-transfer',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (2B FEA uçları ya da bitmiş 3B sonuç) ve '
                'paket yazar. Gövdenin her girdisi ve ret yolları '
                'tests/test_v310_api_aktarim.py ile kilitlidir.',
    ),
    '/api/cae-transfer/options': UcKaydi(
        yol='/api/cae-transfer/options',
        sinif='olculebilir',
        kaynak='uretici: kati_plan (örnek katı motorun canlı yanıtı)',
        uretici='kati_plan',
    ),
    '/api/cae-transfer/<job_id>/cancel': UcKaydi(
        yol='/api/cae-transfer/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/stress-results': UcKaydi(
        yol='/api/stress-results',
        sinif='yan_etkili',
        gerekce='Kayıtlı sonuç dosyalarını listeler; yanıt diskteki dosyalara '
                'bağlıdır. tests/test_v310_api_gerilme.py ölçer.',
    ),
    '/api/stress-results/<name>/open': UcKaydi(
        yol='/api/stress-results/<name>/open',
        sinif='yan_etkili',
        gerekce='Kayıtlı sonuç dosyasını okur; var olan dosya adı ister. '
                'tests/test_v310_api_gerilme.py ölçer.',
    ),
    '/api/parametric-sweeps': UcKaydi(
        yol='/api/parametric-sweeps',
        sinif='yan_etkili',
        gerekce='Ayrı süreç başlatır (parametrik tarama). Taşıdığı gövde '
                '/calculate_solid, /calculate_liquid ve /calculate '
                'kayıtlarında ölçülür; her noktanın o uçlarla aynı olduğunu '
                'tests/test_v310_kati_tarama.py kilitler.',
    ),
    '/api/parametric-sweeps/<job_id>/cancel': UcKaydi(
        yol='/api/parametric-sweeps/<job_id>/cancel',
        sinif='govdesiz',
        gerekce='İş kimliği yoldadır; gövde okunmaz.',
    ),
    '/api/tasarim-uzayi': UcKaydi(
        yol='/api/tasarim-uzayi',
        sinif='yan_etkili',
        gerekce='İki ayrı süreçte dakikalar süren arama başlatır. Gereksinim '
                'kapısı, sonucun modülün doğrudan çağrısıyla aynılığı ve '
                'iptal tests/test_v310_tasarim_uc.py ile kilitlidir.',
    ),
    '/api/tasarim-uzayi/<job_id>/motor': UcKaydi(
        yol='/api/tasarim-uzayi/<job_id>/motor',
        sinif='yan_etkili',
        gerekce='Biten bir aramanın adayını ister; geçerli yük önce iş '
                'başlatmayı gerektirir. tests/test_v310_tasarim_uc.py ölçer.',
    ),
    '/api/ui/analiz/motor-plani': UcKaydi(
        yol='/api/ui/analiz/motor-plani',
        sinif='olculebilir',
        kaynak='uretici: kati_plan (örnek katı motorun canlı yanıtı)',
        uretici='kati_plan',
    ),
    '/api/ui/cad-plan': UcKaydi(
        yol='/api/ui/cad-plan',
        sinif='olculebilir',
        kaynak='uretici: kati_plan (örnek katı motorun canlı yanıtı)',
        uretici='kati_plan',
    ),
    '/api/uncertainty-analysis/jobs/<job_id>/cancel': UcKaydi(
        yol='/api/uncertainty-analysis/jobs/<job_id>/cancel',
        sinif='govdesiz',
        gerekce=('V306/HIZ: govde yok, is kimligi yolda; yalniz async '
                 'belirsizlik kosusu kuyrugundaki bir isi iptal eder - '
                 'sarsilacak alan yok, kimliksiz cagri 404'),
    ),
    '/api/update/download': UcKaydi(
        yol='/api/update/download',
        sinif='yan_etkili',
        gerekce='GitHub uzerinden surum paketi INDIRIR (ag + disk); olcum ugruna cagrilmaz',
    ),
    '/api/update/install': UcKaydi(
        yol='/api/update/install',
        sinif='yan_etkili',
        gerekce='indirilen paketi KURAR ve uygulamayi yeniden baslatir; olcum ugruna cagrilmaz',
    ),
    '/api/update/open-download': UcKaydi(
        yol='/api/update/open-download',
        sinif='yan_etkili',
        gerekce='sunucu makinesinde SISTEM TARAYICISINI acar (webbrowser.open)',
    ),
    '/api/user-guide/open': UcKaydi(
        yol='/api/user-guide/open',
        sinif='govdesiz',
        gerekce='yuk JSON degil sorgu dizgesidir (?lang=tr|en) ve yanit dosya yolu/URL beyanidir; sarsilacak sayisal alan yok',
    ),
    '/api/validate-fuel': UcKaydi(
        yol='/api/validate-fuel',
        sinif='olculebilir',
        kaynak='tests/test_d16_app_api_a2.py:258 (AST hasadi)',
        yuk=_YUKLER['/api/validate-fuel'],
    ),
    '/api/validation/upload-csv': UcKaydi(
        yol='/api/validation/upload-csv',
        sinif='olculebilir',
        kaynak='tests/test_wave4a_contract.py (canli kayit)',
        yuk=_YUKLER['/api/validation/upload-csv'],
    ),
    '/api/water-hammer': UcKaydi(
        yol='/api/water-hammer',
        sinif='olculebilir',
        kaynak='tests/test_wave4b_contract.py (canli kayit)',
        yuk=_YUKLER['/api/water-hammer'],
    ),
    '/calculate': UcKaydi(
        yol='/calculate',
        sinif='olculebilir',
        kaynak='tests/test_field_wiring_layer_b.HYBRID_BASE',
        uretici='hibrit',
    ),
    '/calculate_liquid': UcKaydi(
        yol='/calculate_liquid',
        sinif='olculebilir',
        kaynak='examples/*.hrma (sivi)',
        uretici='sivi',
    ),
    '/calculate_solid': UcKaydi(
        yol='/calculate_solid',
        sinif='olculebilir',
        kaynak='examples/*.hrma (kati)',
        uretici='kati',
    ),
    '/export_liquid_cad': UcKaydi(
        yol='/export_liquid_cad',
        sinif='kataloglanmadi',
        gerekce='olculdu: results tasiyicisi tam bir COZULMUS sivi motor sonucu ister; odunc yukler 422 (CAD ureticileri geometriyi reddediyor)',
    ),
    '/export_solid_motor_cad': UcKaydi(
        yol='/export_solid_motor_cad',
        sinif='kataloglanmadi',
        gerekce='olculdu: results tasiyicisi tam bir COZULMUS kati motor sonucu ister; odunc yukler 422',
    ),
    '/export_tank_cad': UcKaydi(
        yol='/export_tank_cad',
        sinif='olculebilir',
        kaynak='tests/test_z5s_ihracat_kapisi.py (canli kayit)',
        yuk=_YUKLER['/export_tank_cad'],
    ),
    '/parametric-analysis': UcKaydi(
        yol='/parametric-analysis',
        sinif='olculebilir',
        kaynak='tests/test_faz4_app_export.py (canli kayit)',
        yuk=_YUKLER['/parametric-analysis'],
    ),
}
