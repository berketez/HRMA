"""Kapak ve lüle girişi yalıtımı: S08a, S08b (katı), H09c (hibrit).

V308 PARÇA-ISIL (F-CAD-11). Bu dosya aynı zamanda ISIL parça ailesinin ortak
tabanıdır (boğaz eki, ablatif astar ve conta modülleri buradan ithal eder):
parça kaydı kurucusu, ısıl ortam okuyucusu, astar kalınlığı kuralı ve radyal
geçici iletim çözücüsü burada TEK kez yazılır.

SÖZLEŞME
--------
``size_parts(motor_data, motor_type, context=None) -> {'parts',
'not_modelled', 'sources', 'checks'}``. ``parts`` öğeleri CAD v2 B1 §2.3
kaydıdır (OCC'siz veri). ``context`` öteki parçaların kayıtlarını taşır;
``None`` ise bugünkü plan (``motor_assembly.build_plan``) okunur. DİKKAT:
plan kurucusu bu modülü çağıracaksa ``context`` VERMEK ZORUNDADIR (boş sözlük
de olur), yoksa plan ⟷ modül özyinelemesi doğar.

KALINLIK KURALI
---------------
Depodaki hibrit astarın kuralının AYNISI (``hybrid_rocket_engine
.hybrid_liner_sizing``; ikinci bir kural icat edilmez), kömürleşme denetimiyle:

    t = gerileme x tasarım payı + max(iletim payı, 1,25 x kömür derinliği)

* Gerileme: ``thermal_protection.ablative_thickness`` (Seviye-1 Q*). Karbon-
  fenolikte Q* modeli "net ısınma yok" der ama kimyasal aşınma sürer (modülün
  kendi notu); orada ölçüme dayalı hız da hesaplanır ve BÜYÜK olan alınır.
* Tasarım payı 1,5: SP-8115 s. 52 bandının (0,2-0,5) üst ucu.
* İletim payı: arka yüz artışı, yüzey-başlangıç farkının en çok %1'i
  (Carslaw & Jaeger §3.3 kesin levha çözümü; kasanın oda sıcaklığı
  dayanımıyla boyutlandırılmasını bu sınır doğrular).
* Kömür derinliği: SP-8115 Denk. 4-6 (s. 51-52); 1,25 katsayısı SP-8124
  §3.1.1.1.3 (s. 62). Elastomerde bağıntı yoktur; bozunma başlangıç
  sıcaklığının eş sıcaklık derinliği kullanılır.

Kaynak sayfaları görüntüden okundu (22 Ara 2026).
"""

import copy
import hashlib
import math

import numpy as np

from hrma.constants import LB_KG
from hrma.data.seal_tables import INCH_MM, SEAL_STANDARD_TABLES

# ---------------------------------------------------------------------------
# Birim çevrimleri (tanım değerleri)
# ---------------------------------------------------------------------------
FOOT_M = 0.3048
BTU_J = 1055.05585262
#: 1 Btu/(ft²·s) [W/m²]
BTU_FT2_S_W_M2 = BTU_J / FOOT_M ** 2
#: 1 Btu·ft/(h·ft²·°F) [W/(m·K)]
BTU_FT_HR_FT2_F_W_MK = BTU_J / 3600.0 / FOOT_M * 1.8
#: 1 Btu/(lbm·°F) [J/(kg·K)]
BTU_LBM_F_J_KGK = BTU_J / LB_KG * 1.8
#: 1 ft²/h [m²/s]
FT2_HR_M2_S = FOOT_M ** 2 / 3600.0

# ---------------------------------------------------------------------------
# Kaynaklı katsayılar
# ---------------------------------------------------------------------------
#: Kömür derinliği X = A·θ^m·exp(−B/Q) [inç, s, Btu/(ft²·s) soğuk cidar akısı]
#: NASA SP-8115 (1975) Denk. 4-6, s. 51-52 (katsayılar kaynağın ref. 65'i).
CHAR_CORRELATIONS = {
    'silica_phenolic': {'A': 0.031, 'm': 0.68, 'B': 90.4,
                        'equation': 'SP-8115 Eq. 6'},
    # Kaynak grafit kumaş/fenolik için verir; karbon kumaş/fenoliğe aynı
    # bağıntı uygulanır. Yön muhafazakâr: SP-8115 s. 56 karbon kumaşın ısıl
    # yayınımının daha düşük olduğunu yazar.
    'carbon_phenolic': {'A': 0.036, 'm': 0.68, 'B': 66.5,
                        'equation': 'SP-8115 Eq. 5 (graphite cloth/phenolic, '
                                    'applied to carbon cloth/phenolic)'},
}
#: Kömür derinliği emniyet katsayısı (NASA SP-8124 §3.1.1.1.3, s. 62).
CHAR_SAFETY_FACTOR = 1.25
#: Elastomerde bozunma başlangıcı [K] (~550 °C; Koo 2009, DTIC ADA564427 —
#: ``thermal_protection`` EPDM kaydının ``surface_source`` metnindeki değer).
DECOMPOSITION_ONSET_K = {'epdm': 800.0}
#: Fenolik kompozitlerin ısıl yayınımı [ft²/h], 750 °F sütunu (NASA SP-8115
#: Tablo III, s. 55). Silika-fenolik merkezî DB'den okunur (deponun tek
#: kaynağı); buradaki değer onun çapraz denetimidir.
PHENOLIC_DIFFUSIVITY_FT2_HR = {'carbon_phenolic': 0.0125,
                               'silica_phenolic': 0.0080}
#: Gerileme tasarım payı (1 + emniyet payı). SP-8115 s. 52 ve §3.2.2.2:
#: boğaz ve girişte 0,2-0,5; ``ablative_thickness`` varsayılanıyla aynı.
RECESSION_DESIGN_MARGIN = 1.5
RECESSION_MARGIN_MIN = 1.2
#: Karbon-fenolik boğaz erozyonu / C-C erozyonu oranı. SP-8115 s. 50: 1,40-
#: 1,50 g/cm³ C-C, karbon/fenoliğin üçte biri ile yarısı kadar aşınır; oran
#: 2-3, muhafazakâr uç 3.
CARBON_PHENOLIC_TO_CC_EROSION = 3.0
#: Bartz alan terimi: h ∝ (A_t/A)^0,9 (Bartz 1957; sıvı çözücünün
#: ``bartz_area_scaling_(At_over_Ac)^0.9`` alanıyla aynı üs).
BARTZ_AREA_EXPONENT = 0.9
#: Boğaz ekinin başladığı / bittiği alan oranı. SP-8115 s. 52: karbon ya da
#: grafit kumaşlı astardan yalıtkan astara geçiş genişleme oranı 2-4'te.
INSERT_AREA_RATIO = 2.0

#: Başlangıç sıcaklığı yayımlanmıyorsa [K]. Kalınlığa GİRMEZ (kural bağıl);
#: yalnız çözücünün mutlak sıcaklık çıktısını kaydırır.
INITIAL_TEMPERATURE_FALLBACK_K = 293.15

#: Bu ailenin yerleşim / şekil kuralları (kalınlık DEĞİL). Birleştirme kartı
#: ``motor_assembly.ASSUMED_RULES``e ekler; alan adları o tablonundur.
THERMAL_ASSUMED_RULES = {
    'INSERT_AREA_RATIO_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_insulation.INSERT_AREA_RATIO',
        'text': ('assumed: the throat insert spans the contour between the '
                 'stations of area ratio 2 upstream and downstream of the '
                 'throat (NASA SP-8115 p. 52 places the change to an '
                 'insulator-type liner at an expansion ratio of 2 to 4)'),
        'parts': ('S10', 'H11', 'S08b', 'H09c'), 'replaced_by': None},
    'INSERT_RAMP_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_throat_insert.INSERT_RAMP_DEG',
        'text': ('assumed: 5 deg conical back face, larger diameter forward, '
                 'so the insert cannot be ejected (NASA SP-8115 p. 43 and '
                 'SP-8124 p. 65 require the ramp; no angle is given there)'),
        'parts': ('S10', 'H11'), 'replaced_by': None},
    'SEAL_LAND_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_seals.LAND_TO_GROOVE_WIDTH',
        'text': ('assumed: a face groove keeps one groove width of metal to '
                 'the bore and to the bolt holes (CAD v2 B1 sec. 3.3)'),
        'parts': ('S13', 'H13', 'L15'), 'replaced_by': None},
    'SEAL_SPIGOT_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_seals.SPIGOT_LENGTH_FRACTION',
        'text': ('assumed: the closure rim that carries the radial O-ring '
                 'is as long as the published closure head thickness; the '
                 'nozzle rim starts where the entry liner pocket clears the '
                 'groove'),
        'parts': ('S13',), 'replaced_by': None},
}


# ---------------------------------------------------------------------------
# Küçük okuyucular
# ---------------------------------------------------------------------------
def finite(v):
    """Sonlu gerçek sayı ya da ``None`` (bool ve metin sayı değildir)."""
    if isinstance(v, bool) or not isinstance(v, (int, float, np.floating,
                                                 np.integer)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def positive(v):
    """Sonlu ve pozitif sayı ya da ``None``."""
    f = finite(v)
    return f if f is not None and f > 0.0 else None


def lookup(data, path):
    """Noktalı yol -> değer; yol kırılırsa ``None``."""
    node = data
    for key in path.split('.'):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def first_field(data, paths, reader=positive):
    """İlk okunabilen alan: ``(değer, yol)`` ya da ``(None, None)``."""
    for path in paths:
        v = reader(lookup(data, path))
        if v is not None:
            return v, path
    return None, None


def _text(v):
    return v.strip() if isinstance(v, str) and v.strip() else None


# ---------------------------------------------------------------------------
# Parça kaydı kurucusu (B1 §2.3)
# ---------------------------------------------------------------------------
#: Bu ailenin katalog satırları: kimlik -> (ad, grup, rol, sınıf). İlk beş
#: alan ``motor_assembly.PART_CATALOG`` ile aynıdır (bekçili); ``S10b`` /
#: ``H11b`` YENİ satırlardır (birleştirme kartına devir).
CATALOG = {
    'S08a': ('forward_insulation', '30_thermal', 'thermal', 'thermal'),
    'S08b': ('aft_insulation', '30_thermal', 'thermal', 'thermal'),
    'H09c': ('nozzle_entry_liner', '30_thermal', 'thermal', 'thermal'),
    'S10': ('throat_insert', '50_nozzle', 'throat_insert',
            'pressure_boundary'),
    'H11': ('throat_insert', '50_nozzle', 'throat_insert',
            'pressure_boundary'),
    'S10b': ('throat_insert_insulator', '30_thermal', 'thermal', 'thermal'),
    'H11b': ('throat_insert_insulator', '30_thermal', 'thermal', 'thermal'),
    'S10c': ('exit_cone_liner', '30_thermal', 'thermal', 'thermal'),
    'H11c': ('exit_cone_liner', '30_thermal', 'thermal', 'thermal'),
    'S09': ('nozzle_housing', '50_nozzle', 'nozzle_housing',
            'pressure_boundary'),
    'H10': ('nozzle_housing', '50_nozzle', 'nozzle_housing',
            'pressure_boundary'),
    'S13': ('oring_seals', '60_fasteners', 'seal', 'seal'),
    'H13': ('oring_seals', '60_fasteners', 'seal', 'seal'),
    'L09': ('ablative_liner', '30_thermal', 'thermal', 'thermal'),
    'L15': ('oring_seals_and_bolts', '60_fasteners', 'seal', 'seal'),
}
#: ``PART_CATALOG``da OLMAYAN, bu modüllerin eklediği kimlikler.
NEW_CATALOG_IDS = ('S10b', 'H11b', 'S10c', 'H11c')


def dim(value, kind, *, field=None, raw=None, unit=None, basis=None,
        rule=None, table=None, function=None, selected_by=None):
    """Tek ölçü kaydı ``{value, source}`` (``motor_assembly._dim`` biçimi)."""
    src = {'kind': kind}
    for name, v in (('field', field), ('rule', rule), ('table', table),
                    ('basis', basis), ('function', function),
                    ('selected_by', selected_by)):
        if v is not None:
            src[name] = v
    if raw is not None:
        src['raw'], src['raw_unit'] = raw, unit
    return {'value': None if value is None else float(value), 'source': src}


def _signed_area(poly):
    return 0.5 * sum(x1 * r2 - x2 * r1 for (x1, r1), (x2, r2)
                     in zip(poly, poly[1:] + poly[:1]))


def clean_profile(points, tol=1e-9):
    """Ardışık çakışık noktaları atar, saat yönü tersine çevirir."""
    out = []
    for x, r in points:
        p = (float(x), max(float(r), 0.0))
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > tol:
            out.append(p)
    while len(out) > 1 and math.hypot(out[0][0] - out[-1][0],
                                      out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out if _signed_area(out) >= 0.0 else out[::-1]


def revolve_volume_mm3(profile):
    """Dönel hacim (Pappus / kapalı çokgen integrali), OCC'siz."""
    v = 0.0
    n = len(profile)
    for i in range(n):
        x1, r1 = profile[i]
        x2, r2 = profile[(i + 1) % n]
        v += (x1 * r2 - x2 * r1) * (r1 + r2)
    return abs(v) * math.pi / 3.0


def make_part(pid, profile, dims, *, declared=(), material=None, tags=None,
              name=None, extra=None):
    """B1 §2.3 parça kaydı. ``tags``: ``f(orta_nokta, normal) -> [etiket]``.

    ``pid`` parçalı olabilir (``S10-2``); katalog satırı taban kimlikten.
    """
    from hrma.export.motor_assembly import (NON_LOAD_BEARING_CLASSES,
                                            PROFILE_AXES, ROLE_COLORS)
    base_name, group, role, cls = CATALOG[pid.split('-')[0]]
    poly = clean_profile(profile)
    edge_tags = []
    for i, (xa, ra) in enumerate(poly):
        xb, rb = poly[(i + 1) % len(poly)]
        length = math.hypot(xb - xa, rb - ra)
        normal = ((rb - ra) / length, -(xb - xa) / length)
        mid = ((xa + xb) / 2.0, (ra + rb) / 2.0)
        edge_tags.append(sorted(tags(mid, normal)) if tags else [])
    faces = {}
    for i, edge in enumerate(edge_tags):
        for tag in edge:
            faces.setdefault(tag, []).append(i)
    record = {
        'id': pid, 'name': name or base_name, 'group': group, 'role': role,
        'class': cls, 'load_bearing': cls not in NON_LOAD_BEARING_CLASSES,
        'material': material, 'color': ROLE_COLORS[role], 'drawn': True,
        'geometry': {'kind': 'revolve', 'profile_axes': list(PROFILE_AXES),
                     'profile_rz_mm': [[x, r] for x, r in poly],
                     'edge_tags': edge_tags},
        'dims': dims, 'declared': list(declared),
        'face_tags': {k: faces[k] for k in sorted(faces)},
        'bbox_mm': {'x_mm': [min(p[0] for p in poly),
                             max(p[0] for p in poly)],
                    'r_mm': [min(p[1] for p in poly),
                             max(p[1] for p in poly)]},
        'volume_mm3': revolve_volume_mm3(poly)}
    if extra:
        record.update(extra)
    return record


def make_not_modelled(pid, reason_code, reason, *, missing_inputs=(),
                      fields=(), replaced_by=None, name=None, extra=None):
    """Çizilmeyen parça; ``missing_inputs`` gereken girdinin ADIdır."""
    base_name, group, role, cls = CATALOG[pid.split('-')[0]]
    record = {'id': pid, 'name': name or base_name, 'group': group,
              'role': role, 'class': cls, 'kind': 'not_modelled',
              'reason_code': reason_code, 'reason': reason,
              'missing_inputs': list(missing_inputs)}
    if fields:
        record['fields_looked_for'] = list(fields)
    if replaced_by:
        record['replaced_by'] = replaced_by
    if extra:
        record.update(extra)
    return record


def bind_sources(*trees):
    """Her kaynağa ``kunye_id`` yazar, künye sözlüğünü döndürür (D4).

    Kimlik biçimi ``motor_assembly._kunye`` ile aynıdır; plan birleştirme
    sırasında yeniden bağlarsa kimlikler değişmez.
    """
    table = {}

    def entry(src):
        kind = src['kind']
        if kind == 'assumed' and src.get('rule'):
            row = THERMAL_ASSUMED_RULES[src['rule']]
            return f"rule:{src['rule']}", {
                'kind': kind, 'text': row['text'],
                'citation': row['constant'], 'page': None,
                'confidence': 'declared_rule'}
        if kind == 'standard':
            row = SEAL_STANDARD_TABLES[src['table']]
            return f"standard:{src['table']}", dict(
                {'kind': kind}, **{k: row[k] for k in (
                    'text', 'citation', 'page', 'confidence')})
        if src.get('field'):
            text = {'solver': f"solver response field {src['field']}",
                    'user': f"user input field {src['field']} (as echoed in "
                            'the response)'}[kind]
            return f"{kind}:{src['field']}", {
                'kind': kind, 'text': text, 'citation': src['field'],
                'page': None, 'confidence': 'published_field'}
        digest = hashlib.sha256(src['basis'].encode('utf-8')).hexdigest()
        return f'{kind}:basis:{digest[:12]}', {
            'kind': kind, 'text': src['basis'], 'citation': None,
            'page': None, 'confidence': 'solver_basis'}

    def walk(node):
        if isinstance(node, dict):
            for key, v in node.items():
                if key == 'source' and isinstance(v, dict) and 'kind' in v:
                    kid, row = entry(v)
                    v['kunye_id'] = kid
                    table.setdefault(kid, row)
                else:
                    walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)
    for tree in trees:
        walk(tree)
    return {k: table[k] for k in sorted(table)}


def result(parts, not_modelled, checks):
    """Ortak dönüş biçimi (kimliğe göre sıralı, künyeler bağlı)."""
    parts = sorted(parts, key=lambda p: (p['group'], p['id']))
    not_modelled = sorted(not_modelled, key=lambda n: n['id'])
    return {'parts': parts, 'not_modelled': not_modelled,
            'sources': bind_sources(parts, not_modelled), 'checks': checks}


# ---------------------------------------------------------------------------
# Bağlam: öteki parçalar ve çapa
# ---------------------------------------------------------------------------
def context_parts(motor_data, motor_type, context):
    """Komşu parça kayıtları ``{kimlik: kayıt}``.

    ``context`` biçimleri: ``{'parts': [...]}`` (plan ya da başka bir
    modülün sonucu), kayıt listesi ya da ``{kimlik: kayıt}``. ``None`` ->
    bugünkü plan. Verilen bağlamda OLMAYAN parça bugünkü plandan aranmaz
    (özyineleme yasağı; modül başlığı).
    """
    if context is None:
        from hrma.export.motor_assembly import build_plan
        items = build_plan(motor_data, motor_type)['parts']
    elif isinstance(context, dict) and isinstance(context.get('parts'),
                                                  (list, tuple)):
        items = context['parts']
    elif isinstance(context, dict):
        items = [v for v in context.values()
                 if isinstance(v, dict) and 'geometry' in v]
    else:
        items = context
    return {p['id']: p for p in items
            if isinstance(p, dict) and isinstance(p.get('id'), str)}


def frame(motor_data):
    """Çapa: kamara boyu ve deliği [mm] + alan adları; eksikler adıyla."""
    from hrma.export.motor_assembly import _uzunluk_mm
    out = {'missing': []}
    for key, name in (('chamber_length', 'length_mm'),
                      ('chamber_diameter', 'bore_mm'),
                      ('throat_diameter', 'throat_mm')):
        value, info = _uzunluk_mm(motor_data, key)
        out[name] = value
        out[name + '_source'] = info
        if value is None:
            out['missing'].append(key)
    return out


def nozzle_contour(motor_data, length_mm):
    """Lüle iç konturu ``[(x, r)]`` [mm], x = L + z (tek kontur kaynağı
    ``cad_visualization.nozzle_wall_profile``). ``(noktalar, neden)``."""
    from hrma.export.cad_visualization import nozzle_wall_profile
    from hrma.export.motor_geometry import normalise_export_geometry
    body, _report = normalise_export_geometry(motor_data)
    try:
        prof = nozzle_wall_profile(body, unit='mm', require_solved_length=True)
    except (ValueError, KeyError, TypeError) as exc:
        return None, f'{type(exc).__name__}: {exc}'
    return [(length_mm + float(z), float(r)) for z, r in prof['inner']], None


def contour_radius(contour, x):
    """Kontur yarıçapı (parçalı doğrusal; uçlarda sabit)."""
    xs = [p[0] for p in contour]
    return float(np.interp(x, xs, [p[1] for p in contour]))


def contour_station(contour, radius, side):
    """``r = radius`` istasyonunun x'i; ``side`` 'up' / 'down' (boğaza göre).
    Kontur o yarıçapa ulaşmıyorsa konturun ucu döner."""
    i_t = min(range(len(contour)), key=lambda i: contour[i][1])
    if side == 'up':
        seq = contour[:i_t + 1][::-1]
    else:
        seq = contour[i_t:]
    for (xa, ra), (xb, rb) in zip(seq, seq[1:]):
        if ra <= radius <= rb and rb > ra:
            return xa + (xb - xa) * (radius - ra) / (rb - ra)
    return seq[-1][0]


def contour_slice(contour, xa, xb):
    """``[xa, xb]`` aralığının kontur noktaları (uçlar aradeğerlenir)."""
    inner = [(x, r) for x, r in contour if xa + 1e-9 < x < xb - 1e-9]
    return ([(xa, contour_radius(contour, xa))] + inner
            + [(xb, contour_radius(contour, xb))])


def normal_offset(inner, thickness, samples=33):
    """İç çizgiye her noktada EN AZ ``thickness`` uzak dış zarf ``[(x, r)]``.

    Radyal ofset konik kesimde eti cos(açı) kadar inceltir (45° girişte %29).
    Dış yüz, iç çizgi boyunca yuvarlanan ``thickness`` yarıçaplı dairenin üst
    zarfıdır: ``r_dış(x) = max_ξ r(ξ) + sqrt(t² − (x − ξ)²)``. Eğimi m olan
    doğru parçasında en büyük değer ξ − x = t·m/sqrt(1 + m²)'dedir (parçanın
    ucuna kırpılır); örnekleme hatası yoktur, motor boyundan bağımsızdır.
    """
    p = np.asarray(inner, dtype=float)
    x1, r1, x2, r2 = p[:-1, 0], p[:-1, 1], p[1:, 0], p[1:, 1]
    dx = x2 - x1
    flat = dx <= 0.0
    m = np.where(flat, 0.0, (r2 - r1) / np.where(flat, 1.0, dx))
    base = np.where(flat, np.maximum(r1, r2), r1)
    out = []
    for x in np.linspace(p[0, 0], p[-1, 0], samples):
        xi = np.clip(x + thickness * m / np.sqrt(1.0 + m * m), x1, x2)
        gap2 = thickness ** 2 - (xi - x) ** 2
        near = gap2 >= 0.0
        out.append((float(x), float(np.max(
            base[near] + m[near] * (xi[near] - x1[near])
            + np.sqrt(gap2[near])))))
    return out


# ---------------------------------------------------------------------------
# Isıl ortam
# ---------------------------------------------------------------------------
#: Motor türü -> (hazne istasyonu bloğu yolları, boğaz istasyonu yolları).
STATION_BLOCKS = {
    'solid': (('cad_design.insulation_system.forward_insulation',
               'insulation_system.forward_insulation'),
              ('cad_design.insulation_system.aft_insulation',
               'insulation_system.aft_insulation')),
    'hybrid': (('thermal_protection.chamber_liner',),
               ('thermal_protection.nozzle_entry_liner',)),
    'liquid': (('thermal_protection.passive_thermal_protection'
                '.chamber_liner',),
               ('thermal_protection.passive_thermal_protection'
                '.nozzle_entry_liner',)),
}
INITIAL_TEMPERATURE_FIELDS = (
    'thermal_protection.wall_temperature_history.T_initial_K',
    'structural_analysis.grain_structural.storage_temperature_k')
NOZZLE_MATERIAL_FIELDS = ('nozzle_material', 'nozzle_design.material_key',
                          'nozzle_material_analysis.material')
EROSION_RATE_FIELDS = (
    'nozzle_material_analysis.erosion.radial_recession_rate_mm_s',
    'nozzle_design.performance.erosion_estimate.rate_mm_s')


def material_key(name):
    """Yayımlanan astar adı -> ``ABLATIVE_MATERIALS`` anahtarı ya da None."""
    from hrma.analysis.thermal_protection import (ABLATIVE_ALIASES,
                                                  ABLATIVE_MATERIALS)
    text = _text(name)
    if text is None:
        return None
    low = text.lower()
    low = ABLATIVE_ALIASES.get(low, low)
    if low in ABLATIVE_MATERIALS:
        return low
    for key, rec in ABLATIVE_MATERIALS.items():
        if rec['name'] == text:
            return key
    return None


def _station(motor_data, paths):
    for path in paths:
        block = lookup(motor_data, path)
        if isinstance(block, dict):
            return {
                'field': path,
                'h_gas': positive(block.get('h_gas_W_m2K')),
                'T_recovery': positive(block.get('T_recovery_K')),
                'q_cold': (positive(block.get('heat_flux_kw_m2')) or 0.0)
                * 1e3 or None,
                'gas_cp': positive(block.get('gas_cp_J_kgK')),
                'burn_time': positive(block.get('burn_time_s')),
                'material': material_key(block.get('material')),
                'design_margin': positive(block.get('design_margin'))}
    return {'field': None}


def thermal_environment(motor_data, motor_type):
    """Çözücünün YAYIMLADIĞI ısıl sınır koşulları (yeni Bartz koşulmaz).

    Eksikler ``missing`` listesinde ALAN ADIYLA durur.
    """
    chamber_paths, throat_paths = STATION_BLOCKS[motor_type]
    env = {'chamber': _station(motor_data, chamber_paths),
           'throat': _station(motor_data, throat_paths), 'missing': []}
    t_b, t_field = first_field(motor_data, ('burn_time',))
    station_time = env['chamber'].get('burn_time')
    if station_time is not None:
        # Astarın kullandığı süre esastır (hibritte tank boşalma süresi).
        t_b = station_time
        t_field = env['chamber']['field'] + '.burn_time_s'
    env['burn_time_s'], env['burn_time_field'] = t_b, t_field
    if t_b is None:
        env['missing'].append('burn_time')
    for name, paths in (('chamber', chamber_paths), ('throat', throat_paths)):
        for key, field in (('h_gas', 'h_gas_W_m2K'),
                           ('T_recovery', 'T_recovery_K')):
            if env[name].get(key) is None:
                env['missing'].append(f'{paths[0]}.{field}')
    T0, T0_field = first_field(motor_data, INITIAL_TEMPERATURE_FIELDS)
    env['T_initial_K'] = T0 or INITIAL_TEMPERATURE_FALLBACK_K
    env['T_initial_field'] = T0_field
    env['pc_bar'], env['pc_field'] = first_field(motor_data,
                                                 ('chamber_pressure',))
    return env


# ---------------------------------------------------------------------------
# Kalınlık bileşenleri
# ---------------------------------------------------------------------------
def char_depth_mm(material, burn_time_s, q_cold_W_m2):
    """SP-8115 Denk. 4: kömür derinliği [mm]; bağıntı yoksa ``None``."""
    c = CHAR_CORRELATIONS.get(material)
    if c is None or not burn_time_s or not q_cold_W_m2:
        return None
    q = q_cold_W_m2 / BTU_FT2_S_W_M2
    return c['A'] * burn_time_s ** c['m'] * math.exp(-c['B'] / q) * INCH_MM


def liner_diffusivity(material):
    """Isıl yayınım [m²/s] + kaynağı. Depodaki kayıtlar önce okunur."""
    if material == 'epdm':
        from hrma.engines.solid_rocket_engine import SOLID_INSULATION as si
        return (si['thermal_conductivity_w_mk']
                / (si['density_kg_m3'] * si['specific_heat_j_kgk']),
                'hrma.engines.solid_rocket_engine.SOLID_INSULATION')
    if material == 'silica_phenolic':
        from hrma.data.materials_db import get_material
        rec = get_material('ablative')
        return (rec['thermal_conductivity']
                / (rec['density'] * rec['specific_heat']),
                "materials_db record 'ablative'")
    return (PHENOLIC_DIFFUSIVITY_FT2_HR[material] * FT2_HR_M2_S,
            'NASA SP-8115 (1975) Table III, p. 55 (750 F column)')


def conduction_allowance_mm(material, burn_time_s):
    """Arka yüz artışını %1'de tutan levha kalınlığı [mm] (hibrit kuralı)."""
    from hrma.engines.hybrid_rocket_engine import LINER_CONDUCTION_FOURIER
    alpha, _basis = liner_diffusivity(material)
    return math.sqrt(alpha * burn_time_s / LINER_CONDUCTION_FOURIER) * 1e3


def isotherm_depth_mm(material, burn_time_s, fraction):
    """Sabit yüzey sıcaklıklı yarı sonsuz cisimde (T − T0)/(Ts − T0) =
    ``fraction`` derinliği [mm]: x = 2·sqrt(αt)·erfc⁻¹(fraction)."""
    from scipy.special import erfcinv
    if fraction >= 1.0:
        return 0.0
    alpha, _basis = liner_diffusivity(material)
    return 2.0 * math.sqrt(alpha * burn_time_s) * float(erfcinv(fraction)) \
        * 1e3


def carbon_phenolic_erosion_mm_s(pc_bar, area_ratio=1.0):
    """Karbon-fenolik aşınma hızı [mm/s]: C-C ölçüm çapası (HRMA erozyon
    tablosu) x SP-8115 oranı x Bartz alan terimi."""
    from hrma.analysis.transient_ballistics import ThroatErosionModel
    throat = ThroatErosionModel.for_material('carbon_carbon').rate_mm_s(pc_bar)
    return (throat * CARBON_PHENOLIC_TO_CC_EROSION
            * area_ratio ** -BARTZ_AREA_EXPONENT)


LINER_BASIS = (
    'thickness = recession x design margin + max(conduction allowance, '
    '1.25 x char depth). Recession: Level-1 Q* '
    '(hrma.analysis.thermal_protection.ablative_thickness). Conduction '
    'allowance: insulated back face rises by at most 1 % of the surface-to-'
    'initial temperature difference (hybrid_rocket_engine'
    '.LINER_CONDUCTION_FOURIER, Carslaw & Jaeger 2nd ed. sec. 3.3). Char '
    'depth: NASA SP-8115 (1975) Eq. 4-6, pp. 51-52; factor 1.25: NASA '
    'SP-8124 (1977) sec. 3.1.1.1.3, p. 62')


def liner_thickness(material, station, env, *, area_ratio=1.0,
                    radius_mm=None):
    """Gaza açık astarın kalınlığı. ``area_ratio`` = A / A_t.

    ``station['h_gas']`` o istasyonun kendi katsayısıdır; boğaz bloğundan
    türetilen konik giriş istasyonunda çağıran ``local_station`` kullanır.
    Döner sözlük; ``thickness_mm`` ``None`` ise ``reason`` doludur.
    """
    from hrma.analysis.thermal_protection import (ABLATIVE_MATERIALS,
                                                  ThermalProtectionAnalyzer)
    t_b = env['burn_time_s']
    T0 = env['T_initial_K']
    h, T_r = station['h_gas'], station['T_recovery']
    q_cold = station.get('q_cold') or max(h * (T_r - T0), 0.0)
    margin = max(station.get('design_margin') or RECESSION_DESIGN_MARGIN,
                 RECESSION_MARGIN_MIN)
    kwargs = {}
    if station.get('gas_cp'):
        kwargs['gas_cp_J_kgK'] = station['gas_cp']
    q_star = ThermalProtectionAnalyzer().ablative_thickness(
        q_net_W_m2=q_cold, burn_time_s=t_b, material=material,
        design_margin=margin, h_gas_W_m2K=h, T_recovery_K=T_r,
        station_radius_m=(None if radius_mm is None else radius_mm / 1e3),
        **kwargs)
    out = {'material': material, 'area_ratio': area_ratio,
           'h_gas_W_m2K': h, 'T_recovery_K': T_r,
           'cold_wall_flux_kW_m2': q_cold / 1e3, 'burn_time_s': t_b,
           'design_margin': margin,
           'recession_regime': q_star['recession_regime'],
           'q_star_rate_mm_s': q_star['recession_rate_mm_s'],
           'thickness_mm': None, 'reason': None}
    if (q_star['required_thickness_mm'] is None
            and q_star['recession_regime'] != 'no_net_heating'):
        out['reason'] = q_star['validity_note']
        return out
    rate = q_star['recession_rate_mm_s']
    out['recession_basis'] = 'Level-1 Q*'
    if material == 'carbon_phenolic':
        if env['pc_bar'] is None:
            out['reason'] = ('carbon-phenolic recession needs '
                             'chamber_pressure')
            return out
        measured = carbon_phenolic_erosion_mm_s(env['pc_bar'], area_ratio)
        out['measured_rate_mm_s'] = measured
        if measured >= rate:
            rate = measured
            out['recession_basis'] = (
                'measured C-C anchor x 3 (NASA SP-8115 p. 50) x '
                '(A_t/A)^0.9')
    recession = rate * t_b
    T_surface = min(ABLATIVE_MATERIALS[material]['T_ablation_K'], T_r)
    char = char_depth_mm(material, t_b, q_cold)
    char_basis = (CHAR_CORRELATIONS[material]['equation']
                  if char is not None else None)
    if char is None:
        onset = DECOMPOSITION_ONSET_K.get(material)
        frac = ((onset - T0) / (T_surface - T0) if onset and T_surface > T0
                else 1.0)
        char = isotherm_depth_mm(material, t_b, frac)
        char_basis = (f'depth of the {onset:g} K decomposition-onset '
                      'isotherm, semi-infinite solid')
    conduction = conduction_allowance_mm(material, t_b)
    char_allowance = CHAR_SAFETY_FACTOR * char
    remaining = max(conduction, char_allowance)
    from hrma.engines.hybrid_rocket_engine import LINER_BACK_FACE_RISE_FRACTION
    out.update({
        'recession_rate_mm_s': rate, 'recession_mm': recession,
        'recession_allowance_mm': recession * margin,
        'conduction_allowance_mm': conduction,
        'diffusivity_basis': liner_diffusivity(material)[1],
        'char_depth_mm': char, 'char_basis': char_basis,
        'char_allowance_mm': char_allowance,
        'governing': ('conduction' if conduction >= char_allowance
                      else 'char'),
        'surface_temperature_K': T_surface,
        'back_face_limit_K': T0 + LINER_BACK_FACE_RISE_FRACTION
        * max(T_surface - T0, 0.0),
        'thickness_mm': recession * margin + remaining,
        # Emniyet payı: yanma sonunda kalan et / kömürleşen derinlik.
        'char_margin': ((recession * (margin - 1.0) + remaining) / char
                        if char > 0.0 else None)})
    return out


def local_station(throat, env, area_ratio):
    """Boğaz istasyonundan ``A/A_t = area_ratio`` istasyonuna (Bartz alan
    terimi); toparlanma sıcaklığı boğazınkidir (girişte muhafazakâr fark
    ihmal: T_aw farkı < %1)."""
    k = area_ratio ** -BARTZ_AREA_EXPONENT
    out = dict(throat, h_gas=throat['h_gas'] * k)
    if throat.get('q_cold'):
        out['q_cold'] = throat['q_cold'] * k
    return out


def select_liner(station, env, *, area_ratio=1.0, radius_mm=None,
                 preferred=None):
    """Astar malzemesi + kalınlık. Önce çözücünün malzemesi; Q* zarfı onu
    boyutlandıramıyorsa karbon-fenolik (SP-8115 s. 52: boğazın hemen
    yukarısında ve aşağısında karbon / grafit kumaşlı fenolik)."""
    first = preferred or station.get('material')
    tried = []
    for material in ([first] if first else []) + ['carbon_phenolic']:
        if any(t['material'] == material for t in tried):
            continue
        sizing = liner_thickness(material, station, env,
                                 area_ratio=area_ratio, radius_mm=radius_mm)
        tried.append(sizing)
        if sizing['thickness_mm'] is not None:
            sizing['substituted_for'] = (first if first and material != first
                                         else None)
            sizing['substitution_reason'] = (tried[0]['reason']
                                             if len(tried) > 1 else None)
            return sizing
    return dict(tried[-1], substituted_for=None,
                substitution_reason=tried[0]['reason'])


def liner_material_record(sizing, field):
    """``material`` alanı: merkezî DB kaydı varsa anahtarı, yoksa ablatif
    tablo anahtarı (uydurulmaz)."""
    from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
    key = sizing['material']
    rec = ABLATIVE_MATERIALS[key]
    out = {'key': rec['db_record'] or key, 'liner_key': key,
           'name': rec['name'], 'field': field}
    if rec['db_record'] is None:
        out['note'] = ('no materials_db record; density '
                       f"{rec['density_kg_m3']:g} kg/m3 from "
                       'thermal_protection.ABLATIVE_MATERIALS')
    if sizing.get('substituted_for'):
        out['substituted_for'] = sizing['substituted_for']
    return out


def liner_dims(sizing, extra=None):
    """Astar ölçüleri (hepsi hesaptan)."""
    dims = {'thickness_mm': dim(sizing['thickness_mm'], 'solver',
                                basis=LINER_BASIS,
                                function='hrma.analysis.part_insulation'
                                         '.liner_thickness')}
    for key in ('recession_allowance_mm', 'conduction_allowance_mm',
                'char_allowance_mm'):
        dims[key] = dim(sizing[key], 'solver', basis=LINER_BASIS)
    dims.update(extra or {})
    return dims


def substitution_note(sizing):
    """Malzeme değiştiyse beyan satırı (yoksa boş)."""
    if not sizing.get('substituted_for'):
        return []
    return [f"liner material changed from {sizing['substituted_for']} to "
            f"{sizing['material']}: the Level-1 model cannot size the solver "
            'choice at this station; NASA SP-8115 p. 52 puts carbon- or '
            'graphite-cloth phenolic next to the throat']


# ---------------------------------------------------------------------------
# Radyal geçici iletim (çok katmanlı, örtük sonlu hacim)
# ---------------------------------------------------------------------------
def layered_cylinder_transient(layers, inner_radius_m, h_gas, T_recovery,
                               burn_time_s, T_initial_K, *, cells=60,
                               steps=600):
    """1B radyal geçici iletim: iç yüz taşınım, dış yüz adyabatik.

    ``layers``: içten dışa ``{'thickness_m', 'rho', 'k', 'cp'}``; ``k`` ve
    ``cp`` sayı ya da ``f(T_dizisi)``. Örtük Euler + korunumlu hacimler;
    zaman adımı başlangıçta sık (t ∝ i²). ``h_gas`` sayı ya da cidar
    sıcaklığının işlevidir (önceki adımın cidarıyla değerlenir). Katman arası
    temas mükemmeldir (arka yüz için muhafazakâr). ``thermal_protection.heat_sink_transient``
    düzlem ve tek katmandır; düzlem sınırında ona yakınsar (bekçili).

    Döner: ``r_m`` (hücre merkezleri), ``edges_m``, ``layer_index``,
    ``T_final_K``, ``T_wall_final_K``, ``interface_max_K`` (her katmanın DIŞ
    yüzü, yanma boyunca en yüksek), ``history``, ``absorbed_J_m`` ve
    ``stored_J_m`` (birim boy).
    """
    from scipy.linalg import solve_banded
    edges = [float(inner_radius_m)]
    index = []
    for i, layer in enumerate(layers):
        start = edges[-1]
        edges.extend(start + layer['thickness_m'] * (j + 1) / cells
                     for j in range(cells))
        index.extend([i] * cells)
    edges = np.asarray(edges)
    index = np.asarray(index)
    r = 0.5 * (edges[:-1] + edges[1:])
    area = math.pi * (edges[1:] ** 2 - edges[:-1] ** 2)
    n = r.size

    def prop(name, T):
        out = np.empty(n)
        for i, layer in enumerate(layers):
            m = index == i
            v = layer[name]
            out[m] = v(T[m]) if callable(v) else v
        return out

    rho = prop('rho', np.zeros(n))
    T = np.full(n, float(T_initial_K))
    times = float(burn_time_s) * (np.arange(steps + 1) / steps) ** 2
    absorbed = stored = 0.0
    boundary = [cells * (i + 1) - 1 for i in range(len(layers))]
    peak = np.full(len(layers), float(T_initial_K))
    wall, layer_mean, layer_out = [float(T_initial_K)], [], []
    for dt in np.diff(times):
        k = prop('k', T)
        heat = rho * prop('cp', T) * area
        half_in = np.log(r / edges[:-1]) / (2.0 * math.pi * k)
        half_out = np.log(edges[1:] / r) / (2.0 * math.pi * k)
        link = 1.0 / (half_out[:-1] + half_in[1:])
        h = h_gas(wall[-1]) if callable(h_gas) else h_gas
        film = 1.0 / (2.0 * math.pi * edges[0] * h)
        gas = 1.0 / (film + half_in[0])
        diag = heat / dt
        diag[:-1] += link
        diag[1:] += link
        diag[0] += gas
        rhs = heat / dt * T
        rhs[0] += gas * T_recovery
        band = np.zeros((3, n))
        band[0, 1:], band[1], band[2, :-1] = -link, diag, -link
        new = solve_banded((1, 1), band, rhs)
        q = gas * (T_recovery - new[0])
        absorbed += q * dt
        stored += float(np.sum(heat * (new - T)))
        T = new
        wall.append(float(T_recovery - q * film))
        means = [float(np.sum(T[index == i] * area[index == i])
                       / np.sum(area[index == i]))
                 for i in range(len(layers))]
        outs = []
        for i, b in enumerate(boundary):
            flow = link[b] * (T[b] - T[b + 1]) if b + 1 < n else 0.0
            outs.append(float(T[b] - flow * half_out[b]))
        layer_mean.append(means)
        layer_out.append(outs)
        peak = np.maximum(peak, outs)
    return {'r_m': r, 'edges_m': edges, 'layer_index': index, 'T_final_K': T,
            'T_wall_final_K': wall[-1],
            'interface_max_K': [float(v) for v in peak],
            'history': {'t_s': times, 'T_wall_K': np.asarray(wall),
                        'layer_mean_K': np.asarray(layer_mean),
                        'layer_outer_K': np.asarray(layer_out)},
            'absorbed_J_m': float(absorbed), 'stored_J_m': stored}


# ---------------------------------------------------------------------------
# Parçalar
# ---------------------------------------------------------------------------
def gas_tags(contour, bore_mm, length_mm, front_x=0.0):
    """Gaz hacmine bakan kenara ``HOT_GAS`` (OCC'siz; plan birleştirmede
    kendi komşularıyla yeniden üretir)."""
    eps = 1e-3

    def tags(mid, normal):
        x, r = mid[0] + eps * normal[0], mid[1] + eps * normal[1]
        if r < 0.0:
            return []
        if front_x <= x <= length_mm and r < bore_mm / 2.0:
            return ['HOT_GAS']
        if contour and length_mm < x <= contour[-1][0] \
                and r < contour_radius(contour, x):
            return ['HOT_GAS']
        return []
    return tags


def _grain_span(neighbours):
    """Tane yığınının ``(x0, x1)`` aralığı ya da ``None``."""
    spans = [p['bbox_mm']['x_mm'] for pid, p in neighbours.items()
             if pid.split('-')[0] in ('S05', 'H07')]
    return ((min(s[0] for s in spans), max(s[1] for s in spans))
            if spans else None)


def _closure_faces(neighbours, length_mm):
    """Ön ve arka kapağın kamaraya bakan yüzü. Conta çevre yüzü kamaranın
    içine giriyorsa yalıtım onun önünden başlar. Kayıt yoksa x = 0 ve L."""
    front, aft = 0.0, length_mm
    for pid, p in neighbours.items():
        base = pid.split('-')[0]
        x0, x1 = p['bbox_mm']['x_mm']
        rim = p.get('rim_x_mm') if base == 'S13' else None
        if rim:
            if rim[1] < length_mm / 2.0:
                front = max(front, rim[1])
            else:
                aft = min(aft, rim[0])
        elif base == 'S02' and x1 < length_mm / 2.0:
            front = max(front, x1)
        elif base == 'S03' and x0 > length_mm / 2.0:
            aft = min(aft, x0)
    return front, aft


def _passage_ok(bore_mm, thickness_mm, throat_mm):
    """Astarın bıraktığı geçit boğaz alanının en az ``INSERT_AREA_RATIO``
    katı mı (yoksa boğulma lüleden astara kayar)."""
    free = bore_mm - 2.0 * thickness_mm
    return free > 0.0 and free ** 2 >= INSERT_AREA_RATIO * throat_mm ** 2


def _needs_grain(pid):
    """Tane kaydı yoksa kovanın boyu bilinmez: eksik parça ADIYLA (kısa
    çizilmiş yalıtım sessizce çıplak kasa bırakırdı)."""
    return make_not_modelled(
        pid, 'input_required', 'the grain is not among the neighbour parts, '
        'so the case bore it leaves bare is unknown',
        missing_inputs=['S05 fuel_grain record in context'])


def _forward(motor_data, env, fr, neighbours, contour):
    """S08a: ön kapak diski + tanenin örtmediği delik kesimi (tek gövde)."""
    pid = 'S08a'
    sizing = select_liner(env['chamber'], env,
                          area_ratio=(fr['bore_mm'] / fr['throat_mm']) ** 2)
    if sizing['thickness_mm'] is None:
        return None, make_not_modelled(
            pid, 'calc_status_not_sized', sizing['reason'],
            missing_inputs=['burn_time or chamber_pressure inside the liner '
                            'model envelope']), sizing
    t, rc = sizing['thickness_mm'], fr['bore_mm'] / 2.0
    x0, _aft = _closure_faces(neighbours, fr['length_mm'])
    grain = _grain_span(neighbours)
    if grain is None:
        return None, _needs_grain(pid), sizing
    x_end = grain[0]
    if x_end - x0 < t:
        return None, make_not_modelled(
            pid, 'fit_failed',
            f'the forward insulation needs {t:.3g} mm between the closure '
            f'face (x = {x0:.3g} mm) and the grain (x = {x_end:.3g} mm); '
            f'{x_end - x0:.3g} mm is available',
            missing_inputs=['chamber_length (longer) or grain_length '
                            '(shorter)']), sizing
    if not _passage_ok(fr['bore_mm'], t, fr['throat_mm']):
        return None, make_not_modelled(
            pid, 'fit_failed', f'a {t:.3g} mm liner leaves no usable passage '
            f'in the {fr["bore_mm"]:.4g} mm bore',
            missing_inputs=['chamber_diameter (larger)']), sizing
    if x_end - x0 > t + 1e-9:
        profile = [(x0, 0.0), (x0 + t, 0.0), (x0 + t, rc - t),
                   (x_end, rc - t), (x_end, rc), (x0, rc)]
    else:
        profile = [(x0, 0.0), (x_end, 0.0), (x_end, rc), (x0, rc)]
    block = env['chamber']['field']
    dims = liner_dims(sizing, {
        'outer_diameter_mm': dim(fr['bore_mm'], 'solver',
                                 field=fr['bore_mm_source']['field'],
                                 raw=fr['bore_mm_source']['raw'],
                                 unit=fr['bore_mm_source']['unit']),
        'skirt_length_mm': dim(x_end - x0, 'solver',
                               basis='closure inner face to grain front '
                                     'face')})
    declared = ['disc on the closure inner face plus a sleeve on the case '
                'bore up to the grain: that bore is not covered by the grain '
                'or by S06 / S07'] + substitution_note(sizing)
    part = make_part(pid, profile, dims, declared=declared,
                     material=liner_material_record(sizing, block + '.material'),
                     tags=gas_tags(contour, fr['bore_mm'], fr['length_mm'],
                                   x0))
    return part, None, sizing


def _entry_cone(env, fr, contour, insert_front_x, preferred=None):
    """Yakınsak giriş astarı: gaz konturunun DIŞINDA, normal ofset. En sıcak
    istasyonunun (boğaz eki sınırı) kalınlığı bütün boya uygulanır."""
    ratio = (contour_radius(contour, insert_front_x)
             / (fr['throat_mm'] / 2.0)) ** 2
    station = local_station(env['throat'], env, ratio)
    sizing = select_liner(station, env, area_ratio=ratio, preferred=preferred)
    if sizing['thickness_mm'] is None:
        return None, sizing
    inner = contour_slice(contour, fr['length_mm'], insert_front_x)
    outer = normal_offset(inner, sizing['thickness_mm'])
    return {'inner': inner, 'outer': outer}, sizing


def _insert_front(motor_data, motor_type, contour, neighbours, fr):
    """Giriş astarının bittiği x: boğaz ekinin ön yüzü eksi eksenel genleşme
    boşluğu. Ek bağlamda yoksa AYNI hesapla kurulur (iki yerleşim doğmaz);
    ek hiç yoksa (metal lüle) alan oranı kuralı."""
    base = {'solid': 'S10', 'hybrid': 'H11'}[motor_type]
    inserts = [p for pid, p in neighbours.items()
               if pid.split('-')[0] == base]
    if not inserts:
        from hrma.analysis import part_throat_insert
        inserts = [p for p in part_throat_insert.size_parts(
            motor_data, motor_type, {})['parts']
            if p['id'].split('-')[0] == base]
    if inserts:
        first = min(inserts, key=lambda p: p['bbox_mm']['x_mm'][0])
        gap = (first['dims'].get('axial_expansion_gap_mm') or {}).get('value')
        return (first['bbox_mm']['x_mm'][0] - (gap or 0.0),
                f'{base} front face minus its axial expansion gap')
    radius = fr['throat_mm'] / 2.0 * math.sqrt(INSERT_AREA_RATIO)
    return contour_station(contour, radius, 'up'), 'INSERT_AREA_RATIO_RULE'


def _nozzle_entry(motor_data, motor_type, env, fr, neighbours, contour):
    """S08b / H09c. Katıda tane sonu ile lüle arasındaki kasa deliği de bu
    parçadadır (hibritte onu H09b örter)."""
    pid = {'solid': 'S08b', 'hybrid': 'H09c'}[motor_type]
    x_front, front_basis = _insert_front(motor_data, motor_type, contour,
                                         neighbours, fr)
    L, rc = fr['length_mm'], fr['bore_mm'] / 2.0
    if x_front - L <= 1e-6:
        return None, make_not_modelled(
            pid, 'not_applicable', 'the contraction ratio is so small that '
            'the throat insert starts at the chamber end; there is no '
            'separate entry section'), None
    cone, sizing = _entry_cone(env, fr, contour, x_front)
    if cone is None:
        return None, make_not_modelled(
            pid, 'calc_status_not_sized', sizing['reason'],
            missing_inputs=['burn_time or chamber_pressure inside the liner '
                            'model envelope']), sizing
    t = sizing['thickness_mm']
    inner, outer = cone['inner'], cone['outer']
    declared = ['the liner lies OUTSIDE the gas contour (the aerodynamic '
                'surface is unchanged): the nozzle housing needs the pocket '
                'given in checks.housing_pocket'] + substitution_note(sizing)
    extra_dims = {'aft_end_x_mm': dim(
        x_front, 'assumed', rule='INSERT_AREA_RATIO_RULE',
        basis=front_basis)}
    skirt = None
    if motor_type == 'solid':
        grain = _grain_span(neighbours)
        if grain is None:
            return None, _needs_grain(pid), sizing
        _front, x_aft = _closure_faces(neighbours, L)
        x_start = grain[1]
        bore = liner_thickness(sizing['material'], env['chamber'], env,
                               area_ratio=(fr['bore_mm']
                                           / fr['throat_mm']) ** 2)
        t_bore = bore['thickness_mm']
        if t_bore is not None and x_aft - x_start > 1e-6 \
                and _passage_ok(fr['bore_mm'], t_bore, fr['throat_mm']):
            skirt = {'x': (x_start, x_aft), 'thickness_mm': t_bore,
                     'sizing': bore}
            extra_dims['bore_sleeve_thickness_mm'] = dim(
                t_bore, 'solver', basis=LINER_BASIS)
            extra_dims['bore_sleeve_length_mm'] = dim(
                x_aft - x_start, 'solver',
                basis='grain aft face to the aft closure face')
    # Ek ve kovanı (S10b / H11b) gövdeye önden girer: cep, kovanın ön
    # yarıçapından önce daralamaz. Aradaki boşluğu astarın arka ucu doldurur.
    sleeve = [p for i, p in neighbours.items() if i in ('S10b', 'H11b')]
    if sleeve:
        r_sleeve = max(r for p in sleeve for _x, r in p['geometry'][
            'profile_rz_mm'])
        if min(r for _x, r in outer) < r_sleeve:
            declared.append(
                f'aft end filled out to {r_sleeve:.4g} mm: the insert and '
                'its sleeve enter the housing from the front, so the pocket '
                'must not narrow ahead of them')
        outer = [(x, max(r, r_sleeve)) for x, r in outer]
    profile = inner + outer[::-1]
    if skirt and abs(skirt['x'][1] - L) <= 1e-6:
        # Delik kovanı ile konik kesim x = L yüzünde birleşir: tek gövde.
        # Gaz konturu x = L'de delik yarıçapından başlar; kovanın iç yüzü
        # onu daraldığı yerde keser. (İki gövde yoksa tek noktada değerdi.)
        xs, tb = skirt['x'][0], skirt['thickness_mm']
        r_k = rc - tb
        kalan = [q for q in inner if q[1] < r_k - 1e-9]
        onceki = [q for q in inner if q[1] >= r_k - 1e-9][-1]
        x_k = onceki[0] if onceki[1] <= r_k + 1e-9 or not kalan else (
            onceki[0] + (kalan[0][0] - onceki[0])
            * (onceki[1] - r_k) / (onceki[1] - kalan[0][1]))
        profile = [(xs, r_k), (x_k, r_k)] + kalan + outer[::-1]
        if outer[0][1] > rc + 1e-9:
            profile.append((L, rc))
        profile.append((xs, rc))
    elif skirt:
        # Arka kapak kamaraya girer: kovan ayrı gövdedir.
        declared.append('the case-bore sleeve ends at the aft closure '
                        '(separate body)')
    tags = gas_tags(contour, fr['bore_mm'], L)
    material = liner_material_record(
        sizing, (env['throat']['field'] or '') + '.material')
    parts = [make_part(pid, profile, liner_dims(sizing, extra_dims),
                       declared=declared, material=material, tags=tags)]
    if skirt and abs(skirt['x'][1] - L) > 1e-6:
        xs, xe = skirt['x']
        tb = skirt['thickness_mm']
        parts.append(make_part(
            pid + '-2', [(xs, rc - tb), (xe, rc - tb), (xe, rc), (xs, rc)],
            liner_dims(skirt['sizing']), name='aft_insulation_bore_sleeve',
            declared=['case bore between the grain and the aft closure'],
            material=material, tags=tags))
    return (parts, outer, t), None, sizing


def _back_face_check(sizing, env, radius_mm, station):
    """Çözücüyle ikinci yol: astar arkasının yanma sonundaki sıcaklığı.
    Gerileme payı düşülmüş et, sabit yüzey yerine gerçek taşınım."""
    residual = (sizing['thickness_mm'] - sizing['recession_mm']) / 1e3
    alpha, _basis = liner_diffusivity(sizing['material'])
    # Yalnız α'ya bağlı çözüm için rho·cp keyfidir; k = α·rho·cp. Taşınım
    # direnci gerçek k ister: EPDM / silika DB'den, karbon SP-8115 Tablo III.
    k = _liner_conductivity(sizing['material'])
    run = layered_cylinder_transient(
        [{'thickness_m': residual, 'rho': 1.0, 'k': k, 'cp': k / alpha}],
        radius_mm / 1e3, station['h_gas'],
        min(station['T_recovery'], sizing['surface_temperature_K']),
        env['burn_time_s'], env['T_initial_K'])
    peak = run['interface_max_K'][0]
    return {'back_face_K': peak, 'limit_K': sizing['back_face_limit_K'],
            'ok': bool(peak <= sizing['back_face_limit_K'] + 1e-6)}


def _liner_conductivity(material):
    if material == 'epdm':
        from hrma.engines.solid_rocket_engine import SOLID_INSULATION
        return SOLID_INSULATION['thermal_conductivity_w_mk']
    if material == 'silica_phenolic':
        from hrma.data.materials_db import get_material
        return get_material('ablative')['thermal_conductivity']
    # SP-8115 Tablo III karbon kumaş, kat yönünde, 750 °F: 0,93.
    return 0.93 * BTU_FT_HR_FT2_F_W_MK


def housing_pocket(outer_lines, contour):
    """Gövdeden çıkarılacak cep: eksenden dış zarfa kapalı çokgen [x, r].

    ``outer_lines``: parçaların dış yüz çizgileri (x artan). Üst üste gelen
    aralıklarda büyük yarıçap alınır.
    """
    xs = sorted({round(x, 9) for line in outer_lines for x, _r in line})
    if len(xs) < 2:
        return None
    top = []
    for x in xs:
        for side in (-1e-9, 1e-9):
            cands = [contour_radius(line, x) for line in outer_lines
                     if line[0][0] <= x + side <= line[-1][0]]
            if cands:
                top.append((x, max(cands)))
    return [[x, r] for x, r in clean_profile(
        [(xs[0], 0.0), (xs[-1], 0.0)] + top[::-1])]


def _missing_env(pids, env, fr, contour_reason):
    """Isıl ortam ya da çapa eksikse her parça için adlı kayıt."""
    missing = fr['missing'] + env['missing']
    reason = 'the solver result does not carry: ' + ', '.join(missing)
    if not missing:
        missing = ['nozzle contour']
        reason = f'the nozzle contour is refused: {contour_reason}'
    return [make_not_modelled(
        pid, 'field_missing' if fr['missing'] or env['missing']
        else 'gate_refused', reason, missing_inputs=missing, fields=missing)
        for pid in pids]


def size_parts(motor_data, motor_type, context=None):
    """S08a + S08b (katı), H09c (hibrit). Sıvıda bu ailede parça yoktur."""
    md = copy.deepcopy(motor_data) if isinstance(motor_data, dict) else {}
    pids = {'solid': ('S08a', 'S08b'), 'hybrid': ('H09c',),
            'liquid': ()}[motor_type]
    if not pids:
        return result([], [], {})
    env = thermal_environment(md, motor_type)
    fr = frame(md)
    contour, why = ((None, None) if fr['missing']
                    else nozzle_contour(md, fr['length_mm']))
    if fr['missing'] or env['missing'] or contour is None:
        return result([], _missing_env(pids, env, fr, why), {})
    neighbours = context_parts(md, motor_type, context)
    parts, absent, checks = [], [], {}
    if motor_type == 'solid':
        part, nm, sizing = _forward(md, env, fr, neighbours, contour)
        checks['S08a'] = {'sizing': sizing}
        if part is not None:
            parts.append(part)
            checks['S08a']['back_face'] = _back_face_check(
                sizing, env, fr['bore_mm'] / 2.0 - sizing['thickness_mm'],
                env['chamber'])
        else:
            absent.append(nm)
    pid = pids[-1]
    entry, nm, sizing = _nozzle_entry(md, motor_type, env, fr, neighbours,
                                      contour)
    checks[pid] = {'sizing': sizing}
    if entry is not None:
        entry_parts, outer, _t = entry
        parts.extend(entry_parts)
        r_hot = contour_radius(contour, outer[-1][0])
        checks[pid]['back_face'] = _back_face_check(
            sizing, env, r_hot + sizing['recession_mm'],
            local_station(env['throat'], env, sizing['area_ratio']))
        checks['housing_pocket'] = {
            'parent': {'solid': 'S09', 'hybrid': 'H10'}[motor_type],
            'profile_rz_mm': housing_pocket([outer], contour)}
    else:
        absent.append(nm)
    return result(parts, absent, checks)
