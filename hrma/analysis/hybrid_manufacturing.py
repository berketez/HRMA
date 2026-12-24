"""Hibrit motorun imalat planı: tam montajın parça listesinden.

ÖH V310 HİBRİT-İMALAT (22 Ara 2026). Girdi ``assembly_full.size_full_motor``
çıktısıdır; bu modül parça ölçüsü ÜRETMEZ, yalnız okur. Her parça için: ham
malzeme (standart çubuk, boş çubuk, boru, levha), işlem sırası, kaldırılan
hacim, süre, tolerans, yüzey ve muayene. Bütün hız, fiyat ve stok ölçüleri
``hrma.data.manufacturing_rates``tedir; burada yalnız geometri vardır.

Dürüstlük kuralı: hızı ya da süresi yayımlanmamış işlem sıfır saat sayılmaz.
İşlem listede durur, saati ``None`` olur, eksik satır adıyla yazılır ve o
parçanın (dolayısıyla motorun) toplamı yayımlanmaz.
"""

import math
from dataclasses import dataclass, field
from typing import Callable

from hrma.data import manufacturing_rates as mr

SCHEMA_ID = 'hrma.hybrid_manufacturing.v1'

#: Katı motorun ``manufacturing_costs_usd`` anahtarları + iki ek.
BUCKETS = ('propellant_mixing', 'casting', 'curing', 'machining', 'assembly',
           'testing', 'welding', 'cleaning')


class RateMissing(LookupError):
    """Kaynağı bulunamamış satır istendi; ``name`` satırın adıdır."""

    def __init__(self, name):
        super().__init__(name)
        self.name = name


class PlanError(ValueError):
    """Parça planlanamadı — adlı ret."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


class RateBook:
    """Satır okuyucu: ``book('lathe_usd_per_hour')``. ``overrides`` duyarlık
    hesabı ve kullanıcının kendi değerleri içindir (``user``); ``used``
    okunan satırların adlarını toplar."""

    def __init__(self, overrides=None, user=None):
        self.user = dict(user or {})
        self._over = dict(self.user, **(overrides or {}))
        self._cache = {}
        self.used = set()

    def __call__(self, name):
        self.used.add(name)
        if name in self._over:
            return self._over[name]
        if name not in self._cache:
            self._cache[name] = mr.rate(name)['value']
        if self._cache[name] is None:
            raise RateMissing(name)
        return self._cache[name]


# ---------------------------------------------------------------------------
# İşlem ve parça kayıtları
# ---------------------------------------------------------------------------
@dataclass
class Op:
    process: str
    rate: str                       # saat ücreti satırı
    bucket: str
    run: Callable                   # RateBook -> saat
    setups: int = 0
    removed_mm3: float = 0.0
    elapsed_h: Callable = None      # gözetimsiz süre (kür, baskı)
    detail: dict = field(default_factory=dict)

    def hours(self, book):
        """``(bağlama, işlem)`` saat; eksik satırda ``RateMissing``."""
        kur = self.setups * book('setup_h') if self.setups else 0.0
        return kur, self.run(book)

    def billed_hours(self, book):
        """Ücretlenen saat: gözetimsiz fırında işçilik sıfırdır ama fırın
        bekleme süresi boyunca ücretlidir (B22, 23 Ara 2026)."""
        if self.rate == 'cure_equipment_usd_per_hour':
            return 0.0, self.elapsed_h(book)
        return self.hours(book)


@dataclass
class Takeoff:
    """Parçanın hız ve fiyattan bağımsız dökümü."""
    id: str
    name: str
    category: str                   # material_costs_usd anahtarı
    quantity: int
    material: str = None
    mass_kg: float = None
    volume_mm3: float = None
    route: str = None
    stock: dict = None
    ops: list = field(default_factory=list)
    material_rate: str = None       # fiyat satırı
    material_qty: float = None      # kg ya da adet
    envelope: dict = None
    tolerance: dict = None
    surface: dict = None
    inspection: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    reason: str = None              # adlı ret kodu
    message: str = None
    oxidizer_wetted: bool = False
    recipe: dict = None             # yalnız yakıt


def _missing_run(name):
    def run(book):
        return book(name)
    return run


def _covered_by(name):
    """Süresi başka bir satırın içinde olan işlem: ikinci kez sayılmaz, ama o
    satır boşsa bu işlem de boş kalır."""
    def run(book):
        book(name)
        return 0.0
    return run


#: Fiyata girmeyen, yalnız döküm tarifinde okunan satırlar: kullanıcı değeri
#: burada hiçbir sayıyı değiştirmezdi, bu yüzden alınmaz.
RECIPE_ROWS = ('paraffin_shrinkage', 'paraffin_solidification_mm_per_s',
               'paraffin_spin_accel_m_s2')


def check_user_rates(rates):
    """Kullanıcının birim değerleri ``{satır adı: sayı}`` -> temiz sözlük.
    Bilinmeyen ad ya da sayı olmayan / sıfır / eksi değer adlı ret alır."""
    if rates is None:
        return {}
    if not isinstance(rates, dict):
        raise PlanError('rates_not_an_object',
                        'rates must be an object of rate name and value')
    out = {}
    for ad, v in rates.items():
        if ad not in mr.RATES:
            raise PlanError('rate_unknown', f'no rate row named {ad!r:.60}')
        if ad in RECIPE_ROWS:
            raise PlanError('rate_not_used_in_cost',
                            f'{ad} belongs to the casting recipe, not to the '
                            'cost')
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or v <= 0.0:
            raise PlanError('rate_not_positive',
                            f'{ad} must be a finite number > 0')
        out[ad] = float(v)
    return out


# ---------------------------------------------------------------------------
# Süre modelleri
# ---------------------------------------------------------------------------
def machinability_ratio(key):
    """304'e göre kaldırma hızı oranı; kaydı yoksa ``RateMissing``."""
    v = mr.MACHINABILITY_PCT.get(key)
    if v is None:
        raise RateMissing(f'machinability of {key}')
    return v / mr.MACHINABILITY_PCT[mr.MACHINABILITY_REFERENCE]


def _interp(tablo, x, sutun, log=False):
    f, g = (math.log, math.exp) if log else (float, float)
    if x <= tablo[0][0] and not log:
        return tablo[0][sutun]
    if x >= tablo[-1][0] and not log:
        return tablo[-1][sutun]
    k = max(1, next((i for i, s in enumerate(tablo) if x <= s[0]),
                    len(tablo) - 1))
    a, b = tablo[k - 1], tablo[k]
    t = (f(x) - f(a[0])) / (f(b[0]) - f(a[0]))
    return g(f(a[sutun]) + t * (f(b[sutun]) - f(a[sutun])))


def drill_minutes(d_mm, length_mm, key, book):
    """Tek deliğin matkap süresi [dk]: ``t = L / (f n)``."""
    v = _interp(mr.DRILL_304_MM, d_mm, 1) * machinability_ratio(key) \
        * book('drill_speed_factor')
    n = 1000.0 * v / (math.pi * d_mm)
    return length_mm / (_interp(mr.DRILL_304_MM, d_mm, 2) * n)


def waterjet_mm_per_min(thickness_mm, book):
    return _interp(mr.WATERJET_SPEED_MM, thickness_mm, 1, log=True) \
        * book('waterjet_speed_factor')


_CUT = {        # malzeme ailesi -> (kaba, ince) satırları
    'metal': ('rough_304_mm3_per_min', 'finish_304_mm2_per_min'),
    'graphite': ('rough_graphite_mm3_per_min', 'finish_graphite_mm2_per_min'),
    'phenolic': ('rough_phenolic_mm3_per_min', 'finish_phenolic_mm2_per_min'),
    'pe': ('rough_pe_mm3_per_min', 'finish_pe_mm2_per_min'),
    'pmma': ('rough_pmma_mm3_per_min', 'finish_pmma_mm2_per_min'),
}


def _speed(family, key):
    return machinability_ratio(key) if family == 'metal' else 1.0


def _rough(family, key, volume):
    return lambda b: volume / (b(_CUT[family][0]) * _speed(family, key)) \
        / 60.0 / b('in_cut_fraction')


def _finish(family, key, area):
    return lambda b: area / (b(_CUT[family][1]) * _speed(family, key)) \
        / 60.0 / b('in_cut_fraction')


# ---------------------------------------------------------------------------
# Stok seçimi
# ---------------------------------------------------------------------------
def _cyl(od, idi, length):
    return math.pi / 4.0 * (od * od - idi * idi) * length


def stock_options(od, idi, length, flat=False, kinds=None):
    """Parçayı temizleme payıyla kapsayan stoklar, satın alınan hacme göre
    artan. ``od/idi/length``: bitmiş zarf [mm] (``idi`` 0: dolu parça)."""
    pay = mr.CLEANUP_ON_DIAMETER_MM
    od_w, id_w = od + pay, max(0.0, idi - pay)
    boy = length + 2.0 * mr.CLEANUP_PER_FACE_MM
    out = []

    def ekle(kind, designation, o, i, L, satin, kaynak, **ek):
        out.append(dict(ek, kind=kind, designation=designation, od_mm=o,
                        id_mm=i, length_mm=L, blank_volume_mm3=_cyl(o, i, L),
                        purchased_volume_mm3=satin, source=kaynak))
    d = next((x for x in mr.ROUND_BAR_MM if x >= od_w), None)
    if d is not None:
        ekle('round_bar', f'round bar {d} mm', float(d), 0.0, boy,
             _cyl(d, 0.0, boy), mr.ROUND_BAR_SOURCE)
    if idi > 0.0:
        for o, i, o_max, i_min in mr.HOLLOW_BAR_MM:
            if o_max >= od and i_min <= idi:
                ekle('hollow_bar', f'hollow bar {o} x {i} mm', float(o),
                     float(i), boy, _cyl(o, i, boy), mr.HOLLOW_BAR_SOURCE)
        for nps, o, etler in mr.PIPE_MM:
            for et, sch in zip(etler, mr.PIPE_SCHEDULES):
                if o >= od_w and o - 2.0 * et <= id_w:
                    ekle('pipe', f'pipe NPS {nps} {sch}', o, o - 2.0 * et,
                         boy, _cyl(o, o - 2.0 * et, boy), mr.PIPE_SOURCE)
    # Hadde yüzü korunabilen düz disk: kalınlığı stok ölçüsüne eşitse
    # yüzlere pay bırakılmaz.
    hadde = flat and any(abs(t - length) < 1e-6 for t in mr.PLATE_MM)
    t = length if hadde else next((x for x in mr.PLATE_MM if x >= boy), None)
    if t is not None:
        kenar = od_w + 2.0 * mr.PLATE_EDGE_MARGIN_MM
        ekle('plate', f'plate {t:g} mm, square blank {kenar:.0f} mm', od_w,
             id_w, float(t), kenar * kenar * t, mr.PLATE_SOURCE,
             as_rolled_faces=hadde, square_side_mm=kenar)
    if kinds:
        out = [s for s in out if s['kind'] in kinds]
    return sorted(out, key=lambda s: s['purchased_volume_mm3'])


def pipe_near_miss(od, idi, length):
    """Temizleme payı yetmediği için elenen ama ölçüsü parçaya en çok
    ``CLEANUP_ON_DIAMETER_MM`` uzak olan en hafif boru (öneri satırı)."""
    pay = mr.CLEANUP_ON_DIAMETER_MM
    aday = []
    for nps, o, etler in mr.PIPE_MM:
        for et, sch in zip(etler, mr.PIPE_SCHEDULES):
            i = o - 2.0 * et
            if abs(o - od) < pay and abs(i - idi) < pay:
                aday.append({'designation': f'pipe NPS {nps} {sch}',
                             'od_mm': o, 'id_mm': i,
                             'od_change_mm': o - od, 'bore_change_mm': i - idi,
                             'volume_mm3': _cyl(o, i, length)})
    return min(aday, key=lambda a: a['volume_mm3']) if aday else None


# ---------------------------------------------------------------------------
# Talaşlı parça (metal, grafit, fenolik, plastik)
# ---------------------------------------------------------------------------
def _lateral_area(kesit, skip_faces=False):
    """Kesitin döndürülmesiyle oluşan yüzey [mm²] (Pappus)."""
    top = 0.0
    for halka in (kesit.exterior, *kesit.interiors):
        n = list(halka.coords)
        for (x0, r0), (x1, r1) in zip(n, n[1:]):
            if skip_faces and abs(x1 - x0) < 1e-9:
                continue
            top += math.pi * (r0 + r1) * math.hypot(x1 - x0, r1 - r0)
    return top


def _groove_volume(g):
    k = g['rect']
    return 2.0 * math.pi * k.centroid.y * k.area


def _cut_blank(stock, key, family):
    if stock['kind'] == 'plate':
        kesim = math.pi * (stock['od_mm'] + stock['id_mm'])
        t = stock['length_mm']
        return Op('waterjet_blank', 'waterjet_usd_per_hour', 'machining',
                  lambda b: kesim / waterjet_mm_per_min(t, b) / 60.0, setups=1,
                  removed_mm3=stock['purchased_volume_mm3']
                  - stock['blank_volume_mm3'],
                  detail={'cut_length_mm': kesim, 'thickness_mm': t})
    alan = _cyl(stock['od_mm'], stock['id_mm'], 1.0)
    return Op('saw_to_length', 'manual_shop_usd_per_hour', 'machining',
              lambda b: alan / (b('saw_304_mm2_per_min')
                                * _speed(family, key)) / 60.0,
              detail={'cut_area_mm2': alan})


def machined_ops(stock, unit_volume, family, key, id_mm, finish_area,
                 holes=(), grooves=()):
    """Kütükten bitmiş parçaya işlemler. Kaldırılan hacimlerin toplamı
    satın alınan hacim ile parça hacminin farkına eşittir (torna kabası
    kalanı alır)."""
    ops = [_cut_blank(stock, key, family)]
    L = stock['length_mm']
    kalan = stock['blank_volume_mm3'] - unit_volume
    if stock['id_mm'] == 0.0 and id_mm > 0.0 and family == 'metal':
        d = min(max(id_mm - mr.CLEANUP_ON_DIAMETER_MM, id_mm / 2.0),
                mr.DRILL_304_MM[-1][0])
        v = _cyl(d, 0.0, L)
        kalan -= v
        ops.append(Op('drill_core', 'lathe_usd_per_hour', 'machining',
                      lambda b: drill_minutes(d, L, key, b) / 60.0
                      / b('in_cut_fraction'), removed_mm3=v,
                      detail={'diameter_mm': d, 'depth_mm': L}))
    delik = sum(_cyl(d, 0.0, u) * n for d, u, n in holes)
    oluk = sum(_groove_volume(g) for g in grooves)
    kaba = kalan - delik - oluk
    if kaba < -1e-6 * unit_volume:
        raise PlanError('stock_smaller_than_part',
                        'the selected stock does not contain the part')
    # Bir yüz ve kavrama tarafı ayrı bağlanır: dönel parça iki bağlama ister;
    # yüzleri haddeden kalan ince diskte yalnız çevre tornalanır.
    dolu = stock['id_mm'] == 0.0 and id_mm > 0.0 and family != 'metal'
    ops.append(Op('turn_rough', 'lathe_usd_per_hour', 'machining',
                  _rough(family, key, max(kaba, 0.0)),
                  setups=1 if stock.get('as_rolled_faces') else 2,
                  removed_mm3=max(kaba, 0.0),
                  detail={'note': 'the bore starts from a pilot drill in the '
                          'same set-up, counted at the turning rate'}
                  if dolu else {}))
    ops.append(Op('turn_finish', 'lathe_usd_per_hour', 'machining',
                  _finish(family, key, finish_area),
                  detail={'area_mm2': finish_area,
                          'note': 'finishing skin is counted in turn_rough'}))
    for g in grooves:
        x0, r0, x1, r1 = g['rect'].bounds
        alan = 2.0 * math.pi * (r0 + r1) / 2.0 * (
            (r1 - r0) + 2.0 * (x1 - x0) if g['type'] == 'face'
            else (x1 - x0) + 2.0 * (r1 - r0))
        ops.append(Op('turn_seal_groove', 'lathe_usd_per_hour', 'machining',
                      _finish(family, key, alan),
                      removed_mm3=_groove_volume(g),
                      detail={'seal': g['feature'], 'form': g['type']}))
    if holes:
        ops.append(Op('drill_holes', 'mill_usd_per_hour', 'machining',
                      lambda b: sum(n * drill_minutes(d, u, key, b)
                                    for d, u, n in holes) / 60.0
                      / b('in_cut_fraction'), setups=1, removed_mm3=delik,
                      detail={'holes': [{'diameter_mm': d, 'depth_mm': u,
                                         'count': n} for d, u, n in holes]}))
    return ops


def _stock_record(s, density, quantity):
    kg = s['purchased_volume_mm3'] * density * 1e-9
    return dict(s, quantity=quantity, unit_mass_kg=kg,
                mass_kg=kg * quantity)


def _tolerances(t, env, m, denetim):
    from hrma.data.seal_tables import FACE_GLAND_FINISH_RMS
    from hrma.export.assembly_mates import general_tolerance_mm
    ozel = []
    for g in m.grooves:
        x0, _r0, x1, _r1 = g['rect'].bounds
        k = denetim.get(g['feature']) or {}     # part_seals'in seçtiği oluk
        ozel.append({
            'feature': f'seal groove {g["feature"]}',
            'nominal_depth_mm': x1 - x0,
            'nominal_width_mm': k.get('groove_width_mm'),
            'tolerance_mm': k.get('groove_depth_tolerance_mm'),
            'source': 'hrma.analysis.part_seals (NASA SP-125 Table 9-5, '
                      'SP-8119 Table V)'})
    conta = bool(ozel) or 'GASKET_SEAT' in (m.record.get('face_tags') or {})
    t.tolerance = {
        'general_class': 'ISO 2768-1 class m',
        'outer_diameter_mm': general_tolerance_mm(env['od_mm']),
        'length_mm': general_tolerance_mm(env['length_mm']),
        'special': ozel, 'source': 'hrma.export.assembly_mates'}
    t.surface = {'ra_um': mr.GENERAL_RA_UM, 'sealing_face_rms_uin':
                 FACE_GLAND_FINISH_RMS if conta else None}


def _weld_hours_from_kg(book):
    """Ölçüsü yayımlanmayan dikiş: kullanıcı kaynak metalini [kg] verirse süre
    öbür dikişlerle aynı bağıntıdan çıkar."""
    return book('weld_volume_not_published') / (
        book('tig_deposit_kg_per_h') * book('tig_duty_cycle'))


def _plan_metal(t, m, key, density, unit_volume):
    kesit = m.section
    x0, r0, x1, r1 = kesit.bounds
    od, idi, L = 2.0 * r1, 2.0 * r0, x1 - x0
    rol = m.record.get('role')
    duz = not m.grooves and \
        abs(kesit.area - (x1 - x0) * (r1 - r0)) < 1e-9 * kesit.area
    kinds = {'flange': ('plate',),          # halka levhadan: çubuk dilimi değil
             'case': ('hollow_bar', 'pipe', 'round_bar')}.get(rol)
    sec = stock_options(od, idi, L, flat=duz, kinds=kinds)
    if not sec:
        raise PlanError('stock_not_found',
                        f'no listed stock covers OD {od:.1f} x ID {idi:.1f} x '
                        f'{L:.1f} mm')
    s = sec[0]
    t.route = {'plate': 'plate_ring_turned' if idi else 'plate_disc_turned',
               'round_bar': 'turned_from_bar'}.get(s['kind'],
                                                   'turned_from_tube')
    t.stock = _stock_record(s, density, t.quantity)
    say = {}
    for h in m.holes:
        if not h.axial or h.inner_d:
            raise PlanError('hole_type_not_planned',
                            f'{h.circuit}: only straight axial holes are '
                            'planned')
        k = (round(h.d, 9), round(h.x1 - h.x0, 9))
        say[k] = say.get(k, 0) + 1
    delikler = [(d, u, n) for (d, u), n in sorted(say.items())]
    t.ops = machined_ops(s, unit_volume, 'metal', key, idi,
                         _lateral_area(kesit, s.get('as_rolled_faces')),
                         delikler, m.grooves)
    t.material_rate, t.material_qty = _metal_rate(key), t.stock['mass_kg']
    if rol == 'case' or (idi and L > idi):
        oran = L / idi
        sinif = next((k for k, v in mr.BORING_OVERHANG.items() if oran <= v),
                     None)
        if sinif != 'steel':
            t.flags.append({'code': 'long_bore', 'severity': 'warning',
                            'length_to_bore': oran, 'boring_bar': sinif,
                            'note': 'even a bar as thick as the bore exceeds '
                                    'the 4 x D limit of a steel boring bar'})
    if rol == 'case':
        yakin = pipe_near_miss(od, idi, L)
        if yakin:
            t.flags.append(dict(yakin, code='standard_pipe_close',
                                severity='info',
                                note='a standard pipe is within the clean-up '
                                     'allowance of the drawn tube; taking its '
                                     'sizes as the design removes the bore '
                                     'work',
                                saved_stock_kg=t.stock['mass_kg']
                                - yakin['volume_mm3'] * density * 1e-9))
    if m.joins or m.welded_to or m.record.get('joint_method'):
        yuz = (m.record.get('face_tags') or {}).get('GASKET_SEAT')
        if yuz and rol == 'flange' and m.record.get('joins'):
            alan = math.pi * (r1 * r1 - r0 * r0)
            t.ops.append(Op('face_after_weld', 'lathe_usd_per_hour',
                            'machining', _finish('metal', key, alan), setups=1,
                            detail={'area_mm2': alan, 'note': 'sealing face '
                                    'is finished after welding'}))
    for es in m.welded_to:
        t.ops.append(Op('weld_not_sized', 'manual_shop_usd_per_hour',
                        'welding', _weld_hours_from_kg,
                        detail={'with': es}))
        t.inspection.append(f'penetrant test of the weld to {es}')
    if rol == 'injector_plate':
        t.ops.append(Op('deburr_and_flow_check', 'labor_usd_per_hour',
                        'testing', _missing_run('injector_flow_test_h'),
                        detail={'note': 'inlet burrs change the discharge '
                                'coefficient (NASA SP-8089)'}))
        t.inspection.append('water flow test of every orifice (NASA SP-8089)')


def _metal_rate(key):
    from hrma.engines.solid_rocket_engine import SOLID_CASE_COST_FAMILY
    aile = SOLID_CASE_COST_FAMILY.get(key)
    return f'{aile}_usd_per_kg' if f'{aile}_usd_per_kg' in mr.RATES else None


def _plan_graphite(t, m, density, unit_volume):
    x0, r0, x1, r1 = m.section.bounds
    sec = stock_options(2 * r1, 2 * r0, x1 - x0, kinds=('round_bar',))
    if not sec:
        raise PlanError('stock_not_found', 'graphite rod diameter not listed')
    t.route = 'turned_from_graphite_rod'
    t.stock = _stock_record(sec[0], density, t.quantity)
    t.ops = machined_ops(sec[0], unit_volume, 'graphite', 'graphite', 2 * r0,
                         _lateral_area(m.section))
    t.material_rate, t.material_qty = 'graphite_usd_per_kg', \
        t.stock['mass_kg']
    t.inspection.append('visual check for chips and cracks; keep dry')


def _plan_phenolic(t, m, density, unit_volume):
    x0, r0, x1, r1 = m.section.bounds
    pay, yuz = mr.CLEANUP_ON_DIAMETER_MM, mr.CLEANUP_PER_FACE_MM
    od, idi, L = 2 * r1 + pay, max(0.0, 2 * r0 - pay), x1 - x0 + 2 * yuz
    s = {'kind': 'wrapped_billet', 'od_mm': od, 'id_mm': idi, 'length_mm': L,
         'designation': f'tape wrapped billet {od:.0f} x {idi:.0f} x '
                        f'{L:.0f} mm on a {idi:.0f} mm mandrel',
         'blank_volume_mm3': _cyl(od, idi, L),
         'purchased_volume_mm3': _cyl(od, idi, L),
         'source': 'NASA SP-8115 (1975) pp. 58-59, tape wrapping'}
    t.route = 'tape_wrapped_and_turned'
    t.stock = _stock_record(s, density, t.quantity)
    # SP-8115 s. 59: boğaz yaklaşımı ve boğaz hidroklav, izolatör ve çıkış
    # astarı otoklav.
    sicak = 'insulator' not in m.name and any(
        k in m.name for k in ('entry', 'throat'))
    kur = 'hydroclave' if sicak else 'autoclave'
    c = mr.PHENOLIC_CURE[kur]
    kg = t.stock['mass_kg']
    t.ops = [
        Op('tape_wrap_and_debulk', 'labor_usd_per_hour', 'casting',
           lambda b: b('tape_wrap_cure_h_per_kg') * kg,
           detail={'mandrel_diameter_mm': idi}),
        Op(f'{kur}_cure', 'cure_equipment_usd_per_hour', 'curing',
           lambda b: 0.0,
           elapsed_h=lambda b: c['dwell_h'],
           detail=dict(c, source=mr.PHENOLIC_CURE['source'])),
        Op('turn_rough', 'lathe_usd_per_hour', 'machining',
           _rough('phenolic', None, s['blank_volume_mm3'] - unit_volume),
           setups=2, removed_mm3=s['blank_volume_mm3'] - unit_volume),
        Op('turn_finish', 'lathe_usd_per_hour', 'machining',
           _finish('phenolic', None, _lateral_area(m.section)),
           detail={'area_mm2': _lateral_area(m.section)})]
    t.material_rate, t.material_qty = 'phenolic_prepreg_usd_per_kg', kg
    t.inspection += ['tap test or radiography for delamination',
                     'bond gap %.2f-%.2f mm (NASA SP-8115 p. 93)'
                     % mr.THERMAL_BOND_GAP_MM]


# ---------------------------------------------------------------------------
# Kaynak, bağlantı elemanı, conta
# ---------------------------------------------------------------------------
_FILLER = {'ss_304': 'filler_308l_usd_per_kg'}


def _plan_weld(t, key):
    kg = t.mass_kg
    t.route = 'hand_tig'
    t.ops = [Op('tig_weld', 'manual_shop_usd_per_hour', 'welding',
                lambda b: kg / (b('tig_deposit_kg_per_h')
                                * b('tig_duty_cycle')), setups=1,
                detail={'deposit_kg': kg}),
             Op('penetrant_test', 'ndt_usd_per_hour', 'testing',
                lambda b: b('penetrant_dwell_h'))]
    t.material_rate = _FILLER.get(key, f'filler for {key}')
    t.material_qty = kg
    t.stock = {'kind': 'filler_rod', 'designation': 'ER308L TIG rod'
               if key in _FILLER else f'filler for {key}', 'mass_kg': None,
               'quantity': 1, 'source': 'AWS A5.9 class for 304 base metal'}
    t.inspection.append('penetrant test (ASME BPVC V Article 6)')


def _plan_fastener(t, m):
    satir = {'hex_nut': 'nut_usd_per_kg', 'washer': 'washer_usd_per_kg'}.get(
        m.family)
    if satir is None:
        sinif = m.record.get('property_class')
        satir = f'bolt_{sinif}_usd_per_kg'
    geo = m.record['geometry']
    t.route = 'purchased'
    t.stock = {'kind': 'purchased', 'quantity': t.quantity,
               'designation': geo.get('designation') or geo['standard'],
               'mass_kg': t.mass_kg, 'source': str(geo['standard'])}
    t.material_rate, t.material_qty = satir, t.mass_kg
    t.inspection.append('check marking and certificate')


def oring_size(section_mm, inner_diameter_mm):
    """En yakın AS568 ölçüsü: ``(gösterim, serbest iç çap mm, uzama %)``."""
    kes = min(mr.AS568_ID_IN, key=lambda k: abs(k * mr.IN - section_mm))
    if abs(kes * mr.IN - section_mm) > 0.05:
        raise PlanError('oring_section_not_listed',
                        f'no AS568 section near {section_mm:.3f} mm')
    ilk, icler = mr.AS568_ID_IN[kes]
    k = min(range(len(icler)),
            key=lambda j: abs(icler[j] * mr.IN - inner_diameter_mm))
    serbest = icler[k] * mr.IN
    return (f'AS568-{ilk + k:03d}', serbest,
            100.0 * (inner_diameter_mm / serbest - 1.0))


def _plan_oring(t, m):
    kes = m.seal_section_mm
    if kes is None:
        raise PlanError('oring_section_missing',
                        'the seal record carries no free section diameter')
    ad, serbest, uzama = oring_size(kes, 2.0 * m.section.bounds[1])
    bil = (m.record.get('material') or {}).get('compound')
    t.route = 'purchased'
    t.material = bil
    t.stock = {'kind': 'purchased', 'designation': f'{ad} {bil}',
               'quantity': t.quantity, 'free_inner_diameter_mm': serbest,
               'installed_stretch_pct': uzama, 'mass_kg': None,
               'source': mr.AS568_SOURCE}
    t.material_rate = 'fkm_oring_usd_each' if bil == 'fluorocarbon' \
        else f'o-ring price for {bil}'
    t.material_qty = t.quantity


# ---------------------------------------------------------------------------
# Yakıt
# ---------------------------------------------------------------------------
def port_cores(m):
    """Yakıt bloğunun port kalıpları: ``[(çevrel çap mm, dairesel mi)]``."""
    if m.yz_section is None:
        d = 2.0 * m.section.bounds[1]
        return [(d, True)] if d > 0.0 else []
    out = []
    from shapely.geometry import Polygon
    for h in m.yz_section.interiors:
        p = Polygon(h)
        cy, cz = p.centroid.x, p.centroid.y
        r = max(math.hypot(y - cy, z - cz) for y, z in h.coords)
        out.append((2.0 * r, abs(p.area / (math.pi * r * r) - 1.0) < 0.01))
    return out


def port_core_areas_mm2(m):
    """Port kalıplarının kesit alanları [mm²]; sıra :func:`port_cores` ile
    aynıdır."""
    if m.yz_section is None:
        return [math.pi * d * d / 4.0 for d, _c in port_cores(m)]
    from shapely.geometry import Polygon
    return [Polygon(h).area for h in m.yz_section.interiors]


FUEL_ROUTES = {'htpb': 'cast_and_cure', 'paraffin': 'cast_and_solidify',
               'abs': 'printed', 'pla': 'printed',
               'pe': 'machined_from_rod', 'pmma': 'machined_from_rod'}


def _plan_fuel(t, m, key, density, unit_volume):
    yol = FUEL_ROUTES.get(key)
    if yol is None:
        raise PlanError('fuel_route_unknown', f'no recipe for fuel {key!r}')
    x0, _r, x1, r1 = m.section.bounds
    od, L = 2.0 * r1, x1 - x0
    cekirdek = port_cores(m)
    t.route, t.material_rate = yol, f'{key}_usd_per_kg'
    pay = mr.CAST_TRIM_PER_END_MM
    ortak = {'fuel': key, 'outer_diameter_mm': od, 'length_mm': L,
             'ports': [{'core_diameter_mm': d, 'circular': c}
                       for d, c in cekirdek]}
    kalip = []
    if yol == 'machined_from_rod':
        if any(not c for _d, c in cekirdek):
            raise PlanError('port_shape_not_machinable',
                            'a non-circular port cannot be bored from rod')
        sec = stock_options(od, 0.0, L, kinds=('round_bar',))
        if not sec:
            raise PlanError('stock_not_found', 'fuel rod diameter not listed')
        t.stock = _stock_record(sec[0], density, t.quantity)
        alan = math.pi * (od + sum(d for d, _c in cekirdek)) * L \
            + 2.0 * unit_volume / L
        t.ops = machined_ops(sec[0], unit_volume, key, key, 0.0, alan)
        t.recipe = dict(ortak, method=yol)
        t.material_qty = t.stock['mass_kg']
        return kalip
    dokum = unit_volume * (L + 2.0 * pay) / L
    if yol == 'printed':
        dokum = unit_volume
    t.stock = _stock_record({
        'kind': 'printed' if yol == 'printed' else 'cast_blank',
        'designation': 'filament' if yol == 'printed' else
        f'casting {od:.0f} mm x {L + 2 * pay:.0f} mm', 'od_mm': od,
        'id_mm': cekirdek[0][0] if len(cekirdek) == 1 else None,
        'length_mm': L if yol == 'printed' else L + 2.0 * pay,
        'blank_volume_mm3': dokum, 'purchased_volume_mm3': dokum,
        'source': 'finished size plus trim'}, density, t.quantity)
    t.material_qty = t.stock['mass_kg']
    n = t.quantity
    if yol == 'printed':
        t.ops = [Op('fdm_print', 'fdm_usd_per_hour', 'casting',
                    lambda b: dokum / b('fdm_flow_mm3_per_s') / 3600.0,
                    detail={'volume_mm3': dokum})]
        t.recipe = dict(ortak, method=yol,
                        note='flow limit of a 0.4 mm hot end; print height '
                             f'{L:.0f} mm needs a machine that tall or a '
                             'bonded stack')
        return kalip
    kes = Op('trim_ends', 'labor_usd_per_hour', 'casting',
             _covered_by('fuel_batch_h'), removed_mm3=dokum - unit_volume,
             detail={'trim_per_end_mm': pay})
    parti = Op('mix_deaerate_cast' if key == 'htpb' else 'melt_and_cast',
               'labor_usd_per_hour', 'propellant_mixing',
               _missing_run('fuel_batch_h'),
               detail={'batch_kg': t.stock['mass_kg']})
    if key == 'htpb':
        t.ops = [parti, Op('oven_cure', 'cure_equipment_usd_per_hour',
                           'curing', lambda b: 0.0,
                           elapsed_h=lambda b: b('fuel_cure_dwell_h'),
                           detail=dict(mr.BINDER_CURE, note='unattended; '
                                       'dwell time from the binder data '
                                       'sheet')), kes]
        kalip_ic = od
        t.recipe = dict(ortak, method=yol, mould_bore_mm=kalip_ic,
                        steps=['weigh', 'mix', 'de-aerate under vacuum',
                               'cast into the mould around the core',
                               'oven cure', 'draw the core', 'trim ends',
                               'inspect'],
                        cure=mr.BINDER_CURE, shrinkage=None,
                        note='cure shrinkage and core taper come from trial '
                             'castings (NASA SP-8075 sec. 3.2.1.2)')
    else:
        s = mr.rate('paraffin_shrinkage')['value']
        kalip_ic = od / (1.0 - s) ** (1.0 / 3.0)
        ic = cekirdek[0][0] if len(cekirdek) == 1 else None
        et = min((od - d) / 2.0 for d, _c in cekirdek) \
            if len(cekirdek) == 1 else None
        donen = len(cekirdek) == 1 and cekirdek[0][1]
        t.ops = [parti, kes]
        t.recipe = dict(
            ortak, method='centrifugal' if donen else 'core_casting',
            mould_bore_mm=kalip_ic, volume_shrinkage=s,
            liquid_volume_mm3=dokum / (1.0 - s),
            steps=['melt', 'pour in several layers',
                   'spin until solid' if donen else 'cool around the core',
                   'cool', 'demould', 'trim ends', 'inspect'])
        if donen:
            t.recipe.update(
                spin_rpm=30.0 / math.pi * math.sqrt(
                    mr.rate('paraffin_spin_accel_m_s2')['value']
                    / (ic / 2000.0)),
                solidification_s=et / mr.rate(
                    'paraffin_solidification_mm_per_s')['value'])
    # Kalıp takımı: gövde + (santrifüjde yok) port çekirdekleri.
    kalip.append(('fuel mould tube', kalip_ic, None, L + 2 * pay, 'ss_304'))
    if t.recipe['method'] != 'centrifugal':
        for k, ((d, c), a) in enumerate(zip(cekirdek,
                                            port_core_areas_mm2(m)), 1):
            kalip.append((f'port core {k}', None, d, L + 2 * pay,
                          'aluminum_6061') + (() if c else (a,)))
    t.recipe['parts_per_mould'] = n
    return kalip


def _tooling(kalip):
    """Kalıp takımı satırları (bir kerelik)."""
    from hrma.data.materials_db import get_material
    out = []
    for ad, ic, dis, L, key, *kesit in kalip:
        ro = float(get_material(key)['density'])
        t = Takeoff(id=f'tool:{ad.replace(" ", "_")}', name=ad,
                    category='tooling', quantity=1, material=key)
        try:
            if ic is not None:      # gövde: dış yüz stokta kaldığı gibi
                sec = [s for s in stock_options(ic + 2.0 * mr.
                                                CLEANUP_ON_DIAMETER_MM, ic, L,
                                                kinds=('hollow_bar', 'pipe'))]
                if not sec:
                    raise PlanError('stock_not_found', 'mould tube size')
                s = sec[0]
                hacim = _cyl(s['od_mm'], ic, L)
                alan = math.pi * ic * L
                t.envelope = {'od_mm': s['od_mm'], 'id_mm': ic,
                              'length_mm': L}
            else:
                sec = stock_options(dis, 0.0, L, kinds=('round_bar',))
                if not sec:
                    raise PlanError('stock_not_found', 'core bar size')
                s = sec[0]
                hacim = _cyl(dis, 0.0, L)
                alan = math.pi * dis * L
                t.envelope = {'od_mm': dis, 'id_mm': 0.0, 'length_mm': L}
                if kesit:
                    # Vagon dilimi ve D portu tornalanmaz: kütük çevrel
                    # daireden, kütle kendi kesitinden; freze hızının
                    # kaynağı yok, fiyat yazılmaz.
                    hacim = kesit[0] * L
                    t.stock = _stock_record(s, ro, 1)
                    t.mass_kg, t.volume_mm3 = hacim * ro * 1e-9, hacim
                    t.route = 'milled_tooling'
                    t.material_rate = _metal_rate(key)
                    t.material_qty = t.stock['mass_kg']
                    raise PlanError(
                        'shaped_core_milling_rate_missing',
                        'this port is not round: the core is milled to its '
                        'section and no milling rate has a source')
            t.stock = _stock_record(s, ro, 1)
            t.mass_kg, t.volume_mm3 = hacim * ro * 1e-9, hacim
            t.ops = machined_ops(s, hacim, 'metal', key, ic or 0.0, alan)
            t.route = 'turned_tooling'
            t.material_rate = _metal_rate(key)
            t.material_qty = t.stock['mass_kg']
        except PlanError as e:
            t.reason, t.message = e.code, str(e)
        out.append(t)
    return out


# ---------------------------------------------------------------------------
# Motorun tümü
# ---------------------------------------------------------------------------
_KATEGORI = {'thermal': 'insulation', 'propellant': 'propellant',
             'fastener': 'hardware', 'seal': 'hardware'}
_ROL_KATEGORI = {'nozzle_housing': 'nozzle', 'throat_insert': 'nozzle',
                 'injector_plate': 'injector', 'manifold': 'injector',
                 'feed': 'injector'}


def _category(m):
    return _KATEGORI.get(m.cls) or _ROL_KATEGORI.get(
        m.record.get('role'), 'case_materials')


def _material_family(record):
    """``('metal', anahtar)``, ``('graphite', ..)``, ``('phenolic', ..)``."""
    mal = record.get('material')
    ad = mal.get('key') if isinstance(mal, dict) else None
    if not isinstance(ad, str) or not ad:
        raise PlanError('material_missing', f'part {record.get("id")} has no '
                        'material key')
    from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
    for k, r in ABLATIVE_MATERIALS.items():
        if ad in (k, r['name']) and 'phenolic' in k:
            return 'phenolic', k
    from hrma.data.materials_db import canonical_name
    kan = canonical_name(ad)
    if kan is None:
        raise PlanError('material_unknown', f'{ad!r} is not in materials_db')
    return ('graphite', kan) if 'graphite' in kan else ('metal', kan)


def _plan_part(m, kutle, aciklar, denetim):
    k = kutle['parts'][m.id]
    mal = m.record.get('material')
    t = Takeoff(id=m.id, name=m.name, category=_category(m), quantity=m.count,
                material=mal.get('key') if isinstance(mal, dict) else None,
                mass_kg=k['mass_kg'], volume_mm3=k['volume_mm3'])
    kalip = []
    try:
        birim, ro = k['volume_mm3'] / m.count, k['density_kg_m3']
        if m.section is not None and m.family is None:
            x0, r0, x1, r1 = m.section.bounds
            t.envelope = {'od_mm': 2 * r1, 'id_mm': 2 * r0,
                          'length_mm': x1 - x0}
        if m.is_seal:
            _plan_oring(t, m)
        elif m.family is not None:
            _plan_fastener(t, m)
        elif ro is None:
            raise PlanError('density_missing',
                            f'no density for part {m.id}')
        elif m.cls == 'propellant':
            kalip = _plan_fuel(t, m, t.material, ro, birim)
        elif m.kind == 'weld_bead':
            _plan_weld(t, _material_family(m.record)[1])
        elif m.section is None or m.radial is not None or m.channels:
            raise PlanError('geometry_not_planned',
                            f'{m.kind} parts have no route here')
        else:
            aile, key = _material_family(m.record)
            if aile == 'phenolic':
                _plan_phenolic(t, m, ro, birim)
            elif aile == 'graphite':
                _plan_graphite(t, m, ro, birim)
            else:
                _plan_metal(t, m, key, ro, birim)
            _tolerances(t, t.envelope, m, denetim)
    except PlanError as e:
        t.reason, t.message, t.ops = e.code, str(e), []
    t.flags += aciklar.get(m.id, [])
    return t, kalip


def _add_fits(parca, mates):
    """Montajın geçme kararları: kayan yüzde H8/f7 boşluğu, yapıştırılan
    ısıl parçada SP-8115 yapıştırma boşluğu. Çizimde iki çap eşittir; boşluk
    atölyeye bu satırla gider."""
    kayit = {t.id: t for t in parca}
    for m in mates:
        g = m.get('fit')
        if m['kind'] != 'radial_fit' or not g:
            continue
        a, b = kayit.get(m['a']), kayit.get(m['b'])
        if a is None or b is None or 'hand_tig' in (a.route, b.route):
            continue
        ortak = {'nominal_diameter_mm': 2.0 * m['r_mm'][0],
                 'drawn_clearance_mm': 2.0 * m['gap_nominal_mm']}
        if g['class']:
            ek = {'fit': g['class'], 'diametral_clearance_mm': [
                g['min_diametral_clearance_mm'],
                g['max_diametral_clearance_mm']],
                'source': 'hrma.export.assembly_mates (ISO 286-1)'}
        else:
            ek = {'fit': 'bond line', 'radial_gap_mm':
                  list(mr.THERMAL_BOND_GAP_MM),
                  'source': 'NASA SP-8115 (1975) p. 93'}
        for u, v in ((a, b), (b, a)):
            if u.reason is None:
                u.tolerance = u.tolerance or {'special': []}
                u.tolerance['special'].append(
                    dict(ortak, **ek, feature=f'fit with {v.id}'))


def _weld_flags(modeller, parca):
    """Köşe dikişinin bacağı, dikildiği borunun etinden kalınsa işaret:
    dikiş ince cidarı eritir ve deliği çeker."""
    for t in parca:
        m = modeller[t.id]
        bacak = (m.record.get('dims') or {}).get('leg_mm')
        bacak = bacak.get('value') if isinstance(bacak, dict) else bacak
        if m.kind != 'weld_bead' or not bacak:
            continue
        for i in m.joins:
            b = modeller.get(i)
            if b is None or b.record.get('role') != 'case':
                continue
            _x0, r0, _x1, r1 = b.section.bounds
            if bacak > r1 - r0:
                t.flags.append({
                    'code': 'weld_leg_thicker_than_wall',
                    'severity': 'warning', 'leg_mm': bacak,
                    'wall_mm': r1 - r0, 'tube': i,
                    'note': 'the fillet leg is larger than the tube wall; '
                            'expect bore shrinkage, finish the bore after '
                            'welding'})


def _open_decisions(plan, kutle):
    """Tasarımın bilinen açık kararları, parça kimliğine göre."""
    out = {}
    for p in plan.get('parts') or ():
        g = p.get('safety') or {}
        if g.get('ok') is False:
            out.setdefault(p['id'], []).append({
                'code': 'strength_not_met', 'severity': 'critical',
                'safety_factor': g.get('safety_factor'),
                'target': g.get('target_safety_factor'),
                'note': 'priced as drawn; the design is still open'})
    h = (plan.get('checks') or {}).get('H11') or {}
    if h.get('verdict') == 'FAIL':
        for p in plan['parts']:
            if p.get('role') == 'throat_insert':
                out.setdefault(p['id'], []).append({
                    'code': 'strength_not_met', 'severity': 'critical',
                    'safety_factor': h.get('safety_factor'),
                    'target': h.get('required_safety_factor'),
                    'note': 'priced as drawn; the design is still open'})
    bos = kutle.get('empty') or {}
    fl = [p['id'] for p in plan.get('parts') or ()
          if p.get('role') == 'flange' and p.get('class') ==
          'pressure_boundary' and p['id'] in kutle['parts']]
    kg = {i: kutle['parts'][i]['mass_kg'] for i in fl}
    if bos.get('mass_kg') and all(kg.values()) and kg:
        top = sum(kg.values())
        # Gövde borusundan ağır flanş takımı: atölyenin ilk soracağı şey.
        boru = sum(kutle['parts'][p['id']]['mass_kg'] or 0.0
                   for p in plan['parts'] if p.get('role') == 'case'
                   and p['id'] in kutle['parts'])
        if top > boru:
            for i in fl:
                out.setdefault(i, []).append({
                    'code': 'flange_set_heavier_than_case',
                    'severity': 'warning', 'flange_set_kg': top,
                    'case_tube_kg': boru,
                    'share_of_empty_mass': top / bos['mass_kg'],
                    'note': 'flange factor = max(user target, pressure rule '
                            'factor); the two are not multiplied'})
    return out


def _wetted(modeller):
    """Oksitleyiciyle ıslanan parçalar: plakanın kendisi ve plakanın yanma
    odası yüzünden önce (x ekseninde yukarı akışta) kalan her parça."""
    plaka = [m for m in modeller.values()
             if m.record.get('role') == 'injector_plate']
    if not plaka:
        return None
    x = min(m.x_range[0] for m in plaka)
    return {m.id for m in modeller.values() if m.cls != 'fastener' and (
        m in plaka or m.x_range[1] <= x + 1e-6)}


@dataclass
class MotorTakeoff:
    parts: list
    tooling: list
    shop: list                      # motor düzeyi işler (Takeoff, id=None)
    models: dict
    mass: dict
    bom: dict
    sequence: dict
    plan: dict
    missing_parts: list
    rejected_parts: list
    proof: dict


def take_off(plan, motor_data=None):
    """Hız ve fiyattan bağımsız döküm. ``plan``: ``size_full_motor`` çıktısı.
    Montaj kurulamazsa ``PlanError`` / ``AssemblyError``."""
    from hrma.export.assembly_bom import bill_of_materials
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_mates import find_mates
    from hrma.export.assembly_model import build_models
    from hrma.export.assembly_sequence import plan_sequence
    if not isinstance(plan, dict) or not plan.get('parts'):
        raise PlanError('part_list_missing',
                        'the assembly plan carries no parts')
    if plan.get('motor_type') not in (None, 'hybrid'):
        raise PlanError('motor_type_not_hybrid',
                        f'motor type {plan.get("motor_type")!r}')
    modeller = build_models(plan, drop_invalid=True)
    if not modeller:
        raise PlanError('part_list_missing', 'no part record could be read')
    kutle = mass_properties(modeller, 'hybrid', motor_data)
    liste = bill_of_materials(modeller, kutle,
                              not_modelled=plan.get('not_modelled'))
    esler = find_mates(modeller)['mates']
    sira = plan_sequence(modeller, esler)
    acik = _open_decisions(plan, kutle)
    parca, takim = [], []
    for m in modeller.values():
        t, kalip = _plan_part(m, kutle, acik, plan.get('checks') or {})
        parca.append(t)
        takim += kalip
    _add_fits(parca, esler)
    _weld_flags(modeller, parca)
    islak = _wetted(modeller)
    for t in parca:
        t.oxidizer_wetted = bool(islak and t.id in islak)
    return MotorTakeoff(
        parts=parca, tooling=_tooling(takim),
        shop=_shop_work(modeller, sira, parca, islak), models=modeller,
        mass=kutle, bom=liste, sequence=sira, plan=plan,
        missing_parts=liste['missing'], rejected_parts=modeller.rejected,
        proof=_proof(plan, parca))


def _shop_work(modeller, sira, parca, islak):
    """Parçaya yazılamayan işler: montaj, temizlik, sınama, ölçü, program."""
    civata = sum(len(h.get('instances') or ()) for s in sira.get('steps', ())
                 if s['action'] == 'fit_nuts' for h in s['moves'])
    if not civata:
        civata = sum(m.count for m in modeller.values()
                     if m.family in ('hex_bolt', 'socket_screw'))
    n = len(islak or ())

    def is_(ad, op, **ek):
        return Takeoff(id=f'motor:{ad}', name=ad.replace('_', ' '),
                       category='shop', quantity=1, ops=[op], route='shop',
                       **ek)
    el = 'labor_usd_per_hour'
    return [
        is_('bolt_tightening', Op(
            'torque_in_cross_pattern', el, 'assembly',
            lambda b: civata * b('bolt_torque_h_each'),
            detail={'bolts': civata})),
        is_('assembly_handling', Op(
            'fit_parts_in_sequence', el, 'assembly',
            _missing_run('assembly_handling_h'),
            detail={'steps': len(sira.get('steps', ()))})),
        is_('oxidizer_cleaning', Op(
            'clean_dry_inspect_bag', el, 'cleaning',
            _missing_run('n2o_clean_h'), detail={'parts': n})),
        is_('dimensional_inspection', Op(
            'measure', el, 'testing', _missing_run('inspection_h'))),
        is_('proof_test', Op(
            'hydrostatic_proof', el, 'testing',
            _missing_run('proof_test_h'))),
        is_('cam_programming', Op(
            'program', el, 'machining', _missing_run('cam_programming_h')))]


def _proof(plan, parca):
    from hrma.analysis.pressure_vessel import AIAA_PROOF_FACTOR
    out = []
    for ad, j in ((plan.get('checks') or {}).get('joints') or {}).items():
        p = j.get('design_pressure_bar')
        if p:
            out.append({'joint': ad, 'design_pressure_bar': p,
                        'proof_pressure_bar': AIAA_PROOF_FACTOR * p,
                        'floor_bar': mr.PROOF_FLOOR_SP8025 * p})
    engel = [t.id for t in parca for f in t.flags
             if f['code'] == 'strength_not_met']
    return {'factor': AIAA_PROOF_FACTOR, 'medium': 'water',
            'joints': out, 'blocked_by': engel,
            'status': 'not_evaluated' if not out else 'ok',
            'source': 'AIAA S-080A-2018 proof factor 1.5; lower limit 1.05 x '
                      'MEOP from NASA SP-8025 (1970) p. 83',
            'note': 'do not proof test before the listed parts meet their '
                    'strength target' if engel else None}


# ---------------------------------------------------------------------------
# Yayım
# ---------------------------------------------------------------------------
def part_hours(t, book):
    """``(işlem satırları, toplam saat ya da None, eksik satır adları)``."""
    satir, top, eksik = [], 0.0, []
    for k, o in enumerate(t.ops, 1):
        try:
            kur, is_ = o.hours(book)
            # Çok adetli parçada bağlama bir kez, işlem her parça içindir.
            is_ *= t.quantity
            top += kur + is_
            durum = {'setup_h': kur, 'run_h': is_, 'hours': kur + is_,
                     'status': 'ok'}
        except RateMissing as e:
            eksik.append(e.name)
            durum = {'setup_h': None, 'run_h': None, 'hours': None,
                     'status': 'not_evaluated', 'missing_rate': e.name}
        try:
            bekleme = o.elapsed_h(book) if o.elapsed_h else None
        except RateMissing:
            bekleme = None              # maliyet satırı eksik adı ayrıca yazar
        satir.append(dict(durum, seq=k, process=o.process,
                          cost_rate=o.rate, category=o.bucket,
                          removed_volume_mm3=o.removed_mm3 * t.quantity,
                          elapsed_h=bekleme, detail=o.detail))
    return satir, (None if eksik or t.reason else top), eksik


def _publish_part(t, book):
    islem, saat, eksik = part_hours(t, book)
    kaldirilan = sum(o['removed_volume_mm3'] for o in islem)
    s = t.stock or {}
    return {
        'id': t.id, 'name': t.name, 'material': t.material,
        'quantity': t.quantity, 'mass_kg': t.mass_kg,
        'volume_mm3': t.volume_mm3, 'envelope_mm': t.envelope,
        'route': t.route, 'stock': t.stock, 'operations': islem,
        'removed_volume_mm3': kaldirilan,
        'stock_to_part_mass_ratio': (s['mass_kg'] / t.mass_kg
                                     if s.get('mass_kg') and t.mass_kg
                                     else None),
        'hours': saat, 'priced_hours': sum(o['hours'] or 0.0 for o in islem),
        'tolerance': t.tolerance, 'surface': t.surface,
        'inspection': t.inspection, 'oxidizer_wetted': t.oxidizer_wetted,
        'flags': t.flags,
        'status': 'rejected' if t.reason else
        ('not_evaluated' if eksik else 'ok'),
        'reason_code': t.reason, 'reason': t.message,
        'missing_rates': sorted(set(eksik))}


def _warnings(tk, satirlar):
    out = []
    for r in satirlar:
        for f in r['flags']:
            out.append({'code': f['code'], 'severity': f['severity'],
                        'params': dict({k: v for k, v in f.items()
                                        if k not in ('code', 'severity',
                                                     'note')}, part=r['id']),
                        'fallback': f'{r["id"]}: ' + (
                            f.get('note') or f['code'].replace('_', ' '))})
        if r['status'] == 'rejected':
            out.append({'code': r['reason_code'], 'severity': 'critical',
                        'params': {'part': r['id']}, 'fallback': r['reason']})
    for p in tk.missing_parts:
        out.append({'code': 'part_not_drawn', 'severity': 'critical',
                    'params': {'part': p['id'],
                               'reason_code': p['reason_code']},
                    'fallback': f'{p["id"]} {p["name"]}: {p["reason"]}'})
    for p in tk.rejected_parts:
        out.append({'code': 'part_record_rejected', 'severity': 'critical',
                    'params': {'part': p['id'], 'reason_code': p.get('code')},
                    'fallback': f'{p["id"]}: {p.get("reason")}'})
    return out


BASIS = ('Take-off from the full hybrid assembly: stock from listed standard '
         'sizes, hours from published cutting data. Operations without a '
         'published time stay empty and are listed.')


def manufacturing_analysis(tk, book=None):
    """``MotorTakeoff`` -> ``manufacturing_analysis`` bloğu."""
    book = book or RateBook()
    satir = [_publish_part(t, book) for t in tk.parts]
    takim = [_publish_part(t, book) for t in tk.tooling]
    isler = [_publish_part(t, book) for t in tk.shop]
    hepsi = satir + takim + isler
    eksik = sorted({e for r in hepsi for e in r['missing_rates']})
    tamam = not (eksik or tk.missing_parts or tk.rejected_parts
                 or any(r['status'] == 'rejected' for r in hepsi))
    yakit = next((t for t in tk.parts if t.recipe), None)
    islak = [r['id'] for r in satir if r['oxidizer_wetted']]
    return {
        'schema': SCHEMA_ID, 'status': 'ok', 'complete': tamam,
        'basis': BASIS, 'source': 'hrma.data.manufacturing_rates',
        'warnings': _warnings(tk, satir),
        'parts': satir,
        'propellant_manufacturing': yakit.recipe if yakit else {
            'status': 'not_evaluated',
            'reason': next((t.message for t in tk.parts
                            if t.category == 'propellant'),
                           'no fuel grain in the part list')},
        'tooling': takim, 'shop_work': isler,
        'assembly_process': {
            'status': 'ok' if tk.sequence.get('ok') else 'not_evaluated',
            'steps': [{'step': s['step'], 'action': s['action'],
                       'parts': [h['part'] for h in s['moves']],
                       'insert_direction': s['insert_direction'],
                       'at_bench': s['at_bench'],
                       'fastening': s.get('fastening')}
                      for s in tk.sequence.get('steps', ())],
            'source': 'hrma.export.assembly_sequence.plan_sequence'},
        'oxidizer_cleaning': {
            'parts': islak,
            'steps': ['degrease', 'rinse', 'dry with oil-free nitrogen',
                      'inspect under white and ultraviolet light',
                      'wipe test', 'cap and bag'],
            'residue_limit_mg_m2':
                mr.OXIDIZER_CLEAN['residue_limit_mg_m2'],
            'compatibility': 'fluorocarbon seals with N2O are not confirmed '
                             'by NASA SP-8119 Table VI; confirm with the '
                             'supplier',
            'source': mr.OXIDIZER_CLEAN['source']},
        'proof_test': tk.proof,
        'missing_parts': tk.missing_parts, 'rejected_parts': tk.rejected_parts,
        'missing_rates': eksik,
        'totals': {
            'part_mass_kg': sum(r['mass_kg'] or 0.0 for r in satir),
            'mass_missing_for': [r['id'] for r in satir
                                 if r['mass_kg'] is None],
            'stock_mass_kg': sum((r['stock'] or {}).get('mass_kg') or 0.0
                                 for r in satir),
            'solid_count': sum(r['quantity'] for r in satir),
            'hours': sum(r['hours'] for r in hepsi) if tamam else None,
            'hours_status': 'ok' if tamam else 'not_evaluated',
            'priced_hours': sum(r['priced_hours'] for r in hepsi)}}


def rejected_block(code, message):
    """İki bloğun ortak adlı ret biçimi."""
    return {'schema': SCHEMA_ID, 'status': 'rejected', 'complete': False,
            'basis': message, 'reason_code': code, 'source': __name__,
            'warnings': [{'code': code, 'severity': 'critical', 'params': {},
                          'fallback': message}], 'parts': []}


__all__ = ['BUCKETS', 'MotorTakeoff', 'Op', 'PlanError', 'RateBook',
           'RateMissing', 'Takeoff', 'check_user_rates', 'drill_minutes',
           'machined_ops', 'manufacturing_analysis', 'oring_size',
           'part_hours', 'pipe_near_miss', 'port_cores', 'rejected_block',
           'stock_options', 'take_off']
