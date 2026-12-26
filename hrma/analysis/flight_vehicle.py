"""
hrma/analysis/flight_vehicle.py

Uçan-araç (launch site) köprüsü için TEK normalize kaynağı (kural #11).

Üç motor tipi (hybrid / solid / liquid) FARKLI sonuç sözlüğü şemaları üretir:
alan adları, iç içe yerleşim ve BİRİMLER tipe göre değişir. Bu modül onları
TEK "uçan araç" şemasına indirger; böylece launch_site.html ve 6-DOF çözücüsü
motor tipinden bağımsız çalışır (üç ayrı ``thrustProvider`` yerine tek Python
normalize).

Çıktı şeması (``normalize``):
  {
    'motor_type': 'hybrid'|'solid'|'liquid',
    'motor_name': str,
    'thrust_curve': {'time': [s...], 'thrust': [N...]} | None,
    'thrust': float | None,             # temsili/ortalama itki [N]
    'burn_time': float | None,          # [s]
    'propellant_mass': float | None,    # [kg]
    'engine_inert_mass': float | None,  # [kg] UÇAN ATIL KÜTLE (nominal yanan itici hariç)
    'engine_inert_mass_is_estimate': bool,
    'engine_inert_mass_note': str | None,
    'engine_od_m': float | None,        # motor dış çapı [m]
    'engine_od_unit_source': str|None,  # dış çapın birimi NASIL kazanıldı
    'engine_length_m': float | None,    # motor toplam boyu [m]
    'source': str,                      # 'results'|'project'|'example'
    # V306/UÇUŞ (NR-13 / NR-12) — eklenen alanlar (eski anahtarlar AYNEN):
    'engine_inert_mass_items': [{'key': str, 'mass_kg': float}, ...],
                                        # atıl kütlenin KALEMLERİ (toplamı
                                        # engine_inert_mass); ekranlar kalemi
                                        # bu listeden basar
    'vehicle_items_not_in_engine': [{'key': str, 'mass_kg': None}, ...],
                                        # V306/SIVI-KÜTLE: motor kuru
                                        # kütlesinde OLMAYAN araç kalemleri
                                        # (yalnız sıvı; kütlesiz, toplam dışı)
    'propellant_tanks': [{'key', 'diameter_m', 'length_m', 'volume_m3'}],
                                        # motor kasası DIŞINDAKİ itici tankları
                                        # (motorun boyutlandırdığı gibi)
    'propellant_volume_m3': float | None,  # o tankların toplam hacmi
    'propellant_volume_basis': str,
    'airframe_resolved': {...},         # Fırlatma Sahası gövdesi (kaynağı ile)
    # V306/UÇUŞ-2 — uçuşa giren itki (Yörünge, 6-DOF, Fırlatma Sahası TEK
    # kural: ``motor_flight_thrust``); ``thrust_curve`` bu bloğun eğrisidir:
    'flight_thrust': {...},             # eğri/sabit itki, kaynak adı, uçan
                                        # impuls, harcanan/yüklenen itici,
                                        # A_e + p_ref (irtifa düzeltmesi)
    # 3.1.0 (G1) — araç kütlesi ve motorun araçtaki yeri:
    'engine_dry_mass_range': {...} | None,  # yalnız sıvı: motor kütlesinin
                                        # yayımlanan aralığı (apoje bandı)
    'engine_stations': {...} | None,    # çizilen montajın kuru ve itici
                                        # ağırlık merkezi, kıçtan [m]
    'mass_budget': {...},               # yalnız 'project' kolu: motor + gövde
                                        # + yük (vehicle_mass_budget)
  }

ADI VE ETİKETİ (V301/HİBRİT-DIŞA, 28 Eki): ``engine_inert_mass`` motorun
uçuşta araca kattığı ATIL kütledir — arayüzde "Flying inert mass" / "Uçan atıl
kütle", künyesi ``engine_inert_mass_note``. Hibrit/katıda motor kuru
kütlesidir; sıvıda motor kuru kütlesi + itici tankı kuru yapısı + yüklenen eksi
nominal (yedek) itici (``_liquid_inert_mass``). ÖLÇÜLDÜ (örnek sıvı): JSON'da
``design_summary.masses.engine_mass_kg`` ile bu alan FARKLI büyüklüklerdir
(motor ⟷ uçan atıl), aynı adla gösterilmez. Alan adı DEĞİŞMEDİ: araç şemasının
anahtarıdır (6-DOF, Fırlatma Sahası, FlightHandoff localStorage kaydı, kayıtlı
araçlar) ve anlamı aynı kayıttaki künyeyle beyanlıdır.

ÇİFT-SAYIM TUZAĞI (spec TUZAK2): ``engine_inert_mass`` ATIL kütledir;
nominal yanan propelanı İÇERMEZ. 6-DOF çözücüsü toplam kuru kütleyi
``airframe_dry_mass + engine_inert_mass`` olarak, propelanı ise ayrı
(``propellant_mass``) alır. Aynı kütleyi iki kez saymamak için bu ayrım
zorunludur — normalize propelanı atıl kütleye ASLA eklemez.

BİRİM SÖZLEŞMESİ (ÖH D24 / defter P15B2-03) — BU MODÜL ARTIK MOTOR TİPİNDEN
BİRİM ÇIKARMAZ. Eskiden burada "hybrid METRE, solid/liquid MİLİMETRE" yazılı
bir tip↔birim tablosu vardı ve ``chamber_diameter`` o tabloya göre ya olduğu
gibi alınıyor ya da 1000'e bölünüyordu. Tablo ürünün DIŞINDA duran bir
bilgiydi: üretici birimini değiştirse (ya da beyan etse) okuyucu bunu
göremezdi. ÖLÇÜLDÜ (taban ``88a29d3``, ``docs/scofield/raw/OH/D24/hibrit/a1/
once.json`` bölüm C): hibrit sonucun ``length_units`` beyanı **'m'** olduğu
hâlde modül beyanı hiç okumuyordu (``resolve_length_m_kullaniyor = false``);
beyan ``'mm'`` yapılmış bir sonuçta da AYNI sayıyı döndürüyordu, yani birim
yalanı sessizce geçiyordu.

Bugünkü kural: uzunluk birimi ÜRETİCİNİN BEYANINDAN kazanılır ve tek otorite
``hrma/export/motor_geometry.py``dir (``resolve_length_m``: normalize
``motor_geometry`` bloğu > ``length_units`` beyanı > iki-okuma bant kuralı).
Kazanılamayan alan UYDURULMAZ: ``engine_od_m`` ``None`` kalır ve
``engine_od_unit_source`` hangi yolun seçildiğini (ya da ``missing`` /
``ambiguous``) söyler. Birimi ADIYLA beyan eden alanlar (``*_mm``) eskisi gibi
doğrudan çevrilir — orada çıkarım zaten yoktur.
"""

import math
from typing import Any, Dict, List, Optional, Tuple

from hrma.constants import P_SEA_LEVEL_PA
from hrma.flow.separation import SUMMERFIELD_FACTOR_DEFAULT
from hrma.utils import input_guard

_MOTOR_TYPES = ('hybrid', 'solid', 'liquid')

_DEFAULT_NAMES = {
    'hybrid': 'Hybrid Motor',
    'solid': 'Solid Motor',
    'liquid': 'Liquid Motor',
}


# --- Küçük yardımcılar ------------------------------------------------------

def _num(value: Any) -> Optional[float]:
    """Değeri sonlu ``float``'a çevir; olmuyorsa ``None``.

    Sözde-veri üretmez: ``None``, NaN, sonsuz ve dönüştürülemez değerler
    ``None`` olur (uydurma-veri-yasağı: eksik alan sessizce 0 sayılmaz).

    ÖH D30 / termo-ucus a1 · defter OH-D29-06 (OH-D27-11 termo payı) —
    KARAR ARTIK MERKEZDE. Hüküm
    :func:`hrma.utils.input_guard.finite_number`'dadır (TEK KAYNAK,
    CLAUDE.md kural #11); bu ad modül içi takma addır. Kardeşi
    ``_mm_to_m`` D26'da (P15B2-02) zaten ``input_guard.mm_to_m_read``'e
    bağlanmıştı; ``_num``'ın bağlanması D28'de ENGELLİYDİ, engel
    birleşmeyle kalktı (ölçüldü: ``once.json`` K1).

    ÖLÇÜLEN AYRIŞMA (``once.json`` K3, 18 prob): yerel tanım merkezden
    **2 kararda** ayrışıyordu. Yerel süzgeç ``isinstance(value, bool)``
    idi; ``numpy.bool_`` Python ``bool``un alt sınıfı DEĞİLDİR, oysa
    ``float()`` onu da 1,0/0,0'a çevirir — çözücü sonuçları numpy
    taşıdığı için bu delik gerçektir. Ürün yüzeyinde ölçülen sonuç
    (``once.json`` K4): ``normalize('hybrid', {'thrust': np.bool_(True),
    ...})`` uçan araç şemasına **1,0 N itki**, **1,0 s yanma süresi** ve
    **1,0 kg propelan** yazıyordu. ``finite_number`` numpy doğruluk
    değerini ``dtype.kind == 'b'`` ördek denetimiyle eler.
    """
    return input_guard.finite_number(value)


def _get(d: Any, *path: str) -> Any:
    """İç içe sözlükten güvenli okuma (``dict.get`` zinciri)."""
    cur = d
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def _mm_to_m(value: Any) -> Optional[float]:
    """Milimetre değerini metreye çevir (None-güvenli).

    YALNIZ birimini ADIYLA beyan eden alanlar (``*_mm``) için kullanılır;
    beyansız bir alanın birimini varsaymak için KULLANILMAZ (P15B2-03).

    ÖH D26 / app-api a5 (defter P15B2-02) — İKİZ SÖZLEŞME KAPANDI. Depoda
    ``_mm_to_m`` adında İKİ tanım vardı ve aynı girdiye farklı karar
    veriyorlardı: ``hrma/app.py`` tarafı ``0`` ve NEGATİFİ reddederken bu
    tanım onları geçiriyordu (ölçüldü, taban 7751531: ``-120`` mm →
    ``-0,12`` m). Bir boy/çap NEGATİF olamaz; bu modülün kendi birim
    otoritesi (``motor_geometry.resolve_length_m``) da sonlu-pozitif
    olmayanı zaten reddediyor (``f <= 0.0 -> (None, 'missing')``), yani
    burada gevşek kalması modülün İÇİNDE bir çelişkiydi.

    Karar artık ``hrma.utils.input_guard.mm_to_m_read`` içindedir (tek
    kaynak, kural #11); burada yalnız metre ayağı alınır — ret nedenini
    isteyen çağıran merkezi doğrudan çağırır.
    """
    return input_guard.mm_to_m_read(value)[0]


#: V301/FİZİK-2 (kalem 6, KABUL 13-14): çizilen lüle dış zarfının künyesi.
DRAWN_NOZZLE_ENVELOPE_SOURCE = (
    'drawn nozzle outer profile (hrma.export.cad_visualization.'
    'nozzle_wall_profile, the profile the STEP/STL nozzle solid is revolved '
    'from: inner contour + nozzle wall, or + the two-layer jacket stack)')


#: Profilin boğaz/çıkış çapı ⟷ motorun yayımladığı çap eşleşme toleransı
#: (bağıl). Aynı sayının mm ⟷ m dönüşümü ve kayan nokta payı; fizik eşiği
#: değildir (ölçülen gerçek fark 0).
ENVELOPE_PROFILE_MATCH_REL_TOL = 1e-9


def _cooled_jacket_outer_radius_mm(motor: Dict, prof: Dict) -> float:
    """Kanallı soğutma ceketinin çizilen en büyük yarıçapı [mm]; yoksa 0.

    3.1.0: tam montaj (STEP, STL, 3B sekmesi) ceketi gaz yüzüne DİK kalınlıkla
    kurar (``cad_jacket.normal_offset_stations``); ``nozzle_wall_profile`` aynı
    kalınlığı yarıçap yönünde ekler. Eğik çıkışta fark t·(1/cos θ − 1):
    örnek 25 kN motorda çapta 0,108 mm. Zarf çizilen katıdan okunur.
    """
    from hrma.export import cad_jacket as cj
    try:
        olcu = cj.read_regen_wall(motor)
    except cj.RegenGeometryError:
        return 0.0                    # kanallı ceket çizilmiyor
    kapak = olcu.get('closeout')
    t = (olcu['hot_wall'][0] + olcu['channel_depth'][0]
         + (kapak[0] if kapak is not None else 0.0))
    return max(r for _x, r in cj.normal_offset_stations(
        [[float(z), float(r)] for z, r in prof['inner']], float(t)))


def _drawn_nozzle_outer_od_m(motor: Any) -> Tuple[Optional[float], str]:
    """Çizilen lülenin EN BÜYÜK dış çapı [m] — CAD'in katı profili (tek kaynak).

    V301/FİZİK-2 (kalem 6). ÖLÇÜLDÜ (KABUL K3; docs/scofield/raw/OH/V301/
    fizik-2/k6_olcu_once.json): uçuş aracı gövde zarfını lüle çıkışının İÇ
    çapından kuruyordu — sıvı 189,555 mm ⟷ çizilen 200,5 mm (ceket), katı
    89 mm (kasa) ⟷ çizilen lüle 91 mm. Zarf artık STEP/STL lüle katısının
    kurulduğu profilden okunur (CAD'in kendi girdi normalleştirmesiyle,
    STEP'in çağrısıyla aynı ``require_solved_length=True``). Profil
    çözülemezse ``None`` + neden: çağıran eski kuralı beyanla sürdürür.
    """
    if not isinstance(motor, dict):
        return None, 'no motor result'
    try:
        import copy
        from hrma.export.cad_visualization import nozzle_wall_profile
        from hrma.export.motor_geometry import normalise_export_geometry
        md, _rapor = normalise_export_geometry(copy.deepcopy(motor))
        prof = nozzle_wall_profile(md, unit='mm', require_solved_length=True)
        r_max = max(float(r) for _z, r in prof['outer'])
        r_max = max(r_max, _cooled_jacket_outer_radius_mm(motor, prof))
        meta = prof.get('meta') or {}
    except Exception as exc:          # noqa: BLE001 — neden adıyla döner
        return None, ('drawn nozzle profile not resolved (%s)'
                      % type(exc).__name__)
    # Profil MOTORUN kendi boğaz ve çıkış çapıyla kurulmuş olmalı: eksik
    # sonuçta CAD genel yedek geometriyle (ör. 20 mm boğaz) çizer; o profil
    # bu motorun zarfı değildir, benimsenmez (eski kural beyanla sürer).
    for alan, anahtar in (('throat_diameter', 'r_throat'),
                          ('exit_diameter', 'r_exit')):
        d_m = _num(md.get(alan))
        r_mm = _num(meta.get(anahtar))
        if d_m is None or r_mm is None or abs(2.0 * r_mm / 1000.0 - d_m) > (
                ENVELOPE_PROFILE_MATCH_REL_TOL * d_m):
            return None, ('drawn nozzle profile is not built from this '
                          'motor\'s own %s' % alan)
    od = _num(2.0 * r_max / 1000.0)
    if od is None or od <= 0.0:
        return None, 'drawn nozzle profile has no positive radius'
    return od, DRAWN_NOZZLE_ENVELOPE_SOURCE


def _drawn_chamber_outer_od_m(motor: Any) -> Tuple[Optional[float], str]:
    """Çizilen kamaranın dış çapı [m] = delik + 2 × CAD'in çizdiği cidar.

    V301/FİZİK-2 (kalem 6): sıvıda zarfın kamara terimi İÇ kamara çapıydı.
    Cidar CAD'in 3B katı, kütle ve zarf için okuduğu TEK işlevden
    (``cad_visualization._chamber_wall_effective_m``; iki katmanlı cidarda
    yığın). Çözülemezse ``None`` + neden.
    """
    if not isinstance(motor, dict):
        return None, 'no motor result'
    try:
        import copy
        from hrma.export.cad_visualization import _chamber_wall_effective_m
        from hrma.export.motor_geometry import normalise_export_geometry
        md, _rapor = normalise_export_geometry(copy.deepcopy(motor))
        d_m = _num(md.get('chamber_diameter'))
        cidar_m, cidar_kaynak = _chamber_wall_effective_m(md, d_m)
    except Exception as exc:          # noqa: BLE001
        return None, ('drawn chamber wall not resolved (%s)'
                      % type(exc).__name__)
    if d_m is None or _num(cidar_m) is None:
        return None, 'drawn chamber wall not resolved'
    if 'fallback' in str(cidar_kaynak).lower():
        # CAD'in genel yedek cidarı bu motorun cidarı değildir.
        return None, 'drawn chamber wall is the CAD geometric fallback'
    return d_m + 2.0 * float(cidar_m), (
        'drawn chamber outer diameter (bore + 2 x wall from hrma.export.'
        'cad_visualization._chamber_wall_effective_m: %s)' % cidar_kaynak)


def _envelope_od_m(od_m: Optional[float], od_kaynak: str,
                   kd: Dict, motor: Any = None
                   ) -> Tuple[Optional[float], str]:
    """Motorun dış ZARFI [m]: kasa/kamara dış çapı ile lüle dış zarfının büyüğü.

    v3.0.1 (26 Eki 2026, son kullanıcı testi NK-47): fırlatma sahası gövde
    çapının alt sınırını ``engine_od_m``den kuruyor (launch_site.html
    ``applyVehicle``). Sıvıda bu alan iç kamara çapıydı (örnek 25 kN
    LOX/RP-1: 109,4 mm) ve 189,6 mm'lik lüle çıkışı hesaba girmiyordu; 0,15 m
    gövdeli bir araç bu motorla 231 km apojeye "uçuyordu". Lüle çıkışı
    motorun dış zarfının parçasıdır: gövde ondan küçük olamaz.

    V301/FİZİK-2 (kalem 6): lüle terimi artık ÇİZİLEN dış zarftır
    (``_drawn_nozzle_outer_od_m``; et ve ceket dahil). Profil çözülemezse
    eski kural sürer: çıkış İÇ çapı yanıtın ``design_summary.key_dimensions``
    alanından (mm, adıyla); o da yayımlanmamışsa UYDURULMAZ, eski değer ve
    kaynağı aynen kalır.
    """
    cizilen_od, cizilen_kaynak = _drawn_nozzle_outer_od_m(motor)
    if cizilen_od is not None:
        if od_m is None or cizilen_od > od_m:
            return cizilen_od, (cizilen_kaynak + ' — larger than the '
                                f'case/chamber outer diameter ({od_kaynak}); '
                                'the body must enclose the drawn nozzle')
        return od_m, od_kaynak
    cikis_mm = _num(kd.get('nozzle_exit_mm'))
    alan = 'design_summary.key_dimensions.nozzle_exit_mm'
    if cikis_mm is None:
        cikis_mm = _num(kd.get('nozzle_exit_diameter_mm'))
        alan = 'design_summary.key_dimensions.nozzle_exit_diameter_mm'
    if cikis_mm is None or cikis_mm <= 0.0:
        return od_m, od_kaynak
    cikis_m = cikis_mm / 1000.0
    if od_m is None or cikis_m > od_m:
        return cikis_m, (f'nozzle exit diameter ({alan}, mm) — larger than '
                         f'the case/chamber diameter ({od_kaynak}); the body '
                         'must enclose the nozzle exit')
    return od_m, od_kaynak


def drawn_stations(motor_type: str, results: Any,
                   compute: bool = False) -> Optional[Dict[str, Any]]:
    """Tam montajın en geniş çapı, kıç ucu ve ağırlık merkezi [mm] ya da ``None``.

    3.1.0 (G1). Motor yayımlıyorsa (``assembly_weights`` montaj bloğu) oradan
    okunur; yayımlamıyorsa ve ``compute`` istenmişse aynı montaj yanıttan
    kurulur (``hrma.export.assembly_envelope``). Hesap yalnız kütlesi çizilen
    parçalardan gelen motorda yapılır ve tartılan kütle yayımlananla aynı
    değilse kullanılmaz: başka bir motorun ölçüsü alınmaz.
    """
    eng = results.get('motor') if (motor_type == 'hybrid' and isinstance(
        results.get('motor'), dict)) else results
    if motor_type == 'hybrid':
        blok = _get(eng, 'structural_analysis', 'weight_analysis',
                    'drawn_assembly')
        cizildi = isinstance(blok, dict) and blok.get('status') == 'drawn'
        kutle = _num(_get(blok, 'dry_mass_kg'))
    elif motor_type == 'solid':
        blok = _get(eng, 'design_summary', 'masses', 'inert_breakdown')
        cizildi = (isinstance(blok, dict)
                   and blok.get('source') == 'drawn_assembly')
        kutle = _num(_get(blok, 'total_kg'))
    else:
        blok, kutle = None, None
        cizildi = isinstance(_get(eng, 'component_sizing', 'component_masses'),
                             dict)
    if isinstance(blok, dict) and _num(blok.get('envelope_diameter_mm')) \
            and _num(blok.get('aft_end_mm')) is not None \
            and (not compute or motor_type == 'liquid'
                 or _num(blok.get('propellant_cg_mm')) is not None):
        return dict(blok, status='published')
    if not (compute and cizildi):
        return None
    from hrma.export.assembly_envelope import computed_stations
    q = computed_stations(eng, motor_type)
    if q['status'] == 'computed' and kutle is not None and abs(
            q['drawn_dry_mass_kg'] - kutle) > CG_MASS_REL_TOL * kutle:
        return {'status': 'not_evaluated',
                'reason': 'the reassembled motor does not weigh what this '
                          'engine result publishes'}
    return q


DRAWN_ENVELOPE_SOURCE = (
    'widest part of the complete motor as drawn (part %s; flanges and '
    'manifolds included), larger than %s')


ENGINE_STATION_SOURCE = (
    'centre of gravity of the complete motor as drawn (every part volume x '
    'density, hrma.export.assembly_mass), measured from the nozzle exit')


def _apply_drawn_stations(vehicle: Dict[str, Any],
                          st: Optional[Dict[str, Any]]) -> None:
    """Çizilen montajın en geniş çapını ve ağırlık merkezini araca yazar.

    Ağırlık merkezi ``engine_stations``tadır; kütle yerleşimi
    (:func:`mass_layout`) motoru oraya koyar. Sıvıda montaj, turbopomba ve
    besleme hattını çizmez: motorun bütün kuru kütlesi çizilen parçaların
    ağırlık merkezinde sayılır.
    """
    vehicle['engine_stations'] = None
    if not isinstance(st, dict) or st.get('status') == 'not_evaluated':
        return
    cap = _num(st.get('envelope_diameter_mm'))
    od = _num(vehicle.get('engine_od_m'))
    if cap is not None and cap > 0.0 and (od is None or cap / 1000.0 > od):
        vehicle['engine_od_m'] = cap / 1000.0
        vehicle['engine_od_unit_source'] = DRAWN_ENVELOPE_SOURCE % (
            st.get('envelope_part') or '?', vehicle.get('engine_od_unit_source'))
    kic, g = _num(st.get('aft_end_mm')), _num(st.get('center_of_gravity_mm'))
    if kic is None or g is None or not 0.0 <= kic - g:
        return
    boy = _num(vehicle.get('engine_length_m'))
    if boy is not None and (kic - g) / 1000.0 > boy:
        return                  # ağırlık merkezi yayımlanan boyun dışında
    t = _num(st.get('propellant_cg_mm'))
    vehicle['engine_stations'] = {
        'dry_cg_from_tail_m': (kic - g) / 1000.0,
        'grain_cg_from_tail_m': (None if t is None or not 0.0 <= kic - t
                                 else (kic - t) / 1000.0),
        'source': ENGINE_STATION_SOURCE}


def _ilk_sayi(kd: Dict, *anahtarlar: str) -> Optional[float]:
    """``kd`` içinde ilk SONLU sayı olan anahtarın değeri (yoksa None)."""
    for anahtar in anahtarlar:
        deger = _num(kd.get(anahtar))
        if deger is not None:
            return deger
    return None


def _length_m(node: Any, key: str) -> Tuple[Optional[float], str]:
    """Uzunluğu ÜRETİCİNİN BEYANINDAN metreye çöz (P15B2-03).

    Tek birim otoritesi ``hrma.export.motor_geometry.resolve_length_m``tir
    (CLAUDE.md kural #11): normalize ``motor_geometry`` bloğu > ``length_units``
    beyanı > iki-okuma bant kuralı. Burada ikinci bir sezgi YAZILMAZ.

    Döner: ``(metre veya None, kaynak etiketi)``. Otorite yüklenemezse
    ``(None, 'unit_authority_unavailable')`` döner — sessizce bir birim
    varsayılmaz (fail-closed).
    """
    if not isinstance(node, dict):
        return None, 'missing'
    try:
        from hrma.export.motor_geometry import resolve_length_m
    except Exception:                       # pragma: no cover - kurulum arızası
        return None, 'unit_authority_unavailable'
    return resolve_length_m(node, key)


def _curve(time: Any, thrust: Any) -> Optional[Dict[str, List[float]]]:
    """(time, thrust) dizilerinden temiz bir itki eğrisi kur ya da ``None``.

    Kurallar: her iki dizi liste/tuple, eşit uzunlukta ve >= 2 nokta olmalı;
    elemanlar sonlu sayıya çevrilebilmeli. Tek nokta veya bozuk dizi -> None
    (6-DOF paneli >3 nokta arıyor; burada asgari geçerlilik denetlenir).
    """
    if not isinstance(time, (list, tuple)) or not isinstance(thrust, (list, tuple)):
        return None
    if len(time) != len(thrust) or len(time) < 2:
        return None
    t_out: List[float] = []
    f_out: List[float] = []
    for t, f in zip(time, thrust):
        tv = _num(t)
        fv = _num(f)
        if tv is None or fv is None:
            return None
        t_out.append(tv)
        f_out.append(fv)
    return {'time': t_out, 'thrust': f_out}


#: Hibrit atıl kütlesi için tarihsel başparmak kuralı (kuru kütle ≈ oran ×
#: propelan). TEK TANIM NOKTASI (kural #11): hem künye metni hem de künyenin
#: sayıyla tutup tutmadığını sınayan dal buradan okur — ikisi ayrı yazılırsa
#: künye sayıdan yeniden kopar (ÖH defter P4B3-19).
HYBRID_INERT_RULE_OF_THUMB_RATIO = 0.25
#: Künyenin "oran kuralı geçerli" sayılması için gereken bağıl yakınlık.
_RULE_OF_THUMB_REL_TOL = 1e-6


def _single_item(key: str, mass: Optional[float]) -> List[Dict[str, Any]]:
    """Tek kalemli atıl kütle listesi (kütle yoksa boş liste)."""
    return [] if mass is None else [{'key': key, 'mass_kg': float(mass)}]


def _tank_entry(key: str, d_m: Optional[float], l_m: Optional[float],
                v_m3: Optional[float],
                pressure_vessel: Any = None,
                head_type: Any = None,
                profile_rz_mm: Any = None) -> Optional[Dict[str, Any]]:
    """Tank kaydı; çap ya da boy yoksa ``None`` (uydurulmaz).

    V307/UÇUŞ-GÖVDE: ``diameter_m`` / ``length_m`` tankın İÇ ölçüleridir
    (motorun boyutlandırma modeli: düz kapaklı dik silindir, V = π/4·D²·L).
    Kabuk kalınlıkları motorun AYNI tank için yayımladığı basınçlı kap
    bloğundan (``hrma.analysis.pressure_vessel``; birim alan adında, mm)
    okunur: ``wall_thickness_m`` (silindir cidarı) ve
    ``end_closure_thickness_m`` (baş / kapak). Yayımlanmamışsa ``None``
    (uydurulmaz); gövde türetimi o durumu adıyla söyler.

    3.1.0 A1 (CV-9): motor başlık tipini yayımlıyorsa (``head_type``)
    ``length_m`` boşluğun uçtan uca iç boyudur ve düz olmayan başlıkta
    kayıt iç profili de taşır (``inner_profile_rz_m``, (r, z) m; aynı
    meridyen ``tank_mass_properties.TankMeridian``): dizilim, sıvı sütununun
    ağırlık merkezi ve çalkantı aynı eğriyi okur. Düz başlıkta alan yoktur.
    """
    if d_m is None or l_m is None or d_m <= 0.0 or l_m <= 0.0:
        return None
    pv = pressure_vessel if isinstance(pressure_vessel, dict) else {}
    cidar = _mm_to_m(pv.get('wall_thickness_used_mm'))
    bas = _mm_to_m(pv.get('head_thickness_available_mm'))
    kayit = {'key': key, 'diameter_m': float(d_m), 'length_m': float(l_m),
             'volume_m3': (float(v_m3) if v_m3 is not None and v_m3 > 0.0
                           else None),
             'wall_thickness_m': (cidar if cidar is not None and cidar > 0.0
                                  else None),
             'end_closure_thickness_m': (bas if bas is not None and bas > 0.0
                                         else None)}
    profil = tank_inner_profile_m(head_type, float(d_m), float(l_m),
                                  profile_rz_mm)
    if profil is not None:
        kayit['head_type'] = head_type
        kayit['inner_profile_rz_m'] = profil
    return kayit


def tank_inner_profile_m(head_type: Any, d_m: float, l_m: float,
                         profile_rz_mm: Any = None):
    """Motorun tank başlığından iç profil [(r, z), m] ya da ``None`` (düz /
    başlık tipi yayımlanmamış / tanınmayan). Yeni geometri kurulmaz."""
    from hrma.analysis import tank_mass_properties as _tmp
    if head_type == _tmp.HEAD_PROFILE:
        try:
            p = _tmp.profil_dogrula(profile_rz_mm)
        except ValueError:
            return None
        return [[float(r) / 1000.0, float(z - p[0, 1]) / 1000.0]
                for r, z in p]
    k = _tmp.HEAD_DEPTH_TO_RADIUS.get(head_type) if isinstance(
        head_type, str) else None
    if not k:
        return None
    r = 0.5 * d_m
    try:
        m = _tmp.TankMeridian(head_type, r, l_m - 2.0 * k * r, 1.0, 1.0)
    except ValueError:
        return None
    return [list(q) for q in m.inner_profile_rz()]


def _liquid_tank_diameter_m(blok: Any) -> Optional[float]:
    """Sıvı tankın iç çapı [m]: motorun METRE değeri (mm gidiş-dönüşü yok).

    V307/FS-OTURUM (kalem 2; TEK-TANIM DEVİR 1). Motor tank çapını metrede
    hesaplar (D) ve kartta ``dimensions.diameter`` = D·1000 [mm] yayımlar;
    çalkantı kartı aynı tankı ``slosh.radius`` = D/2 [m] ile yayımlar
    (ikiye bölme kayan noktada tamdır: 2·r = D bit-aynı). Kayıt eskiden
    (D·1000)/1000 ile kuruluyordu; ölçüldü (200 000 rastgele tasarım,
    docs/scofield/raw/OH/V307/fs-oturum/mm_gidis_donus.py): %2,2'sinde D'den
    1 ulp farklı → çalkantı tablosunun R'si motorunkinden son bitte ayrışır.

    Yarıçap yalnız yayımlanan mm sayısını BİT BİT yeniden üretiyorsa
    (2·r·1000 == dimensions.diameter, motorun kendi işlem sırası) kullanılır:
    o zaman mm alanının üretildiği metre değeri odur. Yarıçap yoksa
    (çalkantı hesaplanmadı) ya da mm alanını üretmiyorsa kayıt kartın mm
    alanından kurulur (bugünkü yol; uydurma ya da tolerans yok).
    """
    dim = _get(blok, 'dimensions') or {}
    d_mm_ham = _num(dim.get('diameter'))
    d_mm = _mm_to_m(dim.get('diameter'))
    r = _num(_get(blok, 'slosh', 'radius'))
    if (r is not None and r > 0.0 and d_mm_ham is not None
            and 2.0 * r * 1000.0 == d_mm_ham):
        return 2.0 * r
    return d_mm


def _liquid_tanks(results: Dict) -> Optional[List[Dict[str, Any]]]:
    """Sıvı motorun itici tankları (mm / litre adıyla beyanlı alanlardan).

    Tank bloğu hiç yoksa ``None`` (bilinmiyor); varsa okunabilen tanklar.
    """
    pt = results.get('propellant_tanks')
    if not isinstance(pt, dict):
        return None
    out = []
    for key in ('oxidizer_tank', 'fuel_tank'):
        dim = _get(pt, key, 'dimensions') or {}
        hacim_l = _num(dim.get('volume'))           # litre (adıyla)
        kayit = _tank_entry(key, _liquid_tank_diameter_m(pt.get(key)),
                            _mm_to_m(dim.get('length')),
                            hacim_l / 1000.0 if hacim_l is not None else None,
                            _get(pt, key, 'pressure_vessel'),
                            dim.get('head_type'), dim.get('profile_rz_mm'))
        if kayit is None:
            return None        # bir tank okunamıyorsa toplam da bilinmez
        out.append(kayit)
    return out


def _hybrid_tanks(eng: Dict) -> Optional[List[Dict[str, Any]]]:
    """Hibrit motorun oksitleyici tankı (``oxidizer_tank_slosh`` geometrisi)."""
    blok = eng.get('oxidizer_tank_slosh')
    if not isinstance(blok, dict):
        return None
    kayit = _tank_entry('oxidizer_tank', _num(blok.get('tank_diameter_m')),
                        _num(blok.get('tank_length_m')),
                        _num(blok.get('tank_volume_m3')),
                        _get(eng, 'oxidizer_tank_pressure_vessel',
                             'pressure_vessel'),
                        blok.get('head_type'))
    return None if kayit is None else [kayit]


def _tank_fields(tanks: Optional[List[Dict[str, Any]]],
                 basis: str) -> Dict[str, Any]:
    """Araç şemasının tank alanları; tank bilinmiyorsa hacim ``None``."""
    if tanks is None:
        return {'propellant_tanks': None, 'propellant_volume_m3': None,
                'propellant_volume_basis': (
                    'the engine result publishes no propellant tank geometry; '
                    'the propellant volume outside the motor case is unknown')}
    hacim = 0.0
    for t in tanks:
        if t['volume_m3'] is None:
            hacim = None
            break
        hacim += t['volume_m3']
    return {'propellant_tanks': tanks, 'propellant_volume_m3': hacim,
            'propellant_volume_basis': basis}


def _hybrid_tank_shell_kg(eng: Dict, inert: Optional[float]
                          ) -> Optional[float]:
    """Motor kuru kütlesinin İÇİNDEKİ oksitleyici tankı kabuğu [kg].

    3.1.0 (A1 karar 2). Motor kabuğu kuru kütlesine ekler ve payı adıyla
    yayımlar; burada yeniden hesaplanmaz, yalnız ayrılır (tankın ağırlık
    merkezi motorun değil tankın ortasındadır). Pay yayımlanmamışsa ya da
    kuru kütleden küçük pozitif bir sayı değilse ``None``: kalem kurulmaz.
    """
    m = _num(_get(eng, 'design_summary', 'key_dimensions',
                  'oxidizer_tank_shell_mass_kg'))
    if m is None or inert is None or not 0.0 < m < inert:
        return None
    return m


def _hybrid_inert_items(inert: Optional[float],
                        tank: Optional[float]) -> List[Dict[str, Any]]:
    """Uçan atıl kütlenin kalemleri; toplamı ``inert`` (çift sayım yok)."""
    if tank is None:
        return _single_item('engine_dry_estimate', inert)
    return [{'key': 'engine_dry_estimate', 'mass_kg': inert - tank},
            {'key': 'tank_structure', 'mass_kg': tank}]


def _hybrid_inert_note(inert: Optional[float], prop: Optional[float],
                       basis: Any) -> Optional[str]:
    """Hibrit atıl kütle künyesini YAYIMLANAN SAYIDAN üret (P4B3-19).

    Eski hâli SABİT bir cümleydi ("estimated as ~0.25 x propellant mass")
    ve motorun gerçek yapısal hesabından gelen değerle çelişiyordu:
    ÖLÇÜLDÜ (3 kN N2O/HTPB) propelan 7,9590 kg, atıl kütle 54,4513 kg,
    künyenin vaadi 1,9897 kg → oran 27,37× (fark +52,462 kg). Cümlenin iki
    yarısı da yanlıştı (ne oran tutuyordu ne de değer bir başparmak
    kuralından geliyordu).

    Yeni sözleşme: oran iddiası YALNIZCA sayı gerçekten o kuralı sağlıyorsa
    yazılır. Sağlamıyorsa künye oran İDDİA ETMEZ; değerin nereden geldiğini
    (motorun ``dry_mass_basis`` künyesi) söyler ve ölçülen oranı bir kural
    gibi değil, bir GÖZLEM olarak bildirir.
    """
    basis_txt = basis.strip() if isinstance(basis, str) and basis.strip() else None
    if inert is None:
        return ('hybrid dry mass not published by the motor model'
                + (' (' + basis_txt + ')' if basis_txt else ''))
    if prop is not None and prop > 0.0:
        beklenen = HYBRID_INERT_RULE_OF_THUMB_RATIO * prop
        if abs(inert - beklenen) <= _RULE_OF_THUMB_REL_TOL * abs(beklenen):
            return (f'estimated as ~{HYBRID_INERT_RULE_OF_THUMB_RATIO:g} x '
                    'propellant mass (hybrid dry mass has no component '
                    'breakdown)')
    note = ('dry mass computed by the motor structural model, NOT the '
            f'{HYBRID_INERT_RULE_OF_THUMB_RATIO:g} rule of thumb')
    if prop is not None and prop > 0.0:
        # V307/ONARIM2-UÇUŞ-ARAÇ (M7-FS-8): oran iki yayımlanan sayının
        # bölümüdür (hesaplanan), ölçülmüş bir değer değil.
        note += f'; computed dry/propellant ratio {inert / prop:.2f}'
    if basis_txt:
        note += '; basis: ' + basis_txt
    return note


def _hybrid_outer_diameter_m(eng: Dict) -> Tuple[Optional[float], str]:
    """Hibrit motorun DIŞ çapı [m] (P4B3-08).

    Şema beyanı (modül başlığı) 'motor dış çapı' diyor ve kardeş katı kol
    gerçekten kasa DIŞ çapını koyuyor (``cad_design.case_design.
    outer_diameter``). Hibrit kol ise ``chamber_diameter``, yani kamara
    DELİĞİNİ yayımlıyordu. ÖLÇÜLDÜ (3 kN N2O/HTPB): yayımlanan 112,214 mm
    ⟷ gerçek dış çap 135,632 mm (iç çap + 2×11,709 mm cidar), −%17,3;
    launch_site.html gövde çapının ALT SINIRINI bu sayıdan kuruyor →
    S_ref %46,1 eksik, apoje +%2,27 iyimser.

    Dış çap yapısal analizden (iç çap + 2×cidar) kurulur. Yapısal blok yoksa
    UYDURULMAZ: kamara çapına düşülür (bugünkü davranış korunur; cidar
    bilinmiyorsa bir kalınlık icat edilmez).
    """
    ca = _get(eng, 'structural_analysis', 'chamber_analysis') or {}
    ic_mm = _num(ca.get('diameter'))                    # mm, İÇ çap
    cidar_mm = _num(ca.get('wall_thickness_used_mm'))
    if ic_mm is None:
        ic_mm = _num(ca.get('inner_diameter_mm'))
    if cidar_mm is None:
        cidar_mm = _num(ca.get('wall_thickness_mm'))
    if ic_mm is not None and cidar_mm is not None and cidar_mm >= 0.0:
        return ((ic_mm + 2.0 * cidar_mm) / 1000.0,
                'structural_analysis.chamber_analysis (mm, declared by name)')
    # P15B2-03: kamara çapına düşerken birim TİPTEN DEĞİL, üreticinin
    # beyanından kazanılır. Kazanılamazsa sayı üretilmez.
    return _length_m(eng, 'chamber_diameter')


#: V306/UÇUŞ-KÜTLE (kalem 1) — uçuşa giren itici bütçesinin künyesi (API).
HYBRID_LOADED_PROPELLANT_BASIS = (
    'LOADED propellant = propellant_mass_total (loaded oxidizer + burned '
    'fuel) + the unburnt fuel grain (fuel_mass_loaded - fuel_mass); the '
    'same number as the motor propellant_mass_loaded_kg (loaded oxidizer + '
    'cast grain). It is the propellant of the motor lift-off mass '
    '(design_summary.key_dimensions.total_mass_kg = dry + loaded).')
PROPELLANT_RESIDUAL_BASIS = (
    'propellant that flies to burnout as dead weight = loaded - consumed '
    '(unburnt fuel grain + oxidizer left in the tank); it is added to the '
    'flight dry mass, so lift-off mass = dry + loaded propellant and burnout '
    'mass = dry + this residual.')
PROPELLANT_RESIDUAL_NONE_BASIS = (
    'loaded and consumed propellant are the same number for this motor: '
    'nothing is left to fly as dead weight.')


def _hybrid_propellant_budget(eng: Dict) -> Dict[str, Any]:
    """Hibrit uçuşun YÜKLÜ itici kütlesi + yanmayan şerit (V306/UÇUŞ-KÜTLE).

    Mühendis turu / V306/HİBRİT-KÜTLE DEVİR 1: uçuş yüklü kütleyi
    ``propellant_mass_total``tan okuyordu (= yüklü oksitleyici + YANAN
    yakıt). Tane şeridi (``fuel_mass_loaded − fuel_mass``) araçla uçar ama
    uçuş kütlesinde yoktu; motorun kalkış kütlesi ile uçuşunki L4'te
    151,47 kg, L5'te 201,81 kg ayrışıyordu.

    Yüklü itici = ``propellant_mass_total`` + şerit. Bu, motorun
    ``propellant_mass_loaded_kg`` alanıyla (yüklü ox + dökülen tane) CEBİRSEL
    OLARAK AYNI sayıdır; toplama bu sırayla yapılır ki şeridi sıfır olan
    motorda (örnek hibrit, d24, L1, HYBRID_BASE) uçuş BİT-AYNI kalsın
    (ölçüldü: HYBRID_BASE'te iki toplam 3,6·10⁻¹⁵ kg ayrışıyor, yalnız
    toplama sırasından). Şerit çözülemiyorsa (alan yok ya da negatif) sayı
    uydurulmaz: yüklü = ``propellant_mass_total`` ve künye bunu adıyla söyler.
    """
    pmt = _num(eng.get('propellant_mass_total'))
    f_yuklu = _num(eng.get('fuel_mass_loaded'))
    f_yanan = _num(eng.get('fuel_mass'))
    serit = None
    if f_yuklu is not None and f_yanan is not None and f_yuklu >= f_yanan:
        serit = f_yuklu - f_yanan
    if pmt is None:
        return {'loaded': None, 'unburnt_fuel': serit, 'basis': None}
    if serit is None:
        return {'loaded': pmt, 'unburnt_fuel': None, 'basis': (
            'propellant_mass_total: this result publishes no unburnt fuel '
            'grain (fuel_mass_loaded / fuel_mass), so none is added')}
    return {'loaded': pmt + serit, 'unburnt_fuel': serit,
            'basis': HYBRID_LOADED_PROPELLANT_BASIS}


def _resolve_name(motor_name: Any, results: Dict, motor_type: str) -> str:
    """Araç adını çöz: açık ad > sonuç sözlüğü > motor tipine göre varsayılan."""
    if isinstance(motor_name, str) and motor_name.strip():
        return motor_name.strip()
    candidates = [
        results.get('motor_name') if isinstance(results, dict) else None,
        _get(results, 'motor', 'motor_name'),
        _get(results, 'motor_geometry', 'motor_name'),
    ]
    for cand in candidates:
        if isinstance(cand, str) and cand.strip():
            return cand.strip()
    return _DEFAULT_NAMES.get(motor_type, 'Motor')


# --- Motor-tipine özel normalize'lar ---------------------------------------

def _normalize_hybrid(results: Dict) -> Dict[str, Any]:
    """Hibrit motor sonucu -> uçan-araç şeması.

    Gerçek alan adları (hrma/engines/hybrid_rocket_engine.py):
      thrust (:997), burn_time (:1041), propellant_mass_total (:1032),
      chamber_diameter (:1013, METRE), design_summary.key_dimensions.
      {dry_mass_estimate_kg (:1242, =0.25*prop TAHMİN),
       total_motor_length_mm (:1240)}.
    ``/calculate`` sonucu {motor: {...}, ...} sarmalar; recompute doğrudan
    derlenmiş dict döndürür — ikisi de desteklenir (unwrap).
    thrust_curve: V306/UÇUŞ-2'den beri ``normalize`` içinde
    ``motor_flight_thrust``tan (motorun kendi eğrisi; N₂O kendinden basınçlı
    tankta boşalma eğrisi). Zaman Çözümlü panelinin ``motor.transient``
    eki uçuşa GİZLİCE girmez.
    """
    eng = results.get('motor') if isinstance(results.get('motor'), dict) else results
    kd = _get(eng, 'design_summary', 'key_dimensions') or {}

    inert = _num(kd.get('dry_mass_estimate_kg'))
    tank_kabuk = _hybrid_tank_shell_kg(eng, inert)
    # V306/UÇUŞ-KÜTLE (kalem 1): aracın itici kütlesi YÜKLÜ iticidir
    # (Fırlatma Sahası kartı: gövde + uçan atıl + itici = kalkış kütlesi =
    # motorun ``total_mass_kg``ı). Eskiden karışık tabanlı
    # ``propellant_mass_total`` (yanmayan şerit yok) basılıyordu. Uçuşta
    # yanan kütle ``flight_thrust.propellant_consumed_kg``, kalan
    # ``flight_thrust.propellant_residual_kg``.
    prop = _hybrid_propellant_budget(eng)['loaded']
    # V306/UÇUŞ-2: eğri ``normalize`` içinde motor_flight_thrust'tan gelir
    # (motorun kendi eğrisi); ``motor.transient`` artık okunmaz.
    curve = None
    od_m, od_kaynak = _envelope_od_m(*_hybrid_outer_diameter_m(eng), kd,
                                     eng)

    return {
        'thrust_curve': curve,
        'thrust': _num(eng.get('thrust')),
        'burn_time': _num(eng.get('burn_time')),
        'propellant_mass': prop,
        'engine_inert_mass': inert,
        'engine_inert_mass_is_estimate': True,
        # P4B3-19: künye SABİT metin değil, yayımlanan sayıdan üretilir.
        'engine_inert_mass_note': _hybrid_inert_note(
            inert, prop, kd.get('dry_mass_basis')),
        'engine_inert_mass_items': _hybrid_inert_items(inert, tank_kabuk),
        # V306/SIVI-KÜTLE şeması: motor kuru kütlesinden çıkarılmış araç
        # kalemi hibrit motor modelinde YOK (sabit aviyonik payı yalnız sıvı
        # modelindeydi) → boş liste, alan her motor türünde aynı şemada.
        'vehicle_items_not_in_engine': [],
        **_tank_fields(_hybrid_tanks(eng),
                       'the oxidizer tank as the hybrid engine sized it '
                       '(oxidizer_tank_slosh.tank_volume_m3: barrel + both '
                       'heads); the fuel grain '
                       'is inside the motor case'),
        # P4B3-08: alanın ADI DIŞ çap; kamara deliği değil (bkz. yardımcı).
        'engine_od_m': od_m,
        'engine_od_unit_source': od_kaynak,
        # V301/FİZİK-2 (kalem 6): THE toplam boy CAD-2'nin tek tanımı
        # (ön kapak + oda + çizilen lüle); yoksa eski kapaksız toplam.
        'engine_length_m': _mm_to_m(_ilk_sayi(
            kd, 'total_motor_length_with_caps_mm',
            'total_motor_length_mm')),
    }


def _normalize_solid(results: Dict) -> Dict[str, Any]:
    """Katı motor sonucu -> uçan-araç şeması.

    Gerçek alan adları (hrma/engines/solid_rocket_engine.py):
      thrust_curve {time, thrust, ...} (:4381, top-level),
      average_thrust (:4357), burn_time (:4356), propellant_mass (:4363),
      design_summary.masses.dry_mass_kg (:4322, propelan HARİÇ),
      design_summary.key_dimensions.total_length_mm (:4306),
      cad_design.case_design.outer_diameter (:2483, MİLİMETRE).
    """
    masses = _get(results, 'design_summary', 'masses') or {}
    kd = _get(results, 'design_summary', 'key_dimensions') or {}
    tc = results.get('thrust_curve') if isinstance(results.get('thrust_curve'), dict) else {}

    # Dış çap: kasa dış çapı (cad_design) tercih; yoksa hazne çapı.
    # P15B2-03: tercih sırası DEĞİŞMEDİ, birim çıkarımı değişti — hazne
    # çapına düşülürken birim artık üreticinin beyanından kazanılır
    # ('solid = mm' tip tablosu ürünün dışındaydı).
    od_mm = _get(results, 'cad_design', 'case_design', 'outer_diameter')
    if od_mm is not None:
        od_m = _mm_to_m(od_mm)
        od_kaynak = 'cad_design.case_design.outer_diameter (mm, declared by name)'
    else:
        od_m, od_kaynak = _length_m(results, 'chamber_diameter')
    od_m, od_kaynak = _envelope_od_m(od_m, od_kaynak, kd, results)

    return {
        'thrust_curve': _curve(tc.get('time'), tc.get('thrust')),
        'thrust': _num(results.get('average_thrust')),
        'burn_time': _num(results.get('burn_time')),
        'propellant_mass': _num(results.get('propellant_mass')),
        'engine_inert_mass': _num(masses.get('dry_mass_kg')),
        'engine_inert_mass_is_estimate': False,
        'engine_inert_mass_note': None,
        'engine_inert_mass_items': _single_item(
            'engine_dry', _num(masses.get('dry_mass_kg'))),
        # V306/SIVI-KÜTLE şeması: katı motor kuru kütlesinden çıkarılmış araç
        # kalemi yok → boş liste (alan her motor türünde aynı şemada).
        'vehicle_items_not_in_engine': [],
        # Katı itici motor KASASININ İÇİNDEDİR (tane): gövdede ayrıca yer
        # kaplamaz; hacmi motor boyuna zaten dahildir.
        'propellant_tanks': [],
        'propellant_volume_m3': 0.0,
        'propellant_volume_basis': (
            'solid propellant is cast inside the motor case; it needs no '
            'volume outside the engine length'),
        'engine_od_m': od_m,
        'engine_od_unit_source': od_kaynak,
        # V301/FİZİK-2 (kalem 6): kapaklı toplam (kasa + çizilen lüle +
        # çizilen ön kapak) — hibritle aynı tanım; yoksa eski toplam.
        'engine_length_m': _mm_to_m(_ilk_sayi(
            kd, 'total_length_with_closure_mm', 'total_length_mm')),
    }


def _liquid_overall_length_m(results: Dict, kd: Dict) -> Optional[float]:
    """Sıvı motorun TOPLAM boyu [m] (P4B3-09).

    Aynı yanıtta İKİ toplam boy yayımlanıyor ve normalize sessizce KISA
    olanı seçiyordu. ÖLÇÜLDÜ (10 kN LOX/RP-1):
      ``design_summary.key_dimensions.overall_length_mm`` = 209,499 mm
          (= kamara + ıraksak; YAKINSAK bölüm DÜŞMÜŞ — motorun kendi
          kaynağında ``cooling['chamber_length'] + nozzle_length*1000``)
      ``component_sizing.component_dimensions.overall_length`` = 0,270858 m
          (= kamara + yakınsak + ıraksak, METRE)
    Fark %+29,29. launch_site.html gövde boyu alt sınırını (boy + 1,0 m) bu
    sayıdan kuruyor, yani kısa değer aracı sistematik olarak kısaltıyordu.

    Seçim kuralı: bileşen boyutlandırmasının TAM toplamı varsa o kullanılır
    (üç bölümü de içerir); yoksa key_dimensions'ın mm değerine düşülür.
    Sayı uydurulmaz — iki kaynak da yoksa ``None``.
    """
    tam_m = _num(_get(results, 'component_sizing', 'component_dimensions',
                      'overall_length'))          # METRE
    kisa_m = _mm_to_m(kd.get('overall_length_mm'))
    if tam_m is not None:
        # Kısa kaynak yoksa da tam kaynak meşrudur; ikisi varsa TAM olan
        # (yakınsak bölümü içeren) seçilir.
        if kisa_m is None or tam_m >= kisa_m:
            return tam_m
    return kisa_m


#: V306/UÇUŞ NR-13 — atıl kütle kaleminin İngilizce adı (künye metni). Ekran
#: metni bu anahtarlarla i18n sözlüğünden gelir (``flight.inertItem.<key>``).
_INERT_ITEM_TEXT_EN = {
    'engine_dry': 'engine dry mass',
    'engine_dry_estimate': 'engine dry mass (estimate)',
    'tank_structure': 'propellant tank dry structure',
    'reserve_propellant': 'loaded-minus-nominal (reserve) propellant',
    # 3.1.0 (T1 taraması, D23A-B372): şişe ve gaz araç kalemidir, motorun
    # kuru kütlesine (itki/ağırlık) girmez ama uçar. Hibrit aynı adı kullanır.
    'pressurant_bottle': 'pressurant bottle',
    'pressurant_gas': 'pressurant gas',
}


#: V306/SIVI-KÜTLE (M-SIVI-1) — motor kuru kütlesinde OLMAYAN araç
#: kalemlerinin İngilizce adı (künye metni). Kalem listesi motorun kendi
#: beyanından okunur (``component_sizing.not_in_engine_dry_mass``); ekran
#: metni i18n sözlüğünden (``flight.vehicleItem.<key>``).
_VEHICLE_ITEM_TEXT_EN = {
    'controls_avionics':
        'controls / avionics (controller box, harness, sensors)',
    # Yalnız hesaplanamadığında (tank basıncı ya da gaz yayımlanmadı).
    'pressurant_bottle': 'pressurant bottle and gas',
}
#: Künyenin araç kalemi eki (Fırlatma Sahası künyesi; TR karşılığı
#: ``i18n_charts.js`` sözlüğünde).
VEHICLE_ITEMS_NOT_IN_ENGINE_NOTE = (
    '; not in the engine dry mass: {items}, a vehicle item HRMA does not '
    'estimate - include it in the airframe dry mass')


def _liquid_pressurant(results: Dict) -> Tuple[List[Dict[str, Any]], bool]:
    """(şişe ve gaz kalemleri, sayılamadı mı) — tanım ``design_space.
    mass_items.pressurant`` (tek yer; motor araması da onu okur).

    Tankı itici kendi buharıyla basınçlanan motorda şişe yoktur: ([], False).
    Tank bloğu olmayan sonuçta (eski kayıt) kalem de iddia da kurulmaz.
    """
    if not isinstance(results.get('propellant_tanks'), dict):
        return [], False
    from hrma.design_space.mass_items import pressurant
    kalemler, eksik = pressurant(results)
    return ([{'key': k['key'], 'mass_kg': float(k['mass_kg'])}
             for k in kalemler], bool(eksik))


def _liquid_vehicle_items(results: Dict) -> List[Dict[str, Any]]:
    """Motor kuru kütlesinde OLMAYAN araç kalemleri (V306/SIVI-KÜTLE).

    Motor sonucu ``component_sizing.not_in_engine_dry_mass`` listesini
    yayımlıyorsa (bugünkü sıvı motor: kumanda / aviyonik) kalemler adıyla
    döner; kütlesi yoktur (``None``: HRMA tahmin etmez, kullanıcı aracın
    kuru kütlesine ekler). Liste yoksa (eski sonuç) boş: kalem uydurulmaz.
    """
    liste = _get(results, 'component_sizing', 'not_in_engine_dry_mass')
    disarida = ([] if not isinstance(liste, list) else
                [{'key': k['key'], 'mass_kg': None}
                 for k in liste if isinstance(k, dict)
                 and k.get('key') in _VEHICLE_ITEM_TEXT_EN])
    if _liquid_pressurant(results)[1]:
        disarida.append({'key': 'pressurant_bottle', 'mass_kg': None})
    return disarida


def _liquid_inert_items(results: Dict,
                        engine_dry: Optional[float]) -> List[Dict[str, Any]]:
    """Sıvı motorun uçan atıl kütle KALEMLERİ (V306/UÇUŞ NR-13).

    :func:`_liquid_inert_mass` toplamı ve künyesi bu listeden kurulur; aynı
    liste araç şemasında ``engine_inert_mass_items`` olarak yayımlanır, yani
    ekrandaki kalem satırı ile toplam TEK hesaptan gelir. Alan yoksa kalem
    eklenmez (sayı uydurulmaz).
    """
    if engine_dry is None:
        return []
    ss = _get(results, 'propellant_tanks', 'system_summary') or {}
    tank = _num(ss.get('total_tank_mass'))
    yuklenen = _num(ss.get('total_propellant_mass'))
    nominal = _num(ss.get('total_propellant_mass_nominal'))
    kalemler = [{'key': 'engine_dry', 'mass_kg': float(engine_dry)}]
    if tank is not None and tank > 0.0:
        kalemler.append({'key': 'tank_structure', 'mass_kg': float(tank)})
    kalemler += _liquid_pressurant(results)[0]
    if yuklenen is not None and nominal is not None and yuklenen > nominal:
        kalemler.append({'key': 'reserve_propellant',
                         'mass_kg': float(yuklenen - nominal)})
    return kalemler


def _liquid_inert_mass(results: Dict,
                       engine_dry: Optional[float]
                       ) -> Tuple[Optional[float], Optional[str]]:
    """Sıvı motorun UÇAN atıl kütlesi [kg] + künyesi (P4B3-20).

    Eski hâli motorun kuru kütlesini "tahmin değil / not yok" damgasıyla
    yayımlıyordu. ÖLÇÜLDÜ (10 kN LOX/RP-1): atıl kütle 43,503 kg iken
    ``propellant_tanks.system_summary.total_tank_mass`` = 77,955 kg (motor
    atıl kütlesinin 1,79 KATI) şemada hiç yoktu; yüklenen ⟷ nominal propelan
    farkı 153,793 kg da yoktu → 231,7 kg gerçek uçan kütle hiçbir alanda
    görünmüyordu.

    ÇİFT-SAYIM (TUZAK2) yasağı EKSİK sayımı meşrulaştırmaz: 6-DOF kuru
    kütlesi ``airframe_dry_mass + engine_inert_mass``tır ve tank yapısı iki
    toplamın da dışında kalırsa uçmayan bir araç çözülür. Tank KURU yapısı
    ve YANMAYAN (rezerv) propelan uçuş boyunca ölü ağırlıktır; ikisi de
    ``propellant_mass``ın (nominal yanan kütle) dışındadır, yani eklemek
    çift sayım DEĞİLDİR.

    Sayı uydurulmaz: alan yoksa eklenmez ve künye neyin DIŞARIDA kaldığını
    söyler (fail-closed künye).
    """
    if engine_dry is None:
        return None, ('engine dry mass not published by the motor model; '
                      'tank structure and residual propellant are therefore '
                      'not accounted for either')
    # V306/UÇUŞ NR-13: toplam ve künye, yayımlanan KALEM listesinden
    # (sıra ve toplama sırası eskisiyle aynı: kuru + tank + rezerv).
    toplam = 0.0
    parcalar = []
    for kalem in _liquid_inert_items(results, engine_dry):
        toplam += kalem['mass_kg']
        parcalar.append(f"{_INERT_ITEM_TEXT_EN[kalem['key']]} "
                        f"{kalem['mass_kg']:.3f} kg")

    # V306/SIVI-KÜTLE (M-SIVI-1): motor kuru kütlesinden çıkan araç kalemi
    # künyede ADIYLA durur (sessizce kaybolmaz, iki kez sayılmaz).
    arac = [_VEHICLE_ITEM_TEXT_EN[k['key']]
            for k in _liquid_vehicle_items(results)]
    ek = (VEHICLE_ITEMS_NOT_IN_ENGINE_NOTE.format(items=', '.join(arac))
          if arac else '')
    if len(parcalar) == 1:
        return toplam, ('engine dry mass only: this result publishes no '
                        'propellant tank mass, so tank structure and any '
                        'residual propellant are NOT included' + ek)
    return toplam, ('flying inert mass = ' + ' + '.join(parcalar)
                    + '; the nominal burned propellant is reported separately '
                      '(no double counting)' + ek)


def _normalize_liquid(results: Dict) -> Dict[str, Any]:
    """Sıvı motor sonucu -> uçan-araç şeması.

    Gerçek alan adları (hrma/engines/liquid_rocket_engine.py):
      thrust (:3625), burn_time (:3702), design_summary.masses.
      propellant_mass_kg (:3770, = mdot_total*burn_time),
      chamber_diameter (:3658, MİLİMETRE),
      design_summary.key_dimensions.overall_length_mm (:3763).

    engine_inert_mass: TAM motor kuru kütlesi
    ``design_summary.masses.engine_mass_kg`` (= component_sizing.
    total_dry_mass = chamber+nozzle+injector+turbopump+feed; V306/SIVI-KÜTLE:
    kumanda / aviyonik motor kütlesinde değil, ``vehicle_items_not_in_engine``
    kalemi olarak adıyla taşınır).
    NOT (spec sapması, gerekçeli): spec ``feed_system.total_mass`` (:1225)
    diyordu; ancak o değer YALNIZCA feed_lines+turbopump (:4316), yani tam
    kuru kütlenin ALT KÜMESİ. Uçan araç için komple motor atıl kütlesi
    gerekir. Her iki değer de propelan hariç (çift-sayım güvenli); engine_mass_kg
    fiziksel olarak doğru olan. feed_system.total_mass yalnız son çare fallback.
    """
    masses = _get(results, 'design_summary', 'masses') or {}
    kd = _get(results, 'design_summary', 'key_dimensions') or {}

    prop = _num(masses.get('propellant_mass_kg'))
    if prop is None:
        mdot = _num(results.get('total_mass_flow'))
        bt = _num(results.get('burn_time'))
        if mdot is not None and bt is not None:
            prop = mdot * bt

    inert = _num(masses.get('engine_mass_kg'))
    if inert is None:
        inert = _num(results.get('engine_mass_estimate'))
    # V306/UÇUŞ-3 (SIVI-SOĞUTMA DEVİR): ``feed_system.total_mass`` yedeği
    # SÖKÜLDÜ. O değer yalnız besleme hattı + turbopompadır (tam kuru
    # kütlenin alt kümesi); motor kütlesi yayımlanmadığında araç onunla
    # EKSİK kütleyle uçabiliyordu. Kütle yoksa atıl kütle ``None`` kalır ve
    # :func:`vehicle_build_refusal` aracı kurdurmaz.
    inert_items = _liquid_inert_items(results, inert)
    inert, inert_note = _liquid_inert_mass(results, inert)
    # V301/FİZİK-2 (kalem 6): kamara terimi ÇİZİLEN dış çap (delik + 2 ×
    # CAD cidarı); çözülemezse eski iç çap okuması adıyla kalır.
    kamara_od, kamara_kaynak = _drawn_chamber_outer_od_m(results)
    if kamara_od is None:
        kamara_od, kamara_kaynak = _length_m(results, 'chamber_diameter')
    od_m, od_kaynak = _envelope_od_m(kamara_od, kamara_kaynak, kd, results)

    # V307/SIVI-ORTAM: ``thrust`` motorun TASARIM ORTAMINDAKİ itkisidir.
    # Araç yerden kalkar ve itkinin irtifa düzeltmesi deniz seviyesi
    # referansıyla kurulur (``motor_flight_thrust``: thrust_sl_N + 1,01325
    # bar). Tasarım ortamı deniz seviyesi DEĞİLSE aracın itkisi de aynı
    # lülenin deniz seviyesi itkisidir; lüle orada ayrılıyorsa motor o
    # sayıyı yayımlamaz ve araç itkisiz kalır (uç adıyla reddeder: uçuş yok).
    # Deniz seviyesi tasarımında iki sayı aynıdır (satır eskisiyle aynı).
    itki = _num(results.get('thrust'))
    _ortam = results.get('design_ambient')
    if isinstance(_ortam, dict) and _ortam.get('is_sea_level') is False:
        itki = _num(_get(results, 'design_summary', 'performance',
                         'thrust_sl_N'))

    return {
        # Kararlı sonuç itki eğrisi taşımaz (transient sıvıda modellenmiyor).
        'thrust_curve': None,
        'thrust': itki,
        'burn_time': _num(results.get('burn_time')),
        'propellant_mass': prop,
        # P4B3-20: uçan atıl kütle tankları ve artık propelanı İÇERİR;
        # içeremediğinde bunu künyede SÖYLER.
        'engine_inert_mass': inert,
        'engine_inert_mass_is_estimate': False,
        'engine_inert_mass_note': inert_note,
        'engine_inert_mass_items': inert_items,
        # V306/SIVI-KÜTLE (M-SIVI-1): motor kuru kütlesinde olmayan araç
        # kalemleri (kütlesiz, adıyla; toplamın DIŞINDA).
        'vehicle_items_not_in_engine': _liquid_vehicle_items(results),
        # P15B2-03: birim TİPTEN değil, üreticinin beyanından kazanılır.
        'engine_od_m': od_m,
        'engine_od_unit_source': od_kaynak,
        # P4B3-09: aynı yanıttaki İKİ toplam boydan TAM olanı seçilir.
        # V301/FİZİK-2 (kalem 6): kapaklı toplam (çizilen düz kapak +
        # kamara + yakınsak + ıraksak) — hibrit/katıyla aynı tanım.
        'engine_length_m': (
            _mm_to_m(kd.get('overall_length_with_closure_mm'))
            if _num(kd.get('overall_length_with_closure_mm'))
            is not None else _liquid_overall_length_m(results, kd)),
        **_tank_fields(_liquid_tanks(results),
                       'the oxidizer and fuel tanks as the liquid engine sized '
                       'them (propellant_tanks.*.dimensions.volume: barrel + '
                       'both heads, loaded propellant + ullage)'),
    }


_NORMALIZERS = {
    'hybrid': _normalize_hybrid,
    'solid': _normalize_solid,
    'liquid': _normalize_liquid,
}


# --- Uçuşa giren itki: TEK KAYNAK (V306/UÇUŞ-2) -------------------------------
#
# Mühendis turu (2 Kas): aynı hibrit motor Yörünge panelinde F×t sabit
# itkiyle (form tasarım noktası, impuls 283 500 N·s), 6-DOF'ta ise Zaman
# Çözümlü paneli koşulmuş mu koşulmamış mı ona göre başka bir eğriyle uçuyordu
# (M-HIBRIT-1/-17/-24: 1 773 m ⟷ 1 540 m ⟷ 1 350 m, aynı girdi). 6-DOF ve
# Yörünge'nin itkiyi irtifaya göre düzeltip düzeltmemesi de farklıydı
# (M-SIVI-18, M-HIBRIT-34). Kural artık tek yerde: motor sonucunun KENDİSİNDEN
# (gizli sayfa durumu olmadan) uçuşa giren itki eğrisi, o eğrinin harcadığı
# itici ve itkinin irtifa düzeltmesi için çıkış alanı + referans basıncı.

#: Motor sonucunun itki eğrisinin hangi ortam basıncında hesaplandığını
#: söyleyen alan (bar). Üç motor da ``nozzle_design.performance.
#: ambient_pressure``ı yayımlıyor (ölçüldü: mühendis turu vakaları, 15/15).
_REFERANS_BASINC_YOLU = ('nozzle_design', 'performance', 'ambient_pressure')
_PA_PER_BAR = 1.0e5


def _referans_basinc_pa(node: Dict) -> Optional[float]:
    p_bar = _num(_get(node, *_REFERANS_BASINC_YOLU))
    # E6: 0 bar (vakumda tasarlanan motor) geçerli bir başvuru basıncıdır;
    # yok sayılırsa itki yerde de vakum değerinde uçar.
    return p_bar * _PA_PER_BAR if (p_bar is not None and p_bar >= 0.0) else None


def _cikis_alani_capdan(d_mm: Optional[float]) -> Optional[float]:
    """A_e = π·(D/2)², D milimetre (alanın ADIYLA beyan ettiği birim)."""
    if d_mm is None or not (d_mm > 0.0):
        return None
    return math.pi * (d_mm / 2000.0) ** 2


def _nozzle_flow_input(motor_type: str, node: Dict, curve: Dict[str, Any],
                       pressure_bar: Any, p_ref_pa: Optional[float]
                       ) -> Optional[Dict[str, Any]]:
    """Ayrılan lülenin uçuş girdisi (3.1.0, Z4/K1) ya da None.

    Yalnız akışın yerde (deniz seviyesinde ya da motorun referans ortamında)
    ayrıldığı motorda döner; ayrılmayan motorun uçuş yükü değişmez. Sayılar
    motorun kendi yanıtındandır: oda basıncı eğrisi, lüle üssü (katıda
    ``thermochemistry.nozzle.gamma_nozzle`` ve ``cf_anchor``, hibritte
    ``gamma`` ve ıraksama verimi), genişleme oranı.
    """
    from hrma.analysis.trajectory_analysis import NozzleFlowThrust
    if not isinstance(pressure_bar, (list, tuple)) \
            or len(pressure_bar) != len(curve['time']) or p_ref_pa is None:
        return None
    pc = [_num(p) for p in pressure_bar]
    if any(p is None or p < 0.0 for p in pc):
        return None
    if motor_type == 'solid':
        lule = _get(node, 'thermochemistry', 'nozzle') or {}
        gamma = _num(lule.get('gamma_nozzle')) or _num(node.get('gamma'))
        carpan = _num(lule.get('cf_anchor')) or 1.0
    else:
        gamma = _num(node.get('gamma'))
        carpan = _num(_get(node, 'nozzle_angles',
                           'divergence_efficiency')) or 1.0
    eps = _num(node.get('expansion_ratio'))
    if gamma is None or not (1.0 < gamma < 2.0) or eps is None or eps <= 1.0:
        return None
    akis = {'chamber_pressure_pa': [p * _PA_PER_BAR for p in pc],
            'gamma': gamma, 'expansion_ratio': eps,
            'momentum_factor': carpan,
            'separation_pressure_ratio': float(SUMMERFIELD_FACTOR_DEFAULT)}
    m = NozzleFlowThrust(curve['time'], curve['thrust'], akis, 1.0, 0.0)
    p_yer = max(float(p_ref_pa), P_SEA_LEVEL_PA)
    ayrik = any(f > 0.0 and pe < m.k * p_yer
                for f, pe in zip(curve['thrust'], m.pe))
    return akis if ayrik else None


def _vacuum_thrust_curve(out: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Ekli akışın VAKUM itkisi ``{'time', 'thrust'}`` ya da None (3.1.0).

    Uçuşun kullandığı aynı itkinin p_a = 0 hâli: yerde ayrılmayan noktada
    F_ref + p_ref·A_e, yerde ayrılan noktada motorun kendi vakum itkisi
    (``NozzleFlowThrust.F_vac``). Çıkış alanı ya da referans basıncı
    bilinmiyorsa yayımlanmaz.
    """
    ae, p_ref = out['nozzle_exit_area_m2'], out['thrust_reference_pressure_pa']
    if ae is None or p_ref is None:
        return None
    tc = out['thrust_curve']
    if tc is None:
        if out['thrust'] is None or out['burn_time'] is None:
            return None
        f = float(out['thrust']) + p_ref * ae
        return {'time': [0.0, float(out['burn_time'])], 'thrust': [f, f]}
    if tc.get('nozzle_flow') is not None:
        from hrma.analysis.trajectory_analysis import NozzleFlowThrust
        n = NozzleFlowThrust(tc['time'], tc['thrust'], tc['nozzle_flow'],
                             ae, p_ref)
        return {'time': list(tc['time']), 'thrust': n.F_vac.tolist()}
    return {'time': list(tc['time']),
            'thrust': [f + p_ref * ae if f > 0.0 else f
                       for f in tc['thrust']]}


def motor_flight_thrust(motor_type: str, results: Dict) -> Dict[str, Any]:
    """Uçuşa giren itki — Yörünge, 6-DOF ve Fırlatma Sahası için TEK kural.

    Dönüş:
      thrust_curve        {time, thrust} | None (None → sabit itki)
      thrust, burn_time   sabit itki kipinde uçan değerler (eğri varsa künye)
      curve_source        'motor_regulated' | 'motor_blowdown' |
                          'motor_thrust_curve' | 'motor_constant' | None
      total_impulse_ns    uçan itkinin impulsu (eğri: çözücülerin okuduğu
                          normalize_thrust_curve integrali; sabit: F·t_b)
      motor_published_impulse_ns  eğri kipinde motorun kendi yayımladığı
                          impuls (uçandan farklıysa ikisi yan yana)
      propellant_consumed_kg  bu itkinin harcadığı itici (6-DOF/Yörünge
                          ``propellant_mass``ı budur)
      propellant_loaded_kg    yüklenen itici (kalkış kütlesine girer)
      vacuum_thrust_curve  ekli akışın vakum itkisi {time, thrust} | None
                          (yörünge hesabı bunu okur; :func:`_vacuum_thrust_curve`)
      nozzle_exit_area_m2, thrust_reference_pressure_pa, nozzle_exit_area_source
                          itkinin irtifa düzeltmesi F(h) = F_ref + (p_ref −
                          p_a(h))·A_e için (yoksa None; uç bunu beyan eder)

    HİBRİT: N₂O kendinden basınçlı (P_sat) tankta motor boşalma çözümünü
    yayımlıyorsa (``tank_blowdown.status == 'modelled'``, ``feed_mode ==
    'blowdown'``) uçuş O eğriyle uçar: tank basıncı düşerken itki de düşer ve
    tankta kalan oksitleyici (``propellant_consumed_kg`` < yüklenen) araçla
    birlikte uçar. Aksi hâlde (regüle/kullanıcı tank basıncı) motorun
    zaman-adımlı regüle eğrisi ``thrust_curve`` uçar (∫F dt =
    ``total_impulse``; itici ``propellant_mass_total``, motorun kendi
    yayımladığı tasarım çifti). Zaman Çözümlü panelinin eğrisi burada
    KULLANILMAZ: o, kullanıcının ayrıca seçtiği bir kiptir.
    Çıkış alanı: ``altitude_performance.nozzle_loss_model.exit_area_m2`` —
    motorun yayımladığı vakum itkisini (``thrust_vacuum_n``) deniz seviyesi
    itkisine bağlayan alan (uç noktalar motorla bit düzeyinde tutar).

    KATI: motorun itki eğrisi ``thrust_curve`` (∫F dt = ``total_impulse``),
    itici ``propellant_mass``; A_e ``exit_diameter`` (mm) çapından.
    SIVI: kararlı motor, sabit deniz seviyesi itkisi
    ``design_summary.performance.thrust_sl_N``; A_e ``exit_diameter_mm``den.
    """
    mt = (motor_type or '').strip().lower()
    out: Dict[str, Any] = {
        'thrust_curve': None, 'thrust': None, 'burn_time': None,
        'curve_source': None, 'total_impulse_ns': None,
        'motor_published_impulse_ns': None,
        'propellant_consumed_kg': None, 'propellant_loaded_kg': None,
        'nozzle_exit_area_m2': None, 'thrust_reference_pressure_pa': None,
        'nozzle_exit_area_source': None,
        # V306/UÇUŞ-KÜTLE (kalem 1): yanma sonunda araçla uçan itici
        # (yüklü − harcanan). Tüketiciler (Yörünge, 6-DOF, Fırlatma Sahası,
        # tarama) bunu kuru kütleye ekler; kalkış = kuru + yüklü.
        'propellant_residual_kg': None, 'propellant_residual_basis': None,
    }
    if not isinstance(results, dict):
        return out
    basinc = None      # uçan eğrinin oda basıncı [bar] (katı, hibrit)
    if mt == 'hybrid':
        eng = (results.get('motor') if isinstance(results.get('motor'), dict)
               else results)
        # V306/UÇUŞ-KÜTLE (kalem 1, S1): yüklü = propellant_mass_total +
        # yanmayan tane şeridi (= motorun propellant_mass_loaded_kg'ı).
        butce = _hybrid_propellant_budget(eng)
        pmt = _num(eng.get('propellant_mass_total'))
        loaded = butce['loaded']
        out['propellant_loaded_kg'] = loaded
        out['propellant_loaded_basis'] = butce['basis']
        out['unburnt_fuel_kg'] = butce['unburnt_fuel']
        # Regüle kipte yanan kütle motorun TESLİM bütçesinin kütlesidir:
        # ``isp_delivered_avg_s`` = total_impulse / (propellant_mass_total ·
        # g0) (motorun künyesi); uçuşun Isp'si o sayıdır (tek sayı). Eğrinin
        # ∫ṁ dt'si (``propellant_mass_consumed_kg``) bundan %0,06 ayrışır
        # (ölçüldü L3: 118,10409 ⟷ 118,17560 kg) — motor tarafının iki
        # sayısı, RAPOR DEVİR; uçuş motorun beyanlı bütçesini uçurur.
        harcanan_r = pmt
        out['thrust'] = _num(eng.get('thrust'))
        out['burn_time'] = _num(eng.get('burn_time'))
        tb = eng.get('tank_blowdown') if isinstance(
            eng.get('tank_blowdown'), dict) else {}
        egri_b = _curve(tb.get('time_s'), tb.get('thrust_N'))
        harcanan_b = _num(tb.get('propellant_consumed_kg'))
        if (tb.get('status') == 'modelled' and tb.get('feed_mode') == 'blowdown'
                and egri_b is not None and harcanan_b is not None
                and harcanan_b > 0.0):
            basinc = tb.get('chamber_pressure_bar')
            out.update(thrust_curve=egri_b, curve_source='motor_blowdown',
                       total_impulse_ns=_num(tb.get('total_impulse_Ns')),
                       propellant_consumed_kg=harcanan_b,
                       burn_time=float(egri_b['time'][-1]))
        else:
            tc = eng.get('thrust_curve') if isinstance(
                eng.get('thrust_curve'), dict) else {}
            egri = _curve(tc.get('time'), tc.get('thrust'))
            if egri is not None:
                basinc = tc.get('pressure')
                out.update(thrust_curve=egri, curve_source='motor_regulated',
                           total_impulse_ns=_num(eng.get('total_impulse')),
                           propellant_consumed_kg=harcanan_r,
                           burn_time=float(egri['time'][-1]))
            elif out['thrust'] is not None and out['burn_time'] is not None:
                out.update(curve_source='motor_constant',
                           total_impulse_ns=out['thrust'] * out['burn_time'],
                           propellant_consumed_kg=harcanan_r)
        # Kalan = yüklü − harcanan; (pmt − harcanan) + şerit sırasıyla
        # (şeridi sıfır motorda eski tankta-kalan sayısı BİT-AYNI).
        harc = out['propellant_consumed_kg']
        if pmt is not None and harc is not None:
            kalan = pmt - harc
            if butce['unburnt_fuel'] is not None:
                kalan = kalan + butce['unburnt_fuel']
            if kalan >= 0.0:
                out['propellant_residual_kg'] = kalan
                out['propellant_residual_basis'] = PROPELLANT_RESIDUAL_BASIS
            else:
                # Yüklüden çok yanma: bütçe kapanmıyor; sayı uydurulmaz.
                out['propellant_residual_basis'] = (
                    'not published: the consumed propellant exceeds the '
                    'loaded propellant of this result')
        ae = _num(_get(eng, 'altitude_performance', 'nozzle_loss_model',
                       'exit_area_m2'))
        if ae is not None and ae > 0.0:
            out['nozzle_exit_area_m2'] = ae
            out['nozzle_exit_area_source'] = (
                'altitude_performance.nozzle_loss_model.exit_area_m2')
        elif eng.get('uq_mode') is True:
            # V306/UÇUŞ-KÜTLE (kalem 4): parametrik tarama motoru uq_mode'da
            # çözer ve danışma amaçlı irtifa tablosu (nozzle_loss_model)
            # atlanır; tarama yörüngesi itkiyi irtifayla düzeltmiyordu
            # (O/F 6: 604,12 m ⟷ /calculate 603,91 m). Aynı alan motorun
            # lüle geometrisidir: nozzle_loss_model.exit_area_m2 = exit_area
            # = ε·A_t (V306/HİBRİT-MODEL kalem 6, tek çıkış alanı).
            ae_g = _num(eng.get('exit_area'))
            if ae_g is not None and ae_g > 0.0:
                out['nozzle_exit_area_m2'] = ae_g
                out['nozzle_exit_area_source'] = (
                    'exit_area (nozzle geometry, A_e = expansion ratio x '
                    'throat area; the same number nozzle_loss_model.'
                    'exit_area_m2 carries, read here because the advisory '
                    'altitude table is skipped in uq_mode)')
        out['thrust_reference_pressure_pa'] = _referans_basinc_pa(eng)
    elif mt == 'solid':
        tc = results.get('thrust_curve') if isinstance(
            results.get('thrust_curve'), dict) else {}
        egri = _curve(tc.get('time'), tc.get('thrust'))
        prop = _num(results.get('propellant_mass'))
        out.update(propellant_loaded_kg=prop, propellant_consumed_kg=prop,
                   thrust=_num(results.get('average_thrust')),
                   burn_time=_num(results.get('burn_time')))
        if prop is not None:
            out.update(propellant_residual_kg=0.0,
                       propellant_residual_basis=PROPELLANT_RESIDUAL_NONE_BASIS)
        if egri is not None:
            basinc = tc.get('pressure')
            out.update(thrust_curve=egri, curve_source='motor_thrust_curve',
                       total_impulse_ns=_num(results.get('total_impulse')),
                       burn_time=float(egri['time'][-1]))
        out['nozzle_exit_area_m2'] = _cikis_alani_capdan(
            _num(results.get('exit_diameter')))
        if out['nozzle_exit_area_m2'] is not None:
            out['nozzle_exit_area_source'] = 'exit_diameter (mm): pi*(D/2)^2'
        out['thrust_reference_pressure_pa'] = _referans_basinc_pa(results)
    elif mt == 'liquid':
        perf = _get(results, 'design_summary', 'performance') or {}
        masses = _get(results, 'design_summary', 'masses') or {}
        f_sl = _num(perf.get('thrust_sl_N'))
        prop = _num(masses.get('propellant_mass_kg'))
        tb_s = _num(results.get('burn_time'))
        out.update(thrust=f_sl, burn_time=tb_s, propellant_loaded_kg=prop,
                   propellant_consumed_kg=prop)
        if prop is not None:
            # Yedek (yüklenen − nominal) itici uçan atıl kütlede
            # (``engine_inert_mass_items`` 'reserve_propellant'); burada
            # ikinci kez sayılmaz.
            out.update(propellant_residual_kg=0.0,
                       propellant_residual_basis=PROPELLANT_RESIDUAL_NONE_BASIS)
        if f_sl is not None and tb_s is not None:
            out.update(curve_source='motor_constant',
                       total_impulse_ns=f_sl * tb_s)
        d_mm = _num(results.get('exit_diameter_mm'))
        if d_mm is None:
            d_m = _num(results.get('exit_diameter'))
            d_mm = d_m * 1000.0 if d_m is not None else None
        out['nozzle_exit_area_m2'] = _cikis_alani_capdan(d_mm)
        if out['nozzle_exit_area_m2'] is not None:
            out['nozzle_exit_area_source'] = 'exit_diameter_mm: pi*(D/2)^2'
        out['thrust_reference_pressure_pa'] = _referans_basinc_pa(results)
    if out['nozzle_exit_area_m2'] is None:
        out['thrust_reference_pressure_pa'] = None
    elif out['thrust_curve'] is not None and basinc is not None:
        # 3.1.0 (Z4/K1): lüle yerde ayrılıyorsa eğri oda basıncını ve lüle
        # sayılarını da taşır; iki çözücü ayrılmayı her irtifada yeniden
        # değerlendirir (``trajectory_analysis.NozzleFlowThrust``).
        akis = _nozzle_flow_input(
            mt, results if mt == 'solid' else eng, out['thrust_curve'],
            basinc, out['thrust_reference_pressure_pa'])
        if akis is not None:
            out['thrust_curve'] = dict(out['thrust_curve'], nozzle_flow=akis)
    out['vacuum_thrust_curve'] = _vacuum_thrust_curve(out)
    # V306/UÇUŞ-2 — YAYIMLANAN İMPULS UÇAN İMPULSTUR (tek büyüklük, tek sayı).
    # İki çözücü eğriyi ``normalize_thrust_curve`` ile okur (örtük ateşleme
    # kuralı: t[0] > 0 ise başa (0, F[0]) eklenir). ÖLÇÜLDÜ (3 Kas, hibrit
    # N₂O 1000 N / 10 s): motorun boşalma serisi t = 0,05 s'de başlıyor ve
    # ``total_impulse_Ns`` 8 927,44 N·s; uçan eğrinin integrali 8 977,44 N·s.
    # 6-DOF rozeti motorun sayısını, Yörünge künyesi uçanı yazıyordu. Artık
    # ``total_impulse_ns`` uçan eğrinin integralidir; motorun yayımladığı
    # sayı farklıysa ``motor_published_impulse_ns``te ayrıca durur.
    if out['thrust_curve'] is not None:
        from hrma.analysis.trajectory_analysis import (
            TrajectoryInputError, normalize_thrust_curve)
        out['motor_published_impulse_ns'] = out['total_impulse_ns']
        try:
            out['total_impulse_ns'] = float(
                normalize_thrust_curve(out['thrust_curve'])[2])
        except TrajectoryInputError:
            # Bozuk eğri: çözücü onu ADIYLA reddeder; impuls yayımlanmaz.
            out['total_impulse_ns'] = None
    return out


# --- Motor kütlesi yayımlanmadıysa araç KURULMAZ (V306/UÇUŞ-3) ---------------
#
# SIVI-SOĞUTMA (M-SIVI-24) soğutma devresi çözülemeyen sıvı motorda motor
# kütlesini ve T/W'yi yayımlamıyor (``cooling_circuit_publication.status ==
# 'not_solved'``, ``engine_mass_estimate = None``). ÖLÇÜLDÜ (4 Kas, F-1 vakası
# ``muhendis-turu/sivi/vakalar/L5.json``): ``/api/flight-vehicle`` yine HTTP
# 200 ile ``engine_inert_mass = None`` + 376 938 kg itici taşıyan bir araç
# yayımlıyordu; sıvı 6-DOF paneli bu aracın iticisini yazıp kuru kütle alanını
# önceki değerinde bırakıyordu (8 kg). Motorun kütlesi bilinmeyen bir araç
# uçurulmaz: kapı adıyla reddeder, yedek kütle yoktur.

#: Ret kodu (``/api/flight-vehicle`` yanıtının ``error`` alanı).
VEHICLE_REFUSAL_ENGINE_MASS = 'engine_mass_not_published'


def vehicle_build_refusal(motor_type: str, results: Any,
                          vehicle: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Araç kurulamıyorsa adlı ret gövdesi, kurulabiliyorsa ``None``.

    Kural: motor gerçek bir tasarım sonucu yayımladığı (``design_summary``
    bloğu var) hâlde uçan atıl kütlesi yoksa araç kurulmaz. Motor kütleyi
    neden yayımlamadığını söylüyorsa (sıvıda ``cooling_circuit_publication``)
    o neden aynen taşınır; sayı uydurulmaz, ikinci bir gerekçe yazılmaz.
    """
    if not isinstance(vehicle, dict) or vehicle.get('engine_inert_mass') is not None:
        return None
    if not isinstance(results, dict):
        return None
    sonuc = results.get('motor') if (motor_type == 'hybrid'
                                     and isinstance(results.get('motor'), dict)) else results
    if not isinstance(sonuc, dict) or not isinstance(sonuc.get('design_summary'), dict):
        return None
    govde = {
        'status': 'error',
        'error': VEHICLE_REFUSAL_ENGINE_MASS,
        'message': ('The engine mass is not published by this engine result, '
                    'so no flight vehicle is built: a vehicle without its engine '
                    'mass would fly lighter than the engine you designed. No '
                    'substitute mass is used.'),
        'engine_inert_mass_note': vehicle.get('engine_inert_mass_note'),
    }
    ccp = sonuc.get('cooling_circuit_publication')
    if isinstance(ccp, dict) and ccp.get('status') == 'not_solved':
        govde['cause'] = 'cooling_circuit_not_solved'
        # 3.0.6 ana model (9 Kas): SIVI-CEKET-A'nın kapı alanları da taşınır
        # (neden kodu ve ekran anahtarı; model sınırı mı, değerlendirilmedi
        # mi) — ikinci bir gerekçe yazılmaz, motorunki aynen geçer.
        govde['cooling_circuit_publication'] = {
            k: ccp.get(k) for k in ('status', 'code', 'reason', 'basis')}
        for k in ('withheld_reason_code', 'withheld_reason',
                  'withheld_reason_key', 'scope'):
            if k in ccp:
                govde['cooling_circuit_publication'][k] = ccp.get(k)
        govde['message'] = (
            'The engine mass is not published because the regenerative cooling '
            'circuit was not solved (cooling_circuit_publication), so no flight '
            'vehicle is built: a vehicle without its engine mass would fly '
            'lighter than the engine you designed. No substitute mass is used.')
    return govde


# --- Genel API --------------------------------------------------------------

def normalize(motor_type: str, results: Dict,
              motor_name: Optional[str] = None,
              source: str = 'results',
              assembly: bool = False) -> Dict[str, Any]:
    """Motor sonucunu tek "uçan araç" şemasına indirge.

    Parametreler
    ------------
    motor_type : 'hybrid' | 'solid' | 'liquid'
    results    : ilgili ``/calculate*`` route'unun ürettiği sonuç sözlüğü
                 (hybrid'de {motor: {...}} sarmalı da kabul edilir).
    motor_name : açık ad; verilmezse sonuçtan/varsayılandan çözülür.
    source     : 'results' (oturum köprüsü) | 'project' (.hrma recompute) |
                 'example' (demo araç).
    assembly   : motor, tam montajın ölçülerini yayımlamıyorsa montaj yanıttan
                 kurulsun mu (0,5-3 s, saklanır). Uçuş uçları ``True`` verir;
                 binlerce aday tarayan çağıran vermez, yayımlananı okur.

    Dönüş: modül başındaki şema. Eksik alanlar ``None`` olur (uydurma yok).
    """
    mt = (motor_type or '').strip().lower()
    if mt not in _MOTOR_TYPES:
        raise ValueError(
            f'unknown motor_type {motor_type!r}; expected one of {_MOTOR_TYPES}')
    if not isinstance(results, dict):
        raise TypeError('results must be a dict')

    vehicle = _NORMALIZERS[mt](results)
    vehicle['motor_type'] = mt
    # 3.1.0 (G1): yalnız sıvıda; motor kütlesinin yayımlanan aralığı (apoje bandı).
    vehicle['engine_dry_mass_range'] = (
        liquid_engine_mass_range(results) if mt == 'liquid' else None)
    # 3.1.0 (G1): dış çap çizilen en geniş parçadan (flanş, manifold).
    olculer = drawn_stations(mt, results, compute=assembly)
    _apply_drawn_stations(vehicle, olculer)
    vehicle['motor_name'] = _resolve_name(motor_name, results, mt)
    vehicle['source'] = source
    # V306/UÇUŞ NR-12: araç tanımı taşımayan kaynakta gövde motordan türer.
    # V306/UÇUŞ-2: uçuşa giren itki TEK kuraldan (motor_flight_thrust).
    # ``flight_thrust`` blok olarak taşınır; ``thrust_curve`` alanı da
    # aynı eğridir (hibritte artık Zaman Çözümlü panelinin motor sonucuna
    # iliştirdiği ``motor.transient`` DEĞİL — o gizli sayfa durumuydu).
    ucus = motor_flight_thrust(mt, results)
    vehicle['flight_thrust'] = ucus
    vehicle['thrust_curve'] = ucus['thrust_curve']
    vehicle['airframe_resolved'] = derive_airframe(vehicle)
    # V307/AĞIRLIK-MERKEZİ: türetilmiş gövdenin kütle yerleşimi (ağırlık
    # merkezi 6-DOF ucunda :func:`component_cg` ile, isteğin kütleleriyle).
    yerlesim, yerlesim_yok = mass_layout(mt, results, vehicle)
    vehicle['airframe_resolved']['mass_layout'] = yerlesim
    vehicle['airframe_resolved']['mass_layout_not_built'] = yerlesim_yok
    # V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-18): bileşen tablosu motordan tohumlanır.
    (vehicle['airframe_resolved']['component_rows'],
     vehicle['airframe_resolved']['component_rows_not_built']) = \
        component_table_rows(yerlesim)
    return vehicle




# --- 3.1.0 (G1) · ARAÇ KÜTLE BÜTÇESİ (TEK işlev) ----------------------------
#
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V310/son-arac-kutle/): hibrit formu aracın kuru
# kütlesini kaynaksız 25 kg ile açıyordu; çizilen motor tek başına 51,6 kg
# (tank kabuğuyla 55,1). Yörünge 25 kg'lık aracı uyarmadan uçuruyordu (apoje
# 8,42 km; aynı motorun kendi kütlesiyle 5,12 km). Kural bu bloktadır ve her
# uçuş yolu onu çağırır:
#
#   araç kuru kütlesi = motor (hesaptan) + tank (hesaptan) + gövde + faydalı yük
#
#   * gövde ve yük KULLANICI girdisidir; HRMA sayı üretmez;
#   * gövde girilmemişse uçuş "yalnız motor, gövde yok" adıyla koşar
#     (``status = 'engine_only'``): uçan kütle motorun hesaplanan kütlesidir ve
#     bunu sonucun yanındaki etiket söyler;
#   * toplam (eski ``final_mass`` / ``vehicle_mass_dry``) motorun altındaysa
#     UÇUŞ adıyla reddedilir (``vehicle_dry_mass_below_engine``) ve en az kaç kg
#     gerektiği yazılır; motor hesabı ve öteki bölümler etkilenmez.

VEHICLE_DRY_BELOW_ENGINE = 'vehicle_dry_mass_below_engine'
VEHICLE_MASS_GIVEN_TWICE = 'vehicle_mass_given_twice'
VEHICLE_MASS_NOT_USABLE = 'vehicle_mass_not_usable'
#: Bütçenin istek adları (``/calculate``, parametrik tarama; kg).
AIRFRAME_MASS_FIELD = 'airframe_mass_kg'
PAYLOAD_MASS_FIELD = 'payload_mass_kg'
TOTAL_DRY_MASS_FIELD = 'vehicle_mass_dry'
#: Uçuş uçlarının (``/api/trajectory-analysis``, ``/api/six-dof-analysis``)
#: motor alt sınırı alanı: motorun uçan kuru kütlesi + tankta kalan itici [kg].
ENGINE_FLYING_DRY_FIELD = 'engine_flying_dry_mass_kg'

VEHICLE_MASS_BASIS = (
    'vehicle dry mass = engine (computed: every drawn part on a hybrid and a '
    'solid motor; on a liquid engine the drawn parts, the head end and joints '
    'included, plus the estimated turbopump, lines, valves and gimbal) + '
    'propellant tank '
    'shell (computed) + airframe (your input: body tube, nose, fins, recovery, '
    'avionics) + payload (your input). Propellant that does not burn (left in '
    'the tank, unburnt fuel grain) flies to burnout on top of the dry mass; '
    'lift-off mass = dry mass + loaded propellant.')
VEHICLE_ENGINE_ONLY_NOTE = (
    'engine only, no airframe: no airframe mass was entered, so the flight '
    'carries the engine and its tank alone. A real rocket is heavier. HRMA does '
    'not assume an airframe mass.')


def dry_mass_refusal(dry_kg: Any, minimum_kg: Any,
                     field: str = TOTAL_DRY_MASS_FIELD
                     ) -> Optional[Dict[str, Any]]:
    """Araç motorundan hafifse adlı ret gövdesi, değilse ``None`` (TEK kural).

    ``minimum_kg``: motorun uçan kuru kütlesi (hibrit ve sıvıda tank kabuğu,
    varsa uçuşta yanmayan itici dahil; ``dry_kg`` ile AYNI kapsamda). Pay
    yalnız form alanlarının yazıldığı basamaktır
    (:data:`CG_DRY_MASS_FIELD_TOL_KG`). Alt sınır bilinmiyorsa hüküm yoktur.
    """
    m, alt = _num(dry_kg), _num(minimum_kg)
    if m is None or alt is None or alt <= 0.0:
        return None
    if m >= alt - max(CG_DRY_MASS_FIELD_TOL_KG, CG_MASS_REL_TOL * alt):
        return None
    return {
        'status': 'error', 'error': VEHICLE_DRY_BELOW_ENGINE,
        'message': (
            f'No flight was solved: the vehicle dry mass {m:.3f} kg is below '
            f'the {alt:.3f} kg its engine alone weighs. Enter at least '
            f'{alt:.3f} kg plus the airframe and the payload.'),
        'message_params': {'dry_kg': m, 'minimum_kg': alt,
                           'shortfall_kg': alt - m},
        'minimum_dry_mass_kg': alt,
        'invalid_fields': [{
            'field': field, 'reason': VEHICLE_DRY_BELOW_ENGINE, 'value': m,
            'minimum': alt, 'unit': 'kg'}],
    }


def flown_mass_block(dry_kg: Any, engine_kg: Any,
                     payload_kg: Any = None) -> Optional[Dict[str, Any]]:
    """Uçan kuru kütlenin motordan gelen ve gelmeyen payı ya da ``None``.

    İki uçuş ucu yanıtına koyar: gövde kütlesi yoksa ``status`` 'engine_only'
    olur ve ekran bunu irtifanın yanına yazar. Yeri verilen faydalı yük
    gövde sayılmaz (``payload_kg``; ``dry_kg`` onu içerir).
    """
    m, alt = _num(dry_kg), _num(engine_kg)
    yuk = _num(payload_kg) or 0.0
    if m is None or alt is None or alt <= 0.0:
        return None
    ek = m - alt - yuk
    yalniz = ek <= max(CG_DRY_MASS_FIELD_TOL_KG, CG_MASS_REL_TOL * alt)
    return {'status': 'engine_only' if yalniz else 'ok',
            'flown_dry_mass_kg': m, 'engine_flying_dry_mass_kg': alt,
            'airframe_kg': 0.0 if yalniz else ek, 'payload_kg': yuk,
            'label': VEHICLE_ENGINE_ONLY_NOTE if yalniz else None}


def layout_engine_dry_kg(layout: Any) -> Optional[float]:
    """Kütle yerleşiminin (:func:`mass_layout`) taşıdığı motorun uçan kuru
    kütlesi [kg]: atıl kalemler + tankta kalan itici; okunamazsa ``None``
    (yerleşimin kendi kapısı adıyla reddeder)."""
    if not isinstance(layout, dict):
        return None
    try:
        return (sum(float(k['mass_kg']) for k in layout['inert'])
                + sum(float(p['loaded_kg']) - float(p['consumed_kg'])
                      for p in layout['propellant']))
    except (KeyError, TypeError, ValueError):
        return None


def request_flight_masses(data: Any) -> Dict[str, Any]:
    """6-DOF isteğinin kuru ve itici kütlesi [kg].

    3.1.0 (H9): uç, verilmeyen kütlenin yerine kaynaksız 20 kg ve 10 kg
    koyuyordu; apoje kimsenin tarif etmediği bir aracın apojesiydi. Şimdi
    verilmeyen kütle isteğin taşıdığı MOTORUN hesaplanan kütlesidir
    (:data:`ENGINE_FLYING_DRY_FIELD` ya da :func:`mass_layout`; kuru kütleye
    yazılan faydalı yük eklenir) ve ``applied`` bunu adıyla söyler. Motor da
    bilinmiyorsa alan ``missing``dedir; sayı üretilmez.

    Dönüş: ``dry_mass``, ``propellant_mass``, ``engine_kg`` (uçan aracın
    motor payı; yalnız kuru kütle motordan geldiyse), ``applied``,
    ``missing``.
    """
    d = data if isinstance(data, dict) else {}

    def oku(alan):
        v = d.get(alan)
        return None if v is None or (isinstance(v, str) and not v.strip()) \
            else float(v)
    kuru, itici = oku('dry_mass'), oku('propellant_mass')
    out: Dict[str, Any] = {'dry_mass': kuru, 'propellant_mass': itici,
                           'engine_kg': None, 'applied': [], 'missing': []}

    def yaz(alan, deger, neden, metin):
        out[alan] = deger
        out['applied'].append({'field': alan, 'value': deger, 'unit': 'kg',
                               'reason': neden, 'message': metin})
    if kuru is None:
        motor = _num(d.get(ENGINE_FLYING_DRY_FIELD))
        if motor is None:
            motor = layout_engine_dry_kg(d.get('mass_layout'))
        if motor is None or motor <= 0.0:
            out['missing'].append('dry_mass')
        else:
            out['engine_kg'] = motor
            yaz('dry_mass', motor + (_num(d.get('payload_mass')) or 0.0),
                'engine_only', VEHICLE_ENGINE_ONLY_NOTE)
    if itici is None:
        try:
            # Yanan itici: kalan, uçan kuru kütlededir (component_cg'nin
            # beklediği bölünme).
            yanan = sum(float(p['consumed_kg'])
                        for p in d['mass_layout']['propellant'])
        except (KeyError, TypeError, ValueError):
            yanan = None
        if yanan is None:
            out['missing'].append('propellant_mass')
        else:
            yaz('propellant_mass', yanan, 'engine_layout',
                'the propellant mass is what the engine burns, computed by '
                'HRMA (mass_layout)')
    return out


def mass_range_input(data: Any) -> Optional[Dict[str, float]]:
    """İsteğin taşıdığı motor kütle aralığı (``engine_dry_mass_range``,
    :func:`normalize`ın aynı adlı alanı) ya da ``None``; bozuksa ``None``."""
    r = data.get('engine_dry_mass_range') if isinstance(data, dict) else None
    if not isinstance(r, dict):
        return None
    n, lo, hi = (_num(r.get(k)) if not isinstance(r.get(k), bool) else None
                 for k in ('nominal_kg', 'low_kg', 'high_kg'))
    if None in (n, lo, hi) or not 0.0 < lo <= n <= hi:
        return None
    return {'nominal_kg': n, 'low_kg': lo, 'high_kg': hi}


APOGEE_BAND_BASIS = (
    'the same flight solved again with the engine at the two ends of its '
    'published mass range (everything else unchanged); the error of the '
    'other inputs is not in it')


def apogee_band(fly: Any, dry_kg: float, nominal_m: Any,
                mass_range: Dict[str, float]) -> Dict[str, Any]:
    """Motor kütlesinin yayımlanan aralığında apoje bandı.

    ``fly(delta_kg)``: motoru ``delta_kg`` kadar değişmiş aynı uçuşun apojesi
    [m]; uçmuyorsa ``None``. Uç çözülemezse sayı uydurulmaz, ``None`` kalır.
    """
    uclar = []
    for ad in ('low_kg', 'high_kg'):
        delta = mass_range[ad] - mass_range['nominal_kg']
        uclar.append({'engine_dry_mass_kg': mass_range[ad],
                      'dry_mass_kg': dry_kg + delta, 'apogee_m': fly(delta)})
    hepsi = [u['apogee_m'] for u in uclar] + [_num(nominal_m)]
    tam = all(v is not None for v in hepsi)
    return {'status': 'ok' if tam else 'not_evaluated',
            'low_m': min(hepsi) if tam else None,
            'high_m': max(hepsi) if tam else None,
            'nominal_m': _num(nominal_m), 'ends': uclar,
            'engine_dry_mass_range_kg': [mass_range['low_kg'],
                                         mass_range['high_kg']],
            'basis': APOGEE_BAND_BASIS}


def _budget_input(data: Any, field: str, kusur: List[Dict[str, Any]],
                  positive: bool) -> Optional[float]:
    """Bütçe girdisi [kg]; boş ``None``, okunamayan ya da negatif → kusur."""
    ham = data.get(field) if isinstance(data, dict) else None
    if ham is None or (isinstance(ham, str) and ham.strip() == ''):
        return None
    v = None if isinstance(ham, bool) else _num(ham)
    if v is None and isinstance(ham, str):
        try:
            v = _num(float(ham))
        except ValueError:
            v = None
    if v is None or v < 0.0 or (positive and v <= 0.0):
        kusur.append({'field': field, 'reason': VEHICLE_MASS_NOT_USABLE,
                      'value': ham if isinstance(ham, (int, float, str))
                      and not (isinstance(ham, float) and ham != ham)
                      else str(ham)[:60], 'unit': 'kg'})
        return None
    return v


def vehicle_mass_budget(vehicle: Dict[str, Any], data: Any = None
                        ) -> Dict[str, Any]:
    """Aracın kütle bütçesi — bütün uçuş yollarının TEK işlevi.

    ``vehicle``: :func:`normalize` çıktısı. ``data``: ``airframe_mass_kg`` ve
    ``payload_mass_kg`` (kg) ya da eski ``vehicle_mass_dry`` (TOPLAM kuru
    kütle: motor + gövde + yük).

    ``status``: ``'ok'`` | ``'engine_only'`` (gövde girilmedi) |
    ``'rejected'`` (``refusal`` dolu) | ``'not_evaluated'`` (motor kütlesi
    yayımlanmadı; ``reason``). ``dry_mass_kg`` tankta kalan iticiyi İÇERMEZ
    (o ``propellant_residual_kg``); ``burnout_mass_kg`` içerir.
    """
    ucus = vehicle.get('flight_thrust') or {}
    motor_kuru = _num(vehicle.get('engine_inert_mass'))
    kalan = _num(ucus.get('propellant_residual_kg')) or 0.0
    yuklu = _num(ucus.get('propellant_loaded_kg'))
    out: Dict[str, Any] = {
        'status': 'not_evaluated', 'reason': None, 'input_mode': 'none',
        'items': [], 'engine_dry_mass_kg': motor_kuru, 'dry_mass_kg': None,
        'propellant_residual_kg': kalan, 'burnout_mass_kg': None,
        'propellant_loaded_kg': yuklu, 'liftoff_mass_kg': None,
        'dry_mass_range_kg': None, 'refusal': None, 'label': None,
        'basis': VEHICLE_MASS_BASIS}
    kusur: List[Dict[str, Any]] = []
    toplam = _budget_input(data, TOTAL_DRY_MASS_FIELD, kusur, True)
    govde = _budget_input(data, AIRFRAME_MASS_FIELD, kusur, False)
    yuk = _budget_input(data, PAYLOAD_MASS_FIELD, kusur, False)
    if kusur:
        out.update(status='rejected', refusal={
            'status': 'error', 'error': VEHICLE_MASS_NOT_USABLE,
            'message': 'No flight was solved: ' + ', '.join(
                k['field'] for k in kusur) + ' is not a usable mass in kg.',
            'invalid_fields': kusur})
        return out
    if toplam is not None and (govde is not None or yuk is not None):
        out.update(status='rejected', refusal={
            'status': 'error', 'error': VEHICLE_MASS_GIVEN_TWICE,
            'message': ('No flight was solved: the vehicle mass was given '
                        f'twice, as a total ({TOTAL_DRY_MASS_FIELD}) and as '
                        f'parts ({AIRFRAME_MASS_FIELD}, {PAYLOAD_MASS_FIELD}). '
                        'Send one of the two.'),
            'invalid_fields': [{'field': TOTAL_DRY_MASS_FIELD, 'value': toplam,
                                'reason': VEHICLE_MASS_GIVEN_TWICE,
                                'unit': 'kg'}]})
        return out
    # Motor kalemleri: uçan atıl kütlenin KENDİ kalemleri (tank ayrı satır).
    kalemler = [{'key': k['key'], 'mass_kg': float(k['mass_kg']),
                 'source': 'computed'}
                for k in vehicle.get('engine_inert_mass_items') or []
                if isinstance(k, dict) and _num(k.get('mass_kg')) is not None]
    if motor_kuru is None:
        out['reason'] = 'engine_mass_not_published'
        if toplam is None:
            return out
        # Motor kütlesi yayımlanmamış: verilen toplam sınanamaz, uçuş onunla
        # koşar ve bunu söyler (sayı uydurulmaz, sessiz geçilmez).
        out.update(input_mode='total', dry_mass_kg=toplam,
                   burnout_mass_kg=toplam + kalan,
                   liftoff_mass_kg=None if yuklu is None else toplam + yuklu,
                   items=[{'key': 'vehicle_total', 'mass_kg': toplam,
                           'source': 'input'}])
        return out
    if toplam is not None:
        kuru, kip = toplam, 'total'
        kalemler.append({'key': 'airframe_and_payload',
                         'mass_kg': toplam - motor_kuru, 'source': 'input'})
    else:
        kuru = motor_kuru + (govde or 0.0) + (yuk or 0.0)
        kip = 'components' if (govde is not None or yuk is not None) else 'none'
        kalemler += [{'key': 'airframe', 'mass_kg': govde, 'source': 'input'
                      if govde is not None else 'not_entered'},
                     {'key': 'payload', 'mass_kg': yuk, 'source': 'input'
                      if yuk is not None else 'not_entered'}]
    out.update(input_mode=kip, items=kalemler, dry_mass_kg=kuru,
               burnout_mass_kg=kuru + kalan,
               liftoff_mass_kg=None if yuklu is None else kuru + yuklu)
    ret = dry_mass_refusal(kuru, motor_kuru)
    if ret is not None:
        out.update(status='rejected', refusal=ret)
        return out
    # Gövde girilmedi (ya da toplam motorun kendisi): yalnız motor uçar.
    govdesiz = (not govde if kip != 'total' else
                toplam - motor_kuru <= CG_DRY_MASS_FIELD_TOL_KG)
    out['status'] = 'engine_only' if govdesiz else 'ok'
    if govdesiz:
        out['label'] = VEHICLE_ENGINE_ONLY_NOTE
    ar = vehicle.get('engine_dry_mass_range')
    if isinstance(ar, dict):
        n, lo, hi = (_num(ar.get(k)) for k in ('nominal_kg', 'low_kg', 'high_kg'))
        if None not in (n, lo, hi):
            out['dry_mass_range_kg'] = [kuru + (lo - n), kuru + (hi - n)]
    return out


def liquid_engine_mass_range(results: Dict) -> Optional[Dict[str, Any]]:
    """Sıvı motorun YAYIMLANAN kuru kütle aralığı [kg] ya da ``None``.

    ``component_sizing.engine_total`` (K3 + K13) okunur; burada aralık
    hesaplanmaz. Aralık motorun kuru kütlesiyle aynı toplamın çevresinde
    değilse (ör. eski sonuç) kullanılmaz.
    """
    et = _get(results, 'component_sizing', 'engine_total')
    kuru = _num(_get(results, 'design_summary', 'masses', 'engine_mass_kg'))
    if not isinstance(et, dict) or kuru is None:
        return None
    m, lo, hi = (_num(et.get(k)) for k in ('mass_kg', 'low_kg', 'high_kg'))
    if None in (m, lo, hi) or not 0.0 < lo <= m <= hi or not _sum_close(m, kuru):
        return None
    return {'nominal_kg': m, 'low_kg': lo, 'high_kg': hi,
            'level': _num(et.get('level')), 'basis': et.get('basis'),
            'source': 'component_sizing.engine_total'}


# --- Gövde ⟷ motor uygunluğu (NK-47, TEK işlev) -----------------------------

#: V307/ONARIM-UÇUŞ (M7-UCUS-8): gövde boyu alanlarının çözünürlüğünün
#: yarısı. 6-DOF paneli ve Fırlatma Sahası toplam boyu 2 ondalıkla yazar
#: (``sixdof_panel.js`` tankliGovdeyiKur ``toFixed(2)``, ``launch_site.html``
#: GOVDE_ALANLARI ``basamak: 2``): türetilen 1,062 m alanda 1,06 m olur. Bu
#: kadarlık açık yuvarlamadır, motorun burna girmesi değil. Sayı gösterimi,
#: fizik değil (``CG_DRY_MASS_FIELD_TOL_KG`` ile aynı gerekçe).
AIRFRAME_LENGTH_FIELD_TOL_M = 0.005


def airframe_fit_conflicts(engine_od_m: Any, engine_length_m: Any,
                           body_diameter_m: Any,
                           body_length_m: Any,
                           nose_length_m: Any = None) -> List[Dict[str, Any]]:
    """Gövde bu motoru TAŞIYABİLİR mi? Çelişki listesi (boş = uygun).

    V301/UÇUŞ NK-47 (son kullanıcı testi 26 Eki): Fırlatma Sahası 189,6 mm
    lüle çıkışlı sıvı motoru 0,15 m gövdeyle uyarısız 231 km'ye
    "uçuruyordu"; aynı motoru sıvı sayfasının 6-DOF paneli "bu gövde bu
    motoru taşıyamaz" diye işaretliyordu. İki yer iki ayrı hüküm veriyordu.
    Hüküm artık TEK yerdedir: ``/api/six-dof-analysis`` bu işlevi motor
    zarfı (``engine_od_m`` / ``engine_length_m`` — :func:`normalize`ın
    yayımladığı alanlar) istekte geldiğinde çağırır; iki sayfa da aynı ucu
    çağırır.

    Kural (yeni eşik İCAT EDİLMEZ — geometrinin kendisi): gövde dış çapı
    motorun dış zarfından (kasa/kamara dış çapı ile lüle çıkış çapının
    büyüğü) küçük olamaz; gövde boyu motor boyundan kısa olamaz. Zarf ya da
    gövde ölçüsü bilinmiyorsa (``None``) o denetim YAPILMAZ ve bir sayı
    uydurulmaz.

    V307/ONARIM-UÇUŞ (M7-UCUS-8): burun boyu verildiyse motor burnun
    ARKASINDAKİ silindirik gövdeye sığmalıdır (toplam boy − burun ≥ motor
    boyu). Bu, gövde türetme kuralının kendi varsayımıdır (toplam boy =
    burun + motor, :func:`derive_airframe`); burun daralan bir kabuktur,
    motor zarfı orada taşınmaz. ÖLÇÜLDÜ (mühendis turu): katı örnekte toplam
    boy 0,80 m girilince motor (0,562 m) burnun (0,50 m) 0,262 m içine
    giriyor, ağırlık merkezi bu çakışık yerleşimden (0,519 m) geliyordu.
    """
    od = _num(engine_od_m)
    boy = _num(engine_length_m)
    cap = _num(body_diameter_m)
    gboy = _num(body_length_m)
    out: List[Dict[str, Any]] = []
    if od is not None and od > 0.0 and cap is not None and cap < od:
        out.append({
            'field': 'body_diameter', 'reason': 'body_narrower_than_engine',
            'body_diameter_m': cap, 'engine_od_m': od, 'unit': 'm',
            'message': (
                f'The body outer diameter {cap * 1000.0:.1f} mm is smaller '
                f'than the engine envelope {od * 1000.0:.1f} mm (its widest '
                'drawn part, flanges included): this '
                'airframe cannot carry this engine.'),
        })
    burun = _num(nose_length_m)
    if boy is not None and boy > 0.0 and gboy is not None and gboy < boy:
        out.append({
            'field': 'body_length', 'reason': 'body_shorter_than_engine',
            'body_length_m': gboy, 'engine_length_m': boy, 'unit': 'm',
            'message': (
                f'The body length {gboy:.3f} m is shorter than the engine '
                f'length {boy:.3f} m: this airframe cannot carry this engine.'),
        })
    elif (boy is not None and boy > 0.0 and gboy is not None
          and burun is not None and burun > 0.0
          and gboy - burun < boy - AIRFRAME_LENGTH_FIELD_TOL_M):
        out.append({
            'field': 'body_length', 'reason': 'engine_reaches_into_nose',
            'body_length_m': gboy, 'nose_length_m': burun,
            'length_behind_nose_m': gboy - burun, 'engine_length_m': boy,
            'unit': 'm',
            'message': (
                f'The body length {gboy:.3f} m minus the nose {burun:.3f} m '
                f'leaves {gboy - burun:.3f} m, shorter than the engine length '
                f'{boy:.3f} m: the engine would reach into the nose.'),
        })
    return out


def reference_area_conflict(area_m2: Any, engine_od_m: Any
                            ) -> Optional[Dict[str, Any]]:
    """Düzlemsel uçuşun referans kesiti motorun en geniş parçasından dar mı?

    Düzlemsel model gövdeyi değil yalnız sürüklemenin referans kesitini bilir;
    bu yüzden uçuş durmaz, darlık adıyla söylenir (gövde GEOMETRİSİNİ veren
    6-DOF'ta aynı darlık :func:`airframe_fit_conflicts` ile reddedilir).
    """
    a, od = _num(area_m2), _num(engine_od_m)
    if a is None or od is None or a <= 0.0 or od <= 0.0:
        return None
    d = math.sqrt(4.0 * a / math.pi)
    # Alan formda tam mm² yazılır; çapa etkisi 1 mm² / (π·d/2) mm'dir.
    if d >= od - AIRFRAME_REFERENCE_DIAMETER_TOL_M:
        return None
    return {'field': 'reference_area', 'reason': 'reference_narrower_than_engine',
            'body_diameter_m': d, 'engine_od_m': od, 'unit': 'm',
            'message': (
                f'The reference area gives a {d * 1000.0:.0f} mm body, narrower '
                f'than the widest part of the engine ({od * 1000.0:.0f} mm): '
                'the drag of this flight is lower than that of a body that '
                'holds the engine.')}


#: Referans kesitten okunan çapın payı: alan 1 mm² adımla yazılır. Gösterim.
AIRFRAME_REFERENCE_DIAMETER_TOL_M = 1.0e-4


# --- V306/UÇUŞ NR-12 · Fırlatma Sahası gövdesi KAYNAKTAN -------------------
#
# ÖLÇÜLDÜ (son kullanıcı turu 28 Eki, NR-12; V306/ucus/olcum_saha_once.json):
# dört kaynakta da ("son hesaplanan motor", üç kayıtlı proje, "örnek araç")
# gövde dış çapı 0,246 m · boy 3,0 m · gövde kuru kütlesi 18 kg değişmiyordu.
# Sayfa gövde alanlarını motordan YALNIZ büyütüyordu (zarftan küçükse), hiç
# küçültmüyordu: bir önceki sıvı motorun 0,246 m'si 75 mm KNDX motoruna ve
# örnek araca kaldı (örnek araç KARARSIZ, oynatım kapalı). 297 kg LOX/RP-1
# (~0,30 m³) Ø0,246 × 3 m gövdeye (~0,14 m³) sığmadığı hâlde uyarı yoktu.
# Bugünkü kural TEK yerde (bu blok):
#   * kaynak gövde tanımı taşıyorsa (örnek araç; kayıtlı projenin
#     ``inputs.airframe``ı) gövde ondan gelir;
#   * taşımıyorsa gövde motorun KENDİ ölçülerinden beyanlı kuralla türer
#     (:data:`AIRFRAME_DERIVATION_BASIS`); gövde kuru kütlesi TÜRETİLMEZ
#     (malzeme ve yapı bilinmez) — alan boş kalır, kullanıcı girer;
#   * itici tankları gövde iç hacmine sığmıyorsa uç bunu adıyla söyler
#     (:func:`airframe_volume_conflicts`).

#: Gövde türetme kuralının künyesi. HRMA SEÇİMİDİR (kaynaklı bir tasarım
#: kuralı değil): araç tasarımı HRMA'nın kapsamı dışındadır (karar 56), bu
#: kural yalnız "motor ve tankları bu gövdeye sığar" alt sınırını kurar.
#:
#: V307/UÇUŞ-GÖVDE (17 Kas 2026) — TÜRETİLMİŞ GÖVDE TANKLARI TAŞIR. ÖLÇÜLDÜ
#: (``docs/scofield/raw/OH/V307/ucus-govde/ONKAYIT.md``): eski kural dış
#: çapı tankın İÇ çapına, boyu tank İÇ boylarının toplamına eşitliyordu;
#: motorun aynı tank için yayımladığı cidar (sıvı 3,0 mm, hibrit 2,7 mm)
#: hesaba girmiyordu ve Fırlatma Sahası alanı aşağı yuvarlayınca (0,473395
#: → 0,473; 3,3523 → 3,35) gövde tankın iç çapından bile dar kalıyordu —
#: çalkantı bağlantısı ``TANK_GOVDEDEN_GENIS`` / ``TANK_BURUN_ICINDE`` ile
#: reddediliyordu. Bugünkü kural: dış çap tankın DIŞ çapını (iç çap + 2 ×
#: yayımlanan cidar), boy tankların dış boyunu (iç boy + iki baş kalınlığı)
#: taşır; ikisi de sayfa alanlarının çözünürlüğüne YUKARI yuvarlanır. Yeni
#: sayı yoktur: kalınlıklar motorun basınçlı kap bloğundandır; seçimler
#: (bütünleşik tank, temas eden başlar, sıra, burun) aşağıdaki metinde adıyla.
AIRFRAME_DERIVATION_BASIS = (
    'HRMA choice, not a sourced design rule: the source carries no airframe, '
    'so the body is the smallest cylinder that carries the engine and its '
    'propellant tanks as the engine sized them. Outer diameter = the larger '
    'of the engine envelope and the widest propellant tank outer diameter '
    '(the published inner diameter + 2 x the wall thickness the engine '
    'publishes for that tank; the tank wall is taken as the body skin, no '
    'separate skin or clearance is added). Length behind the nose = engine '
    'length + the tanks stacked in line in the order of the engine tank '
    'list (oxidizer forward), each with its inner length + its two end '
    'closure thicknesses, neighbouring closures in contact (no inter-tank '
    'bay or feed line length is added). With tanks, both are rounded up to '
    'the resolution of the vehicle forms (1 mm and 10 mm) so every page '
    'shows and flies the same number. A wall or closure thickness the '
    'engine does not publish is taken as zero and named in '
    'tank_shell_not_published (the body is then a lower bound). The nose is '
    'the fixed 0.50 m ogive of the Launch Site view. The airframe dry mass '
    'is not derived: enter it.')

#: Türetilmiş gövdenin burnu (HRMA SEÇİMİ; kaynaklı bir tasarım kuralı
#: değil). Fırlatma Sahası'nın sorulmayan sabit burnuyla AYNI sayıdır
#: (``templates/launch_site.html`` ``LS_FIXED_AIRFRAME``; eşitliği
#: ``tests/test_v307_ucus_govde.py`` bekler). Motor sayfası 6-DOF paneli
#: türetilmiş gövdeyi bu burunla kurar: iki sayfa aynı gövdeyi uçurur.
DERIVED_AIRFRAME_NOSE_LENGTH_M = 0.50
DERIVED_AIRFRAME_NOSE_TYPE = 'ogive'

#: Türetilmiş gövdenin yukarı yuvarlandığı adımlar = sayfaların gövde
#: alanı çözünürlüğü (çap 3, boy 2 ondalık; ``launch_site.html``
#: ``GOVDE_ALANLARI``, ``sixdof_panel.js``). Yuvarlama YUKARIdır: aşağı
#: yuvarlanan gövde taşıdığı tanktan dar/kısa kalır (ölçülen kök).
DERIVED_AIRFRAME_DIAMETER_STEP_M = 0.001
DERIVED_AIRFRAME_LENGTH_STEP_M = 0.01
#: Yukarı yuvarlamada kayan nokta artığı payı (adım cinsinden): 0,116·1000 =
#: 116,00000000000001 bir üst adıma çıkmasın. Fizik değil, sayı gösterimi.
_STEP_ROUNDING_GUARD = 1e-9


def _round_up_to_step(value: float, step: float) -> float:
    """``value``yi ``step``in katına YUKARI yuvarla (onluk adımda tam sayı)."""
    return math.ceil(value / step - _STEP_ROUNDING_GUARD) / round(1.0 / step)


def tank_stack(tanks: Any, engine_length_m: Any,
               inner_lengths_m: Optional[Dict[str, float]] = None
               ) -> Optional[Dict[str, Any]]:
    """Tankların gövde içindeki dizilimi — TEK TANIM (gövde boyu + tank yeri).

    Kıçtan buruna: motor, sonra tanklar; ``tanks`` listesi BURUNDAN KIÇA
    sıradadır (son tank motorun hemen önünde). Her tank iç boyu + iki baş
    kalınlığı kadar yer tutar; komşu başlar temas hâlindedir (tanklar arası
    bölme / boru boşluğu eklenmez — :data:`AIRFRAME_DERIVATION_BASIS`).

    ``inner_lengths_m``: tank anahtarı → iç boy [m] (çalkantı bağlantısı
    yüklenen tank geometrisinin tablo boyunu verir); yoksa kaydın
    ``length_m``i. Baş kalınlığı yayımlanmamışsa 0 alınır ve anahtar
    ``shell_not_published`` listesine girer.

    Dönüş: ``{'length_m': motor + tanklar [m], 'tanks': [{'key',
    'base_from_tail_m', 'top_from_tail_m'}, ...] (burundan kıça),
    'shell_not_published': [key, ...]}``; ``base`` tankın kıça bakan İÇ
    tabanı, ``top`` buruna bakan İÇ tepesidir (gövdenin kıç ucundan uzaklık).
    Motor boyu ya da bir tank boyu bilinmiyorsa ``None`` (uydurulmaz).
    """
    motor = _num(engine_length_m)
    if motor is None or motor < 0.0 or not isinstance(tanks, list):
        return None
    x = motor
    yerler = []
    eksik = []
    for t in reversed(tanks):
        if not isinstance(t, dict):
            return None
        anahtar = t.get('key')
        boy = _num((inner_lengths_m or {}).get(anahtar)
                   if inner_lengths_m and anahtar in inner_lengths_m
                   else t.get('length_m'))
        if boy is None or boy <= 0.0:
            return None
        bas = _num(t.get('end_closure_thickness_m'))
        if bas is None:
            eksik.append(anahtar)
            bas = 0.0
        taban = x + bas
        tepe = taban + boy
        yerler.append({'key': anahtar, 'base_from_tail_m': taban,
                       'top_from_tail_m': tepe})
        x = tepe + bas
    yerler.reverse()
    eksik.reverse()
    return {'length_m': x, 'tanks': yerler, 'shell_not_published': eksik}


def tank_outer_diameter_m(tank: Any) -> Optional[float]:
    """Tankın DIŞ çapı: iç çap + 2 × yayımlanan cidar (cidar yoksa iç çap)."""
    if not isinstance(tank, dict):
        return None
    d = _num(tank.get('diameter_m'))
    if d is None:
        return None
    cidar = _num(tank.get('wall_thickness_m'))
    if tank.get('inner_profile_rz_m') is not None and cidar is not None:
        # 3.1.0 A1: şekilli başlığın eti gövdeninkinden kalınsa teğet
        # çizgisindeki dış çapı o belirler.
        cidar = max(cidar, _num(tank.get('end_closure_thickness_m')) or 0.0)
    return d + 2.0 * cidar if cidar is not None else d


#: Fırlatma Sahası "Örnek araç" — TEK TANIM (HRMA seçimi; gerçek bir motorun
#: ya da roketin verisi DEĞİL, gösterim aracıdır). Sayılar eskiden
#: ``launch_site.html``'de duran örnek motorun sayılarıdır (6500 N × 7,5 s,
#: 18 kg itici, 7 kg atıl, Ø0,15 × 2,0 m) ve sayfanın gövde alanı
#: varsayılanlarıdır (Ø0,15 m, 3,0 m, 18 kg); yeni sayı eklenmedi. Fark:
#: gövde artık ARACIN tanımıdır, önceki kaynaktan kalan gövdeyle uçmaz.
EXAMPLE_VEHICLE = {
    'motor_name': 'Example vehicle', 'name_key': 'site.srcExample',
    'motor_type': None,
    'thrust': 6500.0, 'burn_time': 7.5, 'thrust_curve': None,
    'propellant_mass': 18.0, 'engine_inert_mass': 7.0,
    'engine_inert_mass_is_estimate': False,
    'engine_inert_mass_note': None,
    'engine_inert_mass_items': [{'key': 'engine_dry', 'mass_kg': 7.0}],
    'vehicle_items_not_in_engine': [],
    'engine_od_m': 0.15, 'engine_length_m': 2.0,
    'propellant_tanks': [], 'propellant_volume_m3': 0.0,
    'propellant_volume_basis': (
        'example vehicle: the propellant is inside the motor (solid-motor '
        'style), no volume outside the engine length'),
    'source': 'example',
    'airframe_resolved': {
        'source': 'example',
        'body_diameter_m': 0.15,
        'body_length_m': 3.0,
        'length_behind_nose_m': None,
        'airframe_dry_mass_kg': 18.0,
        'basis': ('example vehicle definition (HRMA choice, a demonstration '
                  'vehicle, not a real rocket)'),
    },
}

#: Kayıtlı projenin ``inputs.airframe`` sözlüğünde okunan gövde anahtarları
#: (6-DOF ucunun alan adlarıyla aynı; birim m / kg).
PROJECT_AIRFRAME_KEYS = {
    'body_diameter': 'body_diameter_m',
    'body_length': 'body_length_m',
    'airframe_dry_mass': 'airframe_dry_mass_kg',
}


def derive_airframe(vehicle: Dict[str, Any]) -> Dict[str, Any]:
    """Araç tanımı taşımayan kaynak için gövde (kural: AIRFRAME_DERIVATION_BASIS).

    Dönüş: ``{'source': 'derived', 'body_diameter_m', 'length_behind_nose_m',
    'body_length_m': None, 'airframe_dry_mass_kg': None, 'basis',
    'nose_length_m', 'nose_type', 'tank_order', 'tank_stations',
    'tank_shell_not_published'}``. Toplam boy burun boyunu içerir: sayfa
    ``nose_length_m + length_behind_nose_m`` toplar (Fırlatma Sahası kendi
    sabit burnuyla — aynı sayı). Motor zarfı ya da boyu bilinmiyorsa ilgili
    alan ``None`` kalır (uydurulmaz) — sayfa alanı boş bırakır ve
    kullanıcıdan ister.

    V307/UÇUŞ-GÖVDE: tank taşıyan araçta (sıvı, hibrit) çap tankın DIŞ
    çapını, boy tankların dış boyunu taşır ve alan çözünürlüğüne yukarı
    yuvarlanır; ``tank_order`` burundan kıça tank anahtarları,
    ``tank_stations`` her tankın iç tepe/taban istasyonu (burun tabanından,
    m). Tanksız araçta (katı, örnek) sayılar 3.0.6 ile bit-aynıdır.
    """
    od = _num(vehicle.get('engine_od_m'))
    boy = _num(vehicle.get('engine_length_m'))
    tanklar = vehicle.get('propellant_tanks')
    cap = od
    arka = boy
    sira: Optional[List[str]] = None
    istasyonlar: Optional[List[Dict[str, Any]]] = None
    eksik: List[str] = []
    if isinstance(tanklar, list):
        sira = [t.get('key') for t in tanklar if isinstance(t, dict)]
        for t in tanklar:
            d = tank_outer_diameter_m(t)
            if d is not None and cap is not None:
                cap = max(cap, d)
            if isinstance(t, dict) and _num(t.get('wall_thickness_m')) is None:
                eksik.append(t.get('key'))
        yigin = tank_stack(tanklar, boy) if tanklar else None
        if tanklar:
            # Tank taşıyan gövde: dizilim tek tanımdan; alan çözünürlüğüne
            # YUKARI yuvarlanır (aşağı yuvarlanan gövde tanktan dar kalır).
            arka = yigin['length_m'] if yigin is not None else None
            if yigin is not None:
                eksik.extend(k for k in yigin['shell_not_published']
                             if k not in eksik)
            if cap is not None:
                cap = _round_up_to_step(cap, DERIVED_AIRFRAME_DIAMETER_STEP_M)
            if arka is not None:
                arka = _round_up_to_step(arka, DERIVED_AIRFRAME_LENGTH_STEP_M)
                istasyonlar = [
                    {'key': y['key'],
                     'top_behind_nose_m': arka - y['top_from_tail_m'],
                     'base_behind_nose_m': arka - y['base_from_tail_m']}
                    for y in yigin['tanks']]
    elif tanklar is None and vehicle.get('motor_type') in ('liquid', 'hybrid'):
        # Tank geometrisi yayımlanmamış bir sıvı/hibrit motorda gövde boyu
        # motordan kurulamaz (tankın yeri bilinmez): uydurulmaz.
        arka = None
    return {
        'source': 'derived',
        'body_diameter_m': cap,
        'body_length_m': None,
        'length_behind_nose_m': arka,
        'airframe_dry_mass_kg': None,
        'basis': AIRFRAME_DERIVATION_BASIS,
        'nose_length_m': DERIVED_AIRFRAME_NOSE_LENGTH_M,
        'nose_type': DERIVED_AIRFRAME_NOSE_TYPE,
        'tank_order': sira,
        'tank_stations': istasyonlar,
        'tank_shell_not_published': eksik,
    }



# --- V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15) · YÜKLENEN TANK GÖVDEYE GİRER --------
#
# ÖLÇÜLDÜ (mühendis turu M7-CALK-15, sıvı örnek): Besleme Sistemi → Çalkantı
# sekmesinde oksitleyici tankına motorunkinden farklı bir geometri yüklenince
# (R 0,300 m × H 0,800 m; ya da R 0,200 m × H 1,6577 m) 6-DOF paneli gövdeyi
# yine MOTORUN tankından türetiyordu (Ø0,480 m): yüklenen tank çapça ya da
# boyca sığmıyor, çalkantı bağlantısından ``TANK_GOVDEDEN_GENIS`` /
# ``TANK_BURUN_ICINDE`` ile düşüyordu. Formun "yüklenen tank geometrisi burada
# da kullanılır" vaadi tutmuyordu. Kural: türetilmiş gövde (aynı
# :func:`derive_airframe`, aynı :data:`AIRFRAME_DERIVATION_BASIS`) yüklenen
# tankın İÇ çapını (profilin en büyük yarıçapı × 2) ve İÇ boyunu (profilin
# z açıklığı) taşır; cidar ve baş kalınlığı motorun o tank için yayımladığı
# sayılardır (çalkantı bağlantısının ``_uygunluk`` denetimiyle aynı tanım).
# Kütle yerleşiminde sıvı sütunu yüklenen profilden kurulur (silindir
# varsayılmaz). Yeni sayı yoktur.

#: Çalkantı tank kimliği (``slosh_tablo.TANK_KIMLIKLERI``) → uçuş tank
#: anahtarı (``propellant_tanks[].key``). Eşleme çalkantı bağlantısının
#: (``slosh_motor_baglanti.SIVI_TANKLARI`` ve hibrit oksitleyici adayı)
#: kendisidir; burada yalnız ters yönü yazılır.
LOADED_TANK_FLIGHT_KEYS = {'oksitleyici': 'oxidizer_tank',
                           'yakit': 'fuel_tank', 'n2o': 'oxidizer_tank'}
#: Motor türüne göre çalkantı tank kimlikleri (sıvıda iki tank; hibritte tek
#: oksitleyici tankı, N₂O ise ``n2o`` — çalkantı bağlantısının adayları).
LOADED_TANK_IDS_BY_MOTOR = {'liquid': ('oksitleyici', 'yakit'),
                            'hybrid': ('oksitleyici', 'n2o')}

LOADED_TANK_BASIS = (
    'the propellant tank geometry you loaded on the Feed System slosh tab '
    'replaces the engine tank in the airframe: inner diameter = 2 x the '
    'largest radius of the loaded profile, inner length = its height; the '
    'wall and end closure thicknesses stay those the engine publishes for '
    'that tank; the liquid column in the centre of gravity is built from '
    'the loaded profile.')


class LoadedTankRejected(ValueError):
    """Yüklenen tank geometrisi gövdeye konamadı: adlı kod, alan, cümle."""

    def __init__(self, code: str, field: str, message: str):
        super().__init__(message)
        self.code = code
        self.field = field


def loaded_tank_geometry(motor_type: str, vehicle: Dict[str, Any],
                         tank_geometries: Any) -> Dict[str, Dict[str, Any]]:
    """Çalkantı bloğunun ``tank_geometrileri``si → uçuş tank anahtarı →
    ``{'tank_id', 'diameter_m', 'length_m', 'volume_m3', 'profile_rz_m'}``.

    Biçim kapısı çalkantı ucununkidir (``calkanti_arayuz._geometri_kapisi``),
    profil denetimi kütle özelliklerininki (``tank_mass_properties.
    profil_dogrula``): ikinci bir kapı yazılmaz. Profil tank çerçevesine
    (en alt nokta z = 0) taşınır. Araçta karşılığı olmayan tank adıyla
    reddedilir (:class:`LoadedTankRejected`).
    """
    from hrma.analysis import calkanti_arayuz as _ca
    from hrma.analysis import tank_mass_properties as _tmp
    try:
        k4, _ozet = _ca._geometri_kapisi(tank_geometries)
    except _ca.CalkantiArayuzHatasi as exc:
        raise LoadedTankRejected(str(exc.kod), 'tank_geometrileri'
                                 + ('.' + str(exc.alan).split('.', 1)[1]
                                    if exc.alan and '.' in str(exc.alan)
                                    else ''), str(exc))
    anahtarlar = {t.get('key') for t in (vehicle.get('propellant_tanks') or [])
                  if isinstance(t, dict)}
    out: Dict[str, Dict[str, Any]] = {}
    for tid, g in (k4 or {}).items():
        anahtar = LOADED_TANK_FLIGHT_KEYS.get(tid)
        if (tid not in LOADED_TANK_IDS_BY_MOTOR.get(motor_type, ())
                or anahtar is None or anahtar not in anahtarlar
                or anahtar in out):
            raise LoadedTankRejected(
                'LOADED_TANK_NOT_IN_VEHICLE', f'tank_geometrileri.{tid}',
                f'this {motor_type} engine has no {tid} tank to replace with '
                'the loaded geometry.')
        try:
            p = _tmp.profil_dogrula(g['sonuc']['profil_rz_m'])
        except ValueError as exc:
            raise LoadedTankRejected('LOADED_PROFILE_INVALID',
                                     f'tank_geometrileri.{tid}.profil_rz_m',
                                     f'the loaded tank profile is not usable '
                                     f'({exc}).')
        z0 = float(p[0, 1])
        profil = [[float(r), float(z) - z0] for r, z in p.tolist()]
        out[anahtar] = {'tank_id': tid,
                        'diameter_m': 2.0 * float(p[:, 0].max()),
                        'length_m': float(p[-1, 1]) - z0,
                        'volume_m3': float(_tmp.ic_hacim(profil)),
                        'profile_rz_m': profil}
    return out


def vehicle_with_loaded_tanks(motor_type: str, results: Dict,
                              vehicle: Dict[str, Any],
                              tank_geometries: Any) -> Dict[str, Any]:
    """Aracın yüklenen tank geometrisiyle yeniden türetilmiş kopyası.

    ``propellant_tanks`` kayıtlarında yüklenen tankın iç çapı/boyu/hacmi
    yüklenen profilden gelir (cidar ve baş kalınlığı motorunki); gövde
    (:func:`derive_airframe`) ve kütle yerleşimi (:func:`mass_layout`) bu
    kayıtlardan yeniden kurulur. ``airframe_resolved.loaded_tanks`` yüklenen
    tankların anahtarlarıdır (gövde notu bunu söyler). Kaynak araç
    değişmez.
    """
    yuklu = loaded_tank_geometry(motor_type, vehicle, tank_geometries)
    v = dict(vehicle)
    if not yuklu:
        return v
    tanklar = []
    for t in vehicle.get('propellant_tanks') or []:
        t2 = dict(t) if isinstance(t, dict) else t
        y = yuklu.get(t2.get('key')) if isinstance(t2, dict) else None
        if y is not None:
            t2['diameter_m'] = y['diameter_m']
            t2['length_m'] = y['length_m']
            t2['volume_m3'] = y['volume_m3']
            t2.pop('inner_profile_rz_m', None)
            t2.pop('head_type', None)
            t2['loaded_geometry'] = {'tank_id': y['tank_id'],
                                     'profile_rz_m': y['profile_rz_m']}
        tanklar.append(t2)
    v['propellant_tanks'] = tanklar
    hacimler = [_num(t.get('volume_m3')) for t in tanklar if isinstance(t, dict)]
    v['propellant_volume_m3'] = (sum(hacimler) if hacimler
                                 and all(h is not None for h in hacimler)
                                 else None)
    v['airframe_resolved'] = derive_airframe(v)
    v['airframe_resolved']['loaded_tanks'] = sorted(yuklu)
    v['airframe_resolved']['loaded_tank_basis'] = LOADED_TANK_BASIS
    yerlesim, yerlesim_yok = mass_layout(motor_type, results, v)
    v['airframe_resolved']['mass_layout'] = yerlesim
    v['airframe_resolved']['mass_layout_not_built'] = yerlesim_yok
    (v['airframe_resolved']['component_rows'],
     v['airframe_resolved']['component_rows_not_built']) = \
        component_table_rows(yerlesim)
    return v

# --- Ağırlık merkezi: bileşenlerden, TEK TANIM (V307/AĞIRLIK-MERKEZİ) --------
#
# Berke kararı (18 Kas, seçenek b): türetilmiş gövdede aracın ağırlık merkezi
# çözücünün sabit boy kesri (0,55·L dolu / 0,50·L boş) DEĞİL, motorun
# yayımladığı kütle kalemlerinden ve gövdenin dizilim tanımından
# (:func:`tank_stack`) kurulur. ÖLÇÜLDÜ (UÇUŞ-GÖVDE KARAR 1,
# ``docs/scofield/raw/OH/V307/ucus-govde/agirlik_merkezi.json``): boş araçta
# kesir tahmini sıvıda 0,70 m, hibritte 0,47 m öndeydi — boş marj, kanat
# açıklığı ve çalkantı kolu ξ = x_tank − x_cg iyimserdi.
#
# İki adım: ``normalize`` motor sonucundan YERLEŞİMİ kurar (kütle + kıçtan
# istasyon; gövde boyundan bağımsız, çünkü motor kıçta ve tanklar onun
# önünde dizilir); 6-DOF ucu isteğin gövde boyu ve kütleleriyle
# :func:`component_cg`'yi çağırır. İstemci yerleşimi olduğu gibi taşır (aynı
# kalıp ``engine_od_m`` / ``propellant_volume_m3``); uç onu güvenilmeyen
# girdi olarak kapıdan geçirir.

#: Yerleşim ve tablonun şema adı/sürümü (istemci taşır, uç denetler).
CG_LAYOUT_SCHEMA = 'hrma.mass_layout'
CG_LAYOUT_SCHEMA_VERSION = 1
#: Yanan itici kesri ızgarasının nokta sayısı (0 … 1 eşit adım). HRMA
#: seçimi: bileşen ağırlık merkezi kesrin düzgün işlevidir; 41 noktada
#: doğrusal ara değerin hatası ölçülen örneklerde 1e-4 m'nin altındadır
#: (RAPOR §2).
CG_TABLE_POINTS = 41
#: Kapı: yerleşimdeki kalem sayısı üst sınırı (saldırgan girdiye karşı;
#: bugünkü motorlarda en çok 3 atıl + 2 itici kalemi). HRMA seçimi.
CG_LAYOUT_ITEM_LIMIT = 16
#: Kütle bütçesi karşılaştırmasının bağıl payı (kayan nokta toplama sırası).
CG_MASS_REL_TOL = 1e-6
#: Sayfa alanlarının çözünürlüğünün yarısı: 6-DOF paneli kuru kütleyi 2,
#: itici kütlesini 3 ondalıkla gönderir (``sixdof_panel.js`` FIELDS). Bu
#: kadarlık fark yuvarlamadır, bütçe farkı değil. Sayı gösterimi, fizik değil.
CG_DRY_MASS_FIELD_TOL_KG = 0.005
CG_PROPELLANT_MASS_FIELD_TOL_KG = 0.0005

#: Yerleşim seçimlerinin künyesi (yanıtta ``stability_basis``; ekranda
#: ``sixdof.cgComponents``). Her seçim HRMA seçimidir, kaynaklı kural değil.
CG_LAYOUT_BASIS = (
    'centre of gravity built from the engine mass items and the airframe '
    'stack (HRMA choice of placement, not a sourced design rule): engine '
    'dry mass at the centre of gravity of the complete motor as drawn (the '
    'middle of the engine length when that assembly cannot be built; a liquid '
    'engine turbopump and feed lines are not drawn and are counted at the '
    'same station); liquid engine tank structure per tank '
    '(propellant_tanks.<tank>.structural.tank_mass) at the middle of that '
    'tank; pressurant bottle and gas of a liquid engine between the two '
    'tanks; propellant in a tank is a liquid column settled on the aft tank '
    'bottom under thrust, its centre of gravity from the same fill model as '
    'the slosh model (fill = m / (rho V), liquid height and centroid of the '
    'tank profile), density at ignition; reserve and residual propellant '
    'stay in their tank as part of that column; hybrid oxidizer left in the '
    'tank (liquid and vapour) is counted as liquid; fuel grain (hybrid) and '
    'solid propellant at the centroid of the drawn grain (radial burn keeps '
    'the grain centroid in place); propellant of every tank burns in the '
    'same fraction of its consumed mass; dry mass not published by the '
    'engine (airframe structure, nose, fins, payload, avionics) spread '
    'uniformly along the body (centre at L/2). Enter the centre of gravity '
    'yourself (component table) to override.')


#: V307/AĞIRLIK-MERKEZİ-2 (Berke kararı, 18 Kas) — FAYDALI YÜK kalemi. Gerçek
#: araç önden yüklüdür (aviyonik, kurtarma sistemi, yük burnun arkasında);
#: motorun yayımlamadığı bu kütle L/2'ye yayılırsa sıvı örnek kanat kuralını
#: sağlayamıyordu (agirlik-merkezi RAPOR KARAR 1). Kütle ve istasyon
#: KULLANICI GİRDİSİDİR (6-DOF isteği ``payload_mass`` [kg] + ``payload_station``
#: [m, burun ucundan]); HRMA sayı üretmez. Noktasal kütle, kuru kütlenin
#: parçası (istemci kuru kütleye ekler); kalan motordan gelmeyen kütle L/2'de.
PAYLOAD_BASIS = (
    'payload entered by you (avionics + recovery + payload): a point mass at '
    'the station you gave, measured from the nose tip; it is part of the dry '
    'mass, the rest of the dry mass the engine does not publish stays spread '
    'along the body (centre at L/2).')


class CgLayoutRejected(ValueError):
    """Bileşen ağırlık merkezi kurulamadı: adlı kod, alan ve cümle."""

    def __init__(self, code: str, field: str, message: str):
        super().__init__(message)
        self.code = code
        self.field = field


def _cg_red(code: str, field: str, message: str):
    raise CgLayoutRejected(code, field, message)


def _tank_liquid_profile(d_m: float, l_m: float) -> List[List[float]]:
    """Düz kapaklı dik silindirin (r, z) iç profili — motorun boyutlandırma
    modeli (V = π/4·D²·L) ve çalkantı modelinin tank çerçevesi (z tabandan
    buruna; ``tank_mass_properties`` sözleşmesi)."""
    r = 0.5 * d_m
    return [[0.0, 0.0], [r, 0.0], [r, l_m], [0.0, l_m]]


def _liquid_column_centroid_m(d_m: float, l_m: float, rho: float,
                              m_kg: float,
                              profile_rz_m: Optional[List[List[float]]] = None
                              ) -> float:
    """Tank tabanından sıvı sütununun ağırlık merkezi [m].

    Çalkantı modeliyle AYNI doluluk tanımı (doluluk = m/(ρ·V_iç);
    ``six_dof_slosh.parametreler``, ``SloshTablo.doluluk_kutleden``) ve AYNI
    profil işlevleri (``tank_mass_properties.doluluk_yuksekligi`` +
    ``kesit_ozellikleri``; silindirde z_km = h/2 = K1 ``silindir_tablosu``).
    """
    from hrma.analysis import tank_mass_properties as _tmp
    # V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15): yüklenen tankta sütun yüklenen
    # profilden (tank çerçevesinde), değilse motorun düz kapaklı silindiri.
    profil = (profile_rz_m if profile_rz_m is not None
              else _tank_liquid_profile(d_m, l_m))
    doluluk = m_kg / (rho * _tmp.ic_hacim(profil))
    if not 0.0 < doluluk < 1.0:
        _cg_red('LIQUID_DOES_NOT_FIT', 'mass_layout.propellant',
                f'{m_kg:.6g} kg of liquid at {rho:.6g} kg/m3 fills '
                f'{doluluk:.4g} of the tank; the centre of gravity of the '
                'liquid column is defined for a fill between 0 and 1.')
    try:
        h = _tmp.doluluk_yuksekligi(profil, doluluk)
        return float(_tmp.kesit_ozellikleri(profil, rho, h)['z_km_m'])
    except ValueError as exc:      # profil kapısı / kök bulma (adıyla, 500 yok)
        _cg_red('LIQUID_COLUMN_NOT_RESOLVED', 'mass_layout.propellant',
                f'the liquid column could not be resolved ({exc}).')


def _layout_tank_items(vehicle: Dict[str, Any]
                       ) -> Tuple[Optional[Dict[str, Dict[str, float]]], str]:
    """Tank anahtarı → {base, top, d, l} (kıçtan, m) ya da (None, sebep)."""
    tanklar = vehicle.get('propellant_tanks')
    if not isinstance(tanklar, list) or not tanklar:
        return {}, ''
    yigin = tank_stack(tanklar, vehicle.get('engine_length_m'))
    if yigin is None:
        return None, 'tank_stack_not_resolved'
    out = {}
    kayit = {t.get('key'): t for t in tanklar if isinstance(t, dict)}
    for y in yigin['tanks']:
        t = kayit.get(y['key']) or {}
        out[y['key']] = {'base': y['base_from_tail_m'],
                         'top': y['top_from_tail_m'],
                         'd': _num(t.get('diameter_m')),
                         'l': _num(t.get('length_m')),
                         'profile': (t.get('loaded_geometry') or {}).get(
                             'profile_rz_m') or t.get('inner_profile_rz_m')}
    return out, ''


#: V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-18): bileşen tablosunun motor satırları.
#: ÖLÇÜLDÜ (mühendis turu): bileşen kipine geçince tablo sabit oyuncak
#: değerleriyle (0,5/3,0/0,5/4,0/4,0 kg; İngilizce adlar) doluyor, koşu 12 kg
#: araçla 225,825 kg oksitleyici tankını reddediyordu. Satırlar artık
#: motorun kütle yerleşiminden (:func:`mass_layout`): her atıl kalem, her
#: itici kaleminin yanan kısmı (itici satırı) ve tankta kalan kısmı (atıl
#: satır). Sıvı sütununda kalanın yeri kalan sütunun ağırlık merkezidir,
#: yananınki dolu sütunla kalan sütunun kütle ağırlıklı farkıdır: tablonun
#: dolu ve boş ağırlık merkezi bileşen ağırlık merkeziyle (:func:`
#: component_cg`) aynıdır. İstasyonlar kıçtandır (sayfa burun ucundan
#: yazar: L − x). Yeni sayı yoktur.
COMPONENT_ROWS_BASIS = (
    'rows from the engine mass layout: each engine dry item at its station; '
    'each propellant item split into the part that burns (propellant row) '
    'and the part left in the tank (dry row), a liquid at the centroid of its '
    'column; the dry mass the engine does not publish (airframe) at L/2 and '
    'the payload at its station, as in the centre of gravity built from '
    'components.')


def component_table_rows(layout: Any) -> Tuple[Optional[List[Dict[str, Any]]],
                                                Optional[str]]:
    """Kütle yerleşimi → bileşen tablosu satırları (kıçtan) ya da
    ``(None, sebep)``. Satır: ``{'key', 'mass_kg', 'x_from_tail_m',
    'propellant'}``; tankta kalan kısım ``<key>.residual``."""
    if not isinstance(layout, dict):
        return None, 'mass_layout_not_built'
    satirlar: List[Dict[str, Any]] = []
    for k in layout.get('inert') or []:
        satirlar.append({'key': k['key'], 'mass_kg': float(k['mass_kg']),
                         'x_from_tail_m': float(k['x_from_tail_m']),
                         'propellant': False})
    try:
        for p in layout.get('propellant') or []:
            m0, mb = float(p['loaded_kg']), float(p['consumed_kg'])
            kalan = m0 - mb
            kalan_var = kalan > CG_MASS_REL_TOL * max(m0, 1.0)
            if p['model'] == 'fixed':
                x_dolu = x_kalan = float(p['x_from_tail_m'])
            else:
                args = (p['inner_diameter_m'], p['inner_length_m'],
                        p['density_kg_m3'])
                prof = p.get('inner_profile_rz_m')
                x_dolu = p['base_from_tail_m'] + _liquid_column_centroid_m(
                    *args, m0, prof)
                x_kalan = (p['base_from_tail_m'] + _liquid_column_centroid_m(
                    *args, kalan, prof)) if kalan_var else x_dolu
            x_yanan = ((m0 * x_dolu - kalan * x_kalan) / mb
                       if kalan_var else x_dolu)
            satirlar.append({'key': p['key'], 'mass_kg': mb,
                             'x_from_tail_m': float(x_yanan),
                             'propellant': True})
            if kalan_var:
                satirlar.append({'key': p['key'] + '.residual',
                                 'mass_kg': kalan,
                                 'x_from_tail_m': float(x_kalan),
                                 'propellant': False})
    except CgLayoutRejected:
        return None, 'liquid_column_not_resolved'
    return satirlar, None


def _sum_close(a: float, b: float) -> bool:
    return abs(a - b) <= CG_MASS_REL_TOL * max(abs(a), abs(b), 1.0)


def mass_layout(motor_type: str, results: Dict,
                vehicle: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]],
                                                  Optional[str]]:
    """Türetilmiş gövdenin kütle YERLEŞİMİ (kıçtan istasyonlar) ya da
    ``(None, sebep)``. Sayı üretmez: kütleler motorun yayımladığı
    kalemlerdir, istasyonlar :func:`tank_stack`'tir; seçimler
    :data:`CG_LAYOUT_BASIS`'te adıyla.

    Dönüş şeması: ``{'schema', 'version', 'stations_from': 'tail',
    'inert': [{'key', 'mass_kg', 'x_from_tail_m', 'length_m'}],
    'propellant': [{'key', 'model': 'fixed'|'liquid_column', 'loaded_kg',
    'consumed_kg', ('x_from_tail_m', 'length_m') | ('base_from_tail_m',
    'inner_diameter_m', 'inner_length_m', 'density_kg_m3')}],
    'dry_total_kg', 'consumed_total_kg', 'basis'}``.
    """
    boy = _num(vehicle.get('engine_length_m'))
    if boy is None or boy <= 0.0:
        return None, 'engine_length_not_published'
    # 3.1.0 (G1): motor, çizilen montajının ağırlık merkezinde; ölçülemediyse
    # (montaj kurulamadı) eskisi gibi boyunun ortasında.
    ist = vehicle.get('engine_stations') or {}
    kuru_x = _num(ist.get('dry_cg_from_tail_m'))
    motor_yeri = 'drawn_assembly' if kuru_x is not None else 'mid_length'
    if kuru_x is None:
        kuru_x = 0.5 * boy
    tane_x = _num(ist.get('grain_cg_from_tail_m'))
    if tane_x is None:
        tane_x = 0.5 * boy
    kalemler = {k['key']: k['mass_kg'] for k in
                vehicle.get('engine_inert_mass_items') or []
                if isinstance(k, dict) and _num(k.get('mass_kg')) is not None}
    ucus = vehicle.get('flight_thrust') or {}
    yuklu = _num(ucus.get('propellant_loaded_kg'))
    yanan = _num(ucus.get('propellant_consumed_kg'))
    if yuklu is None or yanan is None or yanan <= 0.0 or yuklu < yanan:
        return None, 'flight_propellant_not_published'
    tanklar, sebep = _layout_tank_items(vehicle)
    if tanklar is None:
        return None, sebep
    inert: List[Dict[str, Any]] = []
    itici: List[Dict[str, Any]] = []

    def _sutun(key, loaded, consumed, rho):
        t = tanklar.get(key)
        if (t is None or t['d'] is None or t['l'] is None or rho is None
                or rho <= 0.0):
            return False
        itici.append({'key': key, 'model': 'liquid_column',
                      'loaded_kg': float(loaded), 'consumed_kg': float(consumed),
                      'base_from_tail_m': float(t['base']),
                      'inner_diameter_m': float(t['d']),
                      'inner_length_m': float(t['l']),
                      'density_kg_m3': float(rho)})
        if t.get('profile') is not None:
            itici[-1]['inner_profile_rz_m'] = t['profile']
        return True

    if motor_type == 'liquid':
        kuru = kalemler.get('engine_dry')
        if kuru is None:
            return None, 'engine_dry_mass_not_published'
        inert.append({'key': 'engine_dry', 'mass_kg': float(kuru),
                      'x_from_tail_m': kuru_x, 'length_m': boy})
        pt = results.get('propellant_tanks') if isinstance(
            results.get('propellant_tanks'), dict) else {}
        yapi_toplam = 0.0
        yuklu_t = yanan_t = 0.0
        for key in ('oxidizer_tank', 'fuel_tank'):
            blok = pt.get(key) if isinstance(pt.get(key), dict) else {}
            t = tanklar.get(key)
            yapi = _num(_get(blok, 'structural', 'tank_mass'))
            if 'tank_structure' in kalemler:
                if yapi is None or yapi < 0.0 or t is None:
                    return None, 'tank_structure_split_not_published'
                inert.append({'key': 'tank_structure.' + key,
                              'mass_kg': float(yapi),
                              'x_from_tail_m': 0.5 * (t['base'] + t['top']),
                              'length_m': t['top'] - t['base']})
                yapi_toplam += yapi
            pd = blok.get('propellant_data') if isinstance(
                blok.get('propellant_data'), dict) else {}
            m0, m_nom = _num(pd.get('mass')), _num(pd.get('mass_nominal'))
            if m0 is None or m_nom is None or m_nom < 0.0 or m0 < m_nom:
                return None, 'tank_propellant_not_published'
            if not _sutun(key, m0, m_nom, _num(pd.get('density'))):
                return None, 'tank_propellant_not_published'
            yuklu_t += m0
            yanan_t += m_nom
        if 'tank_structure' in kalemler and not _sum_close(
                yapi_toplam, kalemler['tank_structure']):
            return None, 'tank_structure_split_not_published'
        # Basınçlandırma şişesi ve gazı: şişe çizilmez, yeri HRMA seçimidir
        # (iki tankın arası). Yanma boyunca tanklara geçen gazın kütlesi de
        # aynı istasyonda sayılır.
        ara = sorted((t['base'], t['top']) for t in tanklar.values())
        for ad in ('pressurant_bottle', 'pressurant_gas'):
            if kalemler.get(ad):
                # Boyu 0: noktasal kütle (şişe çizilmez). Alan boş kalırsa
                # ``component_cg`` ataleti yerleşimden kuramaz, bütün araç
                # düzgün çubuk sayılırdı (örnek sıvıda %31 fazla).
                inert.append({'key': ad, 'mass_kg': float(kalemler[ad]),
                              'x_from_tail_m': 0.5 * (ara[0][1]
                                                      + ara[-1][0]),
                              'length_m': 0.0})
        # Uçan atıl kütlenin yedek kalemi tanklardaki (yüklenen − nominal)
        # sıvıdır; sütunun parçası olarak taşınır, ikinci kez sayılmaz.
        if not _sum_close(kalemler.get('reserve_propellant', 0.0),
                          yuklu_t - yanan_t) or not _sum_close(yanan_t, yanan) \
                or (_num(ucus.get('propellant_residual_kg')) or 0.0) > 0.0:
            return None, 'tank_propellant_budget_not_closed'
    elif motor_type == 'hybrid':
        kuru = kalemler.get('engine_dry_estimate')
        if kuru is None:
            return None, 'engine_dry_mass_not_published'
        inert.append({'key': 'engine_dry_estimate', 'mass_kg': float(kuru),
                      'x_from_tail_m': kuru_x, 'length_m': boy})
        if 'tank_structure' in kalemler:
            t = tanklar.get('oxidizer_tank')
            if t is None:
                return None, 'tank_structure_split_not_published'
            inert.append({'key': 'tank_structure.oxidizer_tank',
                          'mass_kg': float(kalemler['tank_structure']),
                          'x_from_tail_m': 0.5 * (t['base'] + t['top']),
                          'length_m': t['top'] - t['base']})
        eng = results.get('motor') if isinstance(results.get('motor'), dict) \
            else results
        f_yuklu = _num(eng.get('fuel_mass_loaded'))
        f_yanan = _num(eng.get('fuel_mass'))
        if f_yuklu is None or f_yanan is None or f_yanan < 0.0 \
                or f_yuklu < f_yanan:
            return None, 'fuel_grain_mass_not_published'
        ox_yuklu, ox_yanan = yuklu - f_yuklu, yanan - f_yanan
        if ox_yanan < 0.0 or ox_yuklu < ox_yanan:
            return None, 'tank_propellant_budget_not_closed'
        rho = _num(_get(eng, 'oxidizer_tank_slosh', 'liquid_density_kg_m3'))
        if not _sutun('oxidizer_tank', ox_yuklu, ox_yanan, rho):
            return None, 'tank_propellant_not_published'
        itici.append({'key': 'fuel_grain', 'model': 'fixed',
                      'loaded_kg': float(f_yuklu), 'consumed_kg': float(f_yanan),
                      'x_from_tail_m': tane_x, **_tane_boyu(eng)})
    elif motor_type == 'solid':
        kuru = kalemler.get('engine_dry')
        if kuru is None:
            return None, 'engine_dry_mass_not_published'
        inert.append({'key': 'engine_dry', 'mass_kg': float(kuru),
                      'x_from_tail_m': kuru_x, 'length_m': boy})
        itici.append({'key': 'propellant_grain', 'model': 'fixed',
                      'loaded_kg': float(yuklu), 'consumed_kg': float(yanan),
                      'x_from_tail_m': tane_x, **_tane_boyu(results)})
    else:
        return None, 'motor_type_not_supported'
    kuru_toplam = (sum(k['mass_kg'] for k in inert)
                   + sum(p['loaded_kg'] - p['consumed_kg'] for p in itici))
    return {'schema': CG_LAYOUT_SCHEMA, 'version': CG_LAYOUT_SCHEMA_VERSION,
            'stations_from': 'tail', 'inert': inert, 'propellant': itici,
            'dry_total_kg': kuru_toplam, 'engine_station': motor_yeri,
            'consumed_total_kg': sum(p['consumed_kg'] for p in itici),
            'basis': CG_LAYOUT_BASIS}, None


def _tane_boyu(node: Any) -> Dict[str, float]:
    """Yakıt tanesinin boyu [m] (atalet için); yayımlanmadıysa alan yok."""
    boy, _kaynak = _length_m(node, 'grain_length')
    return {} if boy is None or not boy > 0.0 else {'length_m': float(boy)}


def layout_with_engine_delta(layout: Any, delta_kg: float) -> Any:
    """Motorun kuru kalemi ``delta_kg`` değişmiş yerleşim (apoje bandı)."""
    if not isinstance(layout, dict) or not isinstance(layout.get('inert'), list):
        return layout
    yeni, kaldi = [], delta_kg
    for k in layout['inert']:
        if kaldi and isinstance(k, dict) and k.get('key') in (
                'engine_dry', 'engine_dry_estimate'):
            k = dict(k, mass_kg=float(k['mass_kg']) + kaldi)
            kaldi = 0.0
        yeni.append(k)
    return dict(layout, inert=yeni)


def _layout_number(v: Any, field: str, *, positive: bool = False) -> float:
    # Tel biçimi + sonluluk merkezî kapıdan (input_guard, TEK KAYNAK; OH-D27-11).
    x = input_guard.finite_number(v) if input_guard.is_json_number(v) else None
    if x is None or x < 0.0 or (positive and x <= 0.0):
        _cg_red('LAYOUT_NUMBER_INVALID', field,
                f'{field} must be a finite number '
                + ('above 0' if positive else '0 or above') + '.')
    return x


def _layout_gate(layout: Any, body_length_m: float) -> Dict[str, Any]:
    """İstemcinin taşıdığı yerleşimi denetle (güvenilmeyen girdi)."""
    if not isinstance(layout, dict) or layout.get('schema') != CG_LAYOUT_SCHEMA \
            or layout.get('version') != CG_LAYOUT_SCHEMA_VERSION \
            or layout.get('stations_from') != 'tail':
        _cg_red('LAYOUT_SCHEMA', 'mass_layout',
                'mass_layout is not a layout this version publishes.')
    inert, itici = layout.get('inert'), layout.get('propellant')
    if not isinstance(inert, list) or not isinstance(itici, list) \
            or len(inert) + len(itici) > CG_LAYOUT_ITEM_LIMIT or not itici:
        _cg_red('LAYOUT_SIZE', 'mass_layout',
                f'mass_layout needs 1 to {CG_LAYOUT_ITEM_LIMIT} items.')
    def _boy(k, a):
        # Kalemin boyu (3.1.0, Z4/K5): yalnız kendi enine ataleti için;
        # eski yerleşimde yoktur (None → atalet yerleşimden kurulmaz).
        return (None if k.get('length_m') is None else
                _layout_number(k.get('length_m'), a + '.length_m'))

    out_i, out_p = [], []
    for i, k in enumerate(inert):
        a = f'mass_layout.inert[{i}]'
        if not isinstance(k, dict):
            _cg_red('LAYOUT_SCHEMA', a, f'{a} must be an object.')
        x = _layout_number(k.get('x_from_tail_m'), a + '.x_from_tail_m')
        if x > body_length_m:
            _cg_red('ITEM_OUTSIDE_BODY', a + '.x_from_tail_m',
                    f'{a} sits {x:.4g} m ahead of the tail, beyond the '
                    f'{body_length_m:.4g} m body.')
        out_i.append((_layout_number(k.get('mass_kg'), a + '.mass_kg'), x,
                      _boy(k, a)))
    for i, p in enumerate(itici):
        a = f'mass_layout.propellant[{i}]'
        if not isinstance(p, dict) or p.get('model') not in (
                'fixed', 'liquid_column'):
            _cg_red('LAYOUT_SCHEMA', a, f'{a} must be a fixed or liquid_column '
                    'item.')
        m0 = _layout_number(p.get('loaded_kg'), a + '.loaded_kg')
        mb = _layout_number(p.get('consumed_kg'), a + '.consumed_kg')
        if mb > m0:
            _cg_red('LAYOUT_NUMBER_INVALID', a + '.consumed_kg',
                    f'{a} burns more than it holds.')
        q = {'model': p['model'], 'm0': m0, 'mb': mb}
        if p['model'] == 'fixed':
            q['x'] = _layout_number(p.get('x_from_tail_m'), a + '.x_from_tail_m')
            q['l'] = _boy(p, a)
            ust = q['x']
        else:
            q['base'] = _layout_number(p.get('base_from_tail_m'),
                                       a + '.base_from_tail_m')
            q['d'] = _layout_number(p.get('inner_diameter_m'),
                                    a + '.inner_diameter_m', positive=True)
            q['l'] = _layout_number(p.get('inner_length_m'),
                                    a + '.inner_length_m', positive=True)
            q['rho'] = _layout_number(p.get('density_kg_m3'),
                                      a + '.density_kg_m3', positive=True)
            # V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15): yüklenen tankın iç profili
            # (isteğe bağlı; kütle özelliklerinin kendi kapısından geçer, iç
            # boyu ``inner_length_m`` ile aynı olmalı).
            if p.get('inner_profile_rz_m') is not None:
                from hrma.analysis import tank_mass_properties as _tmp
                try:
                    pr = _tmp.profil_dogrula(p['inner_profile_rz_m'])
                except (ValueError, TypeError) as exc:
                    _cg_red('LAYOUT_NUMBER_INVALID', a + '.inner_profile_rz_m',
                            f'{a} profile is not usable ({exc}).')
                if float(pr[0, 1]) != 0.0 or abs(
                        float(pr[-1, 1]) - q['l']) > CG_MASS_REL_TOL * q['l']:
                    _cg_red('LAYOUT_NUMBER_INVALID', a + '.inner_profile_rz_m',
                            f'{a} profile must start at z = 0 and be '
                            'inner_length_m high.')
                q['profile'] = pr.tolist()
            ust = q['base'] + q['l']
        if ust > body_length_m:
            _cg_red('ITEM_OUTSIDE_BODY', a,
                    f'{a} reaches {ust:.4g} m ahead of the tail, beyond the '
                    f'{body_length_m:.4g} m body.')
        out_p.append(q)
    return {'inert': out_i, 'propellant': out_p}


def _payload_gate(mass: Any, station: Any, body_length_m: float
                  ) -> Optional[Tuple[float, float]]:
    """Faydalı yük girdisi (güvenilmeyen) → ``(kütle, burundan istasyon)``
    ya da ``None`` (ikisi de yok). Biri tek başına gelemez."""
    if mass is None and station is None:
        return None
    if mass is None or station is None:
        _cg_red('PAYLOAD_INCOMPLETE',
                'payload_station' if station is None else 'payload_mass',
                'The payload needs both its mass and its station from the nose '
                'tip.')
    m = _layout_number(mass, 'payload_mass')
    x = _layout_number(station, 'payload_station', positive=True)
    if x > body_length_m:
        _cg_red('PAYLOAD_OUTSIDE_BODY', 'payload_station',
                f'The payload station {x:.4g} m from the nose tip is beyond '
                f'the {body_length_m:.4g} m body.')
    return m, x


def component_cg(layout: Any, body_length_m: float, dry_mass_kg: float,
                 propellant_mass_kg: float, payload_mass_kg: Any = None,
                 payload_station_m: Any = None) -> Dict[str, Any]:
    """Aracın ağırlık merkezi bileşenlerden — TEK TANIM (burundan, m).

    ``dry_mass_kg`` / ``propellant_mass_kg`` 6-DOF isteğinin kütleleridir.
    Kuru kütlenin motorun yayımlamadığı kısmı (gövde yapısı vb.) gövde
    boyunca tekdüze sayılır (L/2). İtici kütlesi yerleşimin yanan
    toplamına eşit olmalı (sayfa alanı çözünürlüğü kadar fark kabul); kuru
    kütle motorun uçan kuru kütlesinden küçük olamaz. Uymazsa
    :class:`CgLayoutRejected` (sayı uydurulmaz).

    Dönüş: ``{'x_cg_full_m', 'x_cg_empty_m', 'table': {'propellant_kg':
    [artan, 0 … P], 'x_cg_m': [...]}, 'airframe_dry_mass_not_from_engine_kg',
    'source', 'basis'}``. Tablo çözücünün kalan itici kütlesine göre ara
    değerlediği ağırlık merkezidir (``SixDOFTrajectory(x_cg_table=…)``).
    """
    from hrma.analysis.six_dof_trajectory import CG_SOURCE_COMPONENTS
    L = float(body_length_m)
    g = _layout_gate(layout, L)
    yuk = _payload_gate(payload_mass_kg, payload_station_m, L)
    kuru_motor = (sum(m for m, _x, _l in g['inert'])
                  + sum(p['m0'] - p['mb'] for p in g['propellant']))
    m_yuk = yuk[0] if yuk is not None else 0.0
    yanan = sum(p['mb'] for p in g['propellant'])
    P = float(propellant_mass_kg)
    if abs(P - yanan) > max(CG_PROPELLANT_MASS_FIELD_TOL_KG,
                            CG_MASS_REL_TOL * max(P, yanan)):
        _cg_red('PROPELLANT_MASS_DIFFERS', 'propellant_mass',
                f'The propellant mass {P:.6g} kg is not the {yanan:.6g} kg the '
                'engine burns in flight, so the engine tanks cannot place it: '
                'the centre of gravity from components is not built. Restore '
                "the engine's propellant mass or enter the centre of gravity "
                '(component table).')
    ek = float(dry_mass_kg) - kuru_motor - m_yuk
    if m_yuk > 0.0 and ek < -max(CG_DRY_MASS_FIELD_TOL_KG,
                                 CG_MASS_REL_TOL * (kuru_motor + m_yuk)):
        _cg_red('DRY_MASS_BELOW_ENGINE_AND_PAYLOAD', 'payload_mass',
                f'The dry mass {float(dry_mass_kg):.6g} kg is below the '
                f'{kuru_motor:.6g} kg the engine flies with plus the '
                f'{m_yuk:.6g} kg payload, so the centre of gravity from '
                'components is not built. The payload is part of the dry mass.')
    if ek < -max(CG_DRY_MASS_FIELD_TOL_KG, CG_MASS_REL_TOL * kuru_motor):
        _cg_red('DRY_MASS_BELOW_ENGINE', 'dry_mass',
                f'The dry mass {float(dry_mass_kg):.6g} kg is below the '
                f'{kuru_motor:.6g} kg the engine flies with (dry items + '
                'propellant left in the tanks), so the centre of gravity from '
                'components is not built. Enter at least the engine flying '
                'dry mass or the centre of gravity (component table).')
    tablo_P, tablo_x, tablo_I = [], [], []
    boylu = (all(l is not None for _m, _x, l in g['inert'])
             and all(p['l'] is not None for p in g['propellant']))
    n = CG_TABLE_POINTS
    for i in range(n):
        f = 1.0 - i / (n - 1)               # yanan kesir: boş (1) → dolu (0)
        m_top = ek
        mx = ek * 0.5 * L
        # (kütle, kıçtan yer, boy): ağırlık merkezi çevresindeki enine atalet
        kutleler = [(ek, 0.5 * L, L)]
        if m_yuk > 0.0:
            m_top += m_yuk
            mx += m_yuk * (L - yuk[1])     # istasyon burundan → kıçtan
            kutleler.append((m_yuk, L - yuk[1], 0.0))
        for m, x, l in g['inert']:
            m_top += m
            mx += m * x
            kutleler.append((m, x, l))
        for p in g['propellant']:
            m = p['m0'] - p['mb'] * f
            if m <= 0.0:
                continue
            if p['model'] == 'fixed':
                s, l = p['x'], p['l']
            else:
                orta = _liquid_column_centroid_m(
                    p['d'], p['l'], p['rho'], m, p.get('profile'))
                # sütun yüksekliği ≈ 2 × ağırlık merkezinin yüksekliği
                s, l = p['base'] + orta, min(2.0 * orta, p['l'])
            m_top += m
            mx += m * s
            kutleler.append((m, s, l))
        if not m_top > 0.0:
            _cg_red('DRY_MASS_BELOW_ENGINE', 'dry_mass',
                    'the vehicle mass is not positive.')
        tablo_P.append(P * (1.0 - f))
        tablo_x.append(L - mx / m_top)
        if boylu:
            tablo_I.append(sum(
                m * ((s - mx / m_top) ** 2 + l * l / 12.0)
                for m, s, l in kutleler))
    tablo_P[0], tablo_P[-1] = 0.0, P
    return {'x_cg_full_m': tablo_x[-1], 'x_cg_empty_m': tablo_x[0],
            # Enine atalet ağırlık merkezi çevresinde: Σ m·(s² + l²/12);
            # gövde yarıçapının payını (3·r²/12) çözücü ekler.
            'table': dict({'propellant_kg': tablo_P, 'x_cg_m': tablo_x},
                          **({'inertia_kg_m2': tablo_I} if boylu else {})),
            'airframe_dry_mass_not_from_engine_kg': ek,
            'payload': (None if yuk is None else {
                'mass_kg': yuk[0], 'station_from_nose_m': yuk[1],
                'basis': PAYLOAD_BASIS}),
            'source': CG_SOURCE_COMPONENTS, 'basis': CG_LAYOUT_BASIS}


def project_airframe(airframe: Any) -> Optional[Dict[str, Any]]:
    """Kayıtlı projenin gövde tanımı (``inputs.airframe``) ya da ``None``.

    Yalnız :data:`PROJECT_AIRFRAME_KEYS` anahtarlarından en az biri pozitif
    sonlu sayıysa tanım sayılır; okunamayan anahtar ``None`` kalır.
    """
    if not isinstance(airframe, dict):
        return None
    out = {'source': 'project', 'body_diameter_m': None,
           'body_length_m': None, 'length_behind_nose_m': None,
           'airframe_dry_mass_kg': None,
           'basis': 'airframe stored in the saved project (inputs.airframe)'}
    bulundu = False
    for anahtar, hedef in PROJECT_AIRFRAME_KEYS.items():
        v = _num(airframe.get(anahtar))
        if v is not None and v > 0.0:
            out[hedef] = v
            bulundu = True
    return out if bulundu else None


#: V307/FS-YÜK — kayıtlı projenin 6-DOF uçuş kurulumundaki faydalı yük
#: alanları (motor sayfası 6-DOF paneli ``sixdof_panel.js`` FIELDS
#: kimlikleri; belgede ``inputs.dynamic.flight.sixdof.fields``) → aracın
#: ``payload`` bloğundaki ad. Fırlatma Sahası alanlarını bundan doldurur.
PROJECT_PAYLOAD_FIELDS = {'sd_payload_m': 'payload_mass_kg',
                          'sd_payload_x': 'payload_station_m'}


def project_payload(doc: Any, source: str = 'project'
                    ) -> Optional[Dict[str, Any]]:
    """Kayıtlı projenin (ya da proje dosyasının) faydalı yükü ya da ``None``.

    Motor sayfasının 6-DOF paneli projeyi açınca bu iki alanı belgeden AYNEN
    kurar ve koşuda gönderir; Fırlatma Sahası aynı aracı uçursun diye aynı
    değerler okunur (tek araç, tek sayı). Panel bileşen kipindeyse alanlar
    kullanılmaz → ``None``. Boş alan yok sayılır (kalem yok); dolu ama sayı
    olmayan alan ``unreadable`` listesine adıyla girer (sessizce düşmez).
    Kabul aralığı burada DENETLENMEZ: 6-DOF ucunun tek kapısı
    (:func:`_payload_gate`) uçuşta adıyla reddeder.
    """
    try:
        sd = doc['inputs']['dynamic']['flight']['sixdof']
    except (KeyError, TypeError):
        return None
    if not isinstance(sd, dict) or sd.get('mass_mode') == 'component':
        return None
    alanlar = sd.get('fields')
    if not isinstance(alanlar, dict):
        return None
    out = {'payload_mass_kg': None, 'payload_station_m': None,
           'unreadable': [], 'source': source,
           'basis': ('payload stored with the 6-DOF setup of the motor page '
                     '(inputs.dynamic.flight.sixdof)')}
    bulundu = False
    for anahtar, hedef in PROJECT_PAYLOAD_FIELDS.items():
        ham = alanlar.get(anahtar)
        if ham is None or (isinstance(ham, str) and ham.strip() == ''):
            continue
        bulundu = True
        deger = None if isinstance(ham, bool) else _num(ham)
        if deger is None:
            out['unreadable'].append(hedef)
        else:
            out[hedef] = deger
    return out if bulundu else None


#: 3.1.0 (G1) — form alanı kimlikleri → bütçe girdisi. ``airframe_mass`` alanı
#: olan proje yeni kuraldadır (gövde ve yük ayrı); yoksa eski toplam alanı
#: (motor türüne göre) aracın TOPLAM kuru kütlesidir.
PROJECT_TOTAL_MASS_FIELDS = {'hybrid': 'final_mass',
                             'solid': 'traj_final_mass',
                             'liquid': 'traj_final_mass'}


def project_mass_input(motor_type: str, doc: Any) -> Dict[str, Any]:
    """Kayıtlı projenin kütle girdisi (:func:`vehicle_mass_budget` ``data``sı).

    Eski toplam alanı sayfanın kendiliğinden doldurduğu bir değerse (katı ve
    sıvı sayfa alanı motorun kuru kütlesiyle doldurur; kullanıcının yazdığı
    alanlar ``inputs.dynamic.flight.trajectory_user_typed``tadır) girdi
    sayılmaz: motor değişince o sayı bayatlar.
    """
    alanlar = _get(doc, 'inputs', 'fields')
    if not isinstance(alanlar, dict):
        return {}
    if 'airframe_mass' in alanlar:
        return {AIRFRAME_MASS_FIELD: alanlar.get('airframe_mass'),
                PAYLOAD_MASS_FIELD: alanlar.get('payload_mass')}
    ad = PROJECT_TOTAL_MASS_FIELDS.get(motor_type)
    yazilan = _get(doc, 'inputs', 'dynamic', 'flight', 'trajectory_user_typed')
    if motor_type != 'hybrid' and not (
            isinstance(yazilan, list) and ad in yazilan):
        return {}
    return {TOTAL_DRY_MASS_FIELD: alanlar.get(ad)}


def apply_project_masses(vehicle: Dict[str, Any], doc: Any) -> None:
    """Projenin kütle girdisini araca işler (Fırlatma Sahası, uçuş ekranı).

    ``mass_budget`` bütçedir; gövde kütlesi biliniyorsa türetilmiş gövdenin
    ``airframe_dry_mass_kg``i ondan dolar. Yeri verilmemiş faydalı yük gövde
    kütlesine katılır (sessizce düşmez) ve bu yazılır.
    """
    b = vehicle_mass_budget(vehicle, project_mass_input(
        vehicle.get('motor_type'), doc))
    vehicle['mass_budget'] = b
    g = vehicle.get('airframe_resolved')
    if b['status'] != 'ok' or not isinstance(g, dict) \
            or _num(g.get('airframe_dry_mass_kg')) is not None:
        return
    k = {i['key']: _num(i.get('mass_kg')) for i in b['items']}
    if b['input_mode'] == 'total':
        g['airframe_dry_mass_kg'] = k['airframe_and_payload']
        g['airframe_dry_mass_basis'] = (
            'saved total dry mass minus the engine and its tank (airframe and '
            'payload together)')
        return
    yuk = k.get('payload') or 0.0
    yeri_var = project_payload(doc) is not None
    g['airframe_dry_mass_kg'] = (k.get('airframe') or 0.0) + (
        0.0 if yeri_var else yuk)
    g['airframe_dry_mass_basis'] = (
        'airframe mass of the saved project'
        + ('' if yeri_var or not yuk else ' plus the payload mass (no payload '
           'station was saved)'))


#: V307/ONARIM-UÇUŞ (M7-FS-14, M7-FS-5) — kayıtlı projenin 6-DOF uçuş
#: kurulumundaki araç Cd₀'ı ve uçuş ortamı (motor sayfası 6-DOF paneli
#: ``sixdof_panel.js`` FIELDS kimlikleri) → Fırlatma Sahası'nın istek adları
#: (``launch_site.html`` buildFlightPayload). ÖLÇÜLDÜ (mühendis turu,
#: 19 Kas): hibrit örnek projede ``sd_cd0`` = 0,50; Fırlatma Sahası aynı
#: projeyi HTML varsayılanı 0,45 ile uçuruyordu (apoje +%7,0).
PROJECT_SIXDOF_SETUP_FIELDS = {'sd_cd0': 'cd0',
                               'sd_wind': 'wind_speed',
                               'sd_wind_dir': 'wind_direction_deg',
                               'sd_elev': 'launch_elevation_deg',
                               'sd_azimuth': 'launch_azimuth_deg',
                               'sd_rail': 'rail_length_m'}


def project_sixdof_setup(doc: Any, source: str = 'project'
                         ) -> Optional[Dict[str, Any]]:
    """Kayıtlı projenin 6-DOF kurulumundaki Cd₀ ve uçuş ortamı ya da ``None``.

    Cd₀ aracın özelliğidir: Fırlatma Sahası alanı bundan dolar (tek araç,
    tek sayı). Ortam (rüzgâr, atış/azimut açısı, ray) sahanın girdisidir;
    sayfa onu doldurmaz, farkı ekranda adıyla yazar. Bileşen kipinde de
    geçerlidir (Cd₀ kütle kipinden bağımsız). Boş alan yok sayılır; dolu ama
    sayı olmayan alan ``unreadable`` listesine adıyla girer. Kabul aralığı
    burada DENETLENMEZ: 6-DOF ucunun kapıları uçuşta adıyla reddeder.
    """
    try:
        alanlar = doc['inputs']['dynamic']['flight']['sixdof']['fields']
    except (KeyError, TypeError):
        return None
    if not isinstance(alanlar, dict):
        return None
    out: Dict[str, Any] = {hedef: None for hedef in
                           PROJECT_SIXDOF_SETUP_FIELDS.values()}
    out.update({'unreadable': [], 'source': source,
                'basis': ('6-DOF setup stored with the motor page '
                          '(inputs.dynamic.flight.sixdof.fields)')})
    bulundu = False
    for anahtar, hedef in PROJECT_SIXDOF_SETUP_FIELDS.items():
        ham = alanlar.get(anahtar)
        if ham is None or (isinstance(ham, str) and ham.strip() == ''):
            continue
        bulundu = True
        deger = None if isinstance(ham, bool) else _num(ham)
        if deger is None:
            out['unreadable'].append(hedef)
        else:
            out[hedef] = deger
    return out if bulundu else None


def airframe_volume_conflicts(propellant_volume_m3: Any,
                              engine_length_m: Any,
                              body_diameter_m: Any,
                              body_length_m: Any,
                              nose_length_m: Any) -> List[Dict[str, Any]]:
    """İtici tankları gövdeye SIĞIYOR mu? Çelişki listesi (boş = sığar).

    Gövde iç hacmi ÜST SINIRLA alınır: dış çaplı silindir × (toplam boy −
    burun − motor boyu); cidar kalınlığı yok sayılır. İtici hacmi bu üst
    sınırı bile aşıyorsa tanklar KESİNLİKLE sığmaz. Motor ya da burun boyu
    bilinmiyorsa 0 alınır (yine üst sınır yönünde). İtici hacmi ya da gövde
    ölçüsü bilinmiyorsa denetim YAPILMAZ.
    """
    v = _num(propellant_volume_m3)
    cap = _num(body_diameter_m)
    gboy = _num(body_length_m)
    if v is None or v <= 0.0 or cap is None or gboy is None:
        return []
    import math
    motor = _num(engine_length_m) or 0.0
    burun = _num(nose_length_m) or 0.0
    serbest = max(0.0, gboy - burun - motor)
    ic_hacim = math.pi / 4.0 * cap * cap * serbest
    if v <= ic_hacim:
        return []
    return [{
        'field': 'body_length', 'reason': 'propellant_does_not_fit',
        'propellant_volume_m3': v, 'body_volume_available_m3': ic_hacim,
        'body_diameter_m': cap, 'body_length_m': gboy,
        'engine_length_m': motor, 'nose_length_m': burun, 'unit': 'm3',
        'message': (
            f'The propellant tanks need {v:.3f} m3 but the body holds at '
            f'most {ic_hacim:.3f} m3 behind the nose and in front of the '
            f'engine (outer diameter {cap:.3f} m, wall ignored): the '
            'propellant does not fit in this airframe.'),
    }]


# --- .hrma projesinden yeniden hesap (recompute) ---------------------------
#
# V301/UÇUŞ C-1 (27 Eki 2026) — KAYITLI PROJE, SAYFANIN HESAPLADIĞI MOTORU
# UÇURUR. Eskiden burada üç ``_recompute_*`` işlevi motoru KENDİSİ kuruyordu:
# modül yedekleri (``chamber_diameter 100``, ``thrust 10000`` …) ve sayfa
# ucunun geçirdiği argümanların bir kısmıyla. ÖLÇÜLDÜ (26 Eki 15:00 +
# ``docs/scofield/raw/OH/V301/ucus/c1_once.json``): katı örnekte kuru kütle
# uç 3,0898 ⟷ proje 4,5536 kg, dış çap 83 ⟷ 104,8 mm (kasa 100 mm modül
# yedeği); hibrit örnekte itici 14,5406 ⟷ 12,9457 kg, kuru 11,1953 ⟷
# 9,6418 kg (η_c* ve /calculate'in ~10 argümanı geçmiyordu). Yani Fırlatma
# Sahası "kayıtlı proje" seçildiğinde motor sayfasında hesaplanandan BAŞKA
# bir motor uçuruyordu.
#
# Bugünkü kural: recompute motor KURMAZ. Sayfanın çağırdığı hesap ucunun
# GÖVDESİNİ (``/calculate``, ``/calculate_solid``, ``/calculate_liquid``)
# aynı yükle koşar ve ucun yanıt gövdesini olduğu gibi döndürür. Böylece
# girdi ayrıştırma, kapılar, beyanlı varsayılanlar (``defaults_applied``) ve
# adlı retler TEK yerde kalır: uçta. Eksik alan için recompute sayı
# UYDURMAZ; uç ne diyorsa (beyanlı varsayılan ya da adlı ret) o geçerlidir.

#: motor tipi -> sayfanın hesap ucu. TEK KAYNAK (kural #11):
#: ``tests/test_example_projects.ENDPOINTS`` bunu yeniden dışa aktarır.
CALCULATION_ENDPOINTS = {
    'hybrid': '/calculate',
    'solid': '/calculate_solid',
    'liquid': '/calculate_liquid',
}


def _is_number(value: Any) -> bool:
    """JSON sayısı mı (``bool`` hariç, sonlu)? Toplayıcının ``numById``ı."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and _num(value) is not None)


def project_field_sources(doc: Any) -> Dict[str, str]:
    """Belgenin sakladığı alan kökenleri (``inputs.dynamic.field_sources``).

    Kimlik -> ``'user'`` | ``'project_file'``. 3.1.0 öncesi dosyada yoktur:
    boş sözlük, alanlar beyansız sayılır (eski kural).
    """
    ham = _get(doc, 'inputs', 'dynamic', 'field_sources')
    return {k: v for k, v in ham.items() if v in ('user', 'project_file')} \
        if isinstance(ham, dict) else {}


def page_payload(motor_type: str, fields: Any,
                 sources: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """``inputs.fields`` (form alan kimlikleri) -> sayfanın hesap ucu yükü.

    V301/UÇUŞ C-1: eşleme ``tests/test_example_projects.calculate_payload``
    içindeydi (örnekleri üreten betik ve testler onu kullanıyordu); ürünün
    kendisi ise kayıtlı projeden motoru BAŞKA bir kurulumla hesaplıyordu.
    Eşleme artık ürünün tek yeridir; test adı yeniden dışa aktarımla
    içe aktarılabilir kalır.

    Katı ve sıvı sayfalarında toplayıcı (``collectAllParameters``) alan
    kimliğini yük anahtarı olarak birebir kullanır. Hibrit toplayıcı
    (``advanced.html::getFormData``) şu istisnaları taşır ve burada aynen
    yansıtılır:

      * ``single_pressure -> atmospheric_pressure`` (tek irtifa kipi),
      * ``total_impulse = thrust * burn_time`` (itki/süre kipinde; sayfa bunu
        yalnız İKİ alan da sayıyken gönderir — boş alanın çarpımı uydurulmaz),
      * ``contraction_ratio`` / ``mass_flux_chamber`` alan yoksa 0 (sayfa
        boş alanı 0 gönderir: "türet" sentineli),
      * ``calculate_trajectory`` alan yoksa ``False``: uçuş aracı motoru
        ister, hibrit sayfanın 2B yörünge ekini değil (motor sayıları bu
        bayraktan bağımsızdır — ölçüldü, ``c1_sayfa_once.json``: sayfa
        ``true`` gönderdiğinde de atıl kütle/itici/çap bit-aynı).

    ``sources`` (:func:`project_field_sources`): sayfa, kökeni yazılı üç
    enjektör alanını başka adla ya da beyanla gönderir; ayna da aynısını
    yapar (plaka kalınlığı beyanı, basınç düşümü yüzdesi, delik sayısı).
    """
    data = dict(fields) if isinstance(fields, dict) else {}
    # 3.1.0 (G1): gövde ve faydalı yük üç türde aynı adla gider; alan varsa
    # eski toplam (formun hesapladığı satır) gövdeye girmez.
    if 'airframe_mass' in data:
        data[AIRFRAME_MASS_FIELD] = data.pop('airframe_mass')
        data[PAYLOAD_MASS_FIELD] = data.pop('payload_mass', None)
        data.pop(PROJECT_TOTAL_MASS_FIELDS.get(motor_type, ''), None)
    elif motor_type == 'hybrid' and _is_number(data.get('final_mass')) \
            and TOTAL_DRY_MASS_FIELD not in data:
        data[TOTAL_DRY_MASS_FIELD] = data['final_mass']
    if motor_type == 'hybrid':
        if 'single_pressure' in data:
            data['atmospheric_pressure'] = data.pop('single_pressure')
        # V307/ONARIM2-UÇUŞ-ARAÇ (İTKİ-A DEVİR): sayfa tek irtifa kipinde
        # irtifa alanı sayıyken ``design_ambient_altitude_m`` gönderir
        # (``advanced.html`` getFormData, M7-ITKI-13); ayna da aynısını
        # yapar. Ad yalnız basınç o irtifanın ISA basıncıysa uygulanır (uç,
        # ``_hibrit_ortam_irtifasini_adlandir``); sayılar değişmez.
        if _is_number(data.get('single_altitude')) and \
                'design_ambient_altitude_m' not in data:
            data['design_ambient_altitude_m'] = data['single_altitude']
        if _is_number(data.get('thrust')) and _is_number(data.get('burn_time')):
            data['total_impulse'] = data['thrust'] * data['burn_time']
        koken = sources or {}
        if koken.get('plate_thickness') == 'user' \
                and _is_number(data.get('plate_thickness')):
            data['plate_thickness_source'] = 'user'
        yuzde, pc = data.get('pressure_drop_percent'), data.get('chamber_pressure')
        if koken.get('pressure_drop_percent') and _is_number(yuzde) \
                and yuzde > 0 and _is_number(pc):
            data['pressure_drop'] = (yuzde / 100) * pc
            data['pressure_drop_source'] = koken['pressure_drop_percent']
        delik = data.get('n_holes_override')
        if koken.get('n_holes_override') and _is_number(delik) and delik >= 1:
            data['n_holes'] = int(delik)
        data.setdefault('contraction_ratio', 0)
        data.setdefault('mass_flux_chamber', 0)
        data.setdefault('calculate_trajectory', False)
    return data


class ProjectCalculationRejected(ValueError):
    """Sayfanın hesap ucu kayıtlı projeyi HESAPLAMADI (HTTP != 200).

    ``status`` ve ``body`` ucun KENDİ yanıtıdır (adlı ret: ``error``,
    ``missing_fields``, ``invalid_fields`` …); çağıran onu aynen taşır —
    recompute ikinci bir gerekçe yazmaz, sayı da uydurmaz.
    ``ValueError`` alt sınıfıdır: eski çağıranların "fail-closed" dalı
    (``except (ValueError, KeyError)``) aynen çalışır.
    """

    def __init__(self, motor_type: str, endpoint: str, status: int,
                 body: Any):
        self.motor_type = motor_type
        self.endpoint = endpoint
        self.status = int(status)
        self.body = body if isinstance(body, dict) else {}
        neden = (self.body.get('error') or self.body.get('message')
                 or self.body.get('status') or 'no reason in the body')
        super().__init__(
            f'{endpoint} did not calculate the saved project '
            f'(HTTP {self.status}): {neden}')


def run_page_calculation(motor_type: str,
                         payload: Dict[str, Any]) -> Tuple[int, Any]:
    """Sayfanın hesap ucunun GÖVDESİNİ koşar: ``(HTTP durumu, JSON gövde)``.

    Uç gövdesi YENİDEN YAZILMAZ ve kopyalanmaz: Flask
    ``app.test_request_context`` ile aynı yol + aynı JSON gövdeyle bir istek
    bağlamı kurulur ve ucun görünüm işlevi doğrudan çağrılır. Dönen yanıt
    sayfanın aldığı yanıtın aynısıdır (aynı ``jsonify`` + ``sanitize``).
    Kökenler/gövde tavanı gibi taşıma kapıları (``before_request``) burada
    koşmaz: onlar dış isteğin (``/api/flight-vehicle``) kapılarıdır ve o
    istek onlardan zaten geçmiştir.
    """
    mt = (motor_type or '').strip().lower()
    if mt not in CALCULATION_ENDPOINTS:
        raise ValueError(
            f'unknown motor_type {motor_type!r}; expected one of {_MOTOR_TYPES}')
    yol = CALCULATION_ENDPOINTS[mt]
    from flask import request as _istek
    from hrma.app import app as _app
    with _app.test_request_context(yol, method='POST', json=payload):
        gorunum = _app.view_functions[_istek.url_rule.endpoint]
        yanit = _app.make_response(gorunum(**(_istek.view_args or {})))
        govde = yanit.get_json(silent=True)
    return yanit.status_code, govde


def recompute_from_project(doc: Dict) -> Tuple[str, Dict]:
    """Kaydedilmiş .hrma belgesinden motoru SAYFANIN HESAP UCUYLA hesapla.

    ``doc``: ``projects.load_project()`` ile okunmuş belge. ``motor_type`` ve
    ``inputs.fields`` (DOM id -> değer) alanlarını kullanır.

    Dönüş: ``(motor_type, results)`` — ``results`` ilgili ``/calculate*``
    ucunun YANIT GÖVDESİDİR (sayfanın ``currentResults``u ile aynı şekil;
    doğrudan :func:`normalize`'a verilebilir).

    NEDEN recompute: .hrma yalnızca girdi (``inputs.fields``) + düz-skaler
    ``results_summary`` saklar (projects.py). thrust_curve / propellant_mass /
    boyutlar diskte YOK; tek dürüst yol motoru sayfanın ucuyla yeniden
    hesaplamaktır.

    Uç projeyi hesaplamazsa (eksik zorunlu girdi, geçersiz geometri …)
    :class:`ProjectCalculationRejected` atılır ve ucun kendi adlı reddini
    taşır.
    """
    if not isinstance(doc, dict):
        raise TypeError('doc must be a dict')
    motor_type = (doc.get('motor_type') or '').strip().lower()
    if motor_type not in CALCULATION_ENDPOINTS:
        raise ValueError(
            f'unknown motor_type {doc.get("motor_type")!r} in project document')
    fields = _get(doc, 'inputs', 'fields')
    if not isinstance(fields, dict):
        fields = {}
    durum, govde = run_page_calculation(
        motor_type, page_payload(motor_type, fields,
                                 project_field_sources(doc)))
    if durum != 200 or not isinstance(govde, dict) or govde.get('error'):
        raise ProjectCalculationRejected(
            motor_type, CALCULATION_ENDPOINTS[motor_type], durum, govde)
    return motor_type, govde
