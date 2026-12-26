"""Mühendislik CAD montaj planı (CM-0) — motor tipi başına TEK geometri kaynağı.

ÖH D37 A2 cm-0-plan. Tasarım: ``docs/tasarim/cad-montaj/B1_tasarim.md``
(§1 montaj ağacı, §2.1 STEP ağacı, §3 ``cad_assembly`` v1 şeması, §4 fizik
kalemleri, §6 kararlar).

NEDEN VAR
---------
Bugün STEP (``step_export``), STL (``cad_visualization``), DXF
(``drawing_generator``) ve 3B sahne (``motor_viz3d.js``) dört AYRI geometri
kuruyor; ortak olan yalnız kamara kabı, ince kabuk lüle ve tane (B1 §0).
Bu modül motor sonucundan adlı, gruplu, ölçüsü ölçü ölçü künyeli bir parça
listesi üretir; sonraki kademeler (CM-1 STEP, CM-2 STL/DXF/uç, CM-3 sahne)
yalnız bu planı okur, kendi ölçü türetmez.

DOKTRİN (değişmez)
------------------
* Her ölçü ya çözücünün/kullanıcının YAYIMLADIĞI yanıt alanından gelir
  (``solver`` / ``user`` — değer alanın kendisidir; metre alanlarda tek
  çarpma ``x 1000``) ya da ``ASSUMED_RULES`` tablosunda ADI olan bir
  yerleşim/şekil kuralından (``assumed``). Uydurma ölçü sessizce girmez.
* **Karar 1 (B1 §6, öneri uygulanır — itirazda geri):** basınç sınırı
  kalınlıkları (cidar, kapak, plaka, flanş, tutucu, boğaz eki, ceket)
  ASSUMED ÇİZİLMEZ; hesap yoksa parça ``new_calc_required`` ile
  ``not_modelled`` listesine girer. TEK istisna ADIYLA: katı/sıvı lüle
  eti üreteç kuralı (``NOZZLE_WALL_GENERATOR_RULE``) — bugünkü STEP onu
  çiziyor, F-CAD-5 gelene kadar kaldırılmaz (geri gitmemek için, B1 §4).
* ``0,0 = yayımlanmadı``: alanın kaynak künyesi (``*_source``) yoksa sıfır
  bir ölçü sayılmaz (``pre_chamber_length = 0.0`` SOLVER DEĞİLDİR). Künye
  yayımlıysa değer ona göre okunur (``grain_gap_source='user_input'`` 0,0
  = kullanıcının gerçek sıfırı; ``step_export._grain_gap_reading``).
* **Girişim kapısı fail-closed-ama-dosya:** iki parçanın r–z kesitleri
  ``_MONTAJ_GIRISIM_TOLERANS_MM``den derin örtüşürse DÜŞÜK öncelikli parça
  (eşit öncelikte İKİSİ) çizilmez ve gerekçesi ``not_modelled`` listesine
  yazılır. Plan asla 422 üretmez; ret kararı tüketicinin (CM-1'in mevcut
  kapıları) işidir.
* Girişim/temas denetimi OCC'siz, SAF geometridir: eksenel simetrik iki
  katı ancak ve ancak (x, r) yarı düzlemindeki kesitleri örtüşürse
  kesişir; kesitler dışbükey hücrelere bölünüp Sutherland–Hodgman ile
  kırpılır.

EKSEN
-----
+X, x = 0 enjektör yüzü (katıda ön kapak iç yüzü) —
``motor_geometry.EXPORT_AXIS_NOTE`` tek kaynaktır. Kapak ``x ∈ [-t_k, 0]``,
kasa borusu ``[0, L]``. Enjektörlü motorda plakanın eksenel yeri CAD
kulvarının TEK kuralıdır (ÖH V3 CAD A1 · H8, karar §28-21):
``cad_visualization.injector_plate_axial_span_mm`` — plaka kapak iç yüzüne
OTURUR, ``[x0, x0 + t]`` (``x0 = INJECTOR_PLATE_SEAT_X_MM``); plenum boşluğu
ve boru uzatması YOKTUR (eski ``INJECTOR_PLATE_AXIAL_OFFSET_MM`` CAD
kulvarında kaldırıldı, bu modül ikinci kaynak yazmaz). Çözücünün
``pre_chamber_length``'i x = 0'dan ölçülür ve ``pre + tane + post ==
chamber_length`` eksenel bütçesi çizimde bit-aynı kapanır; plaka ön odanın
içindedir ve CAD künyesinin söylediği gibi analiz kamara hacmi plakayı
düşmez (uyum turu, 14 Eki — kanıt raporu "Uyum turu (14 Eki)").

ŞEMA v2 (``hrma.cad_assembly.v2``; ÖH V308 CAD-CV1, 19 Kas 2026)
--------------------------------------------------------------
Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md`` §2 (TEK KAYNAK), kart B3 CV-1.
v1'in ürün tüketicisi yoktu (ölçüldü); v2 yerinde değiştirir, adaptör yok.
v2'nin getirdikleri:

* Üst alanlar: ``schema_version`` (semver), ``rules_version`` (ASSUMED_RULES
  + TYPICAL_VALUES + STANDARD_TABLES künyelerinin özeti), ``source_result_id``
  (H1-d yokken null + neden), ``units`` (bütün sayıların birimi),
  ``sources{}`` (künye sözlüğü; her ölçü ``kunye_id`` ile bağlanır),
  ``geometry_signature`` (yalnız şekil).
* Parça kaydı: ``class`` (``PART_CLASSES``), ``load_bearing`` (sınıftan
  türer), ``face_tags`` (profil kenar etiketlerinden yüz kümeleri),
  ``volume_mm3`` (Pappus, OCC'siz).
* Kaynak türleri ``standard`` ve ``typical`` (``TYPICAL_VALUES``: yalnız
  görünüş, yük hesabına girmez).
* ``not_modelled[].reason_code`` sabit sözlükten (``REASON_CODES``); bayat
  "kodda yok" metinleri yerine çözücünün yayımladığı alan okunur (L06 ve
  ``checks.channel_fit``: ``cooling_system.channel_count_fit``).
* D1-D6 değişmezleri ``check_invariants`` ile denetlenir; plan bozuk bir
  değişmezle DIŞARI ÇIKMAZ (``PlanInvariantError``).
* Sayaç tavanları ``hrma.constants.CAD_LIMITS``ten (``cad_limit``); aşım
  adlı ret (``CadLimitError``, kod ``cad_limit_exceeded``).

İTHALLER
--------
``step_export`` / ``cad_visualization`` modül düzeyinde İTHAL EDİLMEZ:
``step_export`` build123d'yi yükler ve CM-1'de bu modülü ithal edeceği için
modül düzeyi ithal döngü yaratır. Sabitler ve çözümleyiciler fonksiyon
içinde tek kaynaktan okunur (``_kaynaklar``).
"""

import copy
import hashlib
import json
import math
import re

# ---------------------------------------------------------------------------
# Şema sabitleri
# ---------------------------------------------------------------------------
#: ``cad_assembly`` şema adı (CAD v2 B1 §2.2; v1 -> v2 ad değişimi).
SCHEMA_ID = 'hrma.cad_assembly.v2'
#: Şema sürümü (semver; B1 §2.2): MAJOR = alan anlamı değişti, MINOR = yeni
#: isteğe bağlı alan ya da geometri türü, PATCH = yalnız metin.
#: 2.1.0 (CAD dalga 2, 22 Ara 2026): ``extrude_section`` ve
#: ``channel_array`` türleri, ``revolve.holes`` faz/eğim alanları,
#: ``volume_basis``, ``detail_level`` ve ``superseded`` neden kodu.
SCHEMA_VERSION = '2.1.0'
#: Planı üreten fonksiyonun tam adı (B1 §3 ``generator`` alanı).
GENERATOR_ID = 'hrma.export.motor_assembly.build_plan'
#: Plan içindeki bütün sayıların birimleri (B1 §2.2 ``units``). Metre alanlar
#: TEK çarpmayla (``M_TO_MM``) çevrilir; ham değer ``source.raw`` /
#: ``raw_unit``te durur (D6).
PLAN_UNITS = {'length': 'mm', 'angle': 'deg', 'mass': 'kg',
              'pressure': 'bar', 'temperature': 'K'}
#: Plan içindeki bütün uzunlukların birimi (``PLAN_UNITS`` satırı).
PLAN_UNIT = PLAN_UNITS['length']
#: ``plan_signature`` uzunluğu (onaltılık karakter; B1 §3 ``[:16]``).
SIGNATURE_HEX_LENGTH = 16
#: Ölçü kaynak türleri (B1 §2.5). ``standard``: HESAPLA seçilen standart
#: parçanın tablo ölçüsü (``STANDARD_TABLES``); ``typical``: yalnız görünüş
#: ölçüsü (``TYPICAL_VALUES``), yük hesabına girmez. Yenisi İCAT EDİLMEZ.
SOURCE_KINDS = ('solver', 'user', 'standard', 'assumed', 'typical',
                'new_calc_required', 'not_modelled')
#: D1: yük taşıyan bir parçanın kalınlık ölçüsünde izinli kaynak türleri.
LOAD_BEARING_SOURCE_KINDS = ('solver', 'user', 'standard')
#: D1'in denetlediği KALINLIK ölçüleri (basınç sınırı / yük yolu eti).
THICKNESS_DIM_NAMES = ('thickness_mm', 'wall_thickness_mm')
#: D1'in tek ADLI istisnası (v1 karar 1; F-CAD-5'e kadar).
D1_NAMED_EXCEPTION_RULE = 'NOZZLE_WALL_GENERATOR_RULE'

#: Parça sınıfları (B1 §2.3). ``load_bearing`` sınıftan türer.
PART_CLASSES = ('pressure_boundary', 'structural', 'seal', 'fastener',
                'flow_path', 'propellant', 'thermal', 'appearance')
#: Yük TAŞIMAYAN sınıflar (B1 §2.3: ``appearance`` -> False, diğerleri True).
NON_LOAD_BEARING_CLASSES = ('appearance',)
#: Basıncı arkasındaki parçaya İLETEN örtü sınıfları (yüz etiketi kuralı:
#: tane ya da ısıl katmanın örttüğü basınç sınırı yüzü yine iç basınç
#: taşır; plaka gibi bir basınç sınırının örttüğü yüz taşımaz).
PRESSURE_TRANSMITTING_CLASSES = ('propellant', 'thermal')

#: ``not_modelled[].reason_code`` sözlüğü (B1 §2.5 D3). ``not_applicable``
#: B1 listesine CV-1'de eklendi (MINOR): parça bu yapılandırmada YOKTUR
#: (rejeneratif kamarada ablatif astar; tanenin örtmediği kesim yok) —
#: veri eksikliği ya da hesap borcu değildir.
REASON_CODES = ('field_missing', 'field_not_positive', 'calc_not_available',
                'calc_status_not_sized', 'input_required', 'interference',
                'fit_failed', 'gate_refused', 'not_in_scope_v31',
                'not_applicable', 'superseded')
#: ``superseded`` (CAD dalga 2): parçanın yerini plandaki başka çizili
#: parçalar almıştır; kayıt ``superseded_by`` ile kimliklerini taşır.

#: Ayrıntı düzeyi. ``envelope``: bugünkü dışa aktarımın çizdiği zarf (kanal
#: katmanı dolu, enjektör delikleri eksenel). ``full``: kanallı astar + ceket
#: ve çözücünün eleman geometrisiyle enjektör deseni. Varsayılan ``envelope``
#: bağlama kartına kadar durur (eski üretici ve tüketicileriyle eşitlik);
#: tane kesiti ve lüle eğrisi iki düzeyde aynıdır.
DETAIL_LEVELS = ('envelope', 'full')
#: ``calc_not_available`` yalnız ``replaced_by`` bir iş kalemini (F-CAD /
#: F-nn / PB / BS) adlandırıyorsa geçerlidir (D3).
REPLACED_BY_PATTERN = re.compile(r'^(F-CAD-\d+|F-\d+[a-z]?|PB-|BS-)')
#: Gerekçe metninde YASAK ifadeler (D3: literal "kodda yok" cümlesi bayat
#: künye sınıfıdır; neden yanıtın kendisinden üretilir).
FORBIDDEN_REASON_PHRASES = ('not in the codebase', 'not in the code base',
                            'is not in the code')

#: Yüz etiketleri (B1 §2.3). ``MATING_<parça kimliği>`` ayrıca üretilir.
FACE_TAGS = ('HOT_GAS', 'COOLANT', 'INNER_PRESSURE', 'GASKET_SEAT',
             'BOLT_BEARING', 'SYM_A', 'SYM_B')
#: Temas yüzü etiket öneki.
MATING_TAG_PREFIX = 'MATING_'
#: Kenar etiketlemede (gaz / basınç sınıflaması) kenar boyunca örnek
#: noktaların kesirleri. Temas (``MATING_``) örneklemeyle DEĞİL, kenar
#: örtüşmesiyle tam bulunur.
EDGE_SAMPLE_FRACTIONS = (0.1, 0.3, 0.5, 0.7, 0.9)

#: Geometri türlerinin veri şeması (B1 §2.4). ``hole_set``, ``torus_ring``,
#: ``groove``, ``standard_part``, ``weld_bead`` ve ``features[]`` kendi
#: kartlarında eklenir.
#: ``revolve`` alan adı v1'in ``profile_rz_mm``idir (eksen sırası
#: ``profile_axes = ['x', 'r']``); B1'deki ``profile_xr_mm`` adına geçiş
#: tüketici testleri (test_v301_cad_lule, test_v301_cad2_*) bu kartın dosya
#: sınırı dışında olduğu için yapılmadı (RAPOR).
GEOMETRY_KINDS = {
    'revolve': {'required': ('profile_axes', 'profile_rz_mm', 'edge_tags'),
                'optional': ('holes',)},
    # ``profile_rz_mm`` burada kesit çokgenidir (kenar noktalarının zinciri):
    # girişim, temas, hacim ve etiket denetimi OCC'siz ondan okur.
    'revolve_curve': {'required': ('profile_axes', 'segments', 'edge_tags'),
                      'optional': ('profile_rz_mm',)},
    # Dolu silindir eksi port ilkelleri (CV-11). ``profile_rz_mm`` zarftır.
    'extrude_section': {'required': ('profile_axes', 'profile_rz_mm',
                                     'edge_tags', 'section_axes', 'x0_mm',
                                     'x1_mm', 'outer_radius_mm', 'ports'),
                        'optional': ()},
    # ``revolve_curve`` zarfı eksi N özdeş kanal (CV-5).
    'channel_array': {'required': ('profile_axes', 'profile_rz_mm',
                                   'segments', 'edge_tags', 'channels'),
                      'optional': ()},
}
#: Kenar zinciri (``segments``) taşıyan türler: ``edge_tags`` kenar başınadır.
SEGMENT_KINDS = ('revolve_curve', 'channel_array')
#: ``extrude_section`` kesit düzlemi eksenleri (dışa aktarım çerçevesi).
SECTION_AXES = ('y', 'z')
#: Port ilkelleri (CV-11): daire ya da kapalı çokgen; üst üste binebilir.
PORT_PRIMITIVES = ('circle', 'polygon', 'path', 'helix_tube')
#: ``volume_mm3``ün dayanağı. ``exact``: kapalı biçim, katı hacmiyle eşit.
#: ``section_polygon``: eğri kenarlar istasyonlar arasında doğru sayılır
#: (CV-2 KARAR 1 (a)); kesin hacim katı kurucunundur
#: (``cad_solids.solid_volume_mm3``).
VOLUME_BASES = ('exact', 'section_polygon')
#: ``revolve_curve`` kenar türleri (B1 §2.4).
CURVE_SEGMENT_TYPES = ('line', 'arc', 'bspline_interp')

#: Görünüş katmanı — beyanlı TİPİK değerler (B1 §3.7, karar §28-42). Her
#: satır: değer, kaynak künyesi ve "yük hesabına girmez" metni. Sayı YALNIZ
#: burada yazılır; plan ve katı kurucu buradan okur (CLAUDE.md §11). Kaynağı
#: olmayan B1 §3.7 satırları (etiket plakası 60 x 30 x 1 mm "tipik") EKLENMEDİ;
#: biçim satırları (cıvata başı, port tapası, diş gösterimi) sayı taşımaz,
#: kendi kartlarında (CV-3, CV-6) standart tablolarıyla gelir.
TYPICAL_VALUES = {
    'EDGE_BREAK_CHAMFER': {
        'value_mm': 0.5, 'angle_deg': 45.0,
        'applies_to': 'outer edges; inner pressure faces excluded',
        'citation': 'ISO 13715 (indication of edge condition); typical '
                    'practice',
        'page': None, 'confidence': 'page_not_verified',
        'text': 'typical value - source ISO 13715 edge-condition '
                'indication, typical practice (page not verified) - not '
                'used in any load calculation',
    },
    'OUTER_CORNER_FILLET': {
        'value_mm': 1.0,
        'applies_to': 'flange outer edge, boss edge',
        'citation': 'ISO 13715 (indication of edge condition); typical '
                    'practice',
        'page': None, 'confidence': 'page_not_verified',
        'text': 'typical value - source ISO 13715 edge-condition '
                'indication, typical practice (page not verified) - not '
                'used in any load calculation',
    },
}
#: ``standard`` kaynak türünün tabloları (ISO 4014 / 4032 / 7089, AS568,
#: DIN 472 ...). CV-3 ve CV-F16 doldurur; bu kartta tablo YOK, bu yüzden
#: hiçbir ölçü ``standard`` değildir (tanınmayan tablo adlı rettir).
STANDARD_TABLES = {}
#: ``profile_rz_mm`` noktalarının eksen SIRASI: [eksenel x, yarıçap r].
#: Depo sözleşmesi (``step_export._revolve_profile(points_rz)`` ve
#: ``sample_nozzle_inner_contour`` (z, r) yazar); B1 §3 örneği (r, z)
#: sırasındaydı — karışmasın diye her geometri bu alanı taşır.
PROFILE_AXES = ('x', 'r')
#: Metre birimli alan -> mm çarpanı (tek çevrim; bekçi ``value == raw *
#: çarpan`` eşitliğini tam sınar).
M_TO_MM = 1000.0

#: Grup kimlikleri (B1 §2.1 ağacı). Numara sırası STEP ağacının sırasıdır;
#: ``extra_groups`` (turbo B1 §6, besleme B1 §6) 70 ve üstünü kullanır.
GROUPS = ('10_case', '20_injector', '30_thermal', '40_propellant',
          '50_nozzle', '60_fasteners')
#: ``extra_groups`` ile eklenen grupların alt sınırı (motor grupları < 70).
EXTRA_GROUP_MIN_NUMBER = 70

#: Rol -> renk (B1 §2.1, karar 6 önerisi: renk = ROL; kaynak türü etikette
#: ve manifestte, renkte değil). TEK TANIM: CM-1/2/3 buradan okur.
ROLE_COLORS = {
    'case': '#2a78d6',
    'closure': '#2a78d6',
    'retainer': '#2a78d6',
    'flange': '#2a78d6',
    'propellant': '#eb6834',
    'nozzle_housing': '#1baf7a',
    'throat_insert': '#3a3f47',
    'injector_plate': '#9aa5b1',
    'manifold': '#9aa5b1',
    'thermal': '#c9a36b',
    'fastener': '#5a6270',
    'seal': '#1a1a1a',
    'igniter': '#5a6270',
    'jacket': '#2a78d6',
    'feed': '#9aa5b1',
    'mount': '#2a78d6',
}

#: Girişimde hangi parçanın KALACAĞI (büyük = öncelikli). Basınç sınırı
#: parçaları kazanır; eşit öncelikte iki parça girişirse İKİSİ de çizilmez
#: (hangisinin doğru olduğu bir fizik kalemi sorusudur, plan seçmez).
ROLE_PRIORITY = {
    'case': 100, 'closure': 100, 'flange': 100, 'retainer': 100,
    'jacket': 90, 'nozzle_housing': 90,
    'injector_plate': 80, 'manifold': 80,
    'propellant': 70,
    'throat_insert': 60,
    'thermal': 50,
    'fastener': 40, 'seal': 40, 'igniter': 40, 'feed': 40, 'mount': 40,
}


class AssemblyPlanError(ValueError):
    """Plan isteği BİÇİMCE geçersiz (motor tipi, ``extra_groups`` şeması).

    Veri eksikliği bu hatayı DOĞURMAZ: eksik ölçü parçayı ``not_modelled``
    listesine iter, plan yine üretilir (fail-closed-ama-dosya).
    """


class CadLimitError(AssemblyPlanError):
    """Bir sayaç ``hrma.constants.CAD_LIMITS`` tavanını aşıyor (B1 §2.9).

    ``code = 'cad_limit_exceeded'``, ``field`` = gövdeye göreli alan yolu,
    ``limit`` = CAD_LIMITS satırı. İleti İSTEK DEĞERİNİ YANSITMAZ.
    """

    code = 'cad_limit_exceeded'

    def __init__(self, limit, field, accepted):
        self.limit = limit
        self.field = field
        self.accepted = accepted
        super().__init__(f'cad_limit_exceeded: {field} is outside the CAD '
                         f'limit {limit} (accepted {accepted})')


class PlanInvariantError(RuntimeError):
    """Kurulan plan bir D1-D6 değişmezini çiziyor: PLANIN KENDİ kusuru.

    İstek biçim hatası değildir (``AssemblyPlanError`` değil); değişmezi
    bozuk plan dışarı çıkmaz (``json.dumps(allow_nan=False)`` emsali).
    """

    def __init__(self, violations):
        self.violations = violations
        satir = '; '.join(f'{k}: {v[0]}' for k, v in violations.items() if v)
        super().__init__(f'assembly plan invariant violated ({satir})')


# ---------------------------------------------------------------------------
# ASSUMED kuralları — TEK TABLO (B1 §4 karar 1; CAD hakem #3/#4)
# ---------------------------------------------------------------------------
#: Her satır bir yerleşim/şekil kuralıdır. ``constant`` satırlarının SAYISI
#: burada YAZILMAZ — tanımlandığı modülden okunur (``assumed_rule_values``).
#: ``defined_at`` satırları ithal edilemeyen (fonksiyon içi literal) çözücü
#: kurallarıdır: sayı yanıt alanından gelir, künye bu tablodan.
#:
#: ``text`` alanı künyenin KENDİSİDİR; 3B sahne (``motor_viz3d.js``
#: ``BOLT_CIRCLE_BASIS``) aynı metni bayt bayt taşır (A1a CM-S1; bekçi
#: ``tests/test_cad_montaj_a1.py``).
ASSUMED_RULES = {
    'INJECTOR_RING_RADIUS_FRACTIONS': {
        'class': 'layout',
        'constant': 'hrma.export.step_export.INJECTOR_RING_RADIUS_FRACTIONS',
        'text': ('assumed: injector orifice ring radius = fraction x '
                 'chamber radius (0.7 R first circuit, 0.38 R second); no '
                 'solver models the orifice layout'),
        'parts': ('H03', 'L01'),
        'replaced_by': None,
    },
    # ÖH V3 CAD A1 · H8 (uyum turu 14 Eki): eski
    # ``INJECTOR_PLATE_AXIAL_OFFSET_MM`` (4,0 mm plenum) satırının yerini
    # aldı; sayı ve yerleşim CAD kulvarının tek kaynağından okunur.
    'INJECTOR_PLATE_SEAT_RULE': {
        'class': 'layout',
        'constant': 'hrma.export.cad_visualization.INJECTOR_PLATE_SEAT_X_MM',
        'text': ('assumed: injector plate seated on the closure-head inner '
                 'face (CAD single rule cad_visualization.'
                 'injector_plate_axial_span_mm); no solver places the plate '
                 'axially or sizes a plenum, so no gap is assumed'),
        'parts': ('H03', 'L01'),
        'replaced_by': 'F-CAD-7',
    },
    'GRAIN_AXIAL_POSITION_RULE': {
        'class': 'layout',
        'constant': (
            'hrma.export.cad_visualization.GRAIN_AXIAL_POSITION_FRACTION',
            'hrma.export.cad_visualization.GRAIN_AXIAL_MIN_SLACK_MM'),
        'text': ('assumed: grain front face at fraction x max(min slack, '
                 'chamber length - grain stack) from x = 0 (generator layout '
                 'rule); no solver publishes the axial position of this '
                 'grain'),
        'parts': ('S05', 'H07'),
        'replaced_by': 'F-CAD-11 (solid forward insulation thickness)',
    },
    'NOZZLE_WALL_GENERATOR_RULE': {
        'class': 'pressure_boundary_exception',
        'constant': (
            'hrma.export.cad_visualization.NOZZLE_WALL_MIN_MM',
            'hrma.export.cad_visualization.NOZZLE_WALL_THROAT_FRACTION'),
        'text': ('assumed generator rule: nozzle wall = max(min wall, '
                 'fraction x throat diameter); NOT from a structural or '
                 'thermal analysis of the nozzle. Named exception to karar 1 '
                 '(today\'s STEP draws it; kept until F-CAD-5 so the export '
                 'does not regress)'),
        # V308 CAD-CV1: H10 eklendi. Hibrit lüle eti yayımlanmazsa plan aynı
        # adlı istisnayla çiziyor (test_lule_eti_yayimlanmazsa_adli_istisna
        # bunu kilitler) ama satır yalnız S09/L10'u taşıyordu; D1 bekçisi
        # bu eksikliği yakaladı (RAPOR).
        'parts': ('S09', 'H10', 'L10'),
        'replaced_by': 'F-CAD-5 (ÖNEMLİ)',
    },
    # CAD dalga 2 (CV-4): eleman halkaları. Sayı sınırları kuralın kendi
    # modülünde; metin tek yerde (``cad_injector_head``).
    'INJECTOR_ELEMENT_LAYOUT_RULE': {
        'class': 'layout',
        'constant': ('hrma.export.cad_injector_head.MAX_ELEMENT_RINGS',
                     'hrma.export.cad_injector_head.RING_PHASE_CYCLES'),
        'text': ('assumed: injector elements on concentric rings of equal '
                 'face area with equal element counts; ring count and phases '
                 'maximise the smallest wall between any two orifices; fuel '
                 'orifice on the outer side. No solver publishes element '
                 'positions; NASA SP-8089 uniform mass distribution (page '
                 'not verified)'),
        'parts': ('H03', 'L01'),
        'replaced_by': None,
    },
    # CAD dalga 2 (CV-11).
    'FINOCYL_FIN_POSITION_RULE': {
        'class': 'layout',
        'defined_at': ('hrma/engines/solid_rocket_engine.py FINOCYL_GRAIN: '
                       'finned length fraction only, no axial position'),
        'text': ('assumed: the finned length of a finocyl grain is at the '
                 'aft end (NASA SP-8076, sec. 2.2.2.1.11 fig. 18, as cited '
                 'by the solver). The solver burning area does not depend on '
                 'the position'),
        'parts': ('S05',),
        'replaced_by': None,
    },
    'HYBRID_MULTI_PORT_LAYOUT_RULE': {
        'class': 'layout',
        'defined_at': ('hrma/engines/hybrid_rocket_engine.py: equivalent '
                       'circular ports, port positions not modelled'),
        'text': ('assumed: N equal ports on one pitch circle, first port on '
                 '+Y, pitch radius from equal webs at the final port '
                 'diameter (port to port = port to grain outer surface). The '
                 'solver runs an equivalent-port model and publishes no port '
                 'position'),
        'parts': ('H07',),
        'replaced_by': None,
    },
    # V308 CAD-CV1: künye satır numarası yerine İŞLEV adına bağlandı (19 Eki
    # künyesi ``:2215`` / ``:1982`` diyordu; satırlar ``:3386`` / ``:3146``e
    # kaymıştı — kod_gercegi.md). Satır kayması ``rules_version``ı bozmasın.
    'STRUCTURAL_BOLT_CIRCLE_RADIUS_RULE': {
        'class': 'layout',
        'defined_at': ('hrma/analysis/structural_analysis.py '
                       'StructuralAnalyzer._analyze_fasteners: '
                       'bolt_circle_radius = D/2 + 0.025 m'),
        'field': 'structural_analysis.fastener_analysis.bolt_circle_radius',
        'text': 'assumed: fixed +25 mm layout rule',
        'parts': ('H14', 'S14', 'L15'),
        'replaced_by': 'F-CAD-3',
    },
    'STRUCTURAL_BOLT_CIRCLE_DIAMETER_RULE': {
        'class': 'layout',
        'defined_at': ('hrma/analysis/structural_analysis.py '
                       'StructuralAnalyzer._analyze_end_caps: '
                       'bolt_circle_diameter = D + 0.05 m'),
        'field': 'structural_analysis.end_cap_analysis.bolt_circle_diameter',
        'text': 'assumed: fixed +50 mm layout rule',
        'parts': ('H14', 'S14', 'L15'),
        'replaced_by': 'F-CAD-3',
    },
}


def _modul_sabiti(yol):
    """``paket.modul.AD`` yolundaki sabiti ithal ederek okur."""
    import importlib
    modul, _, ad = yol.rpartition('.')
    return getattr(importlib.import_module(modul), ad)


def assumed_rule_values():
    """``ASSUMED_RULES`` satırlarının SAYILARINI tanımlandıkları yerden okur.

    Döner ``{kural_adı: değer | (değerler...) | None}``; ``defined_at``
    satırları ``None`` döner (sayı yanıt alanından okunur).
    """
    out = {}
    for ad, satir in ASSUMED_RULES.items():
        sabit = satir.get('constant')
        if sabit is None:
            out[ad] = None
        elif isinstance(sabit, tuple):
            out[ad] = tuple(_modul_sabiti(s) for s in sabit)
        else:
            out[ad] = _modul_sabiti(sabit)
    return out


# ---------------------------------------------------------------------------
# Parça kataloğu (B1 §1, CM-0 düzeltmeleriyle — kanıt raporu "§1/§2.1")
# ---------------------------------------------------------------------------
#: Her motor tipinin TAM parça kataloğu: (kimlik, ad, grup, rol, sınıf).
#: ``sınıf`` v2'de ``PART_CLASSES`` sözlüğündendir (B1 §2.3; V308 CAD-CV1).
#: v1 sınıfları (``layout`` / ``geometry`` / ``region`` / ``hardware``) ile
#: eşleme: ısıl katmanlar -> ``thermal``; tane -> ``propellant``; kanal, port,
#: besleme ağzı ve bölgeler (ön/arka oda boşluğu) -> ``flow_path``; conta ->
#: ``seal``; cıvata / segman -> ``fastener``; ateşleyici GÖVDESİ (S12, H15)
#: basınç kabıdır -> ``pressure_boundary`` (D1 tarafında temkinli taraf);
#: motor bağlantı flanşı (L13) -> ``structural``. Planın ``parts`` ∪
#: ``not_modelled`` ∪ ``regions`` kümesi bu kataloğun TAMAMINI bir kez
#: kapsar (bekçi).
PART_CATALOG = {
    'solid': (
        ('S01', 'case_tube', '10_case', 'case', 'pressure_boundary'),
        ('S02', 'forward_closure', '10_case', 'closure', 'pressure_boundary'),
        ('S03', 'aft_closure_nozzle_retainer', '10_case', 'retainer',
         'pressure_boundary'),
        ('S04', 'retaining_ring', '60_fasteners', 'fastener', 'fastener'),
        ('S05', 'fuel_grain', '40_propellant', 'propellant', 'propellant'),
        ('S06', 'liner_tube', '30_thermal', 'thermal', 'thermal'),
        ('S07', 'insulation_tube', '30_thermal', 'thermal', 'thermal'),
        ('S08a', 'forward_insulation', '30_thermal', 'thermal', 'thermal'),
        ('S08b', 'aft_insulation', '30_thermal', 'thermal', 'thermal'),
        ('S09', 'nozzle_housing', '50_nozzle', 'nozzle_housing',
         'pressure_boundary'),
        ('S10', 'throat_insert', '50_nozzle', 'throat_insert',
         'pressure_boundary'),
        ('S12', 'igniter', '20_injector', 'igniter', 'pressure_boundary'),
        ('S13', 'oring_seals', '60_fasteners', 'seal', 'seal'),
        ('S14', 'closure_bolts', '60_fasteners', 'fastener', 'fastener'),
    ),
    'hybrid': (
        ('H01', 'case_tube', '10_case', 'case', 'pressure_boundary'),
        ('H02', 'forward_closure', '10_case', 'closure', 'pressure_boundary'),
        ('H03', 'injector_plate', '20_injector', 'injector_plate',
         'pressure_boundary'),
        ('H04', 'oxidizer_manifold_dome', '20_injector', 'manifold',
         'pressure_boundary'),
        ('H05', 'oxidizer_inlet_port', '20_injector', 'feed', 'flow_path'),
        ('H06', 'pre_combustion_chamber', '40_propellant', 'region',
         'flow_path'),
        ('H07', 'fuel_grain', '40_propellant', 'propellant', 'propellant'),
        ('H08', 'post_combustion_chamber', '40_propellant', 'region',
         'flow_path'),
        ('H09a', 'chamber_liner_pre', '30_thermal', 'thermal', 'thermal'),
        ('H09b', 'chamber_liner_post', '30_thermal', 'thermal', 'thermal'),
        ('H09c', 'nozzle_entry_liner', '30_thermal', 'thermal', 'thermal'),
        ('H10', 'nozzle_housing', '50_nozzle', 'nozzle_housing',
         'pressure_boundary'),
        ('H11', 'throat_insert', '50_nozzle', 'throat_insert',
         'pressure_boundary'),
        ('H12', 'aft_flange_nozzle_retainer', '10_case', 'flange',
         'pressure_boundary'),
        ('H13', 'oring_seals', '60_fasteners', 'seal', 'seal'),
        ('H14', 'closure_bolts', '60_fasteners', 'fastener', 'fastener'),
        ('H15', 'igniter', '20_injector', 'igniter', 'pressure_boundary'),
    ),
    'liquid': (
        ('L01', 'injector_face_plate', '20_injector', 'injector_plate',
         'pressure_boundary'),
        ('L02', 'oxidizer_manifold_dome', '20_injector', 'manifold',
         'pressure_boundary'),
        ('L03', 'fuel_manifold_ring', '20_injector', 'manifold',
         'pressure_boundary'),
        ('L04', 'propellant_inlets', '20_injector', 'feed', 'flow_path'),
        ('L05', 'chamber_liner_wall', '10_case', 'case', 'pressure_boundary'),
        ('L06', 'regen_channels', '10_case', 'jacket', 'flow_path'),
        ('L07', 'cooling_jacket', '10_case', 'jacket', 'pressure_boundary'),
        ('L08', 'coolant_manifolds', '10_case', 'manifold',
         'pressure_boundary'),
        ('L09', 'ablative_liner', '30_thermal', 'thermal', 'thermal'),
        ('L10', 'nozzle_housing', '50_nozzle', 'nozzle_housing',
         'pressure_boundary'),
        ('L12', 'head_and_nozzle_flanges', '10_case', 'flange',
         'pressure_boundary'),
        ('L13', 'mount_gimbal_flange', '10_case', 'mount', 'structural'),
        ('L14', 'igniter_port', '20_injector', 'igniter', 'flow_path'),
        ('L15', 'oring_seals_and_bolts', '60_fasteners', 'fastener',
         'fastener'),
        ('L16', 'forward_closure', '10_case', 'closure', 'pressure_boundary'),
    ),
}


# ---------------------------------------------------------------------------
# Küçük yardımcılar
# ---------------------------------------------------------------------------
def _sonlu(v):
    """Sonlu float ya da None — merkezî kapıdan (``input_guard``,
    ÖH D28 / OH-D27-11: el yazısı çevirici kapısı açılmaz; bool sayı
    sayılmaz)."""
    from hrma.utils.input_guard import finite_number
    return finite_number(v)


def _pozitif(v):
    """Sonlu ve pozitif float ya da None — merkezî kapıdan."""
    from hrma.utils.input_guard import finite_positive
    return finite_positive(v)


def _yol(d, yol):
    """Noktalı yolu izler. Döner ``(bulundu, değer)``."""
    cur = d
    for parca in yol.split('.'):
        if not isinstance(cur, dict) or parca not in cur:
            return False, None
        cur = cur[parca]
    return True, cur


def _ilk_alan(md, yollar, kok_etiketleri=('', 'motor_geometry')):
    """``yollar``daki ilk POZİTİF sonlu alanı bulur.

    Kökler sırayla denenir: gövdenin kendisi, sonra (varsa) gövdedeki
    ``motor_geometry`` sözlüğü. Döner ``(değer, tam_yol)`` ya da
    ``(None, None)``. ``tam_yol`` gövdeye GÖRELİDİR (aile sözleşmesi:
    ``invalid_fields`` yolları ``motor_data``ya göreli).
    """
    for kok in kok_etiketleri:
        dugum = md if not kok else md.get(kok)
        if not isinstance(dugum, dict):
            continue
        for y in yollar:
            bulundu, deger = _yol(dugum, y)
            if bulundu and _pozitif(deger) is not None:
                return float(deger), (f'{kok}.{y}' if kok else y)
    return None, None


def _dim(value, kind, field=None, raw=None, unit=None, rule=None,
         solver_code=None, basis=None, ref=None):
    """Tek ölçü kaydı (B1 §2.3 ``dims[k]``).

    ``ref``: ``standard`` türünde ``STANDARD_TABLES`` anahtarı, ``typical``
    türünde ``TYPICAL_VALUES`` anahtarı (künye oradan; sayı uydurulmaz).
    ``kunye_id`` burada yazılmaz: ``_bitir`` bütün kaynakları tek geçişte
    ``sources{}``e bağlar (D4).
    """
    if kind not in SOURCE_KINDS:
        raise AssemblyPlanError(f'unknown source kind {kind!r}')
    src = {'kind': kind}
    if kind == 'standard':
        if ref not in STANDARD_TABLES:
            raise AssemblyPlanError(f'standard dimension needs a '
                                    f'STANDARD_TABLES entry; got {ref!r}')
        src['table'] = ref
    elif kind == 'typical':
        if ref not in TYPICAL_VALUES:
            raise AssemblyPlanError(f'typical dimension needs a '
                                    f'TYPICAL_VALUES entry; got {ref!r}')
        src['typical'] = ref
    if field is not None:
        src['field'] = field
    if raw is not None:
        src['raw'] = raw
        src['raw_unit'] = unit
    if rule is not None:
        src['rule'] = rule
    if solver_code is not None:
        src['solver_code'] = solver_code
    if basis is not None:
        src['basis'] = basis
    return {'value': (None if value is None else float(value)),
            'source': src}


#: Gövde içinde alanların arandığı kökler (``_ilk_alan`` ile aynı sıra).
FIELD_ROOTS = ('', 'motor_geometry')


def _alan_mevcut(md, alan):
    """``alan`` yolu gövdede (kök ya da ``motor_geometry``) VAR ve değeri
    ``None`` değil mi? D3'ün ``field_missing`` denetimi ve gerekçe kodu bu
    TEK fonksiyonu okur."""
    if not isinstance(md, dict) or not isinstance(alan, str):
        return False
    for kok in FIELD_ROOTS:
        dugum = md if not kok else md.get(kok)
        if not isinstance(dugum, dict):
            continue
        bulundu, deger = _yol(dugum, alan)
        if bulundu and deger is not None:
            return True
    return False


def _alan_kodu(md, alanlar):
    """Aranan alanlar için D3 kodu: hiçbiri yoksa ``field_missing``; biri
    VAR ama kullanılabilir pozitif sonlu değer değilse (sıfır, negatif,
    sonsuz, yanlış tür ya da uzunluk bandı dışı) ``field_not_positive``."""
    if any(_alan_mevcut(md, a) for a in alanlar or ()):
        return 'field_not_positive'
    return 'field_missing'


def cad_limit(ad):
    """``hrma.constants.CAD_LIMITS[ad]`` satırını SAYIYA çözer.

    Döner ``{'lo': int | None, 'hi': int | None, 'bound_field': str | None,
    'fields': (...)}``. ``range_from`` / ``max_from`` sayıyı tanımlandığı
    modülden okur (ikinci kopya yok); ``bound_field`` satırının tavanı
    yanıttan okunur (çağıran çözer).
    """
    from hrma.constants import CAD_LIMITS
    satir = CAD_LIMITS[ad]
    lo = hi = None
    if 'range_from' in satir:
        yol, anahtar = satir['range_from']
        lo, hi = _modul_sabiti(yol)[anahtar]
    elif 'max_from' in satir:
        # Alt sınır (en az 1 segment) çözümleyicinin kendi kuralıdır
        # (``_grain_segment_plan`` n < 1'i plan saymaz); burada yazılmaz.
        yol, anahtar = satir['max_from']
        hi = _modul_sabiti(yol)[anahtar]
    return {'lo': lo, 'hi': hi, 'bound_field': satir.get('bound_field'),
            'fields': tuple(satir['fields'])}


def _sayac_siniri(md, ad, yol, deger, ust=None):
    """Sayaç ``deger`` CAD_LIMITS[ad] aralığında mı? Değilse adlı ret.

    ``deger`` sayı değilse (None, metin) sınanmaz: sayaç olmayan değer
    plana parça ÜRETMEZ (tüketen kod onu zaten okumaz). ``ust`` verilirse
    (``bound_field`` satırları) üst sınır odur.
    """
    from hrma.utils.input_guard import finite_number
    v = finite_number(deger)
    if v is None:
        return
    sinir = cad_limit(ad)
    lo = sinir['lo']
    hi = ust if ust is not None else sinir['hi']
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise CadLimitError(ad, yol, f'{"" if lo is None else lo}..'
                                     f'{"" if hi is None else hi}')


def _kullanici_mi(kod):
    """Çözücü künye kodu "bu sayı istekten geldi" diyor mu?"""
    if not isinstance(kod, str):
        return False
    k = kod.lower()
    return any(m in k for m in ('user', 'request_value', 'caller',
                                'input'))


def _uzunluk_mm(md, anahtar):
    """Metre/mm belirsiz üst seviye uzunluk alanını mm'ye TEK çevrimle okur.

    Birim ``motor_geometry.resolve_length_m`` ile çözülür (depodaki tek
    kural); ham sayı ALANIN KENDİSİNDEN okunur, böylece ``value == raw *
    1000`` (metre) ya da ``value == raw`` (mm) tam eşitliği sınanabilir.
    Döner ``(mm | None, künye sözlüğü)``.
    """
    from hrma.export.motor_geometry import (EXPORT_LENGTH_FIELDS,
                                            LENGTH_SI_MAX_M, resolve_length_m)
    deger_m, nasil = resolve_length_m(
        md, anahtar, EXPORT_LENGTH_FIELDS.get(anahtar, LENGTH_SI_MAX_M))
    if deger_m is None:
        return None, {'field': anahtar, 'unit_resolution': nasil}
    if nasil == 'motor_geometry':
        alan, ham, birim = f'motor_geometry.{anahtar}', \
            md['motor_geometry'][anahtar], 'm'
    elif nasil in ('declared:m', 'si'):
        alan, ham, birim = anahtar, md[anahtar], 'm'
    else:  # 'declared:mm' / 'mm'
        alan, ham, birim = anahtar, md[anahtar], 'mm'
    ham = float(ham)
    mm = ham * M_TO_MM if birim == 'm' else ham
    return mm, {'field': alan, 'raw': ham, 'unit': birim,
                'unit_resolution': nasil}


# ---------------------------------------------------------------------------
# Saf geometri: kesit hücreleri, kırpma, girişim, temas
# ---------------------------------------------------------------------------
def _alan(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _cevre(poly):
    n = len(poly)
    return sum(math.hypot(poly[(i + 1) % n][0] - poly[i][0],
                          poly[(i + 1) % n][1] - poly[i][1])
               for i in range(n))


def _ccw(poly):
    return poly if _alan(poly) >= 0 else list(reversed(poly))


def _kapali_degil(poly):
    """Son nokta ilkini tekrarlıyorsa atar."""
    pts = [(float(x), float(r)) for x, r in poly]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    # Ardışık tekrarları at (sıfır boy kenar kulak kırpmayı bozar).
    temiz = []
    for p in pts:
        if not temiz or p != temiz[-1]:
            temiz.append(p)
    if len(temiz) > 1 and temiz[0] == temiz[-1]:
        temiz.pop()
    return temiz


def _ucgenlere_bol(poly):
    """Basit çokgeni kulak kırpma ile üçgenlere böler (dışbükey hücreler)."""
    pts = _ccw(_kapali_degil(poly))
    idx = list(range(len(pts)))
    ucgenler = []

    def _cross(o, a, b):
        return ((a[0] - o[0]) * (b[1] - o[1])
                - (a[1] - o[1]) * (b[0] - o[0]))

    def _icinde(p, a, b, c):
        d1 = _cross(a, b, p)
        d2 = _cross(b, c, p)
        d3 = _cross(c, a, p)
        return d1 >= 0 and d2 >= 0 and d3 >= 0

    koruma = 0
    while len(idx) > 3 and koruma < 100000:
        koruma += 1
        kulak = False
        for k in range(len(idx)):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = pts[i0], pts[i1], pts[i2]
            cr = _cross(a, b, c)
            if cr <= 1e-15:
                if abs(cr) <= 1e-15:
                    # Doğrusal köşe: at, üçgen üretme.
                    idx.pop(k)
                    kulak = True
                    break
                continue
            if any(_icinde(pts[j], a, b, c) for j in idx
                   if j not in (i0, i1, i2)):
                continue
            ucgenler.append([a, b, c])
            idx.pop(k)
            kulak = True
            break
        if not kulak:
            break
    if len(idx) == 3:
        a, b, c = (pts[i] for i in idx)
        if abs(_cross(a, b, c)) > 1e-15:
            ucgenler.append([a, b, c])
    return ucgenler


def _hucreler(poly):
    """Kesiti dışbükey hücrelere böler: dikdörtgen tek hücre, gerisi üçgen."""
    pts = _kapali_degil(poly)
    xs = sorted({p[0] for p in pts})
    rs = sorted({p[1] for p in pts})
    if len(pts) == 4 and len(xs) == 2 and len(rs) == 2:
        return [_ccw(pts)]
    return _ucgenlere_bol(pts)


def _kirp(konu, kirpici):
    """Sutherland–Hodgman: dışbükey ``konu`` ∩ dışbükey ``kirpici``."""
    cikti = list(konu)
    n = len(kirpici)
    for i in range(n):
        a, b = kirpici[i], kirpici[(i + 1) % n]
        girdi, cikti = cikti, []
        if not girdi:
            break

        def _ic(p):
            return ((b[0] - a[0]) * (p[1] - a[1])
                    - (b[1] - a[1]) * (p[0] - a[0])) >= 0

        def _kesisim(p, q):
            x1, y1, x2, y2 = p[0], p[1], q[0], q[1]
            x3, y3, x4, y4 = a[0], a[1], b[0], b[1]
            den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
            if den == 0:
                return q
            t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
            return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))

        for j in range(len(girdi)):
            p, q = girdi[j - 1], girdi[j]
            if _ic(q):
                if not _ic(p):
                    cikti.append(_kesisim(p, q))
                cikti.append(q)
            elif _ic(p):
                cikti.append(_kesisim(p, q))
    return cikti


def section_overlap(poly_a, poly_b):
    """İki r–z kesitinin örtüşmesi. Döner ``{'area_mm2', 'depth_mm', 'x_mm',
    'r_mm'}`` (son ikisi örtüşme bölgesinin sınır kutusu, yoksa None).

    ``depth_mm`` örtüşme hücrelerinin en büyük ``2·alan/çevre`` değeridir
    (ince bir şeridin kalınlığı; dikdörtgende kısa kenara yakınsar).
    Eksenel simetrik iki katı ancak kesitleri pozitif alanla örtüşürse
    hacimce kesişir.
    """
    toplam, derin = 0.0, 0.0
    xs, rs = [], []
    ha, hb = _hucreler(poly_a), _hucreler(poly_b)
    for ca in ha:
        xa = [p[0] for p in ca]
        ra = [p[1] for p in ca]
        for cb in hb:
            if (max(xa) <= min(p[0] for p in cb)
                    or min(xa) >= max(p[0] for p in cb)
                    or max(ra) <= min(p[1] for p in cb)
                    or min(ra) >= max(p[1] for p in cb)):
                continue
            ortak = _kirp(ca, cb)
            if len(ortak) < 3:
                continue
            a = abs(_alan(ortak))
            if a <= 0.0:
                continue
            toplam += a
            xs.extend(p[0] for p in ortak)
            rs.extend(p[1] for p in ortak)
            c = _cevre(ortak)
            if c > 0:
                derin = max(derin, 2.0 * a / c)
    return {'area_mm2': toplam, 'depth_mm': derin,
            'x_mm': [min(xs), max(xs)] if xs else None,
            'r_mm': [min(rs), max(rs)] if rs else None}


def _parca_uzaklik(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0.0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def section_distance(poly_a, poly_b):
    """İki kesit sınırı arasındaki en kısa uzaklık [mm] (örtüşme ayrıca)."""
    pa, pb = _kapali_degil(poly_a), _kapali_degil(poly_b)
    en = math.inf
    for i in range(len(pa)):
        a1, a2 = pa[i], pa[(i + 1) % len(pa)]
        for j in range(len(pb)):
            b1, b2 = pb[j], pb[(j + 1) % len(pb)]
            en = min(en, _parca_uzaklik(a1, b1, b2), _parca_uzaklik(a2, b1, b2),
                     _parca_uzaklik(b1, a1, a2), _parca_uzaklik(b2, a1, a2))
            if en == 0.0:
                return 0.0
    return en


def profile_volume_mm3(profile):
    """Kapalı r–z profilinin eksen etrafında döndürülmüş hacmi [mm³].

    Pappus–Guldinus: ``V = 2π · r̄ · A``; çokgen için kapalı biçim
    ``V = (π/3) · |Σ (r_i + r_{i+1}) (x_i r_{i+1} − x_{i+1} r_i)|``
    (sembolik doğrulama kanıt dizininde). OCC'siz ikinci yol: STEP'in OCC
    hacmiyle kıyaslanır.
    """
    pts = _kapali_degil(profile)
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, r1 = pts[i]
        x2, r2 = pts[(i + 1) % n]
        s += (r1 + r2) * (x1 * r2 - x2 * r1)
    return abs(math.pi / 3.0 * s)


def _delik_hacmi_mm3(h, kalinlik):
    """İki paralel yüzü delen (eğik olabilir) deliklerin hacmi: eksen boyu
    ``t / cos θ``, kesit ``π d²/4`` (Cavalieri; kapalı biçim)."""
    egim = math.radians(float(h.get('incline_deg') or 0.0))
    return (h['n'] * math.pi * (h['d_mm'] / 2.0) ** 2 * kalinlik
            / math.cos(egim))


def port_area_mm2(ilkeller):
    """Port ilkellerinin BİRLEŞİM alanı (kapalı biçim).

    Üç durum: ayrık daireler; tek çokgen; merkezi daire + merkezden çıkan
    özdeş radyal yarıklar (daire dışında ayrık). Başka bir birleşim için alan
    uydurulmaz: ``AssemblyPlanError``."""
    if any(p['type'] in ('path', 'helix_tube') for p in ilkeller):
        # Hibrit çok portlu tane: ayrık portlar (``PortSet`` aralık kapısı);
        # üst üste binme kurulan katının hacim denetiminde yakalanır.
        from hrma.export.cad_hybrid_ports import primitive_area_mm2
        return sum(primitive_area_mm2(p) for p in ilkeller)
    daireler = [p for p in ilkeller if p['type'] == 'circle']
    cokgenler = [p for p in ilkeller if p['type'] == 'polygon']
    if daireler and not cokgenler:
        for i, a in enumerate(daireler):
            for b in daireler[i + 1:]:
                if math.dist(a['center_mm'], b['center_mm']) < \
                        (a['r_mm'] + b['r_mm']) * (1.0 - 1e-9):
                    raise AssemblyPlanError('port circles overlap')
        return sum(math.pi * p['r_mm'] ** 2 for p in daireler)
    if len(cokgenler) == 1 and not daireler:
        return abs(_alan(cokgenler[0]['points_mm']))
    if len(daireler) == 1 and daireler[0]['center_mm'] == [0.0, 0.0]:
        r = daireler[0]['r_mm']
        n = len(cokgenler)
        toplam = math.pi * r * r
        for q in cokgenler:
            nok = q['points_mm']
            # Dörtgen: (+h, 0) -> (uç, +h) -> (uç, -h) -> (0, -h).
            h = 0.5 * math.dist(nok[1], nok[2])
            uc = math.dist(nok[0], nok[1])
            if not (len(nok) == 4 and h < r < uc and (
                    n < 2 or h / math.sin(math.pi / n) <= r)):
                raise AssemblyPlanError('slots overlap outside the port')
            toplam += 2.0 * h * uc - (h * math.sqrt(r * r - h * h)
                                      + r * r * math.asin(h / r))
        return toplam
    raise AssemblyPlanError('no closed-form area for this port union')


def volume_basis(geo):
    """``volume_mm3``ün dayanağı (``VOLUME_BASES``)."""
    return 'section_polygon' if geo.get('kind') in SEGMENT_KINDS else 'exact'


def part_volume_mm3(part):
    """Parçanın plan hacmi [mm³], türüne göre (dayanağı ``volume_basis``)."""
    geo = part['geometry']
    tur = geo.get('kind')
    if tur == 'extrude_section':
        R = geo['outer_radius_mm']
        v = math.pi * R * R * (geo['x1_mm'] - geo['x0_mm'])
        for port in geo['ports']:
            v -= port_area_mm2(port['primitives']) * (port['x1_mm']
                                                      - port['x0_mm'])
        return v
    if tur == 'revolve_curve':
        # Hacimde yay kendi eğrisiyle okunur: kesit çokgeni yaya üç nokta
        # verir, yarım küre kubbede hacmi %15 eksik çıkarıyordu.
        return profile_volume_mm3(section_polygon(
            [dict(s, points=_yay_noktalari(s['points']))
             if s['type'] == 'arc' else s for s in geo['segments']])[0])
    v = profile_volume_mm3(geo['profile_rz_mm'])
    if tur == 'channel_array':
        from hrma.export.cad_jacket import channel_volume_mm3
        dis = _dis_kontur(geo)
        kanal = geo['channels']
        return v - kanal['count'] * channel_volume_mm3(kanal, dis)
    kutu = _kutu(geo['profile_rz_mm'])
    kalinlik = kutu['x_mm'][1] - kutu['x_mm'][0]
    for h in geo.get('holes') or ():
        v -= _delik_hacmi_mm3(h, kalinlik)
    return v


#: Hacim hesabında yay başına kiriş sayısı (kiriş hatası yarım dairede
#: yarıçapın 3e-4 katı; ölçü değil).
ARC_VOLUME_SAMPLES = 64


def _yay_noktalari(uc_nokta):
    """Üç noktadan geçen yayın ``ARC_VOLUME_SAMPLES + 1`` noktası; uçlar
    verildiği gibi. Üç nokta doğrusalsa kendileri döner."""
    (x0, r0), (x1, r1), (x2, r2) = ((float(x), float(r))
                                    for x, r in uc_nokta)
    d = 2.0 * (x0 * (r1 - r2) + x1 * (r2 - r0) + x2 * (r0 - r1))
    olcek = max(abs(v) for v in (x0 - x1, x1 - x2, r0 - r1, r1 - r2))
    if abs(d) <= 1e-12 * olcek * olcek:
        return [[x0, r0], [x1, r1], [x2, r2]]
    k0, k1, k2 = x0 * x0 + r0 * r0, x1 * x1 + r1 * r1, x2 * x2 + r2 * r2
    cx = (k0 * (r1 - r2) + k1 * (r2 - r0) + k2 * (r0 - r1)) / d
    cr = (k0 * (x2 - x1) + k1 * (x0 - x2) + k2 * (x1 - x0)) / d
    R = math.hypot(x0 - cx, r0 - cr)
    a0, a1, a2 = (math.atan2(r - cr, x - cx)
                  for x, r in ((x0, r0), (x1, r1), (x2, r2)))
    tur = 2.0 * math.pi
    son = (a2 - a0) % tur
    if (a1 - a0) % tur > son:
        son -= tur
    n = ARC_VOLUME_SAMPLES
    return [[x0, r0]] + [
        [cx + R * math.cos(a0 + son * i / n),
         max(0.0, cr + R * math.sin(a0 + son * i / n))]
        for i in range(1, n)] + [[x2, r2]]


def section_polygon(segments):
    """Kenar zincirinin kesit çokgeni: ``(noktalar, kenar -> parça)``.

    Ardışık parçaların ortak noktası bir kez yazılır; çokgenin i. kenarı
    ``kenar[i]`` numaralı parçaya aittir. ``arc`` üç noktasıyla okunur."""
    nok, kenar = [], []
    for i, s in enumerate(segments):
        for p in s['points'][:-1]:
            nok.append([float(p[0]), float(p[1])])
            kenar.append(i)
    return nok, kenar


def _dis_kontur(geo):
    """``channel_array`` zarfının dış yüz noktaları (artan x)."""
    dis = []
    for i in geo['channels']['outer_segments']:
        for p in geo['segments'][i]['points']:
            if not dis or dis[-1] != list(p):
                dis.append(list(p))
    return sorted(dis)


def _dikdortgen(x0, x1, r0, r1):
    """[x0,x1]×[r0,r1] kapalı r–z profili (saat yönü tersi)."""
    return [[float(x0), float(r0)], [float(x1), float(r0)],
            [float(x1), float(r1)], [float(x0), float(r1)]]


def _kutu(poly):
    xs = [p[0] for p in poly]
    rs = [p[1] for p in poly]
    return {'x_mm': [min(xs), max(xs)], 'r_mm': [min(rs), max(rs)]}


# ---------------------------------------------------------------------------
# İmza
# ---------------------------------------------------------------------------
def canonical_json(obj):
    """Kararlı JSON: sıralı anahtar, boşluksuz, NaN yasak."""
    return json.dumps(obj, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False)


def _ozet(obj):
    return hashlib.sha256(canonical_json(obj).encode('utf-8')).hexdigest()[
        :SIGNATURE_HEX_LENGTH]


def plan_signature(parts, rules_version, schema_version=SCHEMA_VERSION):
    """``sha256(canonical_json({schema_version, rules_version,
    parts}))[:16]`` (B1 §2.2). ``parts`` = plan ``parts`` listesi (yalnız
    çizilen parçalar). Zaman damgası girmez (D5)."""
    return _ozet({'schema_version': schema_version,
                  'rules_version': rules_version, 'parts': parts})


def geometry_signature(parts):
    """``sha256(canonical_json([p.geometry for p in parts]))[:16]`` (B1
    §2.2): yalnız şekil; künye metni değişince sabit kalır."""
    return _ozet([p['geometry'] for p in parts])


def rules_version():
    """Kural ve tablo künyelerinin özeti (B1 §2.2 ``rules_version``).

    ``ASSUMED_RULES`` (metin, sınıf, tanım yeri VE tanımlandığı modülden
    okunan sayısı) ∪ ``TYPICAL_VALUES`` ∪ ``STANDARD_TABLES``. Bir kural
    sayısı, künye metni ya da tablo değişirse sürüm de değişir.
    """
    degerler = assumed_rule_values()
    kurallar = {ad: dict(satir, value=degerler[ad])
                for ad, satir in ASSUMED_RULES.items()}
    return _ozet({'assumed_rules': kurallar,
                  'typical_values': TYPICAL_VALUES,
                  'standard_tables': STANDARD_TABLES})


# ---------------------------------------------------------------------------
# Plan kurucu
# ---------------------------------------------------------------------------
class _Kurucu:
    """Tek planın ara durumu (parça, çizilmeyen, bölge, temas listeleri)."""

    def __init__(self, motor_type):
        self.motor_type = motor_type
        self.katalog = {k[0]: k for k in PART_CATALOG[motor_type]}
        self.parts = []
        self.not_modelled = []
        self.regions = []
        self.contacts = []
        self.declared_global = []
        self.invalid_fields = []
        # Çapasız planda aranan çapa alanları ve D3 kodu (ek parçalar da
        # aynı gerekçeyle düşer).
        self.capa_alanlari = []
        self.capa_kodu = None
        # Lüle iç konturu (yüz etiketleri: lüle geçidi gaz bölgesidir).
        self.lule_ic = None
        self.detail = 'envelope'
        # Çizilen enjektör deseninin bağ kaydı (``checks.ligament``).
        self.bag = None

    def _kat(self, pid):
        return self.katalog[pid]

    def parca(self, pid, profile, dims, declared=(), material=None,
              holes=None, name=None, segments=None, geometry=None):
        """Çizilen parça. ``profile``: r–z çokgeni; ``segments`` verilirse
        ``revolve_curve`` (çokgen zincirden); ``geometry``: hazır tür kaydı."""
        _i, ad, grup, rol, sinif = self._kat(pid)
        if geometry is not None:
            geo = dict(geometry, profile_axes=list(PROFILE_AXES))
        elif segments is not None:
            geo = {'kind': 'revolve_curve',
                   'profile_axes': list(PROFILE_AXES), 'segments': segments}
        else:
            geo = {'kind': 'revolve', 'profile_axes': list(PROFILE_AXES),
                   'profile_rz_mm': [[float(x), float(r)]
                                     for x, r in profile]}
        if geo['kind'] in SEGMENT_KINDS:
            geo['profile_rz_mm'] = section_polygon(geo['segments'])[0]
        if holes:
            geo['holes'] = holes
        kayit = {'id': pid, 'name': name or ad, 'group': grup, 'role': rol,
                 'class': sinif,
                 'load_bearing': sinif not in NON_LOAD_BEARING_CLASSES,
                 'material': material, 'color': ROLE_COLORS[rol],
                 'drawn': True, 'geometry': geo, 'dims': dims,
                 'declared': list(declared)}
        kayit['bbox_mm'] = _kutu(geo['profile_rz_mm'])
        self.parts.append(kayit)
        return kayit

    def cizilmez(self, pid, kind, reason, reason_code, replaced_by=None,
                 fields=None, name=None, extra=None):
        if reason_code not in REASON_CODES:
            raise ValueError(f'reason_code {reason_code!r} is not in '
                             'REASON_CODES')
        _i, ad, grup, rol, sinif = self._kat(pid)
        kayit = {'id': pid, 'name': name or ad, 'group': grup, 'role': rol,
                 'class': sinif, 'kind': kind, 'reason_code': reason_code,
                 'reason': reason}
        if replaced_by:
            kayit['replaced_by'] = replaced_by
        if fields:
            kayit['fields_looked_for'] = list(fields)
        if extra:
            kayit.update(extra)
        self.not_modelled.append(kayit)
        return kayit

    def bolge(self, pid, x0, x1, dims, declared=()):
        _i, ad, _g, _r, _s = self._kat(pid)
        self.regions.append({'id': pid, 'name': ad, 'x_mm': [float(x0),
                                                             float(x1)],
                             'dims': dims, 'declared': list(declared)})

    def temas(self, a, b, kind, gap_mm, basis):
        self.contacts.append({'a': a, 'b': b, 'kind': kind,
                              'gap_mm': float(gap_mm), 'basis': basis})


def _malzeme(md, yollar, not_=None):
    """Yayımlanan malzeme anahtarı; yoksa None (malzeme UYDURULMAZ)."""
    for kok in ('', 'motor_geometry'):
        dugum = md if not kok else md.get(kok)
        if not isinstance(dugum, dict):
            continue
        for y in yollar:
            bulundu, deger = _yol(dugum, y)
            if bulundu and isinstance(deger, str) and deger.strip():
                kayit = {'key': deger.strip(),
                         'field': f'{kok}.{y}' if kok else y}
                if not_:
                    kayit['note'] = not_
                return kayit
    return None


def _cidar(md, k):
    """Kamara/kasa cidarı — ``cad_visualization._chamber_wall_design`` kararı
    ile, değer ise SEÇİLEN alanın kendisinden (bit-aynı)."""
    from hrma.export.cad_visualization import (CHAMBER_WALL_SCHEMAS,
                                               _chamber_wall_design)
    tasarim = _chamber_wall_design(md)
    blok_adi = tasarim.get('schema')
    if tasarim['thickness_m'] is None or blok_adi is None:
        kabul = [f'structural_analysis.{b}.{a}'
                 for b, u, o, _y in CHAMBER_WALL_SCHEMAS for a in (u, o)]
        return None, kabul, tasarim
    struct = md.get('structural_analysis') or {}
    blok = struct.get(blok_adi) or {}
    for b, kullanilan, onerilen, _y in CHAMBER_WALL_SCHEMAS:
        if b != blok_adi:
            continue
        for anahtar in (kullanilan, onerilen):
            v = _sonlu(blok.get(anahtar))
            if v is not None and abs(v / 1000.0 - tasarim['thickness_m']) \
                    <= 1e-15:
                kod = blok.get('wall_thickness_source')
                tur = 'user' if _kullanici_mi(kod) else 'solver'
                return _dim(v, tur,
                            field=f'structural_analysis.{blok_adi}.{anahtar}',
                            raw=v, unit='mm', solver_code=kod,
                            basis=tasarim['source']), None, tasarim
    # V308 CAD-CV1: blok var ama hiçbir alan tasarım kalınlığına eşit değil.
    # Aranan alanlar adıyla döner (D3: "field_missing" boş alan listesiyle
    # yazılamaz; alan VAR olduğu için kod field_not_positive olur).
    return None, [f'structural_analysis.{blok_adi}.{a}'
                  for b, u, o, _y in CHAMBER_WALL_SCHEMAS if b == blok_adi
                  for a in (u, o)], tasarim


def build_plan(motor_data, motor_type, injector=None, extra_groups=None,
               detail='envelope'):
    """Motor sonucundan ``cad_assembly`` v1 planını kurar.

    ``motor_data`` ihraç uçlarının aldığı gövdedir (hibrit
    ``currentResults.motor``, katı/sıvı ``currentResults.motor_geometry``);
    tam ``/calculate_*`` yanıtı da verilebilir — alanlar gövdeye göreli
    yollarla aranır (kök, sonra ``motor_geometry``). ``injector`` hibrit
    sayfanın ayrı tuttuğu enjektör paneli bloğudur (K-1 kablolaması);
    gövdede ``injector`` yoksa oraya konur. ``extra_groups`` turbo/besleme
    planlarının ekleme noktasıdır (turbo B1 §6, besleme B1 §6): ``[{'group':
    '70_ad', 'parts': [<parça şeması>...]}]``. ``detail``: ``DETAIL_LEVELS``
    (kanallı astar + ceket ve gerçek enjektör deseni yalnız ``full``da).

    Veri eksikliği hata DEĞİLDİR: çözülemeyen parça ``not_modelled``
    listesine gerekçesiyle girer. ``AssemblyPlanError`` yalnız biçim
    hatasında (motor tipi, ``extra_groups`` şeması) yükselir.
    """
    from hrma.constants import MOTOR_TYPES
    if not isinstance(motor_type, str) or \
            motor_type.strip().lower() not in MOTOR_TYPES:
        raise AssemblyPlanError(
            f'motor_type must be one of {list(MOTOR_TYPES)}; received '
            f'{motor_type!r}. The part set depends on it, so no substitute '
            'type is assumed.')
    if detail not in DETAIL_LEVELS:
        raise AssemblyPlanError(f'detail must be one of {list(DETAIL_LEVELS)}')
    motor_type = motor_type.strip().lower()
    ham = dict(motor_data) if isinstance(motor_data, dict) else {}
    injector_supplied = isinstance(injector, dict) and bool(injector)
    if injector_supplied and not isinstance(ham.get('injector'), dict):
        ham['injector'] = dict(injector)

    k = _Kurucu(motor_type)
    k.detail = detail
    kurallar = assumed_rule_values()

    # ---- Çapa: kamara boyu, deliği, cidarı ---------------------------------
    L, L_k = _uzunluk_mm(ham, 'chamber_length')
    D, D_k = _uzunluk_mm(ham, 'chamber_diameter')
    cidar, cidar_kabul, cidar_tasarim = _cidar(ham, k)
    if L is None:
        k.invalid_fields.append({'field': 'chamber_length',
                                 'reason': 'unresolved',
                                 'unit_resolution': L_k.get('unit_resolution')})
    if D is None:
        k.invalid_fields.append({'field': 'chamber_diameter',
                                 'reason': 'unresolved',
                                 'unit_resolution': D_k.get('unit_resolution')})
    if cidar is None:
        k.invalid_fields.append({'field': (cidar_kabul or ['?'])[0],
                                 'reason': 'not_supplied',
                                 'accepted_paths': cidar_kabul or []})

    if L is None or D is None or cidar is None:
        # Plan çapasız kurulamaz: HİÇBİR parça çizilmez, katalog gerekçeli.
        neden = ('the assembly cannot be anchored: chamber length, chamber '
                 'bore and chamber wall must all be published (see '
                 'invalid_fields); no part is placed on a guessed frame')
        capa_alanlari = []
        for f in k.invalid_fields:
            capa_alanlari.extend(f.get('accepted_paths') or ())
            if f['field'] != '?' and f['field'] not in capa_alanlari:
                capa_alanlari.append(f['field'])
        capa_kodu = _alan_kodu(ham, capa_alanlari)
        k.capa_alanlari, k.capa_kodu = list(capa_alanlari), capa_kodu
        for pid, *_r in PART_CATALOG[motor_type]:
            k.cizilmez(pid, 'not_modelled', neden, capa_kodu,
                       fields=capa_alanlari)
        return _bitir(k, ham, motor_type, injector_supplied, extra_groups,
                      status='not_drawable')

    rc = D / 2.0
    t_w = cidar['value']
    dims_kamara = {
        'bore_diameter_mm': _dim(D, 'solver', field=D_k['field'],
                                 raw=D_k['raw'], unit=D_k['unit']),
        'chamber_length_mm': _dim(L, 'solver', field=L_k['field'],
                                  raw=L_k['raw'], unit=L_k['unit']),
        'wall_thickness_mm': cidar,
    }
    cidar_beyan = []
    if cidar_tasarim.get('note'):
        cidar_beyan.append(cidar_tasarim['note'])
    sf = cidar_tasarim.get('safety_factor')
    if sf is not None and cidar_tasarim.get('safety_factor_is_measured') \
            is True and sf < 1.0:
        cidar_beyan.append(f'safety factor at this wall = {sf:.4f} - BELOW '
                           '1.0, THE WALL FAILS (drawn as published, K-7)')

    # ---- Enjektör plakası ve baş payı ---------------------------------------
    plaka = None
    if motor_type in ('hybrid', 'liquid'):
        plaka = _enjektor_plakasi(ham, k, motor_type, rc, kurallar)
    if plaka is not None and plaka['x1'] > L:
        # CAD'in STEP kapısıyla aynı hüküm (``shorter_than_injector_plate``):
        # kamaraya sığmayan plaka lüleye taşar; ölçü uydurulmaz, çizilmez.
        k.cizilmez(plaka['id'], 'not_modelled',
                   f'the injector plate ({plaka["t"]:.4g} mm, seated at '
                   f'x = {plaka["x0"]:.4g} mm) does not fit inside the '
                   f'{L:.4g} mm chamber (shorter_than_injector_plate, the '
                   'STEP export refuses the same input)', 'fit_failed',
                   extra={'dims': plaka['dims']})
        plaka = None
    # Kapak iç yüzü x = 0'dadır; boru öne UZAMAZ (plenum yok, CAD H8).
    x_on = 0.0

    # ---- Kasa borusu ---------------------------------------------------------
    kasa_id = {'solid': 'S01', 'hybrid': 'H01', 'liquid': 'L05'}[motor_type]
    kasa_dims = dict(dims_kamara)
    kasa_beyan = list(cidar_beyan)
    # CV-5: kanallı astar kasa + lüle cidarının yerini alır (tek parça).
    kanalli = (motor_type == 'liquid' and detail == 'full'
               and _kanalli_cidar(ham, k, L, kasa_dims, kasa_beyan))
    # V310/T23: ablatif sıvıda kabuk astarın DIŞINDADIR (oda ve nozul).
    ablatif = _ablatif_kabuk(ham, k, D, kasa_dims, kasa_beyan, plaka) \
        if motor_type == 'liquid' and not kanalli else None
    r_dis = rc + t_w if ablatif is None else ablatif['r_outer_mm']
    if ablatif is not None:
        pass                            # L05, L10 ve L09 çizildi
    elif not kanalli:
        k.parca(kasa_id, _dikdortgen(x_on, L, rc, rc + t_w), kasa_dims,
                declared=kasa_beyan,
                material=_malzeme(ham, ('structural_analysis.case_analysis'
                                        '.case_material',
                                        'structural_analysis.chamber_structure'
                                        '.material_key',
                                        'chamber_material')))

    # ---- Ön kapak -----------------------------------------------------------
    kapak_id = {'solid': 'S02', 'hybrid': 'H02', 'liquid': 'L16'}[motor_type]
    kapak, kapak_alan = _ilk_alan(
        ham, ('structural_analysis.end_cap_analysis.flat_head_thickness',))
    # Karar K5 (3.1.0): katıda çizilen kapak çözücünün seçtiği kapaktır.
    from hrma.export.solid_closure import (closure_geometry, dished_segments,
                                           published_closure)
    kapak_tipi, kapak_t = (published_closure(ham) if motor_type == 'solid'
                           else (None, None))
    if kapak_tipi is not None:
        kapak, kapak_alan = kapak_t, ('structural_analysis.end_cap_analysis'
                                      '.closure_thickness_mm')
    if kapak is None:
        kapak_alan = kapak_alan or ('structural_analysis.end_cap_analysis'
                                    '.flat_head_thickness')
        k.cizilmez(kapak_id, 'new_calc_required',
                   f'closure head thickness is not published ({kapak_alan})'
                   '; a pressure-boundary thickness is never drawn from an '
                   'assumed rule (karar 1)',
                   _alan_kodu(ham, [kapak_alan]), fields=[kapak_alan])
    else:
        _b, cap_blok = _yol(ham, kapak_alan.rsplit('.', 1)[0])
        kapak_beyan = ['flat closure head drawn as a disc of the case outer '
                       'diameter (the export and scene definition)']
        if kapak_tipi is None and isinstance(cap_blok, dict) and \
                cap_blok.get('recommended_type') == 'dished':
            kapak_beyan.append('the analysis recommends a DISHED head; this '
                               'plan models a FLAT head, so the flat-head '
                               'thickness is used')
        kapak_beyan.append('closure flange lip (bolt circle + edge margin) '
                           'NOT drawn: flange thickness needs F-CAD-2')
        kapak_olcu = {'thickness_mm': _dim(kapak, 'solver', field=kapak_alan,
                                           raw=kapak, unit='mm')}
        kapak_kenar = None
        if kapak_tipi == 'dished':
            kapak_kenar = dished_segments(rc, kapak)
            kapak_beyan = [
                '2:1 ellipsoidal closure of constant thickness on the case '
                'bore, butt-welded to the front face of the case tube; the '
                'weld and the straight flange of a formed head are not drawn']
            olcu = closure_geometry('dished', rc, rc + t_w, kapak)
            kapak_olcu['head_depth_mm'] = _dim(
                olcu['depth_mm'], 'solver', field=(
                    'structural_analysis.end_cap_analysis.closure_depth_mm'),
                raw=cap_blok.get('closure_depth_mm'), unit='mm')
        if isinstance(cap_blok, dict) and cap_blok.get(
                'closure_thickness_governed_by') == 'manufacturing_minimum':
            kapak_beyan.append(
                'thickness is the manufacturing minimum of the case wall '
                '(case_analysis.wall_thickness_manufacturing_floor_mm); the '
                'pressure needs less (closure_required_thickness_mm)')
        kapak_kaydi = k.parca(
                kapak_id, (None if kapak_kenar else _dikdortgen(
                    x_on - kapak, x_on, 0.0, r_dis)),
                kapak_olcu, segments=kapak_kenar,
                declared=kapak_beyan,
                material=_malzeme(ham, ('structural_analysis.end_cap_analysis'
                                        '.material_key',
                                        'structural_analysis.end_cap_analysis'
                                        '.case_material',
                                        'structural_analysis.case_analysis'
                                        '.case_material',
                                        'structural_analysis'
                                        '.chamber_structure.material_key',
                                        'chamber_material')))
        if kapak_kenar:
            from hrma.export.solid_closure import WELDED_JOINT
            kapak_kaydi.update(WELDED_JOINT)
        k.temas(kapak_id, kasa_id, 'axial_face', 0.0,
                'closure inner face on the tube front face')

    # ---- Plaka parçası (çözüldüyse) -----------------------------------------
    if plaka is not None:
        plaka_id = plaka['id']
        k.parca(plaka_id, _dikdortgen(plaka['x0'], plaka['x1'],
                                      plaka.get('r_in', 0.0), rc),
                plaka['dims'], declared=plaka['declared'],
                material=plaka['material'], holes=plaka['holes'])
        k.temas(plaka_id, kasa_id, 'radial_face', 0.0,
                'plate outer diameter = chamber bore (line-to-line fit)')
        if kapak is not None:
            # Kapak iç yüzü x = x_on = 0; boşluk CAD'in oturma yerinden.
            k.temas(kapak_id, plaka_id, 'axial_gap', plaka['x0'] - x_on,
                    'plate seated on the closure-head inner face '
                    '(INJECTOR_PLATE_SEAT_RULE, CAD single rule)')
        manifold_id = 'H04' if motor_type == 'hybrid' else 'L02'
        k.cizilmez(manifold_id, 'new_calc_required',
                   'manifold dome / plenum is not sized; the plate seats on '
                   'the closure-head inner face (CAD single rule '
                   'injector_plate_axial_span_mm), no plenum gap is assumed '
                   'and no dome solid is drawn', 'calc_not_available',
                   replaced_by='F-CAD-7')

    # ---- Motor tipine özgü parçalar -----------------------------------------
    if motor_type == 'solid':
        _kati_parcalar(ham, k, L, rc, t_w, kurallar, kasa_id)
    elif motor_type == 'hybrid':
        _hibrit_parcalar(ham, k, L, rc, t_w, kurallar, kasa_id, plaka)
    else:
        _sivi_parcalar(ham, k, L, rc, t_w, kurallar, kasa_id, plaka)

    # ---- Lüle ----------------------------------------------------------------
    if not kanalli and ablatif is None:
        _lule(ham, k, L, rc, t_w, kurallar, kasa_id)

    # ---- Bağlantı elemanları (ortak) -----------------------------------------
    _baglanti_elemanlari(ham, k, rc)

    return _bitir(k, ham, motor_type, injector_supplied, extra_groups,
                  status='ok')


def _enjektor_plakasi(md, k, motor_type, rc, kurallar):
    """Plaka kalınlığı + delik planı. Çözülemezse ``None`` (+ not_modelled).

    Kalınlık YALNIZ ``injector_design.plate_thickness_mm``den okunur (A1a
    CM-H1 künyesiyle; sahne ``publishedPartPlan`` ile aynı kural).
    ``injector_results.plate_structural`` üçüncü yolu CM-H1 DEVİR'i
    kapanana kadar okunmaz: kazanılmamış modül varsayılanı taşıyabilir.
    """
    from hrma.export.step_export import resolve_injector_circuits
    pid = 'H03' if motor_type == 'hybrid' else 'L01'
    blok, blok_adi, devreler, eksik = resolve_injector_circuits(
        md, motor_type=motor_type)
    if blok is None:
        k.cizilmez(pid, 'not_modelled',
                   'this result publishes no injector block '
                   '(injector_results / injector_design / injector)',
                   _alan_kodu(md, ['injector_design', 'injector_results',
                                   'injector']),
                   fields=['injector_design', 'injector_results', 'injector'])
        return None
    if not devreler:
        k.cizilmez(pid, 'not_modelled',
                   'injector orifice count / diameter could not be resolved '
                   f'from {blok_adi}; no orifice plan is assumed',
                   _alan_kodu(md, [f'{blok_adi}.number_of_orifices',
                                   f'{blok_adi}.orifice_diameter_mm']),
                   fields=[f'{blok_adi}.number_of_orifices',
                           f'{blok_adi}.orifice_diameter_mm'])
        return None
    inj = md.get('injector_design') if isinstance(
        md.get('injector_design'), dict) else {}
    t = _pozitif(inj.get('plate_thickness_mm'))
    t_alan = 'injector_design.plate_thickness_mm'
    yayimlanan = None
    if t is None and motor_type == 'liquid' and k.detail == 'full':
        from hrma.export.cad_injector_head import published_plate
        yayimlanan = published_plate(md)
        if yayimlanan is not None:
            t, t_alan = yayimlanan['t'], yayimlanan['field']
    if t is None and motor_type == 'liquid' and k.detail == 'full':
        denetim = md.get('injector_plate_structural')
        durum = denetim.get('status') if isinstance(denetim, dict) else None
        k.cizilmez(pid, 'new_calc_required',
                   'injector plate thickness is not published'
                   + (f' (injector_plate_structural.status = {durum!r}: '
                      'select an injector plate material to size it)'
                      if durum == 'not_requested' else '')
                   + '; a pressure-boundary thickness is never assumed '
                   '(karar 1)',
                   'calc_status_not_sized' if durum is not None else
                   _alan_kodu(md, ['injector_design.plate_thickness_mm',
                                   'injector_plate_structural']),
                   fields=['injector_design.plate_thickness_mm',
                           'injector_plate_structural'],
                   extra={'orifice_plan_available': [
                       {'circuit': c['name'], 'n': c['n'], 'd_mm': c['d_mm']}
                       for c in devreler]})
        return None
    if t is None:
        neden = ('injector plate thickness is not published '
                 '(injector_design.plate_thickness_mm); a pressure-boundary '
                 'thickness is never assumed (karar 1)')
        if motor_type == 'liquid':
            # Tam motorun plakası kısa orifis, havşa ve yakıt galerisiyle
            # ``part_injector_plate``te boyutlanır. Burada düz delikli ikinci
            # bir plaka çizmek aynı motorda iki ayrı enjektör gösterirdi.
            neden += ('; the full motor assembly sizes the plate with its '
                      'counterbores and fuel galleries and draws it')
        plaka_kodu = _alan_kodu(md, ['injector_design.plate_thickness_mm'])
        if motor_type == 'liquid' and plaka_kodu == 'field_missing':
            plaka_kodu = 'calc_not_available'
        k.cizilmez(pid, 'new_calc_required', neden, plaka_kodu,
                   replaced_by='F-CAD-9' if motor_type == 'liquid' else None,
                   fields=['injector_design.plate_thickness_mm'],
                   extra={'orifice_plan_available': [
                       {'circuit': c['name'], 'n': c['n'], 'd_mm': c['d_mm']}
                       for c in devreler]})
        return None
    kod = inj.get('plate_thickness_source')
    dims = {'thickness_mm': _dim(
        t, 'user' if _kullanici_mi(kod) else 'solver',
        field=t_alan, raw=t, unit='mm',
        solver_code=kod if yayimlanan is None else yayimlanan['status'],
        basis=(inj.get('plate_thickness_basis')
               if isinstance(inj.get('plate_thickness_basis'), str)
               else None))}
    # V301 CAD-2 kalem 2/4: pintle yüz plakasında TEK delik vardır, kanonik
    # anülüs deliği (STEP/STL/sahne ile aynı çözümleyici); devrenin eşdeğer
    # orifis planı delinmez.
    from hrma.export.cad_visualization import (
        PintleCADError, pintle_cad_geometry, pintle_type_claimed)
    if pintle_type_claimed(md):
        from hrma.export.motor_geometry import normalise_export_geometry
        try:
            _pg = pintle_cad_geometry(normalise_export_geometry(md)[0])
        except PintleCADError as _hata:
            k.cizilmez(pid, 'not_modelled',
                       f'pintle faceplate refused: {_hata}', 'gate_refused')
            return None
        from hrma.export.cad_visualization import \
            injector_plate_axial_span_mm as _span
        x0, x1, yerlesim = _span(t)
        dims['axial_position_mm'] = _dim(
            x0, 'assumed', rule='INJECTOR_PLATE_SEAT_RULE', basis=yerlesim)
        return {'id': pid, 't': float(t), 'x0': float(x0), 'x1': float(x1),
                'r_in': float(_pg['bore']) / 2.0, 'dims': dims,
                'declared': [yerlesim, 'pintle faceplate: one central hole, '
                             'the canonical annulus bore '
                             f"d{_pg['bore']:.3f} mm (pintle_cad_geometry); "
                             'the equivalent orifice plan is NOT drilled'],
                'holes': [],
                'material': _malzeme(md, ('injector_results.plate_structural'
                                          '.material',
                                          'injector_design.plate_material_key',
                                          'injector_material'))}
    if k.detail == 'full':
        desen = _enjektor_deseni(md, k, blok, devreler, rc, t)
        if desen is None and motor_type == 'liquid' and \
                (k.bag or {}).get('counterbored_only'):
            # Eski iki halkalı düz desene DÜŞÜLMEZ: gerçek plaka kısa orifis +
            # arkadan havşadır ve tek yerde kurulur (part_injector_plate).
            k.cizilmez(pid, 'superseded',
                       'the published elements do not fit this plate as '
                       'straight orifices; the counterbored plate with fuel '
                       'galleries is drawn by the full motor assembly',
                       'superseded',
                       replaced_by='hrma.analysis.part_injector_plate'
                                   '.size_parts')
            return None
        if desen is not None:
            from hrma.export.cad_visualization import \
                injector_plate_axial_span_mm
            x0, x1, yerlesim = injector_plate_axial_span_mm(t)
            dims['axial_position_mm'] = _dim(
                x0, 'assumed', rule='INJECTOR_PLATE_SEAT_RULE',
                basis=yerlesim)
            dims.update(desen['dims'])
            return {'id': pid, 't': float(t), 'x0': float(x0),
                    'x1': float(x1), 'dims': dims,
                    'declared': desen['declared'] + list(eksik) + [yerlesim],
                    'holes': desen['holes'],
                    'material': ({'key': yayimlanan['material'],
                                  'field': 'injector_plate_structural'
                                           '.material_key'}
                                 if yayimlanan and yayimlanan['material']
                                 else _malzeme(md, (
                                     'injector_results.plate_structural'
                                     '.material', 'injector_material')))}
    fraksiyonlar = kurallar['INJECTOR_RING_RADIUS_FRACTIONS']
    halka_verilen = _pozitif((blok or {}).get('orifice_ring_radius_mm'))
    if halka_verilen is None:
        # Tek devreli plakada daire tam motorunkiyle aynı yerden okunur.
        from hrma.export.cad_visualization import _plate_module_ring_mm
        halka_verilen = _plate_module_ring_mm(md, devreler)
    delikler = []
    beyan = []
    for i, c in enumerate(devreler):
        if i == 0 and halka_verilen is not None:
            halka = float(halka_verilen)
            h_src = {'kind': 'solver', **(
                {'field': f'{blok_adi}.orifice_ring_radius_mm'}
                if _pozitif((blok or {}).get('orifice_ring_radius_mm'))
                else {'function': 'hrma.analysis.part_injector_plate'
                                  '.size_parts'})}
        else:
            frac = fraksiyonlar[min(i, len(fraksiyonlar) - 1)]
            halka = frac * rc
            h_src = {'kind': 'assumed',
                     'rule': 'INJECTOR_RING_RADIUS_FRACTIONS',
                     'rule_value': frac}
            beyan.append(f'{c["name"]} orifice ring radius ASSUMED '
                         f'{frac:g} x chamber radius = {halka:.4g} mm '
                         '(INJECTOR_RING_RADIUS_FRACTIONS), not from pattern '
                         'analysis')
        delikler.append({'circuit': c['name'], 'n': int(c['n']),
                         'd_mm': float(c['d_mm']), 'ring_r_mm': halka,
                         'count_field': c['count_field'],
                         'diameter_field': c['diameter_field'],
                         'ring_source': h_src})
    for m in eksik:
        beyan.append(m)
    # Eksenel yer: CAD kulvarının TEK kuralı (ÖH V3 CAD A1 · H8). Sayı ve
    # künye cümlesi oradan okunur; burada ikinci bir yerleşim yazılmaz.
    from hrma.export.cad_visualization import injector_plate_axial_span_mm
    x0, x1, yerlesim = injector_plate_axial_span_mm(t)
    dims['axial_position_mm'] = _dim(
        x0, 'assumed', rule='INJECTOR_PLATE_SEAT_RULE', basis=yerlesim)
    beyan.append(yerlesim)
    return {'id': pid, 't': float(t), 'x0': float(x0), 'x1': float(x1),
            'dims': dims, 'declared': beyan,
            'holes': delikler,
            'material': _malzeme(md, ('injector_results.plate_structural'
                                      '.material', 'injector_material'))}


def _enjektor_deseni(md, k, blok, devreler, rc, t):
    """CV-4: çözücünün eleman geometrisiyle delik deseni; kurulamazsa
    ``None`` (zarf deseni çizilir, nedeni ``checks.ligament``te)."""
    from hrma.export import cad_injector_head as ch
    if _pozitif((blok or {}).get('orifice_ring_radius_mm')) is not None:
        # Yayımlanan halka yarıçapı varsa yerleşim kuralına gerek yoktur.
        k.bag = {'ok': None, 'evaluated': False,
                 'reason': 'the orifice ring radius is published; the '
                           'element layout rule is not used'}
        return None
    try:
        el = ch.read_elements(md, devreler)
        yer = ch.element_layout(el, devreler, rc, t)
    except ch.InjectorHeadError as exc:
        k.bag = {'ok': None, 'evaluated': False,
                 'counterbored_only': exc.reason_code == 'fit_failed',
                 'reason': f'element pattern not drawn ({exc.reason_code}): '
                           f'{exc}'}
        return None
    kural = 'INJECTOR_ELEMENT_LAYOUT_RULE'
    for h in yer['holes']:
        h['ring_source'] = {'kind': 'assumed', 'rule': kural}
    dims = {}
    beyan = [ASSUMED_RULES[kural]['text'],
             f'{el["n"]} elements on {yer["rings"]} rings; smallest wall '
             f'between two orifices {yer["ligament_mm"]:.3f} mm']
    if el['pattern'] == 'unlike_doublet':
        dims['impingement_half_angle_deg'] = _dim(
            el['half_angle'], 'solver', field=el['path'] + '.half_angle_deg')
        for ad, a in (('free_jet_length_mm', 'free_jet'),
                      ('element_spacing_mm', 'spacing')):
            dims[ad] = _dim(el[a], 'solver', field=f'{el["path"]}.{ad}',
                            raw=el[a], unit='mm')
        beyan.append('the two jet axes of an element meet one free-jet '
                     'length from the face; the orifice spacing on the face '
                     'follows from it')
    beyan.append('orifices run straight through the plate: counterbore and '
                 'feed-groove sizes are not published')
    # Yayımlanan bağ verimi (plaka hesabı) ile çizilen desenin karşılaştırması.
    plaka = ch.published_plate(md) or {}
    cizilen = (yer['ligament_mm'] / yer['pitch_at_ligament_mm']
               if math.isfinite(yer['ligament_mm']) else None)
    yayin = plaka.get('ligament_efficiency')
    en_kalin = max(h['d_mm'] / math.cos(math.radians(h['incline_deg']))
                   for h in yer['holes'])
    k.bag = {
        'evaluated': yayin is not None and cizilen is not None,
        'ok': (None if yayin is None or cizilen is None
               else cizilen >= yayin),
        'drawn_ligament_mm': (yer['ligament_mm'] if cizilen is not None
                              else None),
        'drawn_ligament_efficiency': cizilen,
        'plate_check_ligament_efficiency': yayin,
        'drawn_orifice_l_over_d_min': t / en_kalin,
        'solver_orifice_l_over_d': _yol(
            md, 'injection_system.injector_design_detail.ox_circuit'
                '.l_over_d')[1],
        'reason': ('smallest wall / centre distance of the drawn orifices '
                   'inside the plate, against the ligament efficiency the '
                   'plate thickness was sized with'
                   if yayin is not None else
                   'the plate check publishes no ligament efficiency')}
    return {'holes': yer['holes'], 'dims': dims, 'declared': beyan}


#: Tane ölçüsü başına aday alan adları (``grain_design`` altında, okuma
#: sırasıyla). ``_tane_alanlari`` ve ``fields_looked_for`` buradan okur.
GRAIN_FIELD_CANDIDATES = {
    'length': ('grain_length_mm',),
    'port': ('port_diameter_initial_mm', 'inner_diameter_mm'),
    'outer': ('grain_outer_diameter_mm', 'outer_diameter_mm'),
}


def _tane_alanlari(md):
    """Tane boyu / port / dış çap — mm alanlarından (``resolve_grain_m`` düğüm
    sırası: önce ``motor_geometry``, sonra kök)."""
    sonuc = {}
    for kok in ('motor_geometry', ''):
        dugum = md.get(kok) if kok else md
        if not isinstance(dugum, dict):
            continue
        gd = dugum.get('grain_design')
        if not isinstance(gd, dict):
            continue
        onek = f'{kok}.grain_design' if kok else 'grain_design'
        for ad, adaylar in GRAIN_FIELD_CANDIDATES.items():
            if ad in sonuc:
                continue
            for a in adaylar:
                v = _pozitif(gd.get(a))
                if v is not None:
                    sonuc[ad] = (v, f'{onek}.{a}')
                    break
    return sonuc


def _daire(y, z, r):
    return {'type': 'circle', 'center_mm': [float(y), float(z)],
            'r_mm': float(r)}


def _cokgen_ilkeli(poly):
    """shapely çokgeninin dış halkası -> port ilkeli (köşeler aynen)."""
    nok = [[float(y), float(z)] for y, z in poly.exterior.coords]
    if nok[0] == nok[-1]:
        nok = nok[:-1]
    return {'type': 'polygon', 'points_mm': nok}


def _tane_tipi(md):
    """Yayımlanan tane tipi ``(anahtar | None, alan)``; çelişki -> ret."""
    from hrma.export.cad_visualization import (GRAIN_TYPE_FIELDS,
                                               _grain_type_key)
    bulunan = []
    for alan in GRAIN_TYPE_FIELDS:
        b, v = _yol(md, alan)
        if b and v is not None:
            bulunan.append((_grain_type_key(v), alan))
    if len({t for t, _a in bulunan}) > 1:
        raise _KesitReddi('gate_refused', 'the body carries conflicting '
                          'grain types', [a for _t, a in bulunan])
    return bulunan[0] if bulunan else (None, None)


class _KesitReddi(ValueError):
    """Port kesiti kurulamıyor (``reason_code`` + aranan alanlar)."""

    def __init__(self, kod, metin, alanlar=()):
        super().__init__(metin)
        self.reason_code = kod
        self.fields = list(alanlar)


def _tane_kesiti(md, alanlar, Lg):
    """CV-11: tane tipinin GERÇEK port kesiti.

    Döner ``None`` (merkezi dairesel port: bugünkü ``revolve``) ya da
    ``{'ports': [{'span': (başlangıç, bitiş) tane ön yüzünden mm,
    'primitives'}], 'r_min', 'dims', 'declared', 'solid'}``. Kesitler
    çözücünün KENDİ modül düzeyi kurucularından alınır
    (``solid_rocket_engine._cached_*``); burada köşe türetilmez.
    """
    from hrma.export.cad_visualization import PORT_COUNT_FIELDS
    tip, alan = _tane_tipi(md)
    _b, gd = _yol(md, 'grain_design')
    onek = 'grain_design'
    if not isinstance(gd, dict):
        _b, gd = _yol(md, 'motor_geometry.grain_design')
        onek = 'motor_geometry.grain_design'
    gd = gd if isinstance(gd, dict) else {}

    def oku(*adlar):
        cikti, eksik = [], []
        for a in adlar:
            v = _pozitif(gd.get(a) if '.' not in a else _yol(gd, a)[1])
            cikti.append(v)
            if v is None:
                eksik.append(f'{onek}.{a}')
        if eksik:
            raise _KesitReddi(_alan_kodu(md, eksik), f'the {tip} port '
                              'section is not fully published: missing '
                              + ', '.join(eksik), eksik)
        return cikti

    def olc(ad, v, a, birim='mm'):
        dims[ad] = _dim(v, 'solver', field=f'{onek}.{a}',
                        raw=v if birim else None, unit=birim)

    dims = {}
    n_port = n_alan = None
    for a in PORT_COUNT_FIELDS:
        b, v = _yol(md, a)
        if b and v is not None:
            n_port, n_alan = _pozitif(v), a
            if n_port is None or n_port != int(n_port):
                raise _KesitReddi('field_not_positive', 'the published port '
                                  'count is not a positive whole number', [a])
            break
    if tip == 'port_layout':
        return _port_duzeni(gd, alanlar, onek, Lg)
    if tip in (None, 'bates', 'cylindrical_bore'):
        if n_port is None or n_port == 1:
            return None
        return _coklu_port(md, alanlar, int(n_port), n_alan, gd, onek, Lg)
    if n_port not in (None, 1):
        raise _KesitReddi('gate_refused', f'{n_port:g} ports are published '
                          f'together with the {tip} section', [n_alan])
    from hrma.engines import solid_rocket_engine as sre
    beyan = ['port section vertices come from the solver section builder; '
             'arcs are true circles (the solver integrates on a fine '
             'polygon)']
    if tip == 'end_burner':
        return {'solid': True, 'ports': [], 'r_min': 0.0, 'dims': dims,
                'declared': ['end burner: solid grain without a port '
                             '(solver definition)']}
    if tip == 'star':
        n, ic_cap, derin = oku('star_points', 'inner_diameter_mm',
                               'point_depth')
        ilk = [_cokgen_ilkeli(sre._cached_star_polygon(int(n), ic_cap / 2.0,
                                                       derin))]
        olc('star_points', n, 'star_points', None)
        olc('port_diameter_mm', ic_cap, 'inner_diameter_mm')
        olc('point_depth_mm', derin, 'point_depth')
        beyan.append('valley corners are sharp: the ballistic model has no '
                     'valley fillet, so none is drawn')
        return {'ports': [{'span': (0.0, Lg), 'primitives': ilk}],
                'r_min': ic_cap / 2.0, 'dims': dims, 'declared': beyan}
    if tip == 'wagon_wheel':
        n, d_h, d_p = oku('wagon_wheel.hole_count',
                          'wagon_wheel.hole_diameter_mm',
                          'wagon_wheel.pitch_diameter_mm')
        ilk = [_daire(0.0, 0.0, d_h / 2.0)]
        for i in range(int(n)):
            a = 2.0 * math.pi * i / int(n)
            ilk.append(_daire(d_p / 2.0 * math.cos(a),
                              d_p / 2.0 * math.sin(a), d_h / 2.0))
        olc('outer_hole_count', n, 'wagon_wheel.hole_count', None)
        olc('port_diameter_mm', d_h, 'wagon_wheel.hole_diameter_mm')
        olc('pitch_diameter_mm', d_p, 'wagon_wheel.pitch_diameter_mm')
        return {'ports': [{'span': (0.0, Lg), 'primitives': ilk}],
                'r_min': d_h / 2.0, 'dims': dims, 'declared': beyan}
    if tip in ('slotted', 'finocyl'):
        on = 'slot' if tip == 'slotted' else 'fin'
        n, w, derin, ic_cap = oku(f'{on}_count', f'{on}_width_mm',
                                  f'{on}_depth_mm', 'inner_diameter_mm')
        merkez = _daire(0.0, 0.0, ic_cap / 2.0)
        yarik = [_cokgen_ilkeli(q) for q in sre._cached_slot_quads(
            ic_cap / 2.0, int(n), w, derin)]
        olc(f'{on}_count', n, f'{on}_count', None)
        olc(f'{on}_width_mm', w, f'{on}_width_mm')
        olc(f'{on}_depth_mm', derin, f'{on}_depth_mm')
        olc('port_diameter_mm', ic_cap, 'inner_diameter_mm')
        if tip == 'slotted':
            portlar = [{'span': (0.0, Lg), 'primitives': [merkez] + yarik}]
        else:
            kanatli, duz = oku('finned_length_mm', 'plain_length_mm')
            if abs(kanatli + duz - Lg) > 1e-9 * Lg:
                raise _KesitReddi(
                    'gate_refused', 'finned + plain length is not the '
                    'published grain length',
                    [f'{onek}.finned_length_mm', f'{onek}.plain_length_mm'])
            olc('finned_length_mm', kanatli, 'finned_length_mm')
            olc('plain_length_mm', duz, 'plain_length_mm')
            portlar = [{'span': (0.0, duz), 'primitives': [merkez]},
                       {'span': (duz, Lg), 'primitives': [merkez] + yarik}]
            dims['fin_position'] = _dim(
                duz, 'assumed', rule='FINOCYL_FIN_POSITION_RULE',
                basis='axial start of the fins from the grain front face')
            beyan.append(ASSUMED_RULES['FINOCYL_FIN_POSITION_RULE']['text'])
        return {'ports': portlar, 'r_min': ic_cap / 2.0, 'dims': dims,
                'declared': beyan}
    raise _KesitReddi('gate_refused', 'the published grain type has no '
                      'drawable port section; no plain tube is drawn in its '
                      'place', [alan])


def _port_duzeni(gd, alanlar, onek, Lg):
    """Hibritte seçilen port düzeni: kesit çözücünün yayımladığı ölçülerden
    (``cad_hybrid_ports.layout_section``; parça STEP'iyle aynı üretici)."""
    from hrma.export.cad_hybrid_ports import layout_section
    from hrma.export.cad_solids import CadSolidsError
    duzen = gd.get('port_layout')
    try:
        kesit = layout_section(duzen, alanlar['outer'][0], Lg)
    except CadSolidsError as exc:
        raise _KesitReddi('gate_refused', str(exc),
                          [f'{onek}.port_layout']) from None
    yol = f'{onek}.port_layout.dimensions'
    dims = {}
    for ad, v in duzen['dimensions'].items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        mm = ad.endswith('_mm')
        dims[ad] = _dim(v, 'solver', field=f'{yol}.{ad}',
                        raw=v if mm else None, unit='mm' if mm else None)
    return dict(kesit, dims=dims, declared=[])


def _coklu_port(md, alanlar, n, n_alan, gd, onek, Lg):
    """Hibrit N eşit port: tek adım çemberi, son port çapında eşit web."""
    r_go = alanlar['outer'][0] / 2.0
    d0, d0_a = alanlar['port']
    d_son = _pozitif(gd.get('port_diameter_final_mm'))
    if d_son is None:
        a = [f'{onek}.port_diameter_final_mm']
        raise _KesitReddi(_alan_kodu(md, a), 'the final port diameter is not '
                          'published, so the web between the ports cannot be '
                          'checked', a)
    s = math.sin(math.pi / n)
    r_adim = (r_go + d_son / 2.0) / (1.0 + 2.0 * s)
    web = r_go - r_adim - d_son / 2.0
    if web < -1e-9 * r_go:
        raise _KesitReddi('fit_failed', f'{n} ports of the final diameter '
                          f'{d_son:.4g} mm do not fit in the '
                          f'{2.0 * r_go:.4g} mm grain on one pitch circle',
                          [n_alan, f'{onek}.port_diameter_final_mm'])
    ilk = [_daire(r_adim * math.cos(2.0 * math.pi * i / n),
                  r_adim * math.sin(2.0 * math.pi * i / n), d0 / 2.0)
           for i in range(n)]
    return {'ports': [{'span': (0.0, Lg), 'primitives': ilk}], 'r_min': 0.0,
            'dims': {
                'port_count': _dim(n, 'solver', field=n_alan),
                'port_diameter_mm': _dim(d0, 'solver', field=d0_a, raw=d0,
                                         unit='mm'),
                'port_pitch_radius_mm': _dim(
                    r_adim, 'assumed', rule='HYBRID_MULTI_PORT_LAYOUT_RULE',
                    basis=f'web at the final port diameter {d_son:.4g} mm = '
                          f'{max(web, 0.0):.4g} mm')},
            'declared': [ASSUMED_RULES['HYBRID_MULTI_PORT_LAYOUT_RULE']
                         ['text']]}


def _kesit_geometrisi(kesit, x0, boy, r_go):
    """``_tane_kesiti`` kaydı -> ``extrude_section`` ya da dolu ``revolve``."""
    if kesit.get('solid'):
        return {'kind': 'revolve',
                'profile_rz_mm': _dikdortgen(x0, x0 + boy, 0.0, r_go)}
    portlar = []
    for p in kesit['ports']:
        a, b = p['span']
        portlar.append({'x0_mm': x0 if a == 0.0 else x0 + a,
                        'x1_mm': x0 + boy if b == boy else x0 + b,
                        'primitives': p['primitives'],
                        'face_tags': ['HOT_GAS']})
    return {'kind': 'extrude_section', 'section_axes': list(SECTION_AXES),
            'profile_rz_mm': _dikdortgen(x0, x0 + boy, kesit['r_min'], r_go),
            'x0_mm': float(x0), 'x1_mm': float(x0 + boy),
            'outer_radius_mm': float(r_go), 'ports': portlar}


def _tane(md, k, L, rc, kurallar, pid, kasa_id, x0_cozucu=None,
          x0_alan=None):
    """Tane (tek parça ya da BATES segmentleri). Döner ``(x0, x1)`` ya da
    ``None``."""
    from hrma.export.step_export import _grain_segment_plan
    alanlar = _tane_alanlari(md)
    eksik = [a for a in ('length', 'port', 'outer') if a not in alanlar]
    if eksik:
        aranan = [f'grain_design.{a}' for ad in eksik
                  for a in GRAIN_FIELD_CANDIDATES[ad]]
        k.cizilmez(pid, 'not_modelled',
                   'the grain geometry is not published: missing '
                   + ', '.join(eksik) + ' (grain_design.*_mm); no grain is '
                   'drawn in its place', _alan_kodu(md, aranan),
                   fields=aranan)
        return None
    Lg, Lg_a = alanlar['length']
    dp, dp_a = alanlar['port']
    do, do_a = alanlar['outer']
    r_go, r_p = do / 2.0, dp / 2.0
    plan = _grain_segment_plan(md)
    if plan is not None:
        # CAD_LIMITS: segment sayısı parça üretir (n segment = n katı); tavan
        # çözücünün kabul aralığından (B1 §2.9). İstek değeri yansıtılmaz.
        _sayac_siniri(md, 'grain_segment_count',
                      'grain_design.number_of_segments', plan['n'])
    yigin = plan['stack_mm'] if plan else Lg
    dims = {'grain_length_mm': _dim(Lg, 'solver', field=Lg_a, raw=Lg,
                                    unit='mm'),
            'port_diameter_mm': _dim(dp, 'solver', field=dp_a, raw=dp,
                                     unit='mm'),
            'outer_diameter_mm': _dim(do, 'solver', field=do_a, raw=do,
                                      unit='mm')}
    beyan = []
    try:
        kesit = _tane_kesiti(md, alanlar, Lg)
        if kesit is not None and plan is not None and plan['n'] > 1:
            raise _KesitReddi('gate_refused', 'a non-circular port section '
                              'is published together with several segments',
                              ['grain_design.number_of_segments'])
    except _KesitReddi as exc:
        k.cizilmez(pid, 'not_modelled', f'grain port section: {exc}',
                   exc.reason_code, fields=exc.fields or None,
                   extra={'dims': dims, 'grain_stack_mm': yigin})
        return None
    if kesit is not None:
        dims.update(kesit['dims'])
        if kesit.get('solid'):
            # Çözücü iç çapı girdi olarak yayımlar ama portsuz tanede yoktur.
            del dims['port_diameter_mm']
        beyan.extend(kesit['declared'])
    # Boyut reddinde de yayımlanan ölçüler kayıtta kalır: eksenel bütçe
    # çizim durumundan bağımsız hesaplanır (denetçi Ş4).
    if r_go > rc:
        k.cizilmez(pid, 'not_modelled',
                   f'the grain outer diameter {do:.4g} mm is larger than the '
                   f'chamber bore {2 * rc:.4g} mm; the grain cannot be loaded '
                   'into its own case and is not drawn', 'fit_failed',
                   extra={'dims': dims, 'grain_stack_mm': yigin})
        return None
    if max(Lg, yigin) > L:
        k.cizilmez(pid, 'not_modelled',
                   f'the grain ({max(Lg, yigin):.4g} mm) is longer than its '
                   f'chamber ({L:.4g} mm); it is not shortened to fit',
                   'fit_failed',
                   extra={'dims': dims, 'grain_stack_mm': yigin})
        return None
    if x0_cozucu is not None:
        x0 = float(x0_cozucu)
        dims['axial_position_mm'] = _dim(
            x0, 'solver', field=x0_alan['field'], raw=x0_alan['raw'],
            unit=x0_alan['unit'],
            basis='grain front face = pre-combustion chamber length from '
                  'the injector face')
    else:
        frac, slack = kurallar['GRAIN_AXIAL_POSITION_RULE']
        x0 = min(frac * max(slack, L - yigin), L - yigin)
        dims['axial_position_mm'] = _dim(
            x0, 'assumed', rule='GRAIN_AXIAL_POSITION_RULE',
            basis=f'{frac:g} x max({slack:g} mm, chamber length - grain '
                  'stack)')
        beyan.append(f'axial position ASSUMED: front face at {x0:.4g} mm '
                     '(GRAIN_AXIAL_POSITION_RULE); no solver publishes it')
    if plan is not None and plan['n'] > 1:
        n, seg, gap = plan['n'], plan['segment_mm'], plan['gap_mm']
        dims['number_of_segments'] = {'value': n, 'source': {
            'kind': 'solver', 'field': 'grain_design.number_of_segments'}}
        dims['segment_length_mm'] = _dim(seg, 'solver',
                                         field='grain_design'
                                               '.segment_length_mm',
                                         raw=seg, unit='mm')
        gap_kod = plan.get('gap_source')
        # Denetçi Ş5(d): YAYIMLANMAYAN boşluk künyesi ne derse desin
        # not_modelled'dır (alan yokken 'user_input' künyesi kalmış olabilir;
        # ölçüldü: eski sıralama onu 'user' yazıyordu); yayımlıysa
        # user_input -> user, öteki kodlar -> solver.
        if not plan['gap_published']:
            gap_turu = 'not_modelled'
        elif gap_kod == 'user_input':
            gap_turu = 'user'
        else:
            gap_turu = 'solver'
        dims['segment_gap_mm'] = _dim(
            gap, gap_turu,
            field='grain_design.grain_gap_mm', raw=gap, unit='mm',
            solver_code=gap_kod)
        beyan.append(plan['source'])
        onceki = None
        for i in range(n):
            a = x0 + i * (seg + gap)
            sid = f'{pid}-{i + 1}'
            kayit = k.parca(pid, _dikdortgen(a, a + seg, r_p, r_go), dims,
                            declared=beyan,
                            name=f'grain_segment_{i + 1}_of_{n}',
                            material=_malzeme(md, ('propellant_type',
                                                   'fuel_type')))
            kayit['id'] = sid
            k.temas(sid, kasa_id, 'radial_gap', rc - r_go,
                    'bore radius - published grain outer radius')
            if onceki is not None:
                k.temas(onceki, sid, 'axial_gap', gap,
                        'inter-segment gap grain_design.grain_gap_mm')
            onceki = sid
        return x0, x0 + yigin
    if plan is None:
        gd = (md.get('grain_design') or {}) if isinstance(
            md.get('grain_design'), dict) else {}
        if gd.get('number_of_segments') is not None:
            beyan.append('grain_design.number_of_segments='
                         f'{gd.get("number_of_segments")} is published '
                         'without segment_length_mm, so the grain is drawn '
                         'as ONE piece (K-8)')
    k.parca(pid, _dikdortgen(x0, x0 + Lg, r_p, r_go), dims, declared=beyan,
            geometry=(_kesit_geometrisi(kesit, x0, Lg, r_go)
                      if kesit is not None else None),
            material=_malzeme(md, ('propellant_type', 'fuel_type')))
    k.temas(pid, kasa_id, 'radial_gap', rc - r_go,
            'bore radius - published grain outer radius')
    return x0, x0 + Lg


#: Katı kapak yalıtım bloklarının arandığı kökler (tam yanıt
#: ``cad_design.insulation_system``; düz gövde ``insulation_system``).
INSULATION_BLOCK_ROOTS = ('cad_design.insulation_system',
                          'insulation_system')
#: Kapak yalıtım bloğunda çözücünün GEREKÇE metnini taşıyan alanlar, okuma
#: sırasıyla. ``basis`` bloğun asıl gerekçesidir (çözücü Q* koşusunda
#: ``validity_note``'u ona gömer: ``solid_rocket_engine._ablative_liner_sizing``);
#: ``validity_note`` yalnız ``basis`` yoksa okunur.
INSULATION_BASIS_FIELDS = ('basis', 'validity_note')
#: Çözücünün "sıfır gerileme, kalınlık yayımlanmadı" hükmünün KENDİ
#: metnindeki işareti (``thermal_protection.ablative_thickness``
#: ``validity_note``). Plan bu işareti UYDURMAZ: yalnız çözücü metninde
#: varsa F-CAD-11'in yeniden tanımını yazar.
NO_NET_HEATING_MARKER = 'NO NET HEATING'
#: F-CAD-11'in NO NET HEATING hükmüne dayanan yeniden tanımı (rapor Kalem 7).
FCAD11_TRANSIENT_REDEFINITION = ('F-CAD-11 (transient conduction, criterion: '
                                 'back-face temperature limit, tool '
                                 'heat_sink_transient)')


def _kapak_yalitimi_gerekcesi(anahtar, blok, blok_yolu):
    """Kalınlığı yayımlanmayan kapak yalıtımının gerekçesi — ÇÖZÜCÜ METNİ.

    Denetçi Ş1 (fail-closed): plan çözücüye bir gerekçe ATFETMEZ. Metin
    bloğun kendi ``basis`` (yoksa ``validity_note``) alanından AYNEN
    aktarılır; metin yoksa "basis not published" denir. F-CAD-11'in geçici
    iletim yeniden tanımı YALNIZ çözücü metni NO NET HEATING hükmünü
    taşıyorsa yazılır; öteki dallarda kalem yalnız ``F-CAD-11``dir.

    Döner ``(neden, replaced_by, ek_alanlar)``.
    """
    on = f'{anahtar}.thickness is not published'
    if blok is None:
        return (on + f' (no {anahtar} block in this body; looked for '
                + ' / '.join(INSULATION_BLOCK_ROOTS) + ')',
                'F-CAD-11', {'solver_basis_field': None})
    durum = blok.get('thickness_status')
    for alan in INSULATION_BASIS_FIELDS:
        metin = blok.get(alan)
        if isinstance(metin, str) and metin.strip():
            kaynak = f'{blok_yolu}.{alan}'
            neden = (on + f' (thickness_status={durum!r}; solver text '
                     f'{kaynak}: "{metin}")')
            nnh = NO_NET_HEATING_MARKER in metin
            return (neden,
                    FCAD11_TRANSIENT_REDEFINITION if nnh else 'F-CAD-11',
                    {'solver_basis_field': kaynak,
                     'solver_no_net_heating': nnh})
    return (on + f' (thickness_status={durum!r}; basis not published: '
            + ' / '.join(f'{blok_yolu}.{a}' for a in INSULATION_BASIS_FIELDS)
            + ' carry no text)',
            'F-CAD-11', {'solver_basis_field': None})


def _kati_parcalar(md, k, L, rc, t_w, kurallar, kasa_id):
    tane = _tane(md, k, L, rc, kurallar, 'S05', kasa_id)
    # Isıl bariyer: kasa zinciri (layer_order) — alanlar ihraç gövdesinde
    # yoksa çizilmez (K-1 sınıfı kablolama devri).
    tb_yol = ('cad_design.insulation_system.thermal_barrier',
              'insulation_system.thermal_barrier')
    tb = None
    tb_alan = None
    for y in tb_yol:
        b, v = _yol(md, y)
        if b and isinstance(v, dict):
            tb, tb_alan = v, y
            break
    alanlar = _tane_alanlari(md)
    if tb is None:
        for pid in ('S06', 'S07'):
            k.cizilmez(pid, 'not_modelled',
                       'the liner / insulation thicknesses are not in this '
                       'body (looked for ' + ' / '.join(tb_yol) + '); the '
                       'solid export body (motor_geometry) does not carry '
                       'them', _alan_kodu(md, list(tb_yol)),
                       fields=list(tb_yol))
    elif 'outer' not in alanlar:
        for pid in ('S06', 'S07'):
            dis_alanlar = [f'grain_design.{a}'
                           for a in GRAIN_FIELD_CANDIDATES['outer']]
            k.cizilmez(pid, 'not_modelled',
                       'the grain outer diameter is not published, so the '
                       'liner/insulation radii cannot be placed',
                       _alan_kodu(md, dis_alanlar), fields=dis_alanlar)
    else:
        r_go = alanlar['outer'][0] / 2.0
        t_li = _sonlu(tb.get('liner_thickness'))
        t_in = _sonlu(tb.get('thickness'))
        x0, x1 = (tane if tane else (0.0, L))
        # Astar tane dış yüzüne sarılır; yalıtım kasa iç yüzüne yapışır
        # (layer_order: grain, liner, insulation, case).
        for pid, t, alan, r0, r1 in (
                ('S06', t_li, f'{tb_alan}.liner_thickness', r_go,
                 None if t_li is None else r_go + t_li),
                ('S07', t_in, f'{tb_alan}.thickness',
                 None if t_in is None else rc - t_in, rc)):
            if t is None or t <= 0.0:
                k.cizilmez(pid, 'not_modelled',
                           f'{alan} is not a positive published thickness '
                           '(0 = no layer specified)', _alan_kodu(md, [alan]),
                           fields=[alan])
                continue
            k.parca(pid, _dikdortgen(x0, x1, r0, r1),
                    {'thickness_mm': _dim(t, 'user', field=alan, raw=t,
                                          unit='mm')},
                    declared=['axial extent = grain stack (the solver '
                              'publishes no separate layer length)'],
                    material=_malzeme(md, (f'{tb_alan}.material',)))
    # Kapak yalıtımları: gerekçe ÇÖZÜCÜNÜN KENDİ metninden (denetçi Ş1).
    for pid, anahtar in (('S08a', 'forward_insulation'),
                         ('S08b', 'aft_insulation')):
        blok = None
        blok_yolu = None
        for kok in INSULATION_BLOCK_ROOTS:
            b, v = _yol(md, f'{kok}.{anahtar}')
            if b and isinstance(v, dict):
                blok, blok_yolu = v, f'{kok}.{anahtar}'
                break
        if blok is not None and _pozitif(blok.get('thickness')) is not None:
            # Bugün hiçbir örnek yayımlamıyor; yayımlanırsa bile bu kademe
            # çizmez: kapak yalıtımı yerleşimi F-CAD-11 ile gelir.
            k.cizilmez(pid, 'new_calc_required',
                       f'{anahtar}.thickness is published but its placement '
                       'on the closure is F-CAD-11 work', 'calc_not_available',
                       replaced_by='F-CAD-11')
            continue
        neden, yerine, ek = _kapak_yalitimi_gerekcesi(anahtar, blok,
                                                     blok_yolu)
        aranan = [f'{kok}.{anahtar}.thickness'
                  for kok in INSULATION_BLOCK_ROOTS]
        durum = blok.get('thickness_status') if blok is not None else None
        kod = (_alan_kodu(md, aranan) if durum is None
               or str(durum).lower() == 'sized'
               else 'calc_status_not_sized')
        k.cizilmez(pid, 'new_calc_required', neden, kod, replaced_by=yerine,
                   fields=aranan, extra=ek)
    k.cizilmez('S03', 'new_calc_required',
               'aft closure / nozzle retainer ring thickness and retaining '
               'ring groove are not sized (closure_joint not sized); a '
               'pressure-boundary thickness is never assumed (karar 1)',
               'calc_not_available', replaced_by='F-CAD-1')
    k.cizilmez('S04', 'not_modelled',
               'retaining ring table (DIN 472) is not in constants yet',
               'calc_not_available', replaced_by='F-CAD-1')
    k.cizilmez('S12', 'new_calc_required',
               'igniter case diameter/length are not published '
               '(igniter_case.material = NOT_DEFINED); only the charge '
               'volume is solved', 'calc_not_available',
               replaced_by='F-CAD-12')
    k.cizilmez('S13', 'not_modelled',
               'seal table absent (Parker ORD 5700 / AS568 not in constants)',
               'calc_not_available', replaced_by='F-CAD-6')


def _hibrit_parcalar(md, k, L, rc, t_w, kurallar, kasa_id, plaka):
    # Ön oda boyu: çözücü yayımlıyorsa tane konumu ondan (B4 tersi: alan
    # VARKEN assumed yazılamaz). 0,0 / yok = yayımlanmadı -> ASSUMED kural.
    pre, pre_k = _uzunluk_mm(md, 'pre_chamber_length')
    post, post_k = _uzunluk_mm(md, 'post_chamber_length')
    tane = _tane(md, k, L, rc, kurallar, 'H07', kasa_id,
                 x0_cozucu=pre, x0_alan=pre_k if pre is not None else None)
    if pre is not None:
        k.bolge('H06', 0.0, pre, {'length_mm': _dim(
            pre, 'solver', field=pre_k['field'], raw=pre_k['raw'],
            unit=pre_k['unit'])})
    else:
        k.cizilmez('H06', 'not_modelled',
                   'pre_chamber_length is not published (0.0 / absent is '
                   'read as not published)',
                   _alan_kodu(md, ['pre_chamber_length']),
                   fields=['pre_chamber_length'])
    if post is not None:
        k.bolge('H08', L - post, L, {'length_mm': _dim(
            post, 'solver', field=post_k['field'], raw=post_k['raw'],
            unit=post_k['unit'])})
    else:
        k.cizilmez('H08', 'not_modelled',
                   'post_chamber_length is not published',
                   _alan_kodu(md, ['post_chamber_length']),
                   fields=['post_chamber_length'])
    # Astar: çözücünün kendi tanımıyla tanenin ÖRTMEDİĞİ kesimler.
    tl, tl_a = _ilk_alan(md, ('thermal_protection.chamber_liner.thickness',))
    blok_ok, cl = _yol(md, 'thermal_protection.chamber_liner')
    if tl is None or tane is None:
        for pid in ('H09a', 'H09b'):
            k.cizilmez(pid, 'not_modelled',
                       'chamber liner thickness is not published '
                       '(thermal_protection.chamber_liner.thickness)'
                       if tl is None else
                       'the grain is not placed, so the liner sections '
                       '(outside the grain) cannot be placed',
                       (_alan_kodu(md, ['thermal_protection.chamber_liner'
                                        '.thickness'])
                        if tl is None else 'fit_failed'),
                       fields=['thermal_protection.chamber_liner.thickness'])
    else:
        x0, x1 = tane
        mal = _malzeme(md, ('thermal_protection.chamber_liner.material',))
        dims = {'thickness_mm': _dim(
            tl, 'solver', field=tl_a, raw=tl, unit='mm',
            solver_code=(cl or {}).get('thickness_status'))}
        # Ön oda astarı plakanın arka yüzünden başlar (plaka [x0p, x1p]
        # kapak iç yüzüne oturur, CAD H8); plaka yoksa x = 0'dan.
        on_bas = plaka['x1'] if plaka is not None else 0.0
        for pid, a, b in (('H09a', on_bas, x0), ('H09b', x1, L)):
            if b - a <= 0.0:
                k.cizilmez(pid, 'not_modelled',
                           'no chamber section outside the grain here',
                           'not_applicable')
                continue
            k.parca(pid, _dikdortgen(a, b, rc - tl, rc), dims,
                    declared=['liner covers the chamber section NOT '
                              'shielded by fuel (solver chamber_liner'
                              '.function); outer face = chamber bore'],
                    material=mal)
            k.temas(pid, kasa_id, 'radial_face', 0.0,
                    'liner outer face on the chamber bore')
            if any(p['id'] == 'H07' for p in k.parts):
                k.temas(pid, 'H07', 'axial_face', 0.0,
                        'liner section ends where the grain begins/ends')
        if plaka is not None and any(p['id'] == 'H09a' for p in k.parts):
            k.temas(plaka['id'], 'H09a', 'axial_face', 0.0,
                    'pre-chamber liner starts at the injector plate aft '
                    'face')
    nel_ok, nel = _yol(md, 'thermal_protection.nozzle_entry_liner')
    nel_durum = nel.get('thickness_status') if isinstance(nel, dict) else None
    k.cizilmez('H09c', 'not_modelled',
               'nozzle_entry_liner thickness is not published'
               + (f' (thickness_status={nel_durum!r})'
                  if isinstance(nel, dict) else ''),
               (_alan_kodu(md, ['thermal_protection.nozzle_entry_liner'
                                '.thickness'])
                if nel_durum is None or str(nel_durum).lower() == 'sized'
                else 'calc_status_not_sized'),
               fields=['thermal_protection.nozzle_entry_liner.thickness'])
    if plaka is None and not any(n['id'] == 'H04'
                                 for n in k.not_modelled):
        k.cizilmez('H04', 'new_calc_required',
                   'manifold dome is not sized and no injector plate is '
                   'placed', 'calc_not_available', replaced_by='F-CAD-7')
    # V308 CAD-CV1: besleme hattı durumu YANITTAN okunur (eski metin
    # "= NOT_MODELLED" literalini yanıta bakmadan yazıyordu).
    fs_ok, fs = _yol(md, 'not_modelled.feed_system')
    fs_durum = (str(fs).split(':', 1)[0].strip() if isinstance(fs, str)
                else None)
    k.cizilmez('H05', 'not_modelled',
               'oxidizer inlet line diameter is not published '
               + (f'(not_modelled.feed_system = {fs_durum})' if fs_durum
                  else '(not_modelled.feed_system is not in this body)')
               + '; no port is cut',
               'calc_status_not_sized' if fs_durum else
               _alan_kodu(md, ['not_modelled.feed_system']),
               fields=['not_modelled.feed_system'])
    k.cizilmez('H12', 'new_calc_required',
               'nozzle retainer flange thickness is not sized (UG-34 bolt '
               'moment term); a pressure-boundary thickness is never assumed '
               '(karar 1)', 'calc_not_available', replaced_by='F-CAD-2')
    k.cizilmez('H13', 'not_modelled',
               'seal table absent (Parker ORD 5700 / AS568 not in constants)',
               'calc_not_available', replaced_by='F-CAD-6')
    ig_ok, ig = _yol(md, 'igniter_sizing')
    ig_durum = (ig or {}).get('status') if isinstance(ig, dict) else None
    if ig_durum is None:
        ig_kodu, ig_yerine = _alan_kodu(md, ['igniter_sizing.status']), None
    elif str(ig_durum).lower() == 'sized':
        ig_kodu, ig_yerine = 'calc_not_available', 'F-CAD-12'
    else:
        ig_kodu, ig_yerine = 'calc_status_not_sized', None
    k.cizilmez('H15', 'not_modelled',
               'igniter_sizing.status = ' + repr(ig_durum)
               + '; no port is cut (a hole is a part)', ig_kodu,
               replaced_by=ig_yerine, fields=['igniter_sizing.status'])


#: Çözücünün kanal sığma bloğu: tek tanım ``regen_cooling.channel_fit_limit``,
#: sıvı çözücü ``cooling_system.channel_count_fit`` olarak yayımlar (F-17).
#: Plan sığmayı YENİDEN HESAPLAMAZ; yayımlananı okur (B1 §2.6).
CHANNEL_FIT_FIELD = 'cooling_system.channel_count_fit'
#: ``channel_count_fit`` bloğundan plana taşınan alanlar.
CHANNEL_FIT_KEYS = ('status', 'n_used', 'n_max', 'channel_width_mm',
                    'land_width_mm', 'hot_wall_thickness_mm')
#: Yayımlanan kanal sayısı alanı (CAD_LIMITS ``channel_count`` satırı).
CHANNEL_COUNT_FIELD = 'cooling_system.cooling_channels'
#: Kanal KATISININ iş kalemi (sıvı soğutma F-18b; CAD v2 kartı CV-5).
CHANNEL_SOLID_WORK_ITEM = 'F-18b (CAD v2 card CV-5)'


def _ilk_yol(md, alan):
    """``alan``ın gövdedeki ilk konumu (kök, sonra ``motor_geometry``).
    Döner ``(tam_yol, değer)`` ya da ``(None, None)``."""
    for kok in FIELD_ROOTS:
        dugum = md if not kok else md.get(kok)
        if not isinstance(dugum, dict):
            continue
        bulundu, deger = _yol(dugum, alan)
        if bulundu:
            return (f'{kok}.{alan}' if kok else alan), deger
    return None, None


def _sayi_metni(v):
    """Gerekçe metninde yanıt sayısı (``repr`` yerine kısa biçim)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return repr(v)
    return f'{v:g}'


def _kanal_sigmasi(md):
    """Çözücünün YAYIMLADIĞI kanal sığmasını okur (L06 + ``checks``).

    Döner ``{'source_field', 'published', 'reason_code', 'reason',
    'replaced_by', 'channel_count_field', 'channel_count'}``. Gerekçe metni
    D3 gereği yanıttaki gerçek değerlerden ÜRETİLİR; "kodda yok" türü sabit
    cümle yazılmaz (19 Eki'deki "F-17 is not in the codebase" metni bayattı:
    ``regen_cooling.channel_fit_limit`` vardır ve sıvı çözücü sonucu
    yayımlar — kod_gercegi.md).
    """
    yol, blok = _ilk_yol(md, CHANNEL_FIT_FIELD)
    n_yol, n_kanal = _ilk_yol(md, CHANNEL_COUNT_FIELD)
    kanal_notu = (f'; the body carries {n_yol} = {_sayi_metni(n_kanal)}'
                  if n_yol is not None and n_kanal is not None else '')
    on = ('regenerative channels are not drawn: the channel solid is '
          f'{CHANNEL_SOLID_WORK_ITEM}')
    if not isinstance(blok, dict):
        return {'source_field': None, 'published': None,
                'reason_code': _alan_kodu(md, [CHANNEL_FIT_FIELD]),
                'reason': (on + '; the solver channel fit '
                           f'({CHANNEL_FIT_FIELD}, single definition '
                           'regen_cooling.channel_fit_limit) is not in this '
                           'body' + kanal_notu),
                'replaced_by': CHANNEL_SOLID_WORK_ITEM,
                'channel_count_field': n_yol, 'channel_count': n_kanal}
    yayim = {a: blok.get(a) for a in CHANNEL_FIT_KEYS}
    durum = yayim['status']
    kod = {'fits': 'calc_not_available',
           'does_not_fit': 'fit_failed'}.get(durum, 'calc_status_not_sized')
    ozet = ', '.join(f'{a} = {_sayi_metni(yayim[a])}' for a in CHANNEL_FIT_KEYS)
    return {'source_field': yol, 'published': yayim, 'reason_code': kod,
            'reason': (on + '; the solver channel fit is read, not '
                       f'recomputed ({yol}: {ozet})' + kanal_notu),
            'replaced_by': CHANNEL_SOLID_WORK_ITEM,
            'channel_count_field': n_yol, 'channel_count': n_kanal}


def _sivi_parcalar(md, k, L, rc, t_w, kurallar, kasa_id, plaka):
    if plaka is None and not any(n['id'] == 'L02' for n in k.not_modelled):
        k.cizilmez('L02', 'new_calc_required',
                   'oxidizer manifold dome is not sized (manifold pressure '
                   '= chamber pressure + injector pressure drop, UG-32)',
                   'calc_not_available', replaced_by='F-CAD-7')
    k.cizilmez('L03', 'new_calc_required',
               'fuel manifold ring is not sized', 'calc_not_available',
               replaced_by='F-CAD-7')
    k.cizilmez('L04', 'not_modelled',
               'propellant inlet stubs: the line diameter is solved '
               '(feed_system) but no stub length / wall / flange is '
               'published; feed-line CAD is BS-7', 'calc_not_available',
               replaced_by='BS-7')
    anilan = {p['id'] for p in k.parts + k.not_modelled + k.regions}
    if 'L06' not in anilan:
        kanal = _kanal_sigmasi(md)
        k.cizilmez('L06', 'new_calc_required', kanal['reason'],
                   kanal['reason_code'], replaced_by=kanal['replaced_by'],
                   fields=[CHANNEL_FIT_FIELD])
    if 'L07' not in anilan and _kabuk_yayimlanmis(md):
        # Zarf düzeyinde dış kabuk çizilen yığının içindedir: "hesaplanmadı"
        # demek yanıta aykırı olurdu (D3).
        k.cizilmez('L07', 'not_modelled',
                   'the closeout thickness is published and is inside the '
                   'drawn wall stack; the separate jacket solid is drawn '
                   "with the channels at detail = 'full'", 'superseded',
                   extra={'superseded_by': [kasa_id]})
    elif 'L07' not in anilan:
        k.cizilmez('L07', 'new_calc_required',
                   'cooling jacket wall is not sized (coolant-pressure '
                   'hoop); a pressure-boundary thickness is never assumed '
                   '(karar 1)', 'calc_not_available', replaced_by='F-CAD-8')
    k.cizilmez('L08', 'new_calc_required',
               'coolant inlet/outlet manifolds are not sized',
               'calc_not_available', replaced_by='F-CAD-8')
    ct_ok, ct = _yol(md, 'cooling_type')
    if any(p['id'].startswith('L09') for p in k.parts):
        pass                            # astar kesimleri çizildi
    elif not isinstance(ct, str):
        k.cizilmez('L09', 'not_modelled',
                   'cooling_type is not in this body; ablative liner '
                   'thickness is not published',
                   _alan_kodu(md, ['cooling_type']), fields=['cooling_type'])
    elif ct == 'ablative':
        # V308 CAD-CV1: eski metin her cooling_type için "yalnız
        # rejeneratif olmayan kamaraya uygulanır" diyordu (ablatif seçilince
        # de). Ablatif kamarada astar VARDIR; sıvı çözücü bu tipte cidar
        # sıcaklığını çözmez, kalınlık boyutlandırılmaz.
        # V310/H4: çözücü oda astarını boyutlandırıyor; bu gövde onu çizmez,
        # tam montaj (``part_ablative``) çizer. Eski metin "boyutlanmıyor"
        # diyordu.
        _al, _t = _yol(md, 'thermal_protection.passive_thermal_protection.'
                           'chamber_liner.thickness')
        k.cizilmez('L09', 'not_modelled' if _t else 'new_calc_required',
                   ("cooling_type = 'ablative': the chamber liner is sized "
                    f'({float(_t):.2f} mm) and drawn in the complete motor '
                    'assembly; this envelope body draws the shell only'
                    if _t else
                    "cooling_type = 'ablative': this body carries no sized "
                    'liner thickness; the complete motor assembly sizes and '
                    'draws the liner'),
                   'not_applicable' if _t else 'calc_status_not_sized',
                   fields=['cooling_type'])
    else:
        k.cizilmez('L09', 'not_modelled',
                   f'cooling_type = {ct!r}: an ablative liner applies only '
                   "to cooling_type 'ablative'", 'not_applicable',
                   fields=['cooling_type'])
    k.cizilmez('L12', 'new_calc_required',
               'head-end / nozzle-end flange thickness is not sized (UG-34 '
               'bolt moment term); bolt count not sized', 'calc_not_available',
               replaced_by='F-CAD-2')
    k.cizilmez('L13', 'not_modelled',
               'engine_mount / gimbal_range are inputs the solver does not '
               'read; no mount is drawn (vehicle interface, karar 56)',
               'not_in_scope_v31')
    # V308 CAD-CV1: ateşleme durumu YANITTAN okunur. Eski metin "NOT_MODELLED
    # (non-hypergolic)" cümlesini yanıta bakmadan yazıyordu (hipergolik çiftte
    # de aynı iddia).
    ig_yol, ig_durum = _ilk_yol(md, 'feed_system.control_system'
                                    '.ignition_system_status')
    is_yol, is_deger = _ilk_yol(md, 'feed_system.control_system'
                                    '.ignition_system')
    if is_deger == 'hypergolic':
        k.cizilmez('L14', 'not_modelled',
                   f"{is_yol} = 'hypergolic': no igniter port",
                   'not_applicable',
                   fields=['feed_system.control_system.ignition_system'])
    elif ig_durum is None:
        k.cizilmez('L14', 'not_modelled',
                   'ignition system status is not in this body (looked for '
                   'feed_system.control_system.ignition_system_status); no '
                   'port is cut',
                   _alan_kodu(md, ['feed_system.control_system'
                                   '.ignition_system_status']),
                   fields=['feed_system.control_system'
                           '.ignition_system_status'])
    else:
        k.cizilmez('L14', 'not_modelled',
                   f'{ig_yol} = {ig_durum!r}; no port is cut',
                   'calc_status_not_sized',
                   fields=['feed_system.control_system'
                           '.ignition_system_status'])


#: Kabuğun iç çapı: motorun çevresel gerilmesinin çapı (ablatifte astarın
#: dışı). Tek ölçü kaynağı; CAD, dayanım hesabı ve yapısal FEA bunu okur.
SHELL_BORE_FIELD = 'structural_analysis.chamber_structure.shell_bore_diameter_mm'


def _ablatif_kabuk(md, k, D, kasa_dims, beyan, plaka):
    """Ablatif sıvıda L09 astar kesimleri ve onları DIŞTAN saran L05 / L10.

    V310/T23 bulgusu: kabuk gaz konturunda çiziliyor, astar onun içine
    giriyordu (metan 800 N: kabuk 19,79–21,79 mm, astar 19,79–28,01 mm). Boyut
    ``part_ablative``dendir (tam montajla aynı işlev); buradaki kesit onun
    yakıt geçitsiz hâlidir. ``None``: ablatif değil ya da astar bu gövdede
    boyutlanmıyor (kabuk eskisi gibi, nedeni L09 satırında)."""
    if md.get('cooling_type') != 'ablative':
        return None
    from hrma.analysis import part_ablative
    from hrma.analysis.part_insulation import nozzle_contour
    komsu = [] if plaka is None else [{
        'id': plaka['id'], 'geometry': {}, 'bbox_mm': {
            'x_mm': [float(plaka['x0']), float(plaka['x1'])]}}]
    r = part_ablative.size_parts(md, 'liquid', {'parts': komsu})
    yer = {p['id']: p for p in r['parts']}
    if 'L05' not in yer or 'L10' not in yer:
        return None
    _a, delik = _yol(md, SHELL_BORE_FIELD)
    for pid, p in yer.items():
        kayit = dict(p, geometry=dict(p['geometry']), dims=dict(p['dims']),
                     declared=list(p['declared']))
        kayit['geometry'].pop('edge_tags', None)
        kayit.pop('face_tags', None)
        # Planın rengi rolündendir; parça modülünün kendi rengi STEP üretecinde
        # ``part_color_mismatch`` reddine düşüyordu (ablatif sıvıda STEP yoktu).
        kayit['color'] = ROLE_COLORS[kayit['role']]
        if pid == 'L05':
            ic = kayit['dims'].pop('inner_diameter_mm')
            kayit['dims'] = {
                'bore_diameter_mm': (
                    _dim(ic['value'], 'solver', field=SHELL_BORE_FIELD,
                         raw=float(delik), unit='mm')
                    if _sonlu(delik) and abs(delik - ic['value']) <= 1e-6
                    else ic),
                'gas_bore_diameter_mm': kasa_dims['bore_diameter_mm'],
                'chamber_length_mm': kasa_dims['chamber_length_mm'],
                **kayit['dims']}
            kayit['declared'] += list(beyan) + [
                'the fuel passages in the front collar are drawn in the '
                'complete motor assembly']
        k.parts.append(kayit)
    L = kasa_dims['chamber_length_mm']['value']
    k.lule_ic = nozzle_contour(md, L)[0]    # gaz yüzünün etiketleri için
    k.temas('L05', 'L10', 'axial_face', 0.0,
            'girth weld at the chamber-nozzle plane (x = chamber length)')
    k.temas('L09-1', 'L05', 'radial_face', 0.0,
            'liner outer face on the shell bore')
    return {'r_outer_mm': max(q for x, q in yer['L05']['geometry'][
        'profile_rz_mm'] if x <= 1e-9), 'length_mm': L}


def _kabuk_yayimlanmis(md):
    """İki katmanlı cidarın dış kabuk (ceket) eti yanıtta var mı?"""
    from hrma.export.cad_visualization import two_layer_wall_cad_geometry
    govde = md if isinstance(md.get('structural_analysis'), dict) else (
        md.get('motor_geometry') or {})
    try:
        return two_layer_wall_cad_geometry(govde) is not None
    except ValueError:
        return False


def _kanalli_cidar(md, k, L, kasa_dims, beyan):
    """CV-5: kanallı astar (L05), ceket (L07), kanal bölgesi (L06); L10'un
    yerini alır. Kurulamazsa ``False`` döner ve L06 nedeniyle yazılır (zarf
    çizimi sürer)."""
    from hrma.export import cad_jacket as cj
    from hrma.export.cad_visualization import nozzle_wall_profile
    from hrma.export.motor_geometry import normalise_export_geometry
    if _yol(md, 'cooling_type')[1] not in (None, 'regenerative'):
        return False
    try:
        olcu = cj.read_regen_wall(md)
        try:
            prof = nozzle_wall_profile(normalise_export_geometry(md)[0],
                                       unit='mm', require_solved_length=True)
        except ValueError as exc:
            raise cj.RegenGeometryError(
                'gate_refused', f'nozzle contour refused: {exc}') from None
        gaz = [[L + float(z), float(r)] for z, r in prof['inner']]
        x0, x1, boy_alani = cj.cooled_extent(md, L, gaz[-1][0])
        profil = cj.regen_wall_profiles(L, gaz, olcu)
    except cj.RegenGeometryError as exc:
        k.cizilmez('L06', 'new_calc_required',
                   f'regenerative channels are not drawn: {exc}',
                   exc.reason_code, replaced_by=CHANNEL_SOLID_WORK_ITEM,
                   fields=exc.fields or None)
        return False

    def olc(ad, birim='mm', tur='solver'):
        v, alan = olcu[ad]
        return _dim(v, tur, field=alan, raw=v if birim else None, unit=birim)

    r_t = min(r for _x, r in gaz)
    taban_r = r_t + olcu['hot_wall'][0]
    adim = 2.0 * math.pi * taban_r / olcu['count'][0]
    kaburga = adim - olcu['channel_width'][0]
    kanal_dims = {
        'channel_count': olc('count', birim=None),
        'channel_width_mm': olc('channel_width'),
        'channel_depth_mm': olc('channel_depth'),
        'land_width_published_mm': olc('land'),
        'land_width_at_throat_mm': {
            'value': kaburga, 'source': {
                'kind': 'solver', 'field': olcu['count'][1],
                'basis': '2*pi*(throat radius + hot wall)/count - channel '
                         'width, at the drawn throat'}},
        'cooled_length_mm': _dim(x1 - x0, 'solver', field=boy_alani,
                                 raw=x1 - x0, unit='mm')}
    n_dis = [i for i, s in enumerate(profil['liner'])
             if i > len(profil['floor'])][:len(profil['floor'])]
    geo = {'kind': 'channel_array', 'segments': profil['liner'],
           'channels': {'count': olcu['count'][0],
                        'width_mm': olcu['channel_width'][0],
                        'depth_mm': olcu['channel_depth'][0],
                        'hot_wall_mm': olcu['hot_wall'][0],
                        'phase_deg': cj.CHANNEL_PHASE_DEG,
                        'x_start_mm': x0, 'x_end_mm': x1,
                        'floor_segments': profil['floor'],
                        'outer_segments': n_dis,
                        'face_tags': ['COOLANT']}}
    dims = {ad: kasa_dims[ad] for ad in ('bore_diameter_mm',
                                         'chamber_length_mm')}
    dims['wall_thickness_mm'] = olc('hot_wall')
    dims.update({ad: kanal_dims[ad] for ad in (
        'channel_count', 'channel_width_mm', 'channel_depth_mm')})
    for ad, alan in (('throat_diameter_mm', 'throat_diameter'),
                     ('exit_diameter_mm', 'exit_diameter')):
        v, kn = _uzunluk_mm(md, alan)
        if v is not None:
            dims[ad] = _dim(v, 'solver', field=kn['field'], raw=kn['raw'],
                            unit=kn['unit'])
    mal = ({'key': olcu['liner_material'],
            'field': 'structural_analysis.chamber_structure'
                     '.wall_layers[liner].material_key'}
           if olcu['liner_material'] else None)
    k.parca('L05', None, dims, geometry=geo, material=mal, declared=[
        'one-piece channelled liner from the injector face to the nozzle '
        'exit: no joint is published between chamber and nozzle',
        'all wall layers are measured normal to the gas contour; the '
        'channel floor is one hot-wall thickness from the gas face at the '
        'channel mid-plane',
        'constant-width milled slots with plane side walls; the first '
        'channel mid-plane is on +Y (direction convention, not published)',
        'channel ends are open: the coolant manifolds are not sized'])
    k.lule_ic = [(float(x), float(r)) for x, r in gaz]
    k.bolge('L06', x0, x1, kanal_dims,
            declared=['the channels are cut out of the liner (L05); they '
                      'are flow passages, not a separate solid'])
    k.cizilmez('L10', 'not_modelled',
               'the nozzle wall is part of the channelled liner (L05) and '
               'the cooling jacket (L07); a second nozzle housing would '
               'double the wall', 'superseded',
               extra={'superseded_by': ['L05', 'L07']
                      if profil['jacket'] else ['L05']})
    if profil['jacket'] is None:
        k.cizilmez('L07', 'new_calc_required',
                   'cooling jacket (closeout) thickness is not published: '
                   f'{olcu["closeout_reason"]}; the jacket solid is not '
                   'drawn and no thickness is assumed (karar 1)',
                   _alan_kodu(md, ['structural_analysis.chamber_structure'
                                   '.wall_layers']),
                   fields=['structural_analysis.chamber_structure'
                           '.wall_layers'])
        return True
    k.parca('L07', None, {
        'wall_thickness_mm': olc('closeout'),
        'wall_stack_thickness_mm': olc('stack')},
        segments=profil['jacket'],
        material={'key': olcu['closeout_material'],
                  'field': 'structural_analysis.chamber_structure'
                           '.wall_layers[closeout].material_key'},
        declared=['closeout bonded to the liner lands: inner face = land '
                  'tops, no gap',
                  'inlet / outlet ports are not cut: the coolant manifolds '
                  'are not sized'])
    k.temas('L05', 'L07', 'radial_face', 0.0,
            'jacket inner face on the liner land tops')
    return True


def _lule_kenarlari(ic, dis_ters, konik):
    """Lüle profili kenar zinciri (B1 §2.4 ``revolve_curve``).

    Çan: iki B-spline + iki uç doğrusu. Konik: son aralık doğrudur; eğri ona
    G1 bağlanır (eski üreticinin ``_occ_bspline_trace`` kuralı)."""
    ic = [list(p) for p in ic]
    dt = [list(p) for p in dis_ters]
    out = []
    if konik:
        out += [{'type': 'bspline_interp', 'points': ic[:-1],
                 'end_tangent': [ic[-1][0] - ic[-2][0],
                                 ic[-1][1] - ic[-2][1]]},
                {'type': 'line', 'points': [ic[-2], ic[-1]]}]
    else:
        out.append({'type': 'bspline_interp', 'points': ic})
    out.append({'type': 'line', 'points': [ic[-1], dt[0]]})
    if konik:
        out += [{'type': 'line', 'points': [dt[0], dt[1]]},
                {'type': 'bspline_interp', 'points': dt[1:],
                 'start_tangent': [dt[1][0] - dt[0][0],
                                   dt[1][1] - dt[0][1]]}]
    else:
        out.append({'type': 'bspline_interp', 'points': dt})
    out.append({'type': 'line', 'points': [dt[-1], ic[0]]})
    return out


def _lule(md, k, L, rc, t_w, kurallar, kasa_id):
    """Lüle gövdesi: iç kontur, et ve dış kontur TEK kaynaktan
    (``cad_visualization.nozzle_wall_profile``); et yayımlanmış ya da ADLI
    istisna kuralı (katı/sıvı)."""
    from hrma.export.motor_geometry import normalise_export_geometry
    pid = {'solid': 'S09', 'hybrid': 'H10', 'liquid': 'L10'}[k.motor_type]
    ek_id = {'solid': 'S10', 'hybrid': 'H11', 'liquid': None}[k.motor_type]
    Dt, Dt_k = _uzunluk_mm(md, 'throat_diameter')
    De, De_k = _uzunluk_mm(md, 'exit_diameter')
    if Dt is None or De is None:
        k.cizilmez(pid, 'not_modelled',
                   'throat / exit diameter could not be resolved; no nozzle '
                   'is drawn on a generator fallback throat',
                   _alan_kodu(md, ['throat_diameter', 'exit_diameter']),
                   fields=['throat_diameter', 'exit_diameter'])
    else:
        md_n, _rap = normalise_export_geometry(md)
        # V301 CAD-2 kalem 1: iç kontur, et ve dış kontur TEK kaynaktan
        # (``cad_visualization.nozzle_wall_profile``; STEP, STL ve kütle
        # dökümü de onu okur). Eskiden bu fonksiyon örnekleyiciyi ayrıca
        # çağırıp eti ``NOZZLE_WALL_GENERATOR_RULE``den kendisi hesaplıyor,
        # dış konturu ``r + et`` diye kendisi kuruyordu (et kuralının
        # dördüncü kopyası). Ölçüm: ``docs/scofield/raw/OH/V301/bilinen/
        # cad2`` (once_k1 / sonra_k1).
        from hrma.export.cad_visualization import nozzle_wall_profile
        try:
            prof = nozzle_wall_profile(md_n, unit='mm',
                                       require_solved_length=True)
        except ValueError as exc:
            k.cizilmez(pid, 'not_modelled',
                       f'nozzle contour refused: {exc}', 'gate_refused')
            prof = None
        if prof is not None:
            meta = prof['meta']
            tasarim = prof['wall_design']
            et = float(prof['wall'])
            beyan = []
            if tasarim.get('two_layer') is not None:
                # V301 CAD-2 kalem 8: ceketli lüle eti iki katmanlı cidarın
                # yayımlanan yığınıdır (üreteç kuralı değil).
                et_dim = _dim(et, 'solver',
                              field='structural_analysis.chamber_structure'
                                    '.wall_stack_thickness_mm',
                              raw=tasarim['two_layer']['stack_mm'],
                              unit='mm', basis=tasarim['source'])
            elif tasarim.get('published'):
                ng = md_n.get('nozzle_geometry')
                et_dim = _dim(et, 'solver',
                              field='nozzle_geometry.wall_thickness',
                              raw=tasarim.get('published_mm'), unit='mm',
                              solver_code=(ng.get('wall_thickness_basis')
                                           if isinstance(ng, dict)
                                           else None))
            else:
                en_az, oran = kurallar['NOZZLE_WALL_GENERATOR_RULE']
                et_dim = _dim(et, 'assumed',
                              rule='NOZZLE_WALL_GENERATOR_RULE',
                              basis=f'max({en_az:g} mm, {oran:g} x throat '
                                    'diameter)')
                beyan.append(ASSUMED_RULES['NOZZLE_WALL_GENERATOR_RULE']
                             ['text'])
            ic = [(L + float(z), float(r)) for z, r in prof['inner']]
            dis = [(L + float(z), float(r))
                   for z, r in reversed(prof['outer'])]
            dims = {'wall_thickness_mm': et_dim,
                    'throat_diameter_mm': _dim(Dt, 'solver',
                                               field=Dt_k['field'],
                                               raw=Dt_k['raw'],
                                               unit=Dt_k['unit']),
                    'exit_diameter_mm': _dim(De, 'solver',
                                             field=De_k['field'],
                                             raw=De_k['raw'],
                                             unit=De_k['unit']),
                    'divergent_length_mm': {
                        'value': float(meta['divergent_length_mm']),
                        'source': {'kind': 'solver',
                                   'basis': str(
                                       meta['divergent_length_source'])}},
                    'convergent_length_mm': {
                        'value': float(meta['z_throat']),
                        'source': {'kind': 'solver',
                                   'basis': 'sample_nozzle_inner_contour '
                                            '(single contour source)'}}}
            beyan.append('inner contour, wall and outer contour = '
                         'cad_visualization.nozzle_wall_profile (the one '
                         'nozzle wall source of STEP/STL/mass/plan); outer '
                         'surface = inner radius + wall at the same axial '
                         'stations (radial offset)')
            if k.motor_type == 'solid':
                beyan.append('exit cone is part of this housing (S11 is not a '
                             'separate part)')
            if k.motor_type == 'liquid':
                beyan.append('convergent/throat (L10) and bell (L11) are one '
                             'housing: no joint is published between them')
            # ``nozzle_geometry.wall_material`` kullanıcının seçtiği nozul
            # malzemesidir (boğaz eki, ör. grafit). Eti çizilen basınç
            # gövdesininki olan parçanın metali gövdenin kendi kaydındadır.
            from hrma.export.nozzle_body import is_drawn
            alanlar = ('nozzle_geometry.wall_material',
                       'nozzle_design.material_key', 'nozzle_material')
            if is_drawn(md_n.get('nozzle_geometry')):
                alanlar = ('nozzle_geometry.nozzle_construction.housing'
                           '.material_key',) + alanlar
            mal = _malzeme(md, alanlar)
            from hrma.export.step_export import NOZZLE_TYPE_CONE
            k.parca(pid, None, dims, declared=beyan, material=mal,
                    segments=_lule_kenarlari(
                        ic, dis, meta['noz_type'] == NOZZLE_TYPE_CONE))
            k.lule_ic = [(float(x), float(r)) for x, r in ic]
            k.temas(kasa_id, pid, 'axial_face', 0.0,
                    'nozzle entry face on the tube aft face (x = chamber '
                    'length)')
    if ek_id is not None:
        k.cizilmez(ek_id, 'new_calc_required',
                   'throat insert thickness is not sized (thermal + erosion '
                   '+ Lamé); a pressure-boundary thickness is never assumed '
                   '(karar 1); single-piece vs housing + insert is karar 9',
                   'calc_not_available', replaced_by='F-CAD-4')


def _baglanti_elemanlari(md, k, rc):
    """Cıvatalar/contalar: sayı ve yerleşim künyesi — bugün çizilmez."""
    pid = {'solid': 'S14', 'hybrid': 'H14', 'liquid': 'L15'}[k.motor_type]
    fa_ok, fa = _yol(md, 'structural_analysis.fastener_analysis')
    bj = None
    for y in ('bolted_joint', 'closure_joint.bearing',
              'structural_analysis.closure_joint.bearing',
              'structural_analysis.assembly_integrity.closure_joint.bearing'):
        b, v = _yol(md, y)
        if b and isinstance(v, dict) and \
                _pozitif(v.get('clearance_hole_diameter_mm')) is not None:
            bj = (y, v)
            break
    extra = {}
    if isinstance(fa, dict):
        n = fa.get('num_bolts')
        _sayac_siniri(md, 'bolt_count',
                      'structural_analysis.fastener_analysis.num_bolts', n)
        rbc = _pozitif(fa.get('bolt_circle_radius'))
        extra['bolt_plan_published'] = {
            'num_bolts': n, 'num_bolts_field':
                'structural_analysis.fastener_analysis.num_bolts',
            'recommended_bolt_size': fa.get('recommended_bolt_size'),
            'bolt_circle_radius_mm': _dim(
                rbc, 'assumed',
                field='structural_analysis.fastener_analysis'
                      '.bolt_circle_radius', raw=rbc, unit='mm',
                rule='STRUCTURAL_BOLT_CIRCLE_RADIUS_RULE',
                basis=ASSUMED_RULES['STRUCTURAL_BOLT_CIRCLE_RADIUS_RULE']
                ['text']) if rbc is not None else None,
            'bolt_circle_offset_from_bore_mm':
                (rbc - rc) if rbc is not None else None}
    ec_ok, ec = _yol(md, 'structural_analysis.end_cap_analysis')
    if isinstance(ec, dict) and _pozitif(ec.get('bolt_circle_diameter')):
        dbc = float(ec['bolt_circle_diameter'])
        extra['end_cap_bolt_circle_diameter_mm'] = _dim(
            dbc, 'assumed',
            field='structural_analysis.end_cap_analysis.bolt_circle_diameter',
            raw=dbc, unit='mm', rule='STRUCTURAL_BOLT_CIRCLE_DIAMETER_RULE',
            basis=ASSUMED_RULES['STRUCTURAL_BOLT_CIRCLE_DIAMETER_RULE']
            ['text'])
        extra['end_cap_bolt_circle_offset_from_bore_mm'] = dbc - 2.0 * rc
    cj = None
    for y in ('closure_joint', 'structural_analysis.closure_joint',
              'structural_analysis.assembly_integrity.closure_joint'):
        b, v = _yol(md, y)
        if b and isinstance(v, dict):
            cj = (y, v)
            break
    if cj is not None:
        _sayac_siniri(md, 'bolt_count', f'{cj[0]}.bolt_count',
                      cj[1].get('bolt_count'))
        extra['closure_joint'] = {'field': cj[0],
                                  'status': cj[1].get('status'),
                                  'bolt_count': cj[1].get('bolt_count')}
    neden = ('bolts are not drawn: '
             + ('no clearance-hole diameter is published '
                '(bolted_joint(.bearing).clearance_hole_diameter_mm)'
                if bj is None else
                f'the clearance hole is published at {bj[0]}')
             + '; the flanges they pass through need F-CAD-2; the published '
               'bolt circle is a fixed layout rule, not a dimension '
               '(hakem #4)')
    k.cizilmez(pid, 'not_modelled', neden, 'calc_not_available',
               replaced_by='F-CAD-2 / F-CAD-3',
               extra=extra)


# ---------------------------------------------------------------------------
# Denetimler ve son biçim
# ---------------------------------------------------------------------------
def _ek_gruplar(k, extra_groups):
    """``extra_groups`` şemasını doğrular ve parçaları plana ekler."""
    if extra_groups is None:
        return []
    if not isinstance(extra_groups, (list, tuple)):
        raise AssemblyPlanError('extra_groups must be a list of '
                                '{group, parts} objects')
    eklenen = []
    mevcut = {p['id'] for p in k.parts} | {n['id'] for n in k.not_modelled}
    for g in extra_groups:
        if not isinstance(g, dict) or not isinstance(g.get('group'), str):
            raise AssemblyPlanError('each extra group needs a string '
                                    '"group"')
        grup = g['group']
        try:
            numara = int(grup.split('_', 1)[0])
        except ValueError:
            raise AssemblyPlanError(f'extra group {grup!r} must start with a '
                                    'two-digit number and an underscore')
        if numara < EXTRA_GROUP_MIN_NUMBER or grup in GROUPS:
            raise AssemblyPlanError(
                f'extra group {grup!r} collides with the motor groups '
                f'(extra groups start at {EXTRA_GROUP_MIN_NUMBER})')
        for p in g.get('parts') or ():
            if not isinstance(p, dict):
                raise AssemblyPlanError('extra part must be an object')
            pid = p.get('id')
            if not isinstance(pid, str) or pid in mevcut:
                raise AssemblyPlanError(f'extra part id {pid!r} is missing '
                                        'or not unique')
            rol = p.get('role')
            if rol not in ROLE_COLORS:
                raise AssemblyPlanError(f'extra part {pid!r} role {rol!r} '
                                        'is not in ROLE_COLORS')
            geo = p.get('geometry') or {}
            prof = geo.get('profile_rz_mm')
            if geo.get('kind') != 'revolve' or not isinstance(prof, list) \
                    or len(prof) < 3:
                raise AssemblyPlanError(f'extra part {pid!r} needs a '
                                        'revolve profile_rz_mm')
            # V308 CAD-CV1: şema v2 (B1 §2.4) — sonlu [x, r >= 0] noktalar;
            # bozuk profil çağıranın biçim hatasıdır (değişmez ihlali değil).
            if not all(_sonlu_nokta(n) for n in prof):
                raise AssemblyPlanError(f'extra part {pid!r} profile_rz_mm '
                                        'needs finite [x, r >= 0] points')
            for d in (p.get('dims') or {}).values():
                if (d.get('source') or {}).get('kind') not in SOURCE_KINDS:
                    raise AssemblyPlanError(f'extra part {pid!r} has a dim '
                                            'with an unknown source kind')
            sinif = p.get('class')
            if sinif is not None and sinif not in PART_CLASSES:
                raise AssemblyPlanError(f'extra part {pid!r} class '
                                        f'{sinif!r} is not in PART_CLASSES')
            tasir = sinif not in NON_LOAD_BEARING_CLASSES
            for ad, d in (p.get('dims') or {}).items():
                src = d.get('source') or {}
                tur = src.get('kind')
                if tur == 'typical' and (
                        tasir or src.get('typical') not in TYPICAL_VALUES):
                    raise AssemblyPlanError(
                        f'extra part {pid!r} dim {ad!r}: a typical value is '
                        'allowed only on a non-load-bearing part and must '
                        'name a TYPICAL_VALUES row (D2)')
                if tur == 'standard' and src.get('table') not in \
                        STANDARD_TABLES:
                    raise AssemblyPlanError(
                        f'extra part {pid!r} dim {ad!r}: a standard '
                        'dimension must name a STANDARD_TABLES entry')
                if tasir and ad in THICKNESS_DIM_NAMES and \
                        tur not in LOAD_BEARING_SOURCE_KINDS:
                    raise AssemblyPlanError(
                        f'extra part {pid!r} dim {ad!r}: a load-bearing '
                        'thickness must come from solver, user or standard '
                        f'(got {tur!r}; D1)')
            # Çağıranın sözlüğü DEĞİŞTİRİLMEZ (künye kimliği ve kenar
            # etiketleri kopyaya yazılır).
            kayit = copy.deepcopy(p)
            kayit['class'] = sinif
            kayit['load_bearing'] = tasir
            kayit['geometry'] = copy.deepcopy(geo)
            eksen = kayit['geometry'].setdefault('profile_axes',
                                                 list(PROFILE_AXES))
            if list(eksen) != list(PROFILE_AXES):
                raise AssemblyPlanError(f'extra part {pid!r} profile_axes '
                                        f'must be {list(PROFILE_AXES)}')
            kayit['group'] = grup
            kayit['drawn'] = True
            kayit['color'] = ROLE_COLORS[rol]
            kayit.setdefault('declared', [])
            kayit['bbox_mm'] = _kutu(prof)
            k.parts.append(kayit)
            mevcut.add(pid)
            eklenen.append(pid)
    return eklenen


#: Çapasız planda (``status: not_drawable``) ek parçanın düşme nedeni.
NOT_ANCHORED_REASON = ('plan not anchored: chamber length, chamber bore and '
                       'chamber wall are not all published (see '
                       'invalid_fields), so this extra part is not placed '
                       'next to a motor that is not drawn and is not '
                       'checked for interference')


def _capasiz_ek_parcalar(k, ek_kimlikler):
    """Çapasız planda ``extra_groups`` parçalarını ``not_modelled``'a taşır."""
    if not ek_kimlikler:
        return
    ek = set(ek_kimlikler)
    kalan = []
    for p in k.parts:
        if p['id'] not in ek:
            kalan.append(p)
            continue
        k.not_modelled.append({
            'id': p['id'], 'name': p.get('name'), 'group': p['group'],
            'role': p['role'], 'class': p.get('class'),
            'kind': 'not_modelled', 'reason_code': k.capa_kodu,
            'reason': NOT_ANCHORED_REASON,
            'fields_looked_for': list(k.capa_alanlari),
            'geometry_not_drawn': p['geometry'],
            'dims': p.get('dims') or {}})
    k.parts = kalan


def _girisim(k, tol):
    """Çift çift örtüşme; düşük öncelikli parça çizilmez (eşitte ikisi)."""
    cizilen = list(k.parts)
    ciftler = []
    dusur = {}
    for i in range(len(cizilen)):
        for j in range(i + 1, len(cizilen)):
            a, b = cizilen[i], cizilen[j]
            ka, kb = a['bbox_mm'], b['bbox_mm']
            if (ka['x_mm'][1] <= kb['x_mm'][0] or kb['x_mm'][1] <= ka['x_mm'][0]
                    or ka['r_mm'][1] <= kb['r_mm'][0]
                    or kb['r_mm'][1] <= ka['r_mm'][0]):
                continue
            o = section_overlap(a['geometry']['profile_rz_mm'],
                                b['geometry']['profile_rz_mm'])
            if o['depth_mm'] <= tol:
                continue
            pa = ROLE_PRIORITY.get(a['role'], 0)
            pb = ROLE_PRIORITY.get(b['role'], 0)
            kaybeden = ([a] if pa < pb else [b] if pb < pa else [a, b])
            ciftler.append({'a': a['id'], 'b': b['id'],
                            'overlap_area_mm2': o['area_mm2'],
                            'penetration_mm': o['depth_mm'],
                            'overlap_x_mm': o['x_mm'], 'overlap_r_mm': o['r_mm'],
                            'not_drawn': [x['id'] for x in kaybeden]})
            for x in kaybeden:
                dusur.setdefault(x['id'], []).append(
                    (b if x is a else a)['id'])
    if dusur:
        kalan = []
        for p in k.parts:
            if p['id'] in dusur:
                diger = ', '.join(dusur[p['id']])
                k.not_modelled.append({
                    'id': p['id'], 'name': p['name'], 'group': p['group'],
                    'role': p['role'], 'class': p.get('class'),
                    'kind': 'not_modelled', 'reason_code': 'interference',
                    'reason': (f'interferes with {diger} by more than the '
                               f'{tol:g} mm assembly tolerance; the part is '
                               'not drawn (fail-closed, the file is still '
                               'produced)'),
                    'geometry_not_drawn': p['geometry'],
                    'dims': p['dims']})
            else:
                kalan.append(p)
        k.parts = kalan
    return ciftler


def _temas_denetimi(k, tol):
    """Beyan edilen temasların ölçülen boşluğu beyana eşit mi?"""
    profil = {p['id']: p['geometry']['profile_rz_mm'] for p in k.parts}
    sonuc = []
    for c in k.contacts:
        if c['a'] not in profil or c['b'] not in profil:
            c = dict(c, measured_gap_mm=None, ok=None,
                     note='a party is not drawn')
            sonuc.append(c)
            continue
        olcum = section_distance(profil[c['a']], profil[c['b']])
        c = dict(c, measured_gap_mm=olcum,
                 ok=abs(olcum - c['gap_mm']) <= tol)
        sonuc.append(c)
    return sonuc


def _yayimlanan_olculer(k, taban_id):
    """Parçanın YAYIMLANAN ölçüleri, çizim durumundan bağımsız (Ş4).

    Önce çizilen parça (segmentlerde ilk çizilen), yoksa ``not_modelled``
    kaydının ``dims``'i (girişimle düşen ya da boyutça reddedilen parça).
    Döner ``(dims | None, çizilmeyen kayıtlar)``; ölçü hiç yayımlanmadıysa
    ``dims`` None'dır.
    """
    cizilen = _cizilen_parcalar(k, taban_id)
    dusen = [n for n in k.not_modelled if n['id'].split('-')[0] == taban_id]
    if cizilen:
        return cizilen[0]['dims'], dusen
    for n in dusen:
        if isinstance(n.get('dims'), dict) and n['dims']:
            return n['dims'], dusen
    return None, dusen


def _cizilen_parcalar(k, taban_id):
    """``taban_id`` kimlikli (segmentlerde ``taban_id-i``) ÇİZİLEN parçalar."""
    return [p for p in k.parts if p['id'].split('-')[0] == taban_id]


def _dusme_nedeni(ad, dusen, cizilen=()):
    """Bütçe terimi çizilmediyse kısa neden.

    Terimin tamamı düştüyse ``grain not drawn (...)``. Segmentlerin YALNIZ
    bir kısmı düştüyse (denetçi-2 notu, 3. tur) düşen ve çizilen kimlikler
    adıyla yazılır: ``grain partly not drawn: S05-2 (interference); drawn:
    S05-1, S05-3`` — "tane çizilmedi" denip çizili segmentler gizlenmez.
    Kimlik sırası parça sırasıdır (segment sırası).
    """
    if not dusen:
        return None
    siniflar = sorted({('interference'
                        if n.get('reason_code') == 'interference'
                        else 'rejected: ' + n['id']) for n in dusen})
    if cizilen:
        return (f'{ad} partly not drawn: '
                + ', '.join(n['id'] for n in dusen)
                + f' ({", ".join(siniflar)}); drawn: '
                + ', '.join(p['id'] for p in cizilen))
    return f'{ad} not drawn ({", ".join(siniflar)})'


def _eksenel_butce(k, tol):
    """Hibrit: pre + tane + post == L; katı: yığın ≤ L. Döner sözlük.

    Denetçi Ş4: terimler çizim durumundan BAĞIMSIZ, yayımlanan ölçülerden
    kurulur. Tane girişimle düştüyse bile artık hesaplanır ve ``reason``
    ``grain not drawn (interference); residual = … mm`` der; artık ≠ 0 ise
    ``ok`` False'tur (tutarsızlık "terim yayımlanmadı" diye gizlenmez).
    """
    kasa_id = {'solid': 'S01', 'hybrid': 'H01', 'liquid': 'L05'}[k.motor_type]
    kasa, _d = _yayimlanan_olculer(k, kasa_id)
    if kasa is None or 'chamber_length_mm' not in kasa:
        return None
    L = kasa['chamber_length_mm']['value']
    if k.motor_type == 'hybrid':
        kural = 'pre + grain + post == chamber length'
        pre = next((r for r in k.regions if r['id'] == 'H06'), None)
        post = next((r for r in k.regions if r['id'] == 'H08'), None)
        tane, dusen = _yayimlanan_olculer(k, 'H07')
        eksik = [ad for ad, v in (('pre_chamber_length', pre),
                                  ('grain_design.grain_length_mm', tane),
                                  ('post_chamber_length', post)) if v is None]
        if eksik:
            return {'rule': kural, 'ok': None,
                    'reason': 'a term is not published: ' + ', '.join(eksik)}
        g = tane['grain_length_mm']['value']
        toplam = (pre['dims']['length_mm']['value'] + g
                  + post['dims']['length_mm']['value'])
        sonuc = {'rule': kural,
                 'sum_mm': toplam, 'chamber_length_mm': L,
                 'residual_mm': toplam - L, 'ok': abs(toplam - L) <= tol}
        neden = _dusme_nedeni('grain', dusen, _cizilen_parcalar(k, 'H07'))
        if neden is not None:
            sonuc['reason'] = f'{neden}; residual = {toplam - L:+.4f} mm'
        return sonuc
    if k.motor_type == 'solid':
        kural = 'grain stack <= chamber length'
        tane, dusen = _yayimlanan_olculer(k, 'S05')
        if tane is None:
            return {'rule': kural, 'ok': None,
                    'reason': 'grain not published'}
        if 'segment_length_mm' in tane and 'number_of_segments' in tane:
            # _grain_segment_plan ile AYNI ifade (stack_mm).
            n = tane['number_of_segments']['value']
            yigin = (n * tane['segment_length_mm']['value']
                     + (n - 1) * tane['segment_gap_mm']['value'])
        else:
            kayit = next((d for d in dusen if 'grain_stack_mm' in d), None)
            yigin = (float(kayit['grain_stack_mm']) if kayit is not None
                     else tane['grain_length_mm']['value'])
        sonuc = {'rule': kural,
                 'stack_mm': yigin, 'chamber_length_mm': L,
                 'free_mm': L - yigin, 'ok': yigin <= L + tol}
        neden = _dusme_nedeni('grain', dusen, _cizilen_parcalar(k, 'S05'))
        if neden is not None:
            sonuc['reason'] = f'{neden}; free = {L - yigin:+.4f} mm'
        return sonuc
    return {'rule': 'no propellant grain in a liquid engine', 'ok': None}


def _delik_denetimi(k):
    sonuc = []
    for p in k.parts:
        kutu = p['bbox_mm']
        kalinlik = kutu['x_mm'][1] - kutu['x_mm'][0]
        for h in (p['geometry'].get('holes') or ()):
            r_dis = kutu['r_mm'][1]
            aralik = (2.0 * math.pi * h['ring_r_mm'] / h['n']
                      if h['n'] > 0 else None)
            # Eğik delik: iki yüzdeki ağız elipsi de plakanın içinde olmalı.
            egim = math.radians(float(h.get('incline_deg') or 0.0))
            arka = h['ring_r_mm'] + kalinlik * math.tan(egim)
            yari = h['d_mm'] / 2.0 / math.cos(egim)
            sonuc.append({
                'part': p['id'], 'circuit': h['circuit'],
                'inside_plate': max(h['ring_r_mm'], arka) + yari <= r_dis,
                'pitch_mm': aralik,
                'holes_do_not_overlap': (aralik is not None
                                         and aralik > h['d_mm'])})
    return sonuc


# ---------------------------------------------------------------------------
# v2: yüz etiketleri (B1 §2.3 ``face_tags``)
# ---------------------------------------------------------------------------
def _icinde(poly, x, r):
    """Nokta çokgenin İÇİNDE mi (ışın atma; sınır belirsiz, çağıran noktayı
    sınırdan ``tol`` kadar uzaklaştırır)."""
    ic = False
    n = len(poly)
    for i in range(n):
        x1, r1 = poly[i]
        x2, r2 = poly[(i + 1) % n]
        if (r1 > r) != (r2 > r):
            xk = x1 + (r - r1) * (x2 - x1) / (r2 - r1)
            if x < xk:
                ic = not ic
    return ic


def _kenar_ortusur(a1, a2, b1, b2, tol):
    """``b1-b2`` kenarı ``a1-a2`` kenarıyla aynı doğru üzerinde (``tol``
    içinde) ve ``tol``dan uzun bir parçada örtüşüyor mu?"""
    dx, dr = a2[0] - a1[0], a2[1] - a1[1]
    boy = math.hypot(dx, dr)
    if boy == 0.0:
        return False
    ux, ur = dx / boy, dr / boy

    def uzak(p):
        return abs((p[0] - a1[0]) * ur - (p[1] - a1[1]) * ux)
    if uzak(b1) > tol or uzak(b2) > tol:
        return False
    t1 = (b1[0] - a1[0]) * ux + (b1[1] - a1[1]) * ur
    t2 = (b2[0] - a1[0]) * ux + (b2[1] - a1[1]) * ur
    return min(boy, max(t1, t2)) - max(0.0, min(t1, t2)) > tol


def _gaz_bolgesi(k):
    """Çizilen planın iç gaz hacmi: kamara silindiri ``[0, L] x [0, rc)`` ∪
    lüle geçidi (``r < r_iç(x)``). Kasa çizilmediyse ``None``. ÇİZİLMEYEN
    katmanlar (not_modelled) çıkarılmaz: etiket çizilen geometrinin
    etiketidir."""
    kasa = next((p for p in k.parts if p['id'] in ('S01', 'H01', 'L05')),
                None)
    olcu = (kasa or {}).get('dims') or {}
    if 'chamber_length_mm' not in olcu or 'bore_diameter_mm' not in olcu:
        return None
    L = olcu['chamber_length_mm']['value']
    rc = olcu['bore_diameter_mm']['value'] / 2.0
    ic = sorted(k.lule_ic) if k.lule_ic else []

    def r_ic(x):
        for (xa, ra), (xb, rb) in zip(ic, ic[1:]):
            if xa <= x <= xb:
                return ra if xb == xa else ra + (rb - ra) * (x - xa) / (xb - xa)
        return None

    def icinde(x, r):
        if r < 0.0:
            return False
        if 0.0 <= x <= L and r < rc:
            return True
        sinir = r_ic(x) if ic else None
        return sinir is not None and r < sinir
    return icinde


def _yuz_etiketleri(k, tol):
    """Her çizilen parçanın profil kenarlarını etiketler (``edge_tags``) ve
    yüz kümelerini (``face_tags``) kurar. Kural (veriden, OCC'siz):

    * kenar başka bir çizilen parçanın bir kenarıyla aynı doğru üzerinde
      ``tol``dan uzun örtüşüyorsa -> ``MATING_<o parça>`` (tam, örneklemesiz);
    * nokta iç gaz hacmindeyse ve hiçbir parça örtmüyorsa -> ``HOT_GAS``
      (+ parça ``pressure_boundary`` ise ``INNER_PRESSURE``);
    * nokta gaz hacminde ama yalnız tane / ısıl katman örtüyorsa basınç o
      katmandan iletilir -> basınç sınırında ``INNER_PRESSURE``.

    Kenar kısmen örtülüyse birden çok etiket taşır (bölme F1c'nin işidir).
    ``COOLANT``, ``GASKET_SEAT``, ``BOLT_BEARING``, ``SYM_A/B`` bu kartta
    çizilen parça olmadığı için ÜRETİLMEZ (kanal, conta, cıvata çizilmiyor;
    tam dönel katıda simetri düzlemi yok).
    """
    gaz = _gaz_bolgesi(k)
    for p in k.parts:
        geo = p['geometry']
        prof = [(float(x), float(r)) for x, r in geo['profile_rz_mm']]
        yon = 1.0 if _alan(prof) >= 0.0 else -1.0
        digerleri = [q for q in k.parts if q is not p]
        komsu = []
        for q in digerleri:
            ka, kb = p['bbox_mm'], q['bbox_mm']
            if (ka['x_mm'][1] + tol < kb['x_mm'][0]
                    or kb['x_mm'][1] + tol < ka['x_mm'][0]
                    or ka['r_mm'][1] + tol < kb['r_mm'][0]
                    or kb['r_mm'][1] + tol < ka['r_mm'][0]):
                continue
            qp = [(float(x), float(r)) for x, r in
                  q['geometry']['profile_rz_mm']]
            komsu.append((q['id'], [(qp[j], qp[(j + 1) % len(qp)])
                                    for j in range(len(qp))]))
        etiketler = []
        n = len(prof)
        for i in range(n):
            (xa, ra), (xb, rb) = prof[i], prof[(i + 1) % n]
            dx, dr = xb - xa, rb - ra
            boy = math.hypot(dx, dr)
            kume = set()
            for qid, kenarlar in komsu:
                if any(_kenar_ortusur(prof[i], prof[(i + 1) % n], b1, b2, tol)
                       for b1, b2 in kenarlar):
                    kume.add(MATING_TAG_PREFIX + qid)
            if boy > 0.0:
                nx, nr = yon * dr / boy, -yon * dx / boy
                for t in EDGE_SAMPLE_FRACTIONS:
                    x = xa + t * dx + tol * nx
                    r = ra + t * dr + tol * nr
                    ortu = [q for q in digerleri
                            if q['bbox_mm']['x_mm'][0] <= x
                            <= q['bbox_mm']['x_mm'][1]
                            and q['bbox_mm']['r_mm'][0] <= r
                            <= q['bbox_mm']['r_mm'][1]
                            and _icinde(q['geometry']['profile_rz_mm'], x, r)]
                    if gaz is None or not gaz(x, r):
                        continue
                    if not ortu:
                        kume.add('HOT_GAS')
                    if p.get('class') == 'pressure_boundary' and all(
                            q.get('class') in PRESSURE_TRANSMITTING_CLASSES
                            for q in ortu):
                        kume.add('INNER_PRESSURE')
            etiketler.append(sorted(kume))
        if geo.get('kind') in SEGMENT_KINDS:
            # Etiket kenar parçası başınadır: çokgen kenarlarının birleşimi.
            _nok, parcasi = section_polygon(geo['segments'])
            birlesik = [set() for _ in geo['segments']]
            for i, e in zip(parcasi, etiketler):
                birlesik[i].update(e)
            if geo['kind'] == 'channel_array':
                for i in geo['channels']['outer_segments']:
                    birlesik[i].update(geo['channels']['face_tags'])
            elif p['role'] == 'jacket':
                # Ceketin kaburga aralarındaki iç yüzü soğutucuyla ıslanır.
                kanalli = {MATING_TAG_PREFIX + q['id'] for q in digerleri
                           if q['geometry'].get('kind') == 'channel_array'}
                for e in birlesik:
                    if e & kanalli:
                        e.add('COOLANT')
            etiketler = [sorted(e) for e in birlesik]
        geo['edge_tags'] = etiketler
        yuz = {}
        for i, liste in enumerate(etiketler):
            for e in liste:
                yuz.setdefault(e, []).append(i)
        p['face_tags'] = {e: yuz[e] for e in sorted(yuz)}


# ---------------------------------------------------------------------------
# v2: künye sözlüğü (``sources{}``, D4)
# ---------------------------------------------------------------------------
def _kaynaklari_gez(o, fn):
    """Plan ağacındaki her kaynak sözlüğüne (``source`` / ``ring_source``
    altında, ``kind`` ∈ SOURCE_KINDS) ``fn`` uygular."""
    if isinstance(o, dict):
        for anahtar, v in o.items():
            if anahtar in ('source', 'ring_source') and isinstance(v, dict) \
                    and v.get('kind') in SOURCE_KINDS:
                fn(v)
            else:
                _kaynaklari_gez(v, fn)
    elif isinstance(o, list):
        for v in o:
            _kaynaklari_gez(v, fn)


def _kunye(src):
    """Kaynak sözlüğünden ``(kunye_id, künye kaydı)``. Kimlik içerikten
    türer (aynı künye iki kez yazılmaz; ``PYTHONHASHSEED``den bağımsız)."""
    tur = src['kind']
    if tur == 'assumed' and isinstance(src.get('rule'), str):
        satir = ASSUMED_RULES.get(src['rule'])
        return f"rule:{src['rule']}", {
            'kind': 'assumed', 'text': satir['text'] if satir else None,
            'citation': ((satir.get('constant') or satir.get('defined_at'))
                         if satir else None),
            'page': None,
            'confidence': 'declared_rule' if satir else 'rule_not_in_table'}
    if tur in ('typical', 'standard'):
        anahtar = src['typical'] if tur == 'typical' else src['table']
        satir = (TYPICAL_VALUES if tur == 'typical'
                 else STANDARD_TABLES)[anahtar]
        return f'{tur}:{anahtar}', {
            'kind': tur, 'text': satir.get('text'),
            'citation': satir.get('citation'), 'page': satir.get('page'),
            'confidence': satir.get('confidence')}
    alan = src.get('field')
    if isinstance(alan, str):
        metin = {'solver': f'solver response field {alan}',
                 'user': f'user input field {alan} (as echoed in the '
                         'response)'}.get(tur, f'response field {alan} is '
                                              'not published')
        return f'{tur}:{alan}', {'kind': tur, 'text': metin,
                                 'citation': alan, 'page': None,
                                 'confidence': 'published_field'}
    temel = src.get('basis')
    if isinstance(temel, str):
        oz = hashlib.sha256(temel.encode('utf-8')).hexdigest()[:12]
        return f'{tur}:basis:{oz}', {'kind': tur, 'text': temel,
                                     'citation': None, 'page': None,
                                     'confidence': 'solver_basis'}
    return f'{tur}:unattributed', {'kind': tur, 'text': None,
                                   'citation': None, 'page': None,
                                   'confidence': 'unattributed'}


def _kunyeleri_bagla(*agaclar):
    """Her kaynağa ``kunye_id`` yazar; künye sözlüğünü döndürür (D4)."""
    sozluk = {}

    def bagla(src):
        kid, kayit = _kunye(src)
        src['kunye_id'] = kid
        sozluk.setdefault(kid, kayit)
    for a in agaclar:
        _kaynaklari_gez(a, bagla)
    return {k_: sozluk[k_] for k_ in sorted(sozluk)}


# ---------------------------------------------------------------------------
# v2: şema ve değişmez denetimi (B1 §2.4, §2.5 D1-D6)
# ---------------------------------------------------------------------------
def _sonlu_nokta(nokta):
    return (isinstance(nokta, (list, tuple)) and len(nokta) == 2
            and all(_sonlu(v) is not None for v in nokta)
            and float(nokta[1]) >= 0.0)


def _etiket_gecerli(e):
    return isinstance(e, str) and (e in FACE_TAGS or (
        e.startswith(MATING_TAG_PREFIX) and len(e) > len(MATING_TAG_PREFIX)))


def _teget_gecerli(v):
    return (isinstance(v, (list, tuple)) and len(v) == 2
            and all(_sonlu(c) is not None for c in v)
            and (float(v[0]) != 0.0 or float(v[1]) != 0.0))


def _zincir_sorunlari(parcalar, kapali):
    """Kenar zinciri (``segments`` ya da kanal tabanı) denetimi."""
    if not isinstance(parcalar, list) or not parcalar:
        return ['segments must be a non-empty list']
    sorun = []
    for i, s in enumerate(parcalar):
        if not isinstance(s, dict) or s.get('type') not in \
                CURVE_SEGMENT_TYPES:
            sorun.append(f'segment {i}: type must be one of '
                         f'{list(CURVE_SEGMENT_TYPES)}')
            continue
        nok = s.get('points')
        en_az = {'line': 2, 'arc': 3, 'bspline_interp': 2}[s['type']]
        if not isinstance(nok, list) or len(nok) < en_az or not all(
                _sonlu_nokta(n) for n in nok) or (
                s['type'] == 'arc' and len(nok) != 3):
            sorun.append(f'segment {i}: {s["type"]} needs '
                         f'{"exactly 3" if s["type"] == "arc" else en_az}'
                         ' finite [x, r >= 0] points')
        for uc in ('start_tangent', 'end_tangent'):
            if uc in s and not (s['type'] == 'bspline_interp'
                                and _teget_gecerli(s[uc])):
                sorun.append(f'segment {i}: {uc} must be a finite non-zero '
                             '[dx, dr] on a bspline_interp segment')
    if sorun:
        return sorun
    for i, s in enumerate(parcalar):
        if i + 1 == len(parcalar) and not kapali:
            break
        sonraki = parcalar[(i + 1) % len(parcalar)]
        if [float(v) for v in s['points'][-1]] != \
                [float(v) for v in sonraki['points'][0]]:
            sorun.append(f'segment {i} does not end where segment '
                         f'{(i + 1) % len(parcalar)} starts (open profile)')
    return sorun


def _kesit_sorunlari(geo):
    """``extrude_section`` alanları (CV-11)."""
    sorun = []
    if list(geo['section_axes']) != list(SECTION_AXES):
        sorun.append(f'section_axes must be {list(SECTION_AXES)}')
    x0, x1 = _sonlu(geo['x0_mm']), _sonlu(geo['x1_mm'])
    R = _pozitif(geo['outer_radius_mm'])
    if x0 is None or x1 is None or x1 <= x0 or R is None:
        return sorun + ['extrude_section needs x0_mm < x1_mm and '
                        'outer_radius_mm > 0']
    if not isinstance(geo['ports'], list) or not geo['ports']:
        return sorun + ['extrude_section needs at least one port']
    for i, p in enumerate(geo['ports']):
        a, b = (_sonlu(p.get('x0_mm')), _sonlu(p.get('x1_mm'))) \
            if isinstance(p, dict) else (None, None)
        if a is None or b is None or not x0 <= a < b <= x1:
            sorun.append(f'port {i}: needs x0 <= x0_mm < x1_mm <= x1')
            continue
        ilkeller = p.get('primitives')
        if not isinstance(ilkeller, list) or not ilkeller:
            sorun.append(f'port {i}: needs primitives')
            continue
        for q in ilkeller:
            tur = q.get('type') if isinstance(q, dict) else None
            if tur == 'circle':
                c, r = q.get('center_mm'), _pozitif(q.get('r_mm'))
                tamam = (r is not None and isinstance(c, list)
                         and len(c) == 2
                         and all(_sonlu(v) is not None for v in c)
                         and math.hypot(*c) + r < R)
            elif tur == 'polygon':
                nok = q.get('points_mm')
                tamam = (isinstance(nok, list) and len(nok) >= 3 and all(
                    isinstance(n, list) and len(n) == 2
                    and all(_sonlu(v) is not None for v in n)
                    and math.hypot(*n) < R for n in nok))
            elif tur in ('path', 'helix_tube'):
                from hrma.export.cad_hybrid_ports import primitive_problem
                tamam = primitive_problem(q, R) is None
            else:
                tamam = False
            if not tamam:
                sorun.append(f'port {i}: a primitive must be one of '
                             f'{list(PORT_PRIMITIVES)} inside the grain')
                break
    return sorun


def _kanal_sorunlari(geo):
    """``channel_array.channels`` alanları (CV-5)."""
    c = geo['channels']
    if not isinstance(c, dict):
        return ['channels must be an object']
    n = c.get('count')
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        return ['channels.count must be a whole number >= 1']
    if any(_pozitif(c.get(a)) is None for a in ('width_mm', 'depth_mm',
                                                'hot_wall_mm')):
        return ['channels need width_mm, depth_mm and hot_wall_mm > 0']
    x0, x1 = _sonlu(c.get('x_start_mm')), _sonlu(c.get('x_end_mm'))
    if x0 is None or x1 is None or x1 <= x0 or \
            _sonlu(c.get('phase_deg')) is None:
        return ['channels need x_start_mm < x_end_mm and phase_deg']
    dis = c.get('outer_segments')
    if not isinstance(dis, list) or not dis or not all(
            isinstance(i, int) and 0 <= i < len(geo['segments'])
            for i in dis):
        return ['channels.outer_segments must index the liner segments']
    return ['channel floor ' + e for e in _zincir_sorunlari(
        c.get('floor_segments'), kapali=False)]


def validate_geometry(geo):
    """``geometry`` kaydını tür şemasına göre denetler (OCC'siz saf veri).
    Döner sorun listesi (boş = geçerli). Türler ``GEOMETRY_KINDS``ta; öteki
    B1 türleri kendi kartlarında eklenir."""
    if not isinstance(geo, dict):
        return ['geometry is not an object']
    tur = geo.get('kind')
    if tur not in GEOMETRY_KINDS:
        return [f'unknown geometry kind {tur!r}']
    sorun = [f'{tur}: missing {a}' for a in GEOMETRY_KINDS[tur]['required']
             if a not in geo]
    if sorun:
        return sorun
    if list(geo['profile_axes']) != list(PROFILE_AXES):
        sorun.append(f'profile_axes must be {list(PROFILE_AXES)}')
    if tur not in SEGMENT_KINDS:
        prof = geo['profile_rz_mm']
        if not isinstance(prof, list) or len(prof) < 3 or not all(
                _sonlu_nokta(n) for n in prof):
            sorun.append('profile_rz_mm must be >= 3 finite [x, r >= 0] '
                         'points')
            return sorun
        kenar = len(prof)
        if tur == 'extrude_section':
            sorun.extend(_kesit_sorunlari(geo))
    else:
        sorun.extend(_zincir_sorunlari(geo['segments'], kapali=True))
        if sorun:
            return sorun
        kenar = len(geo['segments'])
        if 'profile_rz_mm' in geo and geo['profile_rz_mm'] != \
                section_polygon(geo['segments'])[0]:
            sorun.append('profile_rz_mm is not the section polygon of the '
                         'segments')
        if tur == 'channel_array':
            sorun.extend(_kanal_sorunlari(geo))
    et = geo['edge_tags']
    if not isinstance(et, list) or len(et) != kenar:
        sorun.append(f'edge_tags must list one tag set per edge ({kenar})')
    elif not all(isinstance(t, list) and all(_etiket_gecerli(e) for e in t)
                 for t in et):
        sorun.append('edge_tags hold an unknown face tag')
    return sorun


def _olcu_kayitlari(o, yol=''):
    """Plan ağacındaki her ölçü kaydı ``{value, source}``: ``(yol, kayıt)``."""
    if isinstance(o, dict):
        if 'value' in o and isinstance(o.get('source'), dict):
            yield yol, o
        for k_, v in o.items():
            yield from _olcu_kayitlari(v, f'{yol}.{k_}' if yol else k_)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _olcu_kayitlari(v, f'{yol}[{i}]')


def check_invariants(plan, motor_data=None):
    """Planın D1-D6 değişmezleri ve şema denetimi (B1 §2.5).

    Döner ``{'schema': [...], 'D1': [...], 'D2': [...], 'D3': [...],
    'D4': [...], 'D6': [...]}``; her liste ihlal metinleridir (boş = geçer).
    D5 (belirlenimcilik) tek planda sınanamaz: bekçisi ayrı süreçlerde
    ``PYTHONHASHSEED`` 0 / 1 / rastgele ile aynı imzayı ister
    (``tests/test_cad_plan_v2.py``). ``motor_data`` verilirse D3
    ``field_missing`` kayıtlarının alanlarının gövdede GERÇEKTEN olmadığı da
    sınanır.
    """
    out = {'schema': [], 'D1': [], 'D2': [], 'D3': [], 'D4': [], 'D6': []}
    parts = plan.get('parts') or []
    for p in parts:
        pid = p.get('id')
        sinif = p.get('class')
        if sinif is not None and sinif not in PART_CLASSES:
            out['schema'].append(f'{pid}: class {sinif!r} not in '
                                 'PART_CLASSES')
        if p.get('load_bearing') is not (sinif not in
                                         NON_LOAD_BEARING_CLASSES):
            out['schema'].append(f'{pid}: load_bearing does not follow '
                                 f'class {sinif!r}')
        out['schema'].extend(f'{pid}: {e}'
                             for e in validate_geometry(p.get('geometry')))
        dims = p.get('dims') or {}
        # D1: yük taşıyan parçanın kalınlığı solver / user / standard.
        if p.get('load_bearing'):
            for ad in THICKNESS_DIM_NAMES:
                d = dims.get(ad)
                if not isinstance(d, dict):
                    continue
                src = d.get('source') or {}
                if src.get('kind') in LOAD_BEARING_SOURCE_KINDS:
                    continue
                kural = ASSUMED_RULES.get(D1_NAMED_EXCEPTION_RULE, {})
                if src.get('kind') == 'assumed' and \
                        src.get('rule') == D1_NAMED_EXCEPTION_RULE and \
                        str(pid).split('-')[0] in kural.get('parts', ()):
                    continue
                out['D1'].append(f'{pid}.{ad}: load-bearing thickness from '
                                 f'{src.get("kind")!r}')
        # D2: typical yalnız yük taşımayan parçada ya da görünüş işleminde.
        for ad, d in dims.items():
            src = (d or {}).get('source') or {}
            if src.get('kind') == 'typical' and p.get('load_bearing'):
                out['D2'].append(f'{pid}.{ad}: typical value on a '
                                 'load-bearing part')
        for i, f in enumerate((p.get('geometry') or {}).get('features')
                              or ()):
            if not isinstance(f, dict):
                continue
            tipik = []
            _kaynaklari_gez(f, lambda s: tipik.append(s)
                            if s.get('kind') == 'typical' else None)
            if tipik and f.get('appearance') is not True:
                out['D2'].append(f'{pid}.features[{i}]: typical value on a '
                                 'feature that is not appearance-only')
    # D3: gerekçe kodu sözlükten; kod ⟷ veri tutarlı; "kodda yok" yasak.
    for n in plan.get('not_modelled') or []:
        nid = n.get('id')
        kod = n.get('reason_code')
        if kod not in REASON_CODES:
            out['D3'].append(f'{nid}: reason_code {kod!r} not in '
                             'REASON_CODES')
            continue
        if kod == 'calc_not_available' and not (
                isinstance(n.get('replaced_by'), str)
                and REPLACED_BY_PATTERN.match(n['replaced_by'])):
            out['D3'].append(f'{nid}: calc_not_available without a '
                             'replaced_by work item')
        if kod == 'field_missing':
            alanlar = n.get('fields_looked_for') or []
            if not alanlar:
                out['D3'].append(f'{nid}: field_missing without '
                                 'fields_looked_for')
            elif motor_data is not None:
                var = [a for a in alanlar if _alan_mevcut(motor_data, a)]
                if var:
                    out['D3'].append(f'{nid}: field_missing but the body '
                                     f'carries {var}')
        metin = str(n.get('reason') or '').lower()
        for ifade in FORBIDDEN_REASON_PHRASES:
            if ifade in metin:
                out['D3'].append(f'{nid}: reason says {ifade!r} (stale '
                                 'code claim; read the response instead)')
    # D4: her kaynağın künyesi sözlükte; sözlükte kullanılmayan künye yok.
    sozluk = plan.get('sources')
    if not isinstance(sozluk, dict):
        out['D4'].append('sources{} is missing')
        sozluk = {}
    kullanilan = set()

    def _d4(src):
        kid = src.get('kunye_id')
        if kid not in sozluk:
            out['D4'].append(f'source {src.get("kind")!r} has kunye_id '
                             f'{kid!r} that is not in sources{{}}')
        kullanilan.add(kid)
    for a in ('parts', 'not_modelled', 'regions'):
        _kaynaklari_gez(plan.get(a), _d4)
    for kid in sorted(set(sozluk) - kullanilan):
        out['D4'].append(f'sources{{}} entry {kid!r} is not used')
    # D6: birimler ve METRE kaynaklı alanda value == raw x 1000 TAM eşitlik
    # (B1 §2.5 D6; çevrimi planın kendisi yapar: ``_uzunluk_mm``). mm
    # kaynaklı ölçülerde değer başka bir tek kaynaktan gelebilir (lüle eti
    # ``nozzle_wall_profile``); yayımlanan alanla bit eşitliği v1 B2
    # bekçisinin örnek gövde denetimidir (test_cad_montaj_a1).
    if plan.get('units') != PLAN_UNITS:
        out['D6'].append(f'units {plan.get("units")!r} != {PLAN_UNITS!r}')
    for a in ('parts', 'not_modelled', 'regions'):
        for yol, d in _olcu_kayitlari(plan.get(a), a):
            src = d['source']
            if 'raw' not in src or src.get('raw') is None or \
                    d.get('value') is None:
                continue
            birim = src.get('raw_unit')
            if birim not in ('m', 'mm'):
                out['D6'].append(f'{yol}: raw_unit {birim!r} is not m or mm')
                continue
            if birim == 'm' and d['value'] != src['raw'] * M_TO_MM:
                out['D6'].append(f'{yol}: value {d["value"]!r} != raw '
                                 f'{src["raw"]!r} [{birim}] in mm')
    return out


#: H1-d (sonuç kimliği) gelene kadar ``source_result_id`` null'dır.
SOURCE_RESULT_ID_REASON = (
    'H1-d result identity (model version + configuration digest) is not '
    'implemented yet, so the plan cannot name the analysis run it was built '
    'from')

#: Sonraki kartların dolduracağı denetimler (B1 §2.6): bugün DEĞERLENDİRİLMEZ
#: (ilgili parça çizilmiyor); sahte "ok" yazılmaz.
CHECK_SKELETON = {
    'bolt_pitch': 'no bolts are drawn (F-CAD-2 / F-CAD-3; cards CV-3, CV-4)',
    'ligament': 'the drawn orifice pattern is not compared with the plate '
                'calculation ligament yet (H-9; card CV-4)',
    'seal_squeeze': 'no seals are drawn (F-CAD-6; card CV-6)',
    'edge_distance': 'no bolt holes in a flange are drawn (F-CAD-2; card '
                     'CV-3)',
    'weld_throat': 'no welds are drawn (F-CAD-7 / F-CAD-8; cards CV-F78, '
                   'CV-5)',
}


def _kanal_denetimi(md, motor_type, k):
    """``checks.channel_fit`` (B1 §2.6): çözücünün yayımladığı sığma OKUNUR,
    yeniden hesaplanmaz. Kanal çizildiyse çizilen n, w, h ve boğazdaki
    kaburga yayımlananla karşılaştırılır; çizilmediyse ``ok`` None."""
    if motor_type != 'liquid':
        return {'source_field': None, 'published': None,
                'channels_drawn': False, 'ok': None,
                'reason_code': 'not_applicable',
                'reason': f'no regenerative channels in a {motor_type} '
                          'motor'}
    kanal = _kanal_sigmasi(md)
    if kanal['published'] is not None and \
            kanal['channel_count_field'] is not None:
        _sayac_siniri(md, 'channel_count', kanal['channel_count_field'],
                      kanal['channel_count'],
                      ust=_sonlu(kanal['published'].get('n_max')))
    bolge = next((b for b in k.regions if b['id'] == 'L06'), None)
    astar = next((p for p in k.parts if p['id'] == 'L05'
                  and p['geometry'].get('kind') == 'channel_array'), None)
    if bolge is not None and astar is not None:
        cizilen = astar['geometry']['channels']
        y = kanal['published']
        kaburga = bolge['dims']['land_width_at_throat_mm']['value']
        return {'source_field': kanal['source_field'], 'published': y,
                'channels_drawn': True,
                'drawn': {'n_used': cizilen['count'],
                          'channel_width_mm': cizilen['width_mm'],
                          'hot_wall_thickness_mm': cizilen['hot_wall_mm'],
                          'land_width_at_throat_mm': kaburga},
                'ok': (cizilen['count'] == y['n_used']
                       and cizilen['width_mm'] == y['channel_width_mm']
                       and cizilen['hot_wall_mm'] ==
                       y['hot_wall_thickness_mm']
                       and kaburga >= y['land_width_mm']),
                'reason': 'drawn channels compared with the published fit'}
    return {'source_field': kanal['source_field'],
            'published': kanal['published'], 'channels_drawn': False,
            'ok': None, 'reason_code': kanal['reason_code'],
            'reason': ('channels are not drawn (' + CHANNEL_SOLID_WORK_ITEM
                       + '), so there is no drawn count / width / land to '
                       'compare with the published fit'
                       + ('' if kanal['published'] is not None else
                          '; ' + CHANNEL_FIT_FIELD + ' is not in this '
                          'body'))}


def _bitir(k, md, motor_type, injector_supplied, extra_groups, status):
    from hrma import __version__ as hrma_surumu
    from hrma.export.cad_visualization import _MONTAJ_GIRISIM_TOLERANS_MM
    from hrma.export.motor_geometry import EXPORT_AXIS, EXPORT_AXIS_NOTE
    tol = float(_MONTAJ_GIRISIM_TOLERANS_MM)
    ek = _ek_gruplar(k, extra_groups)
    if status != 'ok':
        # Denetçi Ş3: çapasız planda ek parça da ÇİZİLMEZ (şema yine
        # doğrulandı; biçim hatası yine AssemblyPlanError).
        _capasiz_ek_parcalar(k, ek)
    ciftler = _girisim(k, tol) if status == 'ok' else []
    temaslar = _temas_denetimi(k, tol)
    butce = _eksenel_butce(k, tol) if status == 'ok' else None
    # Lüle girişinde kasa dış yarıçapını aşma (K-3; girişim değil, bildirim).
    kasa = next((p for p in k.parts if p['id'] in ('S01', 'H01', 'L05')),
                None)
    lule = next((p for p in k.parts if p['id'] in ('S09', 'H10', 'L10')),
                None)
    tasma = None
    if kasa and lule:
        L = kasa['dims']['chamber_length_mm']['value']
        r_kasa = kasa['bbox_mm']['r_mm'][1]
        giris = [r for x, r in lule['geometry']['profile_rz_mm'] if x == L]
        if giris:
            tasma = max(giris) - r_kasa
    # v2: yüz etiketleri ve hacim SON parça kümesinden (girişim sonrası).
    _yuz_etiketleri(k, tol)
    for p in k.parts:
        p['volume_mm3'] = part_volume_mm3(p)
        p['volume_basis'] = volume_basis(p['geometry'])
    kontroller = {
        'tolerance_mm': tol,
        'interference_pairs': ciftler,
        'contacts_ok': (all(c['ok'] for c in temaslar if c['ok'] is not None)
                        if temaslar else None),
        'axial_budget': butce,
        'axial_budget_ok': (butce or {}).get('ok'),
        'channel_fit': _kanal_denetimi(md, motor_type, k),
        'holes': _delik_denetimi(k),
        'nozzle_entry_overhang_mm': tasma,
    }
    for ad, neden in CHECK_SKELETON.items():
        kontroller[ad] = {'ok': None, 'evaluated': False, 'reason': neden}
    if k.bag is not None:
        kontroller['ligament'] = k.bag
    parts = sorted(k.parts, key=lambda p: (p['group'], p['id']))
    not_modelled = sorted(k.not_modelled, key=lambda n: n['id'])
    kaynaklar = _kunyeleri_bagla(parts, not_modelled, k.regions)
    surum = rules_version()
    plan = {
        'schema': SCHEMA_ID,
        'schema_version': SCHEMA_VERSION,
        'rules_version': surum,
        'generator': GENERATOR_ID,
        'hrma_version': hrma_surumu,
        'source_result_id': None,
        'source_result_id_reason': SOURCE_RESULT_ID_REASON,
        'motor_type': motor_type,
        'detail_level': k.detail,
        'units': dict(PLAN_UNITS),
        'axis': f'+{EXPORT_AXIS}, x=0 injector face',
        'axis_note': EXPORT_AXIS_NOTE,
        'status': status,
        'parts': parts,
        'not_modelled': not_modelled,
        'regions': k.regions,
        'contacts': temaslar,
        'checks': kontroller,
        'sources': kaynaklar,
        'inputs': {'injector_supplied': bool(injector_supplied),
                   'extra_parts': ek,
                   'motor_name': md.get('motor_name')},
        'assumed_rules_used': sorted(_kullanilan_kurallar(parts)),
    }
    if k.invalid_fields:
        plan['invalid_fields'] = k.invalid_fields
    plan['plan_signature'] = plan_signature(parts, surum)
    plan['geometry_signature'] = geometry_signature(parts)
    ihlal = check_invariants(plan, md)
    if any(ihlal.values()):
        raise PlanInvariantError(ihlal)
    json.dumps(plan, allow_nan=False)  # NaN sızarsa burada patlar
    return plan


def _kullanilan_kurallar(parts):
    kural = set()

    def _gez(o):
        if isinstance(o, dict):
            if o.get('kind') == 'assumed' and isinstance(o.get('rule'), str):
                kural.add(o['rule'])
            for v in o.values():
                _gez(v)
        elif isinstance(o, list):
            for v in o:
                _gez(v)
    _gez(parts)
    return kural


def plan_table_rows(plan):
    """Sayısal yerleşim tablosu satırları (kanıt ve DXF ölçü listesi için)."""
    satirlar = []
    for p in plan['parts']:
        kaynaklar = sorted({d['source']['kind'] for d in p['dims'].values()
                            if isinstance(d, dict) and 'source' in d})
        satirlar.append({'id': p['id'], 'name': p['name'],
                         'group': p['group'],
                         'x_mm': p['bbox_mm']['x_mm'],
                         'r_mm': p['bbox_mm']['r_mm'],
                         'source_kinds': kaynaklar})
    return satirlar
