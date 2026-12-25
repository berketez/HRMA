"""Turbopompa beslemeli sıvı motorun kuru kütlesi: kalemlerin toplamı, yayımlanmış motorlarla ayarlı.

    M = c^w(F) · (oda + nozul + turbopompa + hat ve vana + gimbal) + (1 − w(F)) · baş taraf

* Oda ve nozul: CAD'in çizdiği, SP-8087 kanallı cidarı. 3.1.0'da dış kabuk
  kaburgalarla astara bağlı boyutlanınca (``closeout_wall``) çizilen itki
  odası yayımlanana indi (LE-7 597 ⟷ 708 kg, RS-27A 400 ⟷ 331 kg; önce 1015
  ve 1249) ve toplam kalemlerden kurulabildi.
* Turbopompa: NASA SP-8107 (1974) Tablo I, m = a·P^b (karar K3).
* Hat, vana ve gimbal: yayımlanmış kütlelere uyum (``HARDWARE_SOURCE``).
* ``c``: TEK ayar katsayısı, yayımlanmış motorların kuru kütlesinden
  (``item_factor_fit``); motor ailesi dışarıda bırakılarak sınanır. Kalemler
  büyük motorda ortalama fazla verir (RD-253, NK-33), c < 1.
* Baş taraf: CAD'in çizip tarttığı enjektör plakası, kubbe, manifoldlar,
  flanşlar, cıvatalar (``assembly_weights.drawn_head_end_mass``). Küçük
  motorda bir kalemdir. ``c`` ise yayımlanmış motorun BÜTÜNÜNE oturtulur:
  baş taraf, gaz jeneratörü ve öteki parçalar onun içindedir. Bu yüzden baş
  tarafın payı 1 − w'dir; tam ayarda ayrıca eklenmez (çift sayım olurdu).
* ``w(F)``: 0'dan 1'e, ln F'de doğrusal geçiş. Üst uç kalibrasyonun en küçük
  motorudur (HM-7, 62,7 kN): ayar sınandığı bütün motorlarda tamdır. Alt uç
  iki yayımlanmış motordan ölçülür: kalemler + baş taraf HM-7'yi fazla,
  S5.92'yi (19,6 kN) az verir; ln oranı ln F'de doğrusal alınınca toplamın
  yayımlanana eşit olduğu itki alt uçtur (``_blend_thrusts_n``). Onun altında
  kalemlerin yalın toplamı geçerlidir: orada toplam zaten hafiftir, c < 1 ile
  küçültmek güvensiz yönde olurdu. Toplam hiçbir itkide sıçramaz.

Kalemlerden BAĞIMSIZ ikinci yol ``estimate_engine_mass``tır:
M = m_TP(tork) + k·X, X = hacim debisi (NASA TM X-53053 eş. (4.3a), s. 17;
o raporun katsayıları kullanılmaz). Çizilen parçaları okumaz; yanıtta kıyas
olarak durur (``engine_total.relation_check``).

Yayımlanan aralık TAHMİN aralığıdır (yeni bir motorun düşeceği yer),
ortalamanın güven aralığı değildir.

Kapsam: turbopompalı motor. Basınç beslemeli motor sınanmadı; ``not_evaluated``
döner.

SI: W, rpm (devir), m³/s, kg/s, N, kg.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np
from scipy.stats import t as student_t

from hrma.constants import LB_KG

__all__ = ['turbopump_mass', 'turbopump_set_mass', 'chamber_and_hardware_mass', 'estimate_engine_mass',
           'estimate_from_results', 'leave_one_pump_out', 'leave_one_family_out', 'load_records',
           'turbopump_fit', 'TURBOPUMP_POWER_MIN_W', 'TURBOPUMP_POWER_MAX_W', 'SCALING_VARIABLES',
           'TURBOPUMP_BASES', 'TURBOPUMP_BASIS_DEFAULT', 'ENGINE_BASIS_DEFAULT',
           'feed_hardware_mass', 'gimbal_mass', 'leave_one_hardware_out', 'component_estimate',
           'item_factor_fit', 'item_factor_weight', 'leave_one_family_out_items', 'item_total_range', 'calibrated_total',
           'small_engine_exam']

_HP_W = 745.69987158227022                 # tanım (mekanik beygir gücü, 550 ft·lbf/s)
#: Yayımlanan aralığın kapsaması (tasarım seçimi: %90, iki yanlı).
PREDICTION_LEVEL = 0.90
RECORDS_PATH = Path(__file__).resolve().parents[1] / 'data' / 'engine_mass_records.json'

#: Turbopompa ölçekleme kipleri. Tek başına kalem: güç (karar K3, 22 Ara 2026).
TURBOPUMP_BASES = ('power', 'torque')
TURBOPUMP_BASIS_DEFAULT = 'power'
#: Motor TOPLAMI: ön kayıtlı ölçütlerin (OLCUT_EK_1.md) hepsini yalnız tork
#: kipi tuttu. DİKKAT: bu kipte turbopompa payı fazladır, çünkü HRMA 3.0.7'nin
#: oksitleyici pompası devirleri uçmuş motorlardakinin çok altındadır (F-1:
#: 1151 ⟷ 5488 rpm); fazlalığı k dengeler. Devir düzelirse kalibrasyon
#: satırları yeniden ölçülmeli (tools/motor_kutlesi/) ve sınav yinelenmelidir.
ENGINE_BASIS_DEFAULT = 'torque'
TURBOPUMP_SOURCE = {
    'power': 'NASA SP-8107 (1974) Table I, p. 3: log-log least squares m = a*P^b over the 12 gas generator driven '
             'turbopump assemblies; the range is the prediction interval for ONE new pump',
    'torque': 'NASA SP-8107 (1974) Tables I and II, pp. 3-4: log-log least squares m = a*T^b, shaft torque T = sum of '
              'pump power / shaft speed, over the same 12 assemblies; the range is the prediction interval for ONE new '
              'pump'}
HARDWARE_FORM_SOURCE = ('form: NASA TM X-53053 (Verderaime, 1964) Eq. (4.3a), p. 17 (mass proportional to the '
                        'propellant volume flow); coefficient: fitted to the published dry masses in '
                        'hrma/data/engine_mass_records.json')
BELOW_DATA = 'extrapolated below the pump data'
ABOVE_DATA = 'extrapolated above the pump data'

#: 62,7 kN'ın altında toplam verilmez. ÖLÇÜLDÜ: 19,6 kN'lik gaz jeneratörlü
#: S5.92 75 kg'dır (Starsem ST-07 basın dosyası, Şubat 2000, s. 3); doğru
#: orantı oraya uzatılınca motorun yarısından azını verir (bekçi:
#: test_the_relation_really_fails_on_the_published_small_engine). Küçük
#: motorda en az kalınlık ve standart parça ağırlığı baskındır.
SMALL_ENGINE_NOTE = ('extrapolated below that range the relation misses more than half of the published 75 kg of the '
                     '19.6 kN S5.92 engine')

#: İtki odası ve donanımın ölçekleme adayları (ad -> kalibrasyon satırı alanı).
SCALING_VARIABLES = ('volume_flow_m3_s', 'mass_flow_kg_s', 'thrust_vacuum_n')


def _positive(value, name: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number, got {value!r}') from None
    if isinstance(value, bool) or not math.isfinite(v) or v <= 0.0:
        raise ValueError(f'{name} must be finite and positive, got {value!r}')
    return v


@lru_cache(maxsize=1)
def load_records() -> Dict:
    """Yayımlanmış motor, turbopompa ve parça kütleleri (kaynak her satırda)."""
    return json.loads(RECORDS_PATH.read_text(encoding='utf-8'))


# ---------------------------------------------------------------------------
# Turbopompa: SP-8107 uyumu ve tahmin aralığı
# ---------------------------------------------------------------------------
class _LogFit:
    """ln m = a + b·ln x; yeni gözlem için t dağılımlı tahmin aralığı."""

    def __init__(self, size: Sequence[float], mass_kg: Sequence[float]):
        x, y = np.log(np.asarray(size, float)), np.log(np.asarray(mass_kg, float))
        self.n = len(x)
        self.x_mean = float(x.mean())
        self.sxx = float(((x - self.x_mean) ** 2).sum())
        self.b = float(((x - self.x_mean) * (y - y.mean())).sum() / self.sxx)
        self.a = float(y.mean() - self.b * self.x_mean)
        resid = y - (self.a + self.b * x)
        self.s = float(math.sqrt((resid ** 2).sum() / (self.n - 2)))
        self.x_min, self.x_max = float(np.exp(x.min())), float(np.exp(x.max()))

    def predict(self, size: float, level: float = PREDICTION_LEVEL):
        x = math.log(size)
        mid = self.a + self.b * x
        half = (float(student_t.ppf(0.5 + level / 2.0, self.n - 2)) * self.s
                * math.sqrt(1.0 + 1.0 / self.n + (x - self.x_mean) ** 2 / self.sxx))
        return math.exp(mid), math.exp(mid - half), math.exp(mid + half)


def _row_torque(row: Dict, power_w: float) -> float:
    """Mil torku Σ P_i/ω_i [N·m]; pompa gücü basılmamışsa hidrolik güç payı."""
    pumps = row['pumps']
    if len(pumps) == 1:
        share = [1.0]
    elif all(p['power_hp'] for p in pumps):
        total = math.fsum(p['power_hp'] for p in pumps)
        share = [p['power_hp'] / total for p in pumps]
    else:
        hyd = [p['weight_flow_lbm_s'] * p['head_ft'] for p in pumps]
        share = [h / math.fsum(hyd) for h in hyd]
    return math.fsum(f * power_w / (p['speed_rpm'] * math.pi / 30.0) for f, p in zip(share, pumps))


def _pump_rows(in_fit: Optional[bool] = True) -> List[Dict]:
    rows = []
    for r in load_records()['turbopumps']['rows']:
        if in_fit is None or r['in_fit'] is in_fit:
            p = r['weight_lbm'] * r['specific_power_hp_lbm'] * _HP_W
            rows.append(dict(r, mass_kg=r['weight_lbm'] * LB_KG, power_w=p, torque_nm=_row_torque(r, p)))
    return rows


def _size(row: Dict, basis: str) -> float:
    return row['power_w'] if basis == 'power' else row['torque_nm']


def _check_basis(basis: str) -> str:
    if basis not in TURBOPUMP_BASES:
        raise ValueError(f'basis must be one of {TURBOPUMP_BASES}, got {basis!r}')
    return basis


@lru_cache(maxsize=None)
def turbopump_fit(basis: str = TURBOPUMP_BASIS_DEFAULT) -> _LogFit:
    rows = _pump_rows()
    return _LogFit([_size(r, _check_basis(basis)) for r in rows], [r['mass_kg'] for r in rows])


TURBOPUMP_POWER_MIN_W = turbopump_fit('power').x_min
TURBOPUMP_POWER_MAX_W = turbopump_fit('power').x_max


def turbopump_mass(power_w: float, torque_nm: Optional[float] = None, basis: str = TURBOPUMP_BASIS_DEFAULT) -> Dict:
    """Tek turbopompa biriminin kütlesi ve %90 tahmin aralığı."""
    fit = turbopump_fit(basis)
    p = _positive(power_w, 'power_w')
    x = p if basis == 'power' else _positive(torque_nm, 'torque_nm')
    mid, low, high = fit.predict(x)
    side = BELOW_DATA if x < fit.x_min * (1 - 1e-12) else ABOVE_DATA if x > fit.x_max * (1 + 1e-12) else None
    return {'mass_kg': mid, 'low_kg': low, 'high_kg': high, 'power_w': p, 'torque_nm': torque_nm, 'basis': basis,
            'level': PREDICTION_LEVEL, 'extrapolated': side is not None, 'validity': side or 'within the pump data',
            'data_range': [fit.x_min, fit.x_max], 'source': TURBOPUMP_SOURCE[basis]}


def separate_shafts(fuel_type: str) -> bool:
    """LH2'de yakıt ve oksitleyici ayrı turbopompadır; ötekilerde tek birim.

    SP-8107 Tablo I "Arrangement" sütunu: LOX/LH2 J-2 ve SSME "dual turbopump",
    LOX/RP-1 ve N2O4/A-50 motorlarının hepsi tek birim. Genleştiricili RL10 tek
    türbinli ve dişlidir; kural onda kütleyi fazla verebilir.
    """
    return str(fuel_type).strip().lower() in ('lh2', 'h2', 'hydrogen', 'liquid_hydrogen')


def turbopump_set_mass(oxidizer_pump_w: float, fuel_pump_w: float, fuel_type: str, *,
                       oxidizer_pump_rpm: Optional[float] = None, fuel_pump_rpm: Optional[float] = None,
                       basis: str = TURBOPUMP_BASIS_DEFAULT, separate: Optional[bool] = None) -> Dict:
    """Motorun turbopompa takımı. İki birimde uçlar toplanır (tutucu aralık)."""
    po, pf = _positive(oxidizer_pump_w, 'oxidizer_pump_w'), _positive(fuel_pump_w, 'fuel_pump_w')
    to = tf = None
    if _check_basis(basis) == 'torque':
        to = po / (_positive(oxidizer_pump_rpm, 'oxidizer_pump_rpm') * math.pi / 30.0)
        tf = pf / (_positive(fuel_pump_rpm, 'fuel_pump_rpm') * math.pi / 30.0)
    dual = separate_shafts(fuel_type) if separate is None else bool(separate)
    if dual:
        units = [dict(turbopump_mass(po, to, basis), unit='oxidizer'), dict(turbopump_mass(pf, tf, basis), unit='fuel')]
    else:
        units = [dict(turbopump_mass(po + pf, None if to is None else to + tf, basis), unit='single')]
    out = {k: math.fsum(u[k] for u in units) for k in ('mass_kg', 'low_kg', 'high_kg')}
    return dict(out, units=units, arrangement='dual' if dual else 'single', basis=basis,
                extrapolated=any(u['extrapolated'] for u in units),
                validity='; '.join(sorted({u['validity'] for u in units})), source=TURBOPUMP_SOURCE[basis])


def leave_one_pump_out(basis: str = TURBOPUMP_BASIS_DEFAULT) -> Dict:
    """Tahmin aralığının GERÇEK kapsaması: her pompa uydurmanın dışında tutulur."""
    rows, out = _pump_rows(), []
    for i, r in enumerate(rows):
        rest = rows[:i] + rows[i + 1:]
        fit = _LogFit([_size(q, basis) for q in rest], [q['mass_kg'] for q in rest])
        mid, low, high = fit.predict(_size(r, basis))
        out.append({'assembly': r['assembly'], 'power_w': r['power_w'], 'torque_nm': r['torque_nm'],
                    'mass_kg': r['mass_kg'], 'predicted_kg': mid, 'low_kg': low, 'high_kg': high,
                    'inside': low <= r['mass_kg'] <= high, 'error': mid / r['mass_kg'] - 1.0})
    return {'basis': basis, 'rows': out, 'inside': sum(r['inside'] for r in out), 'count': len(out),
            'level': PREDICTION_LEVEL, 'median_abs_error': float(np.median([abs(r['error']) for r in out]))}


# ---------------------------------------------------------------------------
# Kalem kalem donanım: hat + vana ve gimbal (karar K13 adım 2)
# ---------------------------------------------------------------------------
HARDWARE_SOURCE = {
    'feed': 'log-log least squares m = a*W^b (W = propellant flow) over two published budgets (RS-27A; the A-2 design '
            'example of NASA SP-125 Table 2-1) and the lines and valves HRMA sized and drew for two small engines '
            '(hrma/data/engine_mass_records.json, hardware.feed)',
    'gimbal': 'log-log least squares m = a*F^b (F = vacuum thrust) over the gimbals of LE-7, RS-27A, RS-25 and the A-2 '
              'design example and the two small gimbals HRMA sized and drew (hrma/data/engine_mass_records.json, '
              'hardware.gimbal)'}


@lru_cache(maxsize=None)
def hardware_item_fit(item: str) -> _LogFit:
    b = load_records()['hardware'][item]
    return _LogFit([r[b['size_field']] for r in b['rows']], [r['mass_kg'] for r in b['rows']])


def _hardware_item(item: str, size: float, name: str) -> Dict:
    fit = hardware_item_fit(item)
    x = _positive(size, name)
    mid, low, high = fit.predict(x)
    side = BELOW_DATA if x < fit.x_min * (1 - 1e-12) else ABOVE_DATA if x > fit.x_max * (1 + 1e-12) else None
    return {'mass_kg': mid, 'low_kg': low, 'high_kg': high, name: x, 'level': PREDICTION_LEVEL,
            'extrapolated': side is not None,
            'validity': 'within the hardware data' if side is None else side.replace('the pump data', 'the hardware data'),
            'data_range': [fit.x_min, fit.x_max], 'source': HARDWARE_SOURCE[item]}


def feed_hardware_mass(mass_flow_kg_s: float) -> Dict:
    """Hatlar, vanalar, süzgeçler, körükler ve onların cıvataları."""
    return _hardware_item('feed', mass_flow_kg_s, 'mass_flow_kg_s')


def gimbal_mass(thrust_vacuum_n: float) -> Dict:
    """Gimbal mafsalı. İtki çerçevesi, eyleyici ve araç arayüz plakası DEĞİL."""
    return _hardware_item('gimbal', thrust_vacuum_n, 'thrust_vacuum_n')


def leave_one_hardware_out(item: str) -> Dict:
    """Her nokta uydurmanın dışında tutulur: hata ve aralığın kapsaması."""
    b = load_records()['hardware'][item]
    rows, out = b['rows'], []
    for i, r in enumerate(rows):
        rest = rows[:i] + rows[i + 1:]
        mid, low, high = _LogFit([q[b['size_field']] for q in rest], [q['mass_kg'] for q in rest]).predict(r[b['size_field']])
        out.append({'engine': r['engine'], 'mass_kg': r['mass_kg'], 'predicted_kg': mid, 'error': mid / r['mass_kg'] - 1.0,
                    'inside': low <= r['mass_kg'] <= high})
    return {'item': item, 'rows': out, 'count': len(out), 'inside': sum(r['inside'] for r in out),
            'max_abs_error': max(abs(r['error']) for r in out)}


def component_estimate(*, oxidizer_pump_w: float, fuel_pump_w: float, fuel_type: str, mass_flow_kg_s: float,
                       thrust_vacuum_n: float) -> Dict:
    """CAD'in tartmadığı üç kalem, her biri aralığıyla.

    Turbopompa ile hat, vana ve gimbal AYNI adımda gelir (karar K13): SP-8107
    tek başına 25 kN'lik motoru olduğundan hafif gösterir.
    """
    loo = leave_one_pump_out()
    tp = turbopump_set_mass(oxidizer_pump_w, fuel_pump_w, fuel_type)
    return {'turbopump': dict(tp, range_check={'inside': loo['inside'], 'count': loo['count'], 'level': loo['level']}),
            'feed_hardware': feed_hardware_mass(mass_flow_kg_s), 'gimbal': gimbal_mass(thrust_vacuum_n)}


# ---------------------------------------------------------------------------
# İtki odası ve donanım: k·X, motor ailesi dışarıda bırakılarak sınanır
# ---------------------------------------------------------------------------
def _calibration_rows() -> List[Dict]:
    """HRMA'nın pompa gücü, devri, debisi ve itkisi; yayımlanmış kütleyle."""
    return load_records().get('calibration', {}).get('rows', [])


def _row_turbopump(row: Dict, basis: str) -> float:
    return turbopump_set_mass(row['oxidizer_pump_w'], row['fuel_pump_w'], row['fuel'], basis=basis,
                              oxidizer_pump_rpm=row['oxidizer_pump_rpm'], fuel_pump_rpm=row['fuel_pump_rpm'])['mass_kg']


def _fit_k(rows: Sequence[Dict], variable: str, basis: str) -> float:
    """Σ ln²[(m_TP + k·X)/M] en küçük; tek bilinmeyen, k ≥ 0 (altın oran)."""
    base = np.array([_row_turbopump(r, basis) for r in rows])
    x = np.array([r[variable] for r in rows])
    m = np.array([r['dry_mass_kg'] for r in rows])

    def cost(k):
        return float((np.log((base + k * x) / m) ** 2).sum())
    hi = 5.0 * float((m / x).max())
    grid = np.concatenate([[0.0], np.geomspace(hi * 1e-5, hi, 200)])
    i = int(np.argmin([cost(k) for k in grid]))
    lo, up = grid[max(i - 1, 0)], grid[min(i + 1, len(grid) - 1)]
    g = (math.sqrt(5.0) - 1.0) / 2.0
    for _ in range(80):
        c, d = up - g * (up - lo), lo + g * (up - lo)
        if cost(c) < cost(d):
            up = d
        else:
            lo = c
    return float(0.5 * (lo + up))


def _families(rows: Iterable[Dict]) -> List[str]:
    return sorted({r['family'] for r in rows})


def _loo_log_errors(rows: Sequence[Dict], variable: str, basis: str) -> List[float]:
    out = []
    for fam in _families(rows):
        k = _fit_k([r for r in rows if r['family'] != fam], variable, basis)
        out += [math.log((_row_turbopump(r, basis) + k * r[variable]) / r['dry_mass_kg']) for r in rows if r['family'] == fam]
    return out


def _select(rows: Sequence[Dict], basis: str) -> str:
    """Eğitim kümesinin KENDİ içinde bırak-bir-aile karesel hatası en küçük aday."""
    return min(SCALING_VARIABLES, key=lambda v: float(np.mean(np.square(_loo_log_errors(rows, v, basis)))))


@lru_cache(maxsize=None)
def leave_one_family_out(basis: str = ENGINE_BASIS_DEFAULT) -> Dict:
    """İç içe sınav: aday seçimi ve katsayı, sınanan ailenin dışında kurulur."""
    rows, out = _calibration_rows(), []
    for fam in _families(rows):
        train = [r for r in rows if r['family'] != fam]
        var = _select(train, basis)
        k = _fit_k(train, var, basis)
        for r in (q for q in rows if q['family'] == fam):
            tp = _row_turbopump(r, basis)
            m = tp + k * r[var]
            out.append({'engine': r['engine'], 'family': fam, 'variable': var, 'coefficient': k, 'turbopump_kg': tp,
                        'chamber_and_hardware_kg': k * r[var], 'drawn_thrust_chamber_kg': r['drawn_thrust_chamber_kg'],
                        'predicted_kg': m, 'dry_mass_kg': r['dry_mass_kg'], 'error': m / r['dry_mass_kg'] - 1.0})
    ln = np.log([1.0 + r['error'] for r in out])
    return {'basis': basis, 'rows': out, 'count': len(out), 'families': len(_families(rows)),
            'median_abs_error': float(np.median(np.abs(np.expm1(ln)))), 'median_error': float(np.median(np.expm1(ln))),
            'log_sd': float(np.std(ln, ddof=1)), 'log_rms': float(np.sqrt(np.mean(ln ** 2)))}


@lru_cache(maxsize=None)
def total_range(basis: str = ENGINE_BASIS_DEFAULT) -> Dict:
    """Toplamın yarı aralığı (ln) ve GERÇEK kapsaması.

    Kapsama: her ailede aralık yalnız öteki ailelerin hatalarından kurulur ve
    o ailenin motorları sayılır; aralığın kendi verisiyle sınanması değildir.
    """
    loo = leave_one_family_out(basis)

    def half(ln, families):
        return float(student_t.ppf(0.5 + PREDICTION_LEVEL / 2.0, families - 1)) * math.sqrt(
            math.fsum(e * e for e in ln) / len(ln))
    ln = [(r['family'], math.log(1.0 + r['error'])) for r in loo['rows']]
    inside = 0
    for fam in {f for f, _e in ln}:
        rest = [e for f, e in ln if f != fam]
        h = half(rest, loo['families'] - 1)
        inside += sum(abs(e) <= h for f, e in ln if f == fam)
    return {'half_ln': half([e for _f, e in ln], loo['families']), 'inside': inside, 'count': loo['count'],
            'families': loo['families'], 'level': PREDICTION_LEVEL, 'median_abs_error': loo['median_abs_error']}


@lru_cache(maxsize=None)
def hardware_fit(basis: str = ENGINE_BASIS_DEFAULT) -> Dict:
    """Bütün kalibrasyon motorlarıyla kurulan katsayı ve geçerlilik aralığı."""
    rows = _calibration_rows()
    if not rows:
        raise RuntimeError('engine_mass_records.json carries no calibration rows')
    var = _select(rows, basis)
    return {'variable': var, 'coefficient': _fit_k(rows, var, basis), 'x_min': min(r[var] for r in rows),
            'x_max': max(r[var] for r in rows), 'engines': len(rows), 'families': len(_families(rows)),
            'thrust_min_n': min(r['thrust_vacuum_n'] for r in rows), 'thrust_max_n': max(r['thrust_vacuum_n'] for r in rows)}


def chamber_and_hardware_mass(volume_flow_m3_s: float, mass_flow_kg_s: float, thrust_vacuum_n: float,
                              basis: str = ENGINE_BASIS_DEFAULT) -> Dict:
    """Turbopompa dışındaki motor kütlesi: k·X (seçilen X adıyla durur)."""
    fit = hardware_fit(basis)
    x = {'volume_flow_m3_s': _positive(volume_flow_m3_s, 'volume_flow_m3_s'),
         'mass_flow_kg_s': _positive(mass_flow_kg_s, 'mass_flow_kg_s'),
         'thrust_vacuum_n': _positive(thrust_vacuum_n, 'thrust_vacuum_n')}[fit['variable']]
    return {'mass_kg': fit['coefficient'] * x, 'variable': fit['variable'], 'coefficient': fit['coefficient'],
            'extrapolated': not fit['x_min'] <= x <= fit['x_max'], 'data_range': [fit['x_min'], fit['x_max']],
            'source': HARDWARE_FORM_SOURCE}


# ---------------------------------------------------------------------------
# Motor toplamı: kalemler × ortak ayar (SAYI/H1, karar B28-3)
# ---------------------------------------------------------------------------
def _row_items_kg(row: Dict) -> float:
    """Kalibrasyon satırının kalem toplamı: çizilen oda + nozul ve üç kalem."""
    c = component_estimate(oxidizer_pump_w=row['oxidizer_pump_w'], fuel_pump_w=row['fuel_pump_w'], fuel_type=row['fuel'],
                           mass_flow_kg_s=row['mass_flow_kg_s'], thrust_vacuum_n=row['thrust_vacuum_n'])
    return row['drawn_thrust_chamber_kg'] + math.fsum(c[k]['mass_kg'] for k in ('turbopump', 'feed_hardware', 'gimbal'))


def _small_engine_measurement() -> Dict:
    """S5.92'nin HRMA ölçümü; hiçbir uyuma girmez, yalnız geçişin alt ucunu verir."""
    k = load_records()['small_engine_check']
    return dict(k['measured'], thrust_vacuum_n=k['thrust_vacuum_n'], dry_mass_kg=k['dry_mass_kg'])


@lru_cache(maxsize=None)
def _blend_thrusts_n() -> tuple:
    """Geçişin iki ucu [N]: toplamın yayımlanana eşitlendiği itki ve kalibrasyonun en küçük motoru.

    e(F) = ln[(kalemler + baş taraf) / yayımlanan]; S5.92'de e < 0 (hafif),
    en küçük kalibrasyon motorunda e > 0 (ağır). Alt uç, iki nokta arasında
    ln F'de doğrusal e'nin sıfırıdır.
    """
    rows = _calibration_rows()
    if len(rows) < 3:
        raise RuntimeError('engine_mass_records.json carries too few calibration rows')
    r, k = min(rows, key=lambda q: q['thrust_vacuum_n']), _small_engine_measurement()
    top = r['thrust_vacuum_n']
    e_small = math.log((k['items_kg'] + k['head_end_kg']) / k['dry_mass_kg'])
    e_top = math.log((_row_items_kg(r) + r['head_end_kg']) / r['dry_mass_kg'])
    if not e_top > 0.0:
        raise RuntimeError('the items and the head end no longer exceed the smallest calibration engine; the blend '
                           'must be derived again (tools/motor_kutlesi/yeniden_kur.py)')
    start = k['thrust_vacuum_n']
    if e_small < 0.0:
        start = math.exp(math.log(start) + math.log(top / start) * e_small / (e_small - e_top))
    return start, top


def item_factor_weight(thrust_vacuum_n: float) -> float:
    """Ayarın payı w: geçişin alt ucunda 0, en küçük kalibrasyon motorundan sonra 1 (ln F'de doğrusal)."""
    a, b = _blend_thrusts_n()
    return min(max(math.log(_positive(thrust_vacuum_n, 'thrust_vacuum_n') / a) / math.log(b / a), 0.0), 1.0)


def _ln_factor(rows: Sequence[Dict]) -> float:
    """ln c: Σ |ln(kalem/M) + w·ln c| en küçük (ağırlıklı ortanca, kesin çözüm).

    Mutlak hata: sınavın ölçütü de ortanca mutlak hatadır ve iki aykırı motor
    (RD-253, NK-33: benzerlerinden belirgin hafif) katsayıyı sürüklemez. En
    küçük kareyle ortanca daha büyüktür (docs/scofield/raw/OH/V310/
    bit-sivi-sogutma/kutle_14.txt).
    """
    q = sorted((-math.log(_row_items_kg(r) / r['dry_mass_kg']) / w, w) for r, w in (
        (r, item_factor_weight(r['thrust_vacuum_n'])) for r in rows) if w > 0.0)
    half, total = 0.5 * math.fsum(w for _x, w in q), 0.0
    for n, (x, w) in enumerate(q):
        total += w
        if total > half * (1.0 + 1e-12):
            return x
        if total >= half * (1.0 - 1e-12):
            return 0.5 * (x + q[n + 1][0])
    raise RuntimeError('no calibration engine above the smallest one')


@lru_cache(maxsize=None)
def item_factor_fit() -> Dict:
    rows = _calibration_rows()
    a, b = _blend_thrusts_n()
    return {'factor': math.exp(_ln_factor(rows)), 'engines': len(rows), 'families': len(_families(rows)),
            'blend_from_n': a, 'blend_to_n': b, 'thrust_max_n': max(r['thrust_vacuum_n'] for r in rows)}


@lru_cache(maxsize=None)
def leave_one_family_out_items() -> Dict:
    """Sınav: katsayı, sınanan motorun ailesi dışarıda bırakılarak kurulur."""
    rows, out = _calibration_rows(), []
    for fam in _families(rows):
        lc = _ln_factor([r for r in rows if r['family'] != fam])
        for r in (q for q in rows if q['family'] == fam):
            s = _row_items_kg(r)
            m = s * math.exp(lc)      # bütün kalibrasyon motorlarında w = 1
            out.append({'engine': r['engine'], 'family': fam, 'items_kg': s, 'predicted_kg': m,
                        'dry_mass_kg': r['dry_mass_kg'], 'error': m / r['dry_mass_kg'] - 1.0})
    e = [r['error'] for r in out]
    return {'rows': out, 'count': len(out), 'families': len(_families(rows)),
            'median_abs_error': float(np.median(np.abs(e))), 'median_error': float(np.median(e))}


def _half_ln(errors: Sequence[float], families: int) -> float:
    return float(student_t.ppf(0.5 + PREDICTION_LEVEL / 2.0, families - 1)) * math.sqrt(
        math.fsum(e * e for e in errors) / len(errors))


@lru_cache(maxsize=None)
def item_total_range() -> Dict:
    """Toplamın yarı aralığı (ln) ve GERÇEK kapsaması (``total_range`` ile aynı kural)."""
    loo = leave_one_family_out_items()
    ln = [(r['family'], math.log(1.0 + r['error'])) for r in loo['rows']]
    inside = 0
    for fam in {f for f, _e in ln}:
        h = _half_ln([e for f, e in ln if f != fam], loo['families'] - 1)
        inside += sum(abs(e) <= h for f, e in ln if f == fam)
    return {'half_ln': _half_ln([e for _f, e in ln], loo['families']), 'inside': inside, 'count': loo['count'],
            'families': loo['families'], 'level': PREDICTION_LEVEL, 'median_abs_error': loo['median_abs_error']}


def calibrated_total(items_kg: float, thrust_vacuum_n: float, head_end_kg: float = 0.0) -> Dict:
    """Kalem toplamından motorun kuru kütlesi ve %90 tahmin aralığı.

    ``head_end_kg``: çizilen baş taraf (enjektör plakası dahil). Büyük
    motorda ayarın içindedir (katsayı onsuz kalemlerle, yayımlanan motorun
    bütününe kuruldu) ve toplamı değiştirmez; küçük motorda kalem olarak
    eklenir, geçişte payı 1 − w.
    """
    fit, rng = item_factor_fit(), item_total_range()
    w = item_factor_weight(thrust_vacuum_n)
    m = _positive(items_kg, 'items_kg') * fit['factor'] ** w + (1.0 - w) * float(head_end_kg)
    return {'dry_mass_kg': m, 'dry_mass_low_kg': m * math.exp(-rng['half_ln']), 'dry_mass_high_kg': m * math.exp(rng['half_ln']),
            'factor': fit['factor'] ** w, 'weight': w, 'extrapolated': float(thrust_vacuum_n) > fit['thrust_max_n'] * (1 + 1e-9),
            'range_check': {k: rng[k] for k in ('inside', 'count', 'families', 'level', 'median_abs_error')},
            'data_thrust_n': [fit['blend_to_n'], fit['thrust_max_n']],
            'blend_thrust_n': [fit['blend_from_n'], fit['blend_to_n']],
            'band_basis': f'{PREDICTION_LEVEL:.0%} range from the leave-one-family-out errors of {rng["count"]} '
                          f'published engines ({rng["families"]} families)',
            'source': 'hrma/data/engine_mass_records.json'}


@lru_cache(maxsize=None)
def small_engine_exam() -> Dict:
    """Ayarsız toplamın tek yayımlanmış sınavı: S5.92 (uyuma girmez) [kg]."""
    k = _small_engine_measurement()
    return {'engine': load_records()['small_engine_check']['engine'], 'thrust_n': k['thrust_vacuum_n'],
            'published_kg': float(k['dry_mass_kg']), 'predicted_kg': calibrated_total(
                k['items_kg'], k['thrust_vacuum_n'], k['head_end_kg'])['dry_mass_kg']}


# ---------------------------------------------------------------------------
# İkinci, bağımsız yol: turbopompa (tork) + k·X
# ---------------------------------------------------------------------------
_HARDWARE_LIST = ('valves, lines, injector and dome, gimbal, manifolds, gas generator, start and control hardware, mounts')


def _not_evaluated(basis: str) -> Dict:
    return {'status': 'not_evaluated', 'basis': basis, 'dry_mass_kg': None, 'dry_mass_low_kg': None,
            'dry_mass_high_kg': None, 'items': [], 'warnings': [], 'source': None}


def _item(key, mass, method, source, **extra) -> Dict:
    return dict({'key': key, 'mass_kg': mass, 'method': method, 'low_kg': None, 'high_kg': None, 'source': source}, **extra)


def estimate_engine_mass(*, thrust_chamber_kg: float, oxidizer_pump_w: float, fuel_pump_w: float, fuel_type: str,
                         oxidizer_flow_kg_s: float, fuel_flow_kg_s: float, oxidizer_density_kg_m3: float,
                         fuel_density_kg_m3: float, thrust_vacuum_n: float, oxidizer_pump_rpm: Optional[float] = None,
                         fuel_pump_rpm: Optional[float] = None, separate_turbopumps: Optional[bool] = None,
                         drawn_parts_kg: Optional[Dict[str, float]] = None, basis: str = ENGINE_BASIS_DEFAULT) -> Dict:
    """Motor kuru kütlesi: kalemler, toplam ve %90 tahmin aralığı.

    ``thrust_chamber_kg``: CAD'in çizdiği hazne + nozul. ``drawn_parts_kg``:
    CAD'in tarttığı öteki motor parçaları (ad -> kg). İkisi de itki odası ve
    donanım bütçesinin içinden düşülür; toplamı artırmaz.
    """
    drawn = {'thrust_chamber': _positive(thrust_chamber_kg, 'thrust_chamber_kg')}
    drawn.update({str(k): _positive(v, f'drawn_parts_kg[{k}]') for k, v in (drawn_parts_kg or {}).items()})
    mo, mf = _positive(oxidizer_flow_kg_s, 'oxidizer_flow_kg_s'), _positive(fuel_flow_kg_s, 'fuel_flow_kg_s')
    q = (mo / _positive(oxidizer_density_kg_m3, 'oxidizer_density_kg_m3')
         + mf / _positive(fuel_density_kg_m3, 'fuel_density_kg_m3'))
    hw = chamber_and_hardware_mass(q, mo + mf, thrust_vacuum_n, basis)
    fit = hardware_fit(basis)
    outside = not fit['thrust_min_n'] <= float(thrust_vacuum_n) <= fit['thrust_max_n'] or hw['extrapolated']
    # Toplam verilmeyen motorda turbopompa kalemi kararın kipindedir (güç).
    tp_basis = TURBOPUMP_BASIS_DEFAULT if outside else basis
    tp = turbopump_set_mass(oxidizer_pump_w, fuel_pump_w, fuel_type, oxidizer_pump_rpm=oxidizer_pump_rpm,
                            fuel_pump_rpm=fuel_pump_rpm, basis=tp_basis, separate=separate_turbopumps)
    drawn_total = math.fsum(drawn.values())
    exceeds = drawn_total > hw['mass_kg']
    warnings = []
    if tp['extrapolated']:
        warnings.append({'code': 'engine_mass.turbopump_extrapolated', 'severity': 'warning',
                         'params': {'units': [{'unit': u['unit'], 'power_kw': u['power_w'] / 1e3} for u in tp['units']],
                                    'data_range': tp['units'][0]['data_range'], 'basis': tp_basis},
                         'fallback': 'Turbopump mass is an extrapolation: this pump is outside the range of the 12 pumps '
                                     'the relation is based on.'})
    if outside:
        data_kn = [fit['thrust_min_n'] / 1e3, fit['thrust_max_n'] / 1e3]
        warnings.append({'code': 'engine_mass.outside_engine_data', 'severity': 'warning',
                         'params': {'thrust_kn': float(thrust_vacuum_n) / 1e3, 'data_kn': data_kn},
                         'fallback': 'No engine total: the thrust is outside the published engines the estimate was '
                                     'checked against.'})
        out = _not_evaluated(f'the engine total is checked between {data_kn[0]:.1f} and {data_kn[1]:.0f} kN of vacuum thrust; '
                             + SMALL_ENGINE_NOTE)
        return dict(out, turbopump=tp, chamber_and_hardware=None, extrapolated=True, warnings=warnings)
    if exceeds:
        warnings.append({'code': 'engine_mass.drawn_wall_exceeds_estimate', 'severity': 'warning',
                         'params': {'drawn_kg': drawn_total, 'estimate_kg': hw['mass_kg']},
                         'fallback': 'The drawn chamber, nozzle and parts weigh more than the whole engine of this size '
                                     'without its turbopump. Check the wall thickness.'})
    items = [_item('turbopump', tp['mass_kg'], 'relation', tp['source'], low_kg=tp['low_kg'], high_kg=tp['high_kg'],
                   validity=tp['validity'])]
    if exceeds:
        items.append(_item('chamber_and_hardware', hw['mass_kg'], 'relation', hw['source'],
                           includes='chamber, nozzle, ' + _HARDWARE_LIST))
    else:
        items += [_item(k, v, 'drawn', 'CAD volume x density') for k, v in drawn.items()]
        items.append(_item('undrawn_hardware', hw['mass_kg'] - drawn_total, 'relation', hw['source'],
                           includes=_HARDWARE_LIST + ' (less any part listed as drawn)'))
    total = math.fsum(i['mass_kg'] for i in items)
    loo = total_range(basis)
    half = loo['half_ln']
    return {'status': 'ok', 'basis': 'turbopump relation + chamber and hardware relation; drawn parts are a share of the '
                                     'second item, not an addition',
            'dry_mass_kg': total, 'dry_mass_low_kg': total * math.exp(-half), 'dry_mass_high_kg': total * math.exp(half),
            'range_check': {k: loo[k] for k in ('inside', 'count', 'families', 'level', 'median_abs_error')},
            'data_thrust_n': [fit['thrust_min_n'], fit['thrust_max_n']],
            'band_basis': f'{PREDICTION_LEVEL:.0%} range from the leave-one-family-out errors of {loo["count"]} '
                          f'published engines ({loo["families"]} families)',
            'items': items, 'turbopump': tp, 'chamber_and_hardware': dict(hw, drawn_kg=drawn_total, drawn_exceeds=exceeds),
            'extrapolated': tp['extrapolated'], 'warnings': warnings,
            'source': 'hrma/data/engine_mass_records.json'}


def estimate_from_results(results: Dict, drawn_parts_kg: Optional[Dict[str, float]] = None,
                          basis: str = ENGINE_BASIS_DEFAULT) -> Dict:
    """``/calculate_liquid`` yanıtından kütle; eksik girdi adıyla reddedilir."""
    feed = results.get('detailed_feed_system') or {}
    if feed.get('feed_system_type') != 'turbopump':
        return _not_evaluated('the relations are checked against turbopump fed engines only; this engine is '
                              f'{feed.get("feed_system_type") or "of unknown feed type"}')
    masses = (results.get('component_sizing') or {}).get('component_masses') or {}
    pumps = feed.get('turbopump_analysis') or {}

    def pump(name, field, scale=1.0):
        v = (pumps.get(name) or {}).get(field)
        return None if v is None else float(v) * scale
    needed = {'combustion_chamber mass': masses.get('combustion_chamber'), 'nozzle_assembly mass': masses.get('nozzle_assembly'),
              'oxidizer pump power': pump('oxidizer_pump', 'design_power', 1e3), 'fuel pump power': pump('fuel_pump', 'design_power', 1e3),
              **{k: results.get(k) for k in ('fuel_type', 'oxidizer_flow', 'fuel_flow', 'oxidizer_density',
                                             'fuel_density', 'thrust_vacuum')}}
    rpm = {k: pump(k, 'rotational_speed') for k in ('oxidizer_pump', 'fuel_pump')}
    if basis == 'torque':
        needed.update({f'{k} speed': v for k, v in rpm.items()})
    missing = [k for k, v in needed.items() if v is None]
    if missing:
        return _not_evaluated('missing from the engine result: ' + ', '.join(missing))
    drawn = dict(drawn_parts_kg or {})
    if masses.get('injector_assembly') and 'injector_assembly' not in drawn:
        drawn['injector_assembly'] = masses['injector_assembly']
    return estimate_engine_mass(
        thrust_chamber_kg=needed['combustion_chamber mass'] + needed['nozzle_assembly mass'],
        oxidizer_pump_w=needed['oxidizer pump power'], fuel_pump_w=needed['fuel pump power'], fuel_type=results['fuel_type'],
        oxidizer_flow_kg_s=results['oxidizer_flow'], fuel_flow_kg_s=results['fuel_flow'],
        oxidizer_density_kg_m3=results['oxidizer_density'], fuel_density_kg_m3=results['fuel_density'],
        thrust_vacuum_n=results['thrust_vacuum'], oxidizer_pump_rpm=rpm['oxidizer_pump'], fuel_pump_rpm=rpm['fuel_pump'],
        drawn_parts_kg=drawn, basis=basis)
