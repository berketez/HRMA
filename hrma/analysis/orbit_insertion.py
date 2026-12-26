# -*- coding: utf-8 -*-
"""Üst kademe: motorun yörüngeye giriş sınaması (düzlemsel nokta kütle).

Soru: "bu motoru şu irtifada ve hızda ateşlersem yörüngeye girer mi, en çok kaç
kg yük taşır?" Uç: ``POST /api/orbit-insertion`` (``hrma/api_yorunge.py``).

MODEL. Yörünge düzleminde eylemsiz çerçeve, küresel Dünya, μ/r² kütleçekim.
İtki ``flight_vehicle.motor_flight_thrust``tan (6-DOF ile aynı eğri), vakum
değerine çevrilir: F_vak(t) = F_ref(t) + p_ref·A_e. Kütle, motorun kendi debi
eğrisiyle azalır. 120 km'nin altından başlayan uçuşta sürükleme hesaba girer.

YÖNLENDİRME. ``auto``: doğrusal tanjant yasası tan θ = tan θ0 + (tan θ1 −
tan θ0)·t/T; θ, o anki yerel yataydan ölçülür. Düz yüzeyde, sabit kütleçekimde
ve boşlukta en uygun itki yönü tan θ = (a + bt)/(c + dt)'dir; varış menzili
serbestken d = 0 (Horn, Martin & Chandler, NASA TN D-2869, 1965, s. 1; Lawden ve
Fried'e atıfla). Ters kare alanda yaklaşıktır. Ölçüldü (26 Ara 2026, 27–480 s
süren altı yakış): dokuz düğümlü serbest açıya göre Δv en çok %0,05 fazla; açı
ateşleme anındaki yataydan ölçülseydi %0,18. ``prograde``: eylemsiz hız boyunca.
``fixed``: ateşleme anındaki yerel yataydan ölçülen, uzayda sabit kalan açı.

EN İYİLEME. J = min(enberi − hedef enberi, enöte − hedef enöte) en büyüklenir;
hedef ancak ve ancak J ≥ 0 iken tutar. Susturulabilen motorda (sıvı, hibrit)
J* = 0 veren en kısa yakış aranır. Katı yakıtını bitirir: yakıtı artıyorsa hedefi
tutan yakışlardan itki yönü en az döneni alınır, fazlası enöteyi yükseltir. Arama belirlenimcidir:
ızgara, en iyi noktalardan ayrı ayrı inen simpleks ve sonda sık ızgarayla
sağlama (daha iyisi çıkarsa oradan yinelenir).

GERÇEK UÇUŞLA KIYAS. Apollo 11 S-IVB birinci yakışı (NASA SP-4029; bekçi
``tests/test_v310_yorunge.py``): ayrılma durumundan yayımlanan kesme irtifasında
çembere 69 443 lb yakıt (yayımlanan 69 225), hız 7793,2 m/s (7791,2), eğim
32,515° (32,521°). Pegasus XL üçüncü kademesi (User's Guide 8.2, Şekil 2-4 ve
3-1: 736,2 km, 4565,9 m/s, 2,2° → 740,8 km çember): gereken 2 924 m/s; kılavuzun
221 kg yükü ve 67 m/s yedeği, yayımlanmayan aviyonik ve ayırma düzeneğinin
yaklaşık 65 kg olmasıyla tutar (bu kütle yayımlanmadığı için ölçüt değildir).
"""
from __future__ import annotations

import bisect
import math
import time as _time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from hrma.analysis import flight_vehicle as fv
from hrma.analysis.launch_site import WGS84_A
from hrma.analysis.six_dof_trajectory import OMEGA_EARTH, _atmosphere_full
from hrma.constants import G_0

SCHEMA = 'hrma-orbit/1'

#: Dünya'nın kütleçekim parametresi [m³/s²] ve ekvator yarıçapı [m]; irtifa,
#: enberi ve enöte bu küreden ölçülür. WGS 84 tanım değerleri
#: (NGA.STND.0036_1.0.0_WGS84, 2014).
MU_EARTH = 3.986004418e14
R_EARTH_EQUATORIAL = WGS84_A

#: Sürüklemenin hesaba girdiği başlangıç irtifası [m] (brif); üstünde yok sayılır.
DRAG_TOP_M = 120e3
DRAG_SKIP_M = 150e3
#: Sürükleme katsayısı: yörünge irtifalarında genellikle 2 alınır (IPS Radio and
#: Space Services, "Satellite Orbital Decay Calculations", 1999, böl. 3).
DRAG_COEFFICIENT = 2.0
#: Modelin alt irtifası [m]. Altında itki vakum değerinde değildir ve aracın
#: istenen yöne serbestçe çevrilmesi aerodinamik yük yüzünden gerçekçi değildir.
MIN_START_ALTITUDE_M = 50e3
MAX_ALTITUDE_M = 5.0e7
MAX_SPEED_M_S = 1.5e4
MAX_MASS_KG = 1.0e6
MAX_BURN_S = 7200.0
#: Bekçi [s]: denenmiş kimyasal motorların üstünde bir vakum özgül itkisi veri
#: hatasıdır (HRMA sınırı; tasarım değeri değil).
MAX_VACUUM_ISP_S = 550.0

#: Atmosfere giriş arayüzü [km]: 400 000 ft (McNamara, Braun ve ark., AAS 14-094,
#: NTRS 20140004224: havanın yolu etkilemeye başladığı irtifa). Enberisi bunun altında olan yol
#: yörünge sayılmaz: araç ilk turunda atmosfere girer.
ENTRY_INTERFACE_KM = 121.92
#: Bu irtifanın altında ömür çoğu uydu için birkaç saattir (IPS Radio and Space
#: Services, "Satellite Orbital Decay Calculations", 1999, böl. 3).
SHORT_LIFE_ALTITUDE_KM = 180.0
#: Güdüm yedeği [m/s]: Pegasus User's Guide 8.2 (Eylül 2020), Şekil 3-3.
GUIDANCE_RESERVE_M_S = 67.0
#: 100 km ve üstünde çalışan lülelerin alışılmış genişleme oranı: Sutton &
#: Biblarz, Rocket Propulsion Elements, 9. bs., s. 59 (40–200, en çok 400).
HIGH_ALTITUDE_EXPANSION = (40.0, 200.0, 400.0)

#: Dönüş hızı eşiği [derece/s]: Saturn V'in yörüngeye çıkış güdümünde komut edilen
#: dönüş hızının sınırı (Boeing D5-15706-4, NASA-CR-107159, 1967, böl. 4.1.12 ve
#: "IGM boost to orbit" değerleri). Küçük kademe daha hızlı dönebilir: aşınca
#: yalnız söylenir, yönlendirme sınırlanmaz.
TURN_RATE_NOTE_DEG_S = 1.0
#: Enöte hedefi bu kadar aşınca ekranda söylenir [km] (gösterim eşiği).
APOGEE_NOTE_KM = 10.0

STEERING_MODES = ('auto', 'prograde', 'fixed')
IGNITION_MODES = ('start', 'apogee', 'best')
SPEED_FRAMES = ('inertial', 'earth_relative')
CUTOFF_MOTORS = ('liquid', 'hybrid')

#: Alt sınırın 1 km altı için ceza [km enberi]: 7 km iniş her çözümü eler (sayısal).
FLOOR_PENALTY = 1000.0
_ANGLE_LIMIT = math.radians(89.0)
_REACH_TOL_KM = 0.02

SOURCES = (
    'WGS 84 (NGA.STND.0036, 2014): mu = 3.986004418e14 m3/s2, a = 6378137 m',
    'Horn, Martin & Chandler, NASA TN D-2869 (1965): linear tangent steering',
    'Sutton & Biblarz, Rocket Propulsion Elements, 9th ed., p. 59: nozzle area ratios at high altitude',
    'Pegasus User\'s Guide, Release 8.2 (2020), Fig. 3-3: 67 m/s guidance reserve',
    'IPS Radio and Space Services, Satellite Orbital Decay Calculations (1999): lifetime below 180 km, drag coefficient',
    'McNamara et al., AAS 14-094 (NTRS 20140004224): entry interface at 121,920 m',
    'Boeing D5-15706-4 (NASA-CR-107159, 1967), Saturn V guidance equations: 1 deg/s turning rate limit',
    'Check: Apollo 11 S-IVB first burn, NASA SP-4029 (Apollo by the Numbers)',
)


class OrbitInputError(ValueError):
    """İsteğin reddi: ``code`` + ``fields`` (422 gövdesi)."""

    def __init__(self, code: str, message: str, fields=None, extra=None):
        super().__init__(message)
        self.code, self.message = code, message
        self.fields = list(fields or [])
        self.extra = dict(extra or {})


# --- İstek ------------------------------------------------------------------

def _number(node: Dict, path: str, bad: List[Dict], lo=None, hi=None,
            above=None, default=None) -> Optional[float]:
    """``node``daki son anahtar; bozuksa ``bad``e adıyla yazılır."""
    v = node.get(path.split('.')[-1])
    if v is None and default is not None:
        return default
    reason = None
    if v is None:
        reason = 'required'
    elif isinstance(v, bool) or not isinstance(v, (int, float)):
        reason = 'not_a_number'
    else:
        try:
            v = float(v)
        except OverflowError:
            v = math.inf
        if not math.isfinite(v):
            reason = 'not_a_number'
        elif (lo is not None and v < lo) or (above is not None and v <= above):
            reason = 'below_minimum'
        elif hi is not None and v > hi:
            reason = 'above_maximum'
    if reason:
        bad.append({'field': path, 'reason': reason,
                    'minimum': lo if lo is not None else above, 'maximum': hi})
        return None
    return v


def _choice(node: Dict, path: str, allowed, default, bad: List[Dict]) -> str:
    v = node.get(path.split('.')[-1], default)
    if v is None:
        v = default
    if not isinstance(v, str) or v not in allowed:
        bad.append({'field': path, 'reason': 'not_allowed', 'minimum': None,
                    'maximum': None, 'allowed': list(allowed)})
        return default
    return v


def _block(data: Dict, name: str, bad: List[Dict], needed: bool) -> Dict:
    v = data.get(name)
    if v is None and not needed:
        return {}
    if not isinstance(v, dict):
        bad.append({'field': name, 'reason': 'required' if v is None else 'not_an_object',
                    'minimum': None, 'maximum': None})
        return {}
    return v


def parse_request(data: Any) -> Dict[str, Any]:
    """İsteği denetler; bozuksa :class:`OrbitInputError`."""
    if not isinstance(data, dict):
        raise OrbitInputError('invalid_request', 'The request body must be a JSON object.')
    bad: List[Dict] = []
    mt = _choice(data, 'motor_type', ('liquid', 'solid', 'hybrid'), 'liquid', bad)
    if data.get('motor_type') is None:
        bad.append({'field': 'motor_type', 'reason': 'required', 'minimum': None, 'maximum': None})
    results = _block(data, 'results', bad, True)
    st, sa, ig = (_block(data, 'stage', bad, True), _block(data, 'start', bad, True),
                  _block(data, 'ignition', bad, False))
    sr, tg = _block(data, 'steering', bad, False), _block(data, 'target', bad, True)
    q: Dict[str, Any] = {'motor_type': mt, 'results': results}
    q['payload'] = _number(st, 'stage.payload_mass_kg', bad, above=0.0, hi=MAX_MASS_KG)
    q['structure'] = _number(st, 'stage.structure_mass_kg', bad, lo=0.0, hi=MAX_MASS_KG)
    q['altitude'] = _number(sa, 'start.altitude_m', bad, lo=MIN_START_ALTITUDE_M, hi=MAX_ALTITUDE_M)
    q['speed'] = _number(sa, 'start.speed_m_s', bad, lo=0.0, hi=MAX_SPEED_M_S)
    q['frame'] = _choice(sa, 'start.speed_frame', SPEED_FRAMES, 'inertial', bad)
    q['gamma_deg'] = _number(sa, 'start.flight_path_angle_deg', bad, lo=-90.0, hi=90.0)
    q['latitude_deg'] = _number(sa, 'start.latitude_deg', bad, lo=-90.0, hi=90.0, default=0.0)
    q['azimuth_deg'] = _number(sa, 'start.azimuth_deg', bad, lo=-360.0, hi=360.0, default=90.0)
    q['ignition'] = _choice(ig, 'ignition.mode', IGNITION_MODES, 'best', bad)
    q['delay'] = _number(ig, 'ignition.delay_s', bad, lo=0.0, hi=86400.0, default=0.0)
    q['steering'] = _choice(sr, 'steering.mode', STEERING_MODES, 'auto', bad)
    q['pitch_deg'] = (_number(sr, 'steering.pitch_deg', bad, lo=-90.0, hi=90.0)
                      if q['steering'] == 'fixed' else None)
    lo_km, hi_km = ENTRY_INTERFACE_KM, MAX_ALTITUDE_M / 1e3
    q['target_perigee_km'] = _number(tg, 'target.perigee_km', bad, lo=lo_km, hi=hi_km)
    q['target_apogee_km'] = _number(tg, 'target.apogee_km', bad, lo=lo_km, hi=hi_km)
    tp, ta = q['target_perigee_km'], q['target_apogee_km']
    if tp is not None and ta is not None and ta < tp:
        bad.append({'field': 'target.apogee_km', 'reason': 'below_perigee',
                    'minimum': tp, 'maximum': hi_km})
    fmp = data.get('find_max_payload', False)
    if fmp is not None and not isinstance(fmp, bool):
        bad.append({'field': 'find_max_payload', 'reason': 'not_allowed',
                    'minimum': None, 'maximum': None, 'allowed': [True, False]})
    q['find_max_payload'] = fmp is True
    if bad:
        raise OrbitInputError(
            'invalid_input', 'Some inputs are missing or outside the accepted range: '
            + ', '.join(b['field'] for b in bad) + '.', bad)
    return q


# --- Motor ------------------------------------------------------------------

def _published_vacuum_isp(mt: str, res: Dict) -> Optional[float]:
    """Motorun kendi sayfasında yayımladığı vakum özgül itkisi [s]."""
    if mt == 'solid':
        v = res.get('isp_vacuum')
    elif mt == 'hybrid':
        v = fv._get(res, 'altitude_performance', 'vacuum_isp')
    else:
        v = fv._get(res, 'design_summary', 'performance', 'isp_vac_s')
    v = fv._num(v)
    return v if v is not None and v > 0.0 else None


def _area(y, x) -> float:
    """Yamuk kuralıyla ∫y dx."""
    return float(np.sum((y[1:] + y[:-1]) * np.diff(x)) / 2.0)


def _refuse(code: str, message: str, field: str = 'results', **extra):
    raise OrbitInputError(code, message, [
        {'field': field, 'reason': code, 'minimum': None, 'maximum': None}], extra)


def engine_model(motor_type: str, results: Dict) -> Dict[str, Any]:
    """Vakum itki ve debi eğrisi, kuru kütle, yakıt (hesap yanıtından)."""
    vehicle = fv.normalize(motor_type, results)
    red = fv.vehicle_build_refusal(motor_type, results, vehicle)
    if red is not None:
        _refuse(red['error'], red['message'], cause=red.get('cause'))
    ft = vehicle['flight_thrust']
    eng = results.get('motor') if (motor_type == 'hybrid'
                                   and isinstance(results.get('motor'), dict)) else results
    dry = vehicle.get('engine_inert_mass')
    burned, loaded = ft['propellant_consumed_kg'], ft['propellant_loaded_kg']
    tb = ft['burn_time']
    if dry is None or not dry > 0.0:
        _refuse(fv.VEHICLE_REFUSAL_ENGINE_MASS, 'The engine mass is not in this engine result.')
    if burned is None or not burned > 0.0 or loaded is None or loaded < burned * (1.0 - 1e-9):
        _refuse('propellant_not_published', 'The propellant mass is not in this engine result.')
    if tb is None or not tb > 0.0:
        _refuse('thrust_not_published', 'The thrust and burn time are not in this engine result.')
    if tb > MAX_BURN_S:
        _refuse('burn_time_too_long', f'The burn time is above {MAX_BURN_S:.0f} s.')
    egri = ft['thrust_curve']
    # Vakumda tasarlanan sıvı motor yer itkisi yayımlamaz; vakum itkisi doğrudan
    # alınır, çıkış alanı terimi EKLENMEZ (o zaten içindedir).
    direct = None
    if egri is None and ft['thrust'] is None and motor_type == 'liquid':
        direct = fv._num(fv._get(eng, 'design_summary', 'performance', 'thrust_vac_N'))
    if egri is not None:
        t, f = np.asarray(egri['time'], float), np.asarray(egri['thrust'], float)
        if t[0] > 0.0:
            t, f = np.r_[0.0, t], np.r_[f[0], f]
    elif ft['thrust'] is not None and ft['thrust'] > 0.0:
        t, f = np.array([0.0, tb]), np.array([ft['thrust']] * 2)
    elif direct is not None and direct > 0.0:
        t, f = np.array([0.0, tb]), np.array([direct] * 2)
    else:
        _refuse('thrust_not_published', 'The thrust and burn time are not in this engine result.')
    if t.size < 2 or np.any(np.diff(t) <= 0.0) or not np.all(np.isfinite(f)) or np.any(f < 0.0):
        _refuse('thrust_curve_invalid', 'The thrust curve of this engine result cannot be used.')

    published = _published_vacuum_isp(motor_type, eng)
    ae, pref = ft['nozzle_exit_area_m2'], ft['thrust_reference_pressure_pa']
    note = None
    if direct is not None:
        ae, pref = 0.0, 0.0
    if ae is not None and pref is not None:
        fv_vac = f + pref * ae
        basis = 'engine_vacuum_thrust' if direct is not None else 'thrust_plus_exit_pressure'
        isp = _area(fv_vac, t) / (burned * G_0)
        # Yerde akış lüleden ayrıldıysa F_ref + p_ref·A_e gerçekten büyük çıkar;
        # motorun yayımladığı değer küçükse o kullanılır (iyimser olmasın).
        if published is not None and published < isp * (1.0 - 1e-9):
            note = {'computed_s': isp, 'engine_page_s': published}
            fv_vac, isp, basis = fv_vac * (published / isp), published, 'engine_vacuum_isp'
    elif published is not None and _area(f, t) > 0.0:
        isp, basis = published, 'engine_vacuum_isp'
        fv_vac = f * (published * burned * G_0 / _area(f, t))
    else:
        _refuse('vacuum_thrust_not_available',
                'The nozzle exit area and the ambient pressure of the thrust curve are needed '
                'to find the vacuum thrust; this engine result has neither these nor a vacuum '
                'specific impulse.')
    if not _area(fv_vac, t) > 0.0:
        _refuse('thrust_not_published', 'The thrust curve of this engine result is zero.')

    if isp > MAX_VACUUM_ISP_S:
        _refuse('vacuum_isp_not_physical', f'The vacuum specific impulse of this engine result is '
                f'{isp:.0f} s, above what chemical rockets reach.')

    # Debi: motorun kendi eğrisi (aynı zaman örnekleri); yoksa vakum itkisiyle orantılı.
    md, md_basis = None, 'proportional_to_vacuum_thrust'
    tc = eng.get('thrust_curve') if isinstance(eng.get('thrust_curve'), dict) else {}
    if egri is not None:
        c = fv._curve(tc.get('time'), tc.get('mass_flow'))
        if c is not None and len(c['time']) == len(egri['time']) and np.allclose(
                c['time'], egri['time'], rtol=0, atol=1e-9 * tb):
            m = np.asarray(c['thrust'], float)
            if m.size == t.size - 1:
                m = np.r_[m[0], m]
            if m.size == t.size and np.all(np.isfinite(m)) and np.all(m >= 0.0) \
                    and _area(m, t) > 0.0:
                md, md_basis = m, 'engine_mass_flow_curve'
    if md is None:
        md = fv_vac.copy()
    md = md * (burned / _area(md, t))

    dia = max([d for d in [vehicle.get('engine_od_m')] + [
        fv.tank_outer_diameter_m(x) for x in (vehicle.get('propellant_tanks') or [])] if d] or [0.0])
    eps = fv._num(eng.get('expansion_ratio'))
    return {'t': t, 'thrust': fv_vac, 'mdot': md, 'burn_time': float(t[-1]),
            'dry': float(dry), 'burned': float(burned), 'loaded': float(loaded),
            'isp': isp, 'isp_engine_page': published, 'thrust_basis': basis,
            'isp_note': note, 'mass_flow_basis': md_basis, 'diameter': dia or None,
            'expansion_ratio': eps,
            'dry_estimate': bool(vehicle.get('engine_inert_mass_is_estimate')),
            'dry_range': vehicle.get('engine_dry_mass_range'),
            'dry_items': [{'key': i['key'], 'mass_kg': _r(i['mass_kg'])}
                          for i in (vehicle.get('engine_inert_mass_items') or [])
                          if isinstance(i, dict) and fv._num(i.get('mass_kg')) is not None]}


class _Burn:
    """Vakum itkisi ve debinin parçalı doğrusal eğrisi; ivme integralleri."""
    _GX = np.array([-math.sqrt(0.6), 0.0, math.sqrt(0.6)])
    _GW = np.array([5.0, 8.0, 5.0]) / 18.0

    def __init__(self, t, thrust, mdot):
        self.t, self.f, self.md = (np.asarray(a, float) for a in (t, thrust, mdot))
        self.T = float(self.t[-1])
        d = np.diff(self.t)
        self.c = np.r_[0.0, np.cumsum(d * (self.md[1:] + self.md[:-1]) / 2.0)]
        self.slope = np.diff(self.md) / d
        self._lt, self._lf, self._lm, self._lc, self._ls = (
            a.tolist() for a in (self.t, self.f, self.md, self.c, self.slope))
        self._lfs = (np.diff(self.f) / d).tolist()

    def burned(self, t):
        t = np.asarray(t, float)
        k = np.clip(np.searchsorted(self.t, t, side='right') - 1, 0, self.t.size - 2)
        dt = t - self.t[k]
        return self.c[k] + dt * (self.md[k] + 0.5 * self.slope[k] * dt)

    def at(self, t: float) -> Tuple[float, float]:
        """(itki, yanan kütle), skaler."""
        k = min(max(bisect.bisect_right(self._lt, t) - 1, 0), len(self._lt) - 2)
        dt = t - self._lt[k]
        return (self._lf[k] + self._lfs[k] * dt,
                self._lc[k] + dt * (self._lm[k] + 0.5 * self._ls[k] * dt))

    def grid(self, m0: float, T: float, n: int):
        """n eşit adım: (h, a0, a_orta, a1, w). a_orta, Simpson toplamı adımın
        ∫(F/m)dt değerine eşit olacak biçimde seçilir: ideal Δv kayıpsızdır."""
        nodes = np.linspace(0.0, T, n + 1)
        ic = self.t[(self.t > 0.0) & (self.t < T)]
        p = np.unique(np.concatenate([nodes, ic])) if ic.size else nodes
        mid, half = (p[1:] + p[:-1]) / 2.0, np.diff(p) / 2.0
        tt = mid[:, None] + half[:, None] * self._GX
        a = np.interp(tt, self.t, self.f) / (m0 - self.burned(tt))
        w = np.r_[0.0, np.cumsum((a @ self._GW) * 2.0 * half)][np.searchsorted(p, nodes)]
        an = np.interp(nodes, self.t, self.f) / (m0 - self.burned(nodes))
        h = T / n
        return h, an[:-1], (6.0 * np.diff(w) / h - an[:-1] - an[1:]) / 4.0, an[1:], w

    def ideal(self, m0: float, T: float) -> float:
        return float(self.grid(m0, T, 48)[4][-1])


# --- Yörünge elemanları -----------------------------------------------------

def elements(x, y, vx, vy) -> Dict[str, float]:
    """Konum ve hızdan düzlem yörüngesi (uzunluk m)."""
    r = math.hypot(x, y)
    h = x * vy - y * vx
    vr, vt = (x * vx + y * vy) / r, h / r
    k = h * vt / MU_EARTH
    e = math.hypot(k - 1.0, vr * h / MU_EARTH)
    p = h * h / MU_EARTH
    energy = 0.5 * (vx * vx + vy * vy) - MU_EARTH / r
    bound = energy < 0.0
    a = -MU_EARTH / (2.0 * energy) if energy != 0.0 else math.inf
    return {'r': r, 'h': h, 'vr': vr, 'vt': vt, 'e': e, 'a': a, 'energy': energy,
            'rp': p / (1.0 + e), 'ra': (2.0 * a - p / (1.0 + e)) if bound else math.inf,
            'bound': bound, 'speed': math.hypot(vx, vy),
            'gamma': math.atan2(vr, vt) if (vr or vt) else 0.0}


_RHO_H0, _RHO_DH, _RHO_N = 0.0, 500.0, 401


def _density_table() -> List[float]:
    """ln ρ, 0–200 km (``six_dof_trajectory``ın atmosferi)."""
    return [math.log(_atmosphere_full(_RHO_H0 + i * _RHO_DH)[0]) for i in range(_RHO_N)]


_LN_RHO = _density_table()
_LN_RHO_NP = np.array(_LN_RHO)


def _density(h: float) -> float:
    u = h / _RHO_DH
    if u >= _RHO_N - 1:
        return 0.0
    if u <= 0.0:
        return math.exp(_LN_RHO[0])
    i = int(u)
    return math.exp(_LN_RHO[i] + (_LN_RHO[i + 1] - _LN_RHO[i]) * (u - i))


def _density_np(h):
    u = np.clip(h / _RHO_DH, 0.0, _RHO_N - 1.001)
    i = u.astype(int)
    rho = np.exp(_LN_RHO_NP[i] + (_LN_RHO_NP[i + 1] - _LN_RHO_NP[i]) * (u - i))
    return np.where(h >= (_RHO_N - 1) * _RHO_DH, 0.0, rho)


# --- Çözücü -----------------------------------------------------------------

class _Unreachable(Exception):
    """İstenen büyüklük aranan aralıkta yok."""


def _root(f, neg, fneg, pos, fpos, ftol=2e-3, xtol=1e-9):
    """f(neg) < 0 ≤ f(pos): 0 ≤ f ≤ ftol veren x (hedefi TUTAN yaka).

    Illinois yöntemi; aralık yavaş daralırsa ikiye bölme.
    """
    gn, gp, width, last = fneg, fpos, abs(pos - neg), 0
    for k in range(80):
        if fpos <= ftol or abs(pos - neg) <= xtol * max(abs(pos), abs(neg)):
            break
        # kesen, sıfırın yarım ftol üstünü hedefler: tutan yakaya düşsün
        aim = min(0.5 * ftol, 0.5 * gp)
        x = pos - (gp - aim) * (pos - neg) / (gp - gn)
        if k % 3 == 2:
            if abs(pos - neg) > 0.25 * width:
                x = 0.5 * (pos + neg)
            width = abs(pos - neg)
        fx = f(x)
        if fx >= 0.0:
            pos, fpos, gp = x, fx, fx
            gn, last = (0.5 * gn if last > 0 else gn), 1
        else:
            neg, gn = x, fx
            gp, last = (0.5 * gp if last < 0 else gp), -1
    return pos


class _Mission:
    """Tek istek: başlangıç durumu, motor, yönlendirme ve arama."""

    def __init__(self, q: Dict[str, Any], eng: Dict[str, Any], deadline: float):
        self.q, self.eng, self.deadline = q, eng, deadline
        self.burn = _Burn(eng['t'], eng['thrust'], eng['mdot'])
        self.mode, self.ign = q['steering'], q['ignition']
        self.pitch = math.radians(q['pitch_deg']) if q['pitch_deg'] is not None else 0.0
        self.cutoff = q['motor_type'] in CUTOFF_MOTORS
        self.rp_t = R_EARTH_EQUATORIAL + q['target_perigee_km'] * 1e3
        self.ra_t = R_EARTH_EQUATORIAL + q['target_apogee_km'] * 1e3
        # Yolun inebileceği en alçak yer: çıkan kademe başladığı yerin (ve 100 km'nin)
        # 10 km altından geçirilmez; hesap, hava içinde uzun uçan bir çözüm önermesin.
        low = min(q['altitude'], 100e3) - 10e3 if q['gamma_deg'] >= 0.0 else 0.0
        self.floor = R_EARTH_EQUATORIAL + max(low, MIN_START_ALTITUDE_M)
        self._start_state()
        self.drag_on = q['altitude'] < DRAG_TOP_M
        self._coasts: Dict[Tuple, Any] = {}
        self.fixed_mass = q['structure'] + eng['dry'] + eng['loaded']

    # -- başlangıç --
    def _start_state(self):
        q = self.q
        r0 = R_EARTH_EQUATORIAL + q['altitude']
        g, lat, az = (math.radians(q[k]) for k in ('gamma_deg', 'latitude_deg', 'azimuth_deg'))
        e = q['speed'] * math.cos(g) * math.sin(az)
        n = q['speed'] * math.cos(g) * math.cos(az)
        up = q['speed'] * math.sin(g)
        self.k_atm = 0.0
        if q['frame'] == 'earth_relative':
            e += OMEGA_EARTH * r0 * math.cos(lat)
        vh = math.hypot(e, n)
        # Yatay hız sıfırsa düzlem azimutla belirlenir.
        s_az = e / vh if vh > 1e-9 else math.sin(az)
        cos_i = max(-1.0, min(1.0, math.cos(lat) * s_az))
        self.inclination = math.acos(cos_i)
        if q['frame'] == 'earth_relative':
            self.k_atm = OMEGA_EARTH * cos_i
        self.x0 = np.array([r0, 0.0, up, vh])
        el = elements(*self.x0)
        if not el['bound']:
            raise OrbitInputError(
                'start_speed_escapes', 'The start speed is already at or above the escape speed '
                'at this altitude.', [{'field': 'start.speed_m_s', 'reason': 'above_maximum',
                                       'minimum': 0.0,
                                       'maximum': math.sqrt(2.0 * MU_EARTH / r0)}])
        self.start_el = el

    def cda(self) -> float:
        d = self.eng['diameter'] or 0.0
        return DRAG_COEFFICIENT * math.pi / 4.0 * d * d if self.drag_on else 0.0

    # -- süzülüş --
    def coast(self, m0: float):
        """(yoğun çözüm, en uzun süzülüş, tepe anı | None)."""
        key = (round(m0, 9) if self.drag_on else 0.0, self.drag_on)
        if key in self._coasts:
            return self._coasts[key]
        from scipy.integrate import solve_ivp
        el = self.start_el
        period = 2.0 * math.pi * math.sqrt(el['a'] ** 3 / MU_EARTH)
        b, k = self.cda() / m0, self.k_atm

        def rhs(_t, y):
            x, z, vx, vz = y
            r2 = x * x + z * z
            r = math.sqrt(r2)
            g = -MU_EARTH / (r2 * r)
            ax, az = g * x, g * z
            if b:
                ux, uz = vx + k * z, vz - k * x
                d = 0.5 * _density(r - R_EARTH_EQUATORIAL) * b * math.hypot(ux, uz)
                ax, az = ax - d * ux, az - d * uz
            return (vx, vz, ax, az)

        rising = self.q['gamma_deg'] > 0.0
        low = min(self.q['altitude'], 100e3) if rising else MIN_START_ALTITUDE_M
        low_r = R_EARTH_EQUATORIAL + low - (1.0 if not rising else 0.0)

        def fell(_t, y):
            return math.hypot(y[0], y[1]) - low_r
        fell.terminal, fell.direction = True, -1

        def top(_t, y):
            return y[0] * y[2] + y[1] * y[3]
        top.direction = -1
        span = max(period, self.q['delay'] + 1.0)
        sol = solve_ivp(rhs, (0.0, span), self.x0, method='DOP853', rtol=1e-12,
                        atol=[1e-4, 1e-4, 1e-7, 1e-7], dense_output=True, events=(fell, top))
        apo = None
        if self.start_el['vr'] > 0.0 and sol.t_events[1].size:
            apo = float(sol.t_events[1][0])
        elif self.start_el['vr'] == 0.0:
            falling = self.start_el['vt'] ** 2 * self.start_el['r'] < MU_EARTH
            apo = 0.0 if falling else (float(sol.t_events[1][0]) if sol.t_events[1].size else None)
        out = (sol.sol, float(sol.t[-1]), apo)
        self._coasts[key] = out
        return out

    def ignition_range(self, m0: float) -> Tuple[float, float]:
        _sol, tmax, apo = self.coast(m0)
        if self.ign == 'start':
            d = self.q['delay']
            if d > tmax:
                raise OrbitInputError(
                    'ignition_too_late', 'With this delay the stage falls into the dense '
                    'atmosphere before ignition.',
                    [{'field': 'ignition.delay_s', 'reason': 'above_maximum',
                      'minimum': 0.0, 'maximum': tmax}])
            return d, d
        if self.ign == 'apogee':
            if apo is None:
                raise OrbitInputError(
                    'apogee_already_passed', 'The stage is already descending at the start, so '
                    'there is no highest point ahead to ignite at.',
                    [{'field': 'ignition.mode', 'reason': 'not_allowed', 'minimum': None,
                      'maximum': None, 'allowed': ['start', 'best']}])
            return apo, apo
        return 0.0, tmax

    # -- hızlı uçuş (sabit adım) --
    def _steps(self, T: float) -> int:
        return int(math.ceil(max(T / 8.0, 32.0) if T <= 480.0 else 60.0 + (T - 480.0) / 20.0))

    def _fly_vacuum(self, grid, state, th0, th1):
        """``fly``ın sürüklemesiz, tanjant yasalı yolu (aynı adım, satır içi)."""
        h, a0s, ams, a1s, _w = grid
        x, y, u, v = state
        n, mu, sqrt = len(a0s), MU_EARTH, math.sqrt
        q = np.linspace(math.tan(th0), math.tan(th1), 2 * n + 1)
        c = 1.0 / np.sqrt(1.0 + q * q)
        up = c * q                               # yukarı ve yatay bileşen
        rows = zip((a0s * up[:-1:2]).tolist(), (a0s * c[:-1:2]).tolist(),
                   (ams * up[1::2]).tolist(), (ams * c[1::2]).tolist(),
                   (a1s * up[2::2]).tolist(), (a1s * c[2::2]).tolist())
        h2, h6 = 0.5 * h, h / 6.0
        rmin2 = x * x + y * y
        for p0, q0, pm, qm, p1, q1 in rows:
            r2 = x * x + y * y
            r = sqrt(r2)
            g, b = p0 / r - mu / (r2 * r), q0 / r
            k1x, k1y = g * x - b * y, g * y + b * x
            u2, v2, xx, yy = u + h2 * k1x, v + h2 * k1y, x + h2 * u, y + h2 * v
            r2 = xx * xx + yy * yy
            r = sqrt(r2)
            g, b = pm / r - mu / (r2 * r), qm / r
            k2x, k2y = g * xx - b * yy, g * yy + b * xx
            u3, v3, xx, yy = u + h2 * k2x, v + h2 * k2y, x + h2 * u2, y + h2 * v2
            r2 = xx * xx + yy * yy
            r = sqrt(r2)
            g, b = pm / r - mu / (r2 * r), qm / r
            k3x, k3y = g * xx - b * yy, g * yy + b * xx
            u4, v4, xx, yy = u + h * k3x, v + h * k3y, x + h * u3, y + h * v3
            r2 = xx * xx + yy * yy
            r = sqrt(r2)
            g, b = p1 / r - mu / (r2 * r), q1 / r
            x += h6 * (u + 2.0 * (u2 + u3) + u4)
            y += h6 * (v + 2.0 * (v2 + v3) + v4)
            u += h6 * (k1x + 2.0 * (k2x + k3x) + g * xx - b * yy)
            v += h6 * (k1y + 2.0 * (k2y + k3y) + g * yy + b * xx)
            r2 = x * x + y * y
            if r2 < rmin2:
                rmin2 = r2
                if r2 < 1e12:
                    break
        return x, y, u, v, sqrt(rmin2)

    def fly(self, grid, T, state, th0=0.0, th1=0.0, path=None):
        """Skaler RK4. Dönüş: (x, y, vx, vy, en küçük r). ``path``: düğüm durumları."""
        if path is None and self.mode == 'auto':
            free = self._fly_vacuum(grid, state, th0, th1)
            # 150 km üstünde kalan yakışta sürükleme hızlı aramada atlanır
            # (yoğunluk < 1e-8 kg/m³); son uçuş (``trace``) onu yine toplar.
            if not self.drag_on or free[4] > R_EARTH_EQUATORIAL + DRAG_SKIP_M:
                return free
        h, a0s, ams, a1s, _w = grid
        a0s, ams, a1s = a0s.tolist(), ams.tolist(), a1s.tolist()
        x, y, u, v = state
        r0 = math.hypot(x, y)
        rx, ry = x / r0, y / r0            # yukarı; yatay = (−ry, rx)
        n, mu = len(a0s), MU_EARTH
        prograde, auto = self.mode == 'prograde', self.mode == 'auto'
        p = math.tan(th0)
        dq = (math.tan(th1) - p) / n
        k, cda, m0 = self.k_atm, self.cda(), self._m0
        drag = cda > 0.0
        burned = self.burn.at
        sqrt = math.sqrt
        rmin2 = x * x + y * y
        h2, h6 = 0.5 * h, h / 6.0
        if path is not None:
            path.append((0.0, x, y, u, v))

        def acc(x, y, u, v, a, s, bm):
            r2 = x * x + y * y
            g = -mu / (r2 * sqrt(r2))
            if prograde:
                w = sqrt(u * u + v * v)
                if w > 1e-9:
                    ux, uy = u / w, v / w
                else:
                    ux, uy = -ry, rx
            elif auto:
                c = 1.0 / sqrt((1.0 + s * s) * r2)
                ux, uy = c * (s * x - y), c * (s * y + x)
            else:
                c = 1.0 / sqrt(1.0 + s * s)
                ux, uy = c * (s * rx - ry), c * (s * ry + rx)
            ax, ay = g * x + a * ux, g * y + a * uy
            if bm:
                q1, q2 = u + k * y, v - k * x
                d = 0.5 * _density(sqrt(r2) - R_EARTH_EQUATORIAL) * bm * sqrt(q1 * q1 + q2 * q2)
                ax, ay = ax - d * q1, ay - d * q2
            return ax, ay

        for i in range(n):
            s0 = p + dq * i
            sm, s1 = s0 + 0.5 * dq, s0 + dq
            bm = cda / (m0 - burned(h * (i + 0.5))[1]) if drag else 0.0
            am = ams[i]
            k1x, k1y = acc(x, y, u, v, a0s[i], s0, bm)
            u2, v2 = u + h2 * k1x, v + h2 * k1y
            k2x, k2y = acc(x + h2 * u, y + h2 * v, u2, v2, am, sm, bm)
            u3, v3 = u + h2 * k2x, v + h2 * k2y
            k3x, k3y = acc(x + h2 * u2, y + h2 * v2, u3, v3, am, sm, bm)
            u4, v4 = u + h * k3x, v + h * k3y
            k4x, k4y = acc(x + h * u3, y + h * v3, u4, v4, a1s[i], s1, bm)
            x, y = x + h6 * (u + 2.0 * (u2 + u3) + u4), y + h6 * (v + 2.0 * (v2 + v3) + v4)
            u += h6 * (k1x + 2.0 * (k2x + k3x) + k4x)
            v += h6 * (k1y + 2.0 * (k2y + k3y) + k4y)
            r2 = x * x + y * y
            if r2 < rmin2:
                rmin2 = r2
                if r2 < 1e12:              # Dünya'nın çok içinde: sayı anlamsız
                    break
            if path is not None:
                path.append((h * (i + 1), x, y, u, v))
        return x, y, u, v, sqrt(rmin2)

    def fly_batch(self, grid, T, states, th0, th1):
        """Tanjant yasası, B uçuş birden (ızgara taraması)."""
        h, a0s, ams, a1s, _w = grid
        x, y, u, v = (states[i].copy() for i in range(4))
        n = len(a0s)
        p = np.tan(th0)
        dq = (np.tan(th1) - p) / n
        cda, k = self.cda(), self.k_atm
        rmin2 = x * x + y * y

        def unit(s):
            c = 1.0 / np.sqrt(1.0 + s * s)
            return s * c, c

        def acc(x, y, u, v, a, up, level, bm):
            r2 = x * x + y * y
            r = np.sqrt(r2)
            g, b = a * up / r - MU_EARTH / (r2 * r), a * level / r
            ax, ay = g * x - b * y, g * y + b * x
            if bm:
                q1, q2 = u + k * y, v - k * x
                d = 0.5 * _density_np(r - R_EARTH_EQUATORIAL) * bm * np.hypot(q1, q2)
                ax, ay = ax - d * q1, ay - d * q2
            return ax, ay

        n0 = unit(p)
        for i in range(n):
            s0 = p + dq * i
            nm, n1 = unit(s0 + 0.5 * dq), unit(s0 + dq)
            bm = cda / (self._m0 - self.burn.at(h * (i + 0.5))[1]) if cda else 0.0
            k1x, k1y = acc(x, y, u, v, a0s[i], *n0, bm)
            u2, v2 = u + 0.5 * h * k1x, v + 0.5 * h * k1y
            k2x, k2y = acc(x + 0.5 * h * u, y + 0.5 * h * v, u2, v2, ams[i], *nm, bm)
            u3, v3 = u + 0.5 * h * k2x, v + 0.5 * h * k2y
            k3x, k3y = acc(x + 0.5 * h * u2, y + 0.5 * h * v2, u3, v3, ams[i], *nm, bm)
            u4, v4 = u + h * k3x, v + h * k3y
            k4x, k4y = acc(x + h * u3, y + h * v3, u4, v4, a1s[i], *n1, bm)
            x = x + h / 6.0 * (u + 2.0 * (u2 + u3) + u4)
            y = y + h / 6.0 * (v + 2.0 * (v2 + v3) + v4)
            u = u + h / 6.0 * (k1x + 2.0 * (k2x + k3x) + k4x)
            v = v + h / 6.0 * (k1y + 2.0 * (k2y + k3y) + k4y)
            rmin2 = np.minimum(rmin2, x * x + y * y)
            n0 = n1
        return x, y, u, v, np.sqrt(rmin2)

    # -- amaç --
    def score(self, x, y, u, v, rmin) -> float:
        """J [km]: min(enberi, enöte) payı; ``floor`` altına inen yol cezalıdır."""
        el = elements(x, y, u, v)
        j = min(el['rp'] - self.rp_t, el['ra'] - self.ra_t) / 1e3
        return j - FLOOR_PENALTY * max(self.floor - rmin, 0.0) / 1e3

    def score_np(self, x, y, u, v, rmin):
        r = np.hypot(x, y)
        h = x * v - y * u
        vr, vt = (x * u + y * v) / r, h / r
        e = np.hypot(h * vt / MU_EARTH - 1.0, vr * h / MU_EARTH)
        p = h * h / MU_EARTH
        with np.errstate(divide='ignore', invalid='ignore'):
            ra = np.where(e < 1.0, p / np.maximum(1.0 - e, 1e-12), np.inf)
        j = np.minimum(p / (1.0 + e) - self.rp_t, ra - self.ra_t) / 1e3
        j = j - FLOOR_PENALTY * np.maximum(self.floor - rmin, 0.0) / 1e3
        return np.where(np.isfinite(j), j, -1e9)

    # -- arama --
    def setup(self, m0, T):
        self._m0, self._T = m0, T
        self._grid = self.burn.grid(m0, T, self._steps(T))
        self._sol = self.coast(m0)[0]
        return self._grid

    def _value(self, tc, th0, th1) -> float:
        if abs(th0) > _ANGLE_LIMIT or abs(th1) > _ANGLE_LIMIT or not self._lo <= tc <= self._hi:
            return -1e9
        return self.score(*self.fly(self._grid, self._T, self._sol(tc).tolist(), th0, th1))

    def _coarse(self, n_tc: int, n_th: int):
        """Izgaradaki J ve ayrı tepelerin tohumları (en iyiden kötüye)."""
        tcs = np.linspace(self._lo, self._hi, n_tc) if self._hi > self._lo else np.array([self._lo])
        ths = np.radians(np.linspace(-84.0, 84.0, n_th))
        g = np.meshgrid(tcs, ths, ths, indexing='ij')
        tc, a, b = (z.ravel() for z in g)
        st = np.array([self._sol(z) for z in tcs])       # (n_tc, 4)
        states = st[np.repeat(np.arange(tcs.size), n_th * n_th)].T
        j = self.score_np(*self.fly_batch(self._grid, self._T, states, a, b)).reshape(g[0].shape)
        # yerel tepeler: 26 komşusundan küçük olmayan hücreler
        pad = np.pad(j, 1, constant_values=-np.inf)
        peak = np.ones_like(j, bool)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for dk in (-1, 0, 1):
                    if di or dj or dk:
                        peak &= j >= pad[1 + di:pad.shape[0] - 1 + di, 1 + dj:pad.shape[1] - 1 + dj,
                                         1 + dk:pad.shape[2] - 1 + dk]
        idx = np.argwhere(peak)
        order = np.argsort([-j[tuple(i)] for i in idx], kind='stable')
        seeds = [(float(tcs[i[0]]), float(ths[i[1]]), float(ths[i[2]])) for i in idx[order]]
        return seeds, float(j.max()), (tcs[1] - tcs[0] if tcs.size > 1 else 0.0), float(ths[1] - ths[0])

    def _simplex(self, x0, dtc, dth, tol=1e-4, maxfev=600):
        """Nelder–Mead tırmanışı; (J, (tc, θ0, θ1))."""
        from scipy.optimize import minimize
        free_tc = self._hi > self._lo
        ts = 100.0

        def f(z):
            return -(self._value(z[2] * ts, z[0], z[1]) if free_tc
                     else self._value(self._lo, z[0], z[1]))
        z0 = [x0[1], x0[2]] + ([x0[0] / ts] if free_tc else [])
        steps = [dth, dth] + ([dtc / ts] if free_tc else [])
        sim = [list(z0)]
        for i, d in enumerate(steps):
            z = list(z0)
            z[i] += d
            if i < 2 and abs(z[i]) > _ANGLE_LIMIT:  # sınırın dışı: öbür yöne
                z[i] -= 2.0 * d
            if i == 2 and z[i] * ts > self._hi:
                z[i] -= 2.0 * d
            sim.append(z)
        o = minimize(f, z0, method='Nelder-Mead',
                     options={'initial_simplex': np.array(sim), 'xatol': 1e-7, 'fatol': tol,
                              'maxfev': maxfev, 'adaptive': False})
        z = o.x
        return -float(o.fun), (float(z[2] * ts) if free_tc else self._lo, float(z[0]), float(z[1]))

    def best(self, m0, T, warm=None, dense=False):
        """Verilen yakış için en iyi (J, (tc, θ0, θ1)); yakınsama bayrağı."""
        self._lo, self._hi = self.ignition_range(m0)
        self.setup(m0, T)
        if self.mode != 'auto':
            return self._best_plain()
        many = self._hi > self._lo
        seeds, top, dtc, dth = self._coarse((41 if dense else 17) if many else 1,
                                            25 if dense else 13)
        runs = []
        if warm is not None:
            w = (min(max(warm[0], self._lo), self._hi), warm[1], warm[2])
            runs.append(self._simplex(w, 0.05 * dtc if many else 0.0, 0.05 * dth))
        # Ara adımlarda ızgara yalnız sıcak başlangıçtan iyi bir nokta gördüyse
        # oradan da inilir; son adımda (dense) en iyi dört tepe ayrı ayrı denenir.
        if dense or not runs or top > runs[0][0]:
            for t in seeds[:4 if dense else 1]:
                runs.append(self._simplex(t, dtc, dth))
        top_j = max(r[0] for r in runs)
        # Tepeye göre bakışık iki eşdeğer çözümden erken ateşleyen seçilir.
        j, z = min((r for r in runs if r[0] >= top_j - 5e-3), key=lambda r: (round(r[1][0], 1), -r[0]))
        # simpleksin erken büzülmesine karşı: aynı noktadan yeni simpleks
        for _ in range(4):
            j2, z2 = self._simplex(z, 0.05 * dtc if many else 0.0, 0.05 * dth)
            gain, (j, z) = j2 - j, ((j2, z2) if j2 > j else (j, z))
            if gain < 1e-3:
                break
        self._ok = j >= top - 1e-3 and gain < 1e-2
        return j, z

    # -- hız boyunca / sabit açı: açı aranmaz, yalnız ateşleme anı --
    def _plain_path(self, tc):
        """Tek uçuşun düğümlerinde (t, J)."""
        path: List[Tuple] = []
        self.fly(self._grid, self._T, self._sol(tc).tolist(), self.pitch, self.pitch, path)
        a = np.array(path).T
        rmin = np.minimum.accumulate(np.hypot(a[1], a[2]))
        return a[0], self.score_np(a[1], a[2], a[3], a[4], rmin)

    def _plain_value(self, tc) -> float:
        """Karşılaştırma değeri: hedefi en erken tutan; tutmuyorsa sondaki J."""
        t, j = self._plain_path(tc)
        if self.cutoff:
            k = np.flatnonzero(j >= 0.0)
            if k.size:
                i = int(k[0])
                tx = t[i] if i == 0 else t[i - 1] + (t[i] - t[i - 1]) * (-j[i - 1]) / (j[i] - j[i - 1])
                return 1e6 * (1.0 - tx / self._T) + 1.0
        return float(j[-1]) if t.size == len(self._grid[1]) + 1 else -1e9

    def _best_plain(self):
        from scipy.optimize import minimize_scalar
        self._ok = True
        if self._hi <= self._lo:
            v, tc = self._plain_value(self._lo), self._lo
        else:
            ts = np.linspace(self._lo, self._hi, 49)
            vs = [self._plain_value(x) for x in ts]
            i = int(np.argmax(vs))
            v, tc = vs[i], float(ts[i])
            o = minimize_scalar(lambda x: -self._plain_value(x), method='bounded',
                                bounds=(ts[max(i - 1, 0)], ts[min(i + 1, 48)]),
                                options={'xatol': 1e-3})
            if -o.fun > v:
                v, tc = -float(o.fun), float(o.x)
        return v, (tc, self.pitch, self.pitch)

    def _crossing(self, m0) -> Optional[Tuple[float, Tuple]]:
        """Açısı verilmiş uçuşta hedefin tuttuğu ilk an (katıda son giriş)."""
        from scipy.optimize import brentq
        _v, z = self.best(m0, self.burn.T)
        t, j = self._plain_path(z[0])
        k = np.flatnonzero((j[1:] >= 0.0) & (j[:-1] < 0.0))
        if not k.size or (not self.cutoff and j[-1] < 0.0):
            return None
        i = int(k[0] if self.cutoff else k[-1])
        st = self._sol(z[0]).tolist()

        def f(T):
            g = self.burn.grid(m0, T, self._steps(T))
            return self.score(*self.fly(g, T, st, self.pitch, self.pitch))
        lo, hi = float(t[i]) or 1e-6 * self.burn.T, float(t[i + 1])
        if f(lo) >= 0.0:
            return lo, z
        if f(hi) < 0.0:
            hi = min(hi * 1.001, self.burn.T)
            if f(hi) < 0.0:
                return None
        T = brentq(f, lo, hi, xtol=1e-9 * self.burn.T)
        return min(T + 1e-7 * self.burn.T, self.burn.T), z

    def reach(self, m0, warm=None) -> Tuple[float, Tuple]:
        """Hedefe varış ölçüsü (≥ 0: varır), tam yakış."""
        j, z = self.best(m0, self.burn.T, warm)
        return j, z

    def gentlest(self, m0, z) -> Tuple[float, Tuple]:
        """Hedefi tutan tam yakışlar içinde en az dönen (yakıtı artan katı motor).

        Önce sabit yerel açı denenir; yetmezse en yüksek enberi çözümüne (``z``,
        hedefi tutar) doğru yalnız gerektiği kadar yaklaşılır.
        """
        from scipy.optimize import minimize
        j_top, z = self.best(m0, self.burn.T, z)
        many = self._hi > self._lo
        tcs = np.linspace(self._lo, self._hi, 41) if many else np.array([self._lo])
        ths = np.radians(np.linspace(-84.0, 84.0, 57))
        tc, th = (a.ravel() for a in np.meshgrid(tcs, ths, indexing='ij'))
        st = np.array([self._sol(t) for t in tcs])[np.repeat(np.arange(tcs.size), ths.size)].T
        j = self.score_np(*self.fly_batch(self._grid, self._T, st, th, th))
        i = int(np.argmax(j))
        o = minimize(lambda q: -self._value(q[1] * 100.0 if many else self._lo, q[0], q[0]),
                     [th[i], tc[i] / 100.0][:1 + many], method='Nelder-Mead',
                     options={'xatol': 1e-6, 'fatol': 1e-3, 'maxfev': 300,
                              'initial_simplex': ([[th[i], tc[i] / 100.0], [th[i] + 0.05, tc[i] / 100.0],
                                                   [th[i], max(tc[i] / 100.0 - 0.1, self._lo / 100.0) + 0.05]]
                                                  if many else [[th[i]], [th[i] + 0.05]])})
        flat = (float(o.x[1] * 100.0) if many else self._lo, float(o.x[0]), float(o.x[0]))
        j_flat = self._value(*flat)
        if j_flat >= 0.0:
            return j_flat, flat

        def mix(w):
            return tuple(a + w * (b - a) for a, b in zip(flat, z))
        ws = np.linspace(0.0, 1.0, 21)
        k = next((n for n, w in enumerate(ws) if self._value(*mix(w)) >= 0.0), None)
        if k is None:                            # yuvarlama payı: en yüksek enberi çözümü kalır
            return j_top, z
        lo, hi = float(ws[k - 1]), float(ws[k])
        for _ in range(30):
            mid = 0.5 * (lo + hi)
            lo, hi = (lo, mid) if self._value(*mix(mid)) >= 0.0 else (mid, hi)
        return self._value(*mix(hi)), mix(hi)

    def shortest_burn(self, m0, warm, j_full) -> Tuple[float, Tuple]:
        """J*(T) = 0 veren en kısa yakış (auto). Tam yakışın hedefi tuttuğu bilinir."""
        full, state = self.burn.T, {'z': warm}

        def f(T):
            j, z = self.best(m0, T, state['z'])
            state['z'] = z
            if j >= 0.0:
                state['ok'] = (T, z)
            return j
        hi, fhi = full, j_full
        for _ in range(3):
            lo = hi * 0.8
            flo = f(lo)
            while flo >= 0.0:
                hi, fhi, lo = lo, flo, lo * 0.8
                if lo < 1e-3 * full:
                    raise _Unreachable()
                flo = f(lo)
            T = _root(f, lo, flo, hi, fhi)
            z = state['ok'][1] if state.get('ok', (None,))[0] == T else state['z']
            j, z = self.best(m0, T, z, dense=True)
            if j < 0.05:
                break
            hi, fhi, state['z'] = T, j, z        # sık ızgara daha iyisini buldu
        self._ok = self._ok and j < 0.05
        return T, z

    def needed_dv(self, m0, warm) -> Optional[float]:
        """Hedef tutmuyorsa gereken ideal Δv: aynı itki ve debi, daha uzun yakış.

        İtki ve debi eğrisi zamanda s kat uzatılır, başlangıç kütlesi aynı kalır;
        hedefi tutturan en küçük s aranır. Kütlenin %98'i yanmadan varılamıyorsa
        ``None``.
        """
        real, state = self.burn, {'z': warm}
        c, mp = self.eng['isp'] * G_0, self.eng['burned']

        def f(w):
            k = m0 * (1.0 - math.exp(-w / c)) / mp
            self.burn = _Burn(real.t * k, real.f, real.md)
            j, z = self.best(m0, self.burn.T, state['z'])
            state['z'] = z
            return j if self.mode == 'auto' else min(j, 1.0)
        lo, top = c * math.log(m0 / (m0 - mp)), c * math.log(1.0 / 0.02)
        flo, step, hi, fhi = None, 0.1 * lo, None, None
        try:
            while lo < top:
                x = min(lo + step, top)
                fx = f(x)
                if fx >= 0.0:
                    hi, fhi = x, fx
                    break
                lo, flo, step = x, fx, step * 1.6
            if hi is None:
                return None
            if self.mode == 'auto':
                return _root(f, lo, f(lo) if flo is None else flo, hi, fhi, xtol=1e-8)
            for _ in range(30):                  # J sıçrayabilir: ikiye bölme
                mid = 0.5 * (lo + hi)
                lo, hi = (lo, mid) if f(mid) >= 0.0 else (mid, hi)
            return hi
        finally:
            self.burn = real

    def max_payload(self, warm) -> Dict[str, Any]:
        """Hedefe taşınabilen en büyük yük (tam yakış, aynı başlangıç durumu)."""
        state = {'z': warm}

        def f(p):
            if _time.monotonic() > self.deadline:
                raise TimeoutError()
            j, z = self.best(self.fixed_mass + p, self.burn.T, state['z'])
            state['z'] = z
            return j
        try:
            tiny = 1e-6 * self.fixed_mass
            j0 = f(tiny)
            if self.mode != 'auto':
                return self._max_payload_scan(f, tiny, j0)
            if j0 < 0.0:
                return {'kg': None, 'status': 'none',
                        'reason': self.miss_reason(self.fixed_mass + tiny, state['z'])}
            lo, flo, hi = tiny, j0, max(self.q['payload'], 0.02 * self.fixed_mass)
            fhi = f(hi)
            while fhi >= 0.0:
                lo, flo, hi = hi, fhi, hi * 2.0
                if hi > MAX_MASS_KG * 10:
                    return {'kg': None, 'status': 'not_evaluated', 'reason': 'above_search_limit'}
                fhi = f(hi)
            kg = _root(f, hi, fhi, lo, flo)
        except TimeoutError:
            return {'kg': None, 'status': 'not_evaluated', 'reason': 'time_limit'}
        return {'kg': kg, 'status': 'ok', 'reason': None,
                'reserve_m_s': GUIDANCE_RESERVE_M_S,
                'kg_with_reserve': self._payload_with_reserve(kg, state['z'])}

    def _payload_with_reserve(self, kg, warm) -> Optional[float]:
        """Hedefe varınca GUIDANCE_RESERVE_M_S kalan en büyük yük; yoksa ``None``."""
        from scipy.optimize import brentq
        state, full = {'z': warm}, self.burn.T

        def f(p):
            if _time.monotonic() > self.deadline:
                raise TimeoutError()
            m0 = self.fixed_mass + p
            goal = self.burn.ideal(m0, full) - GUIDANCE_RESERVE_M_S
            if goal <= 0.0:
                return -1e9
            T = brentq(lambda t: self.burn.ideal(m0, t) - goal, 1e-9 * full, full, xtol=1e-9 * full)
            j, z = self.best(m0, T, state['z'])
            state['z'] = z
            return j
        try:
            tiny = 1e-6 * self.fixed_mass
            flo = f(tiny)
            return _root(f, kg, f(kg), tiny, flo) if flo >= 0.0 else None
        except TimeoutError:
            return None

    def miss_reason(self, m0, z) -> str:
        """Hedef neden tutmadı: hız mı yetmedi, yakış hedef irtifaya varmadan mı bitti."""
        self.setup(m0, self.burn.T)
        x, y, u, v, _rm = self.fly(self._grid, self.burn.T, self._sol(z[0]).tolist(), z[1], z[2])
        el = elements(x, y, u, v)
        low = el['r'] < self.rp_t - 1e3 * _REACH_TOL_KM
        fast = el['speed'] ** 2 * el['r'] >= 0.98 * MU_EARTH      # çember hızına erişti
        return 'burnout_below_target_altitude' if low and fast else 'delta_v_too_low'

    def _max_payload_scan(self, f, tiny, j0):
        """Açısı aranmayan uçuş: J yükle tekdüze değildir; önce tarama."""
        ps = np.r_[tiny, np.geomspace(1e-3, 30.0, 40) * self.fixed_mass]
        js = [j0] + [f(p) for p in ps[1:]]
        k = [i for i, j in enumerate(js) if j >= 0.0]
        if not k:
            return {'kg': None, 'status': 'none', 'reason': 'steering_does_not_reach_target'}
        if k[-1] == len(ps) - 1:
            return {'kg': None, 'status': 'not_evaluated', 'reason': 'above_search_limit'}
        lo, hi = float(ps[k[-1]]), float(ps[k[-1] + 1])
        for _ in range(26):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if f(mid) >= 0.0 else (lo, mid)
        return {'kg': lo, 'status': 'ok', 'reason': None}

    # -- sıkı toleranslı son uçuş --
    def trace(self, m0, z, T, n=160):
        """DOP853 ile ateşlemeden yakış sonuna; durum + dört Δv toplamı."""
        from scipy.integrate import solve_ivp
        tc, th0, th1 = z
        st = self.coast(m0)[0](tc)
        r0 = math.hypot(st[0], st[1])
        rx, ry = st[0] / r0, st[1] / r0
        p, dq = math.tan(th0), math.tan(th1) - math.tan(th0)
        cda, k, at = self.cda(), self.k_atm, self.burn.at

        def direction(t, x, q, u, v):
            if self.mode == 'prograde':
                w = math.hypot(u, v)
                return (u / w, v / w) if w > 1e-9 else (-ry, rx)
            s = p + dq * t / T
            c = 1.0 / math.sqrt(1.0 + s * s)
            if self.mode == 'auto':
                r = math.hypot(x, q)
                return c * (s * x - q) / r, c * (s * q + x) / r
            return c * (s * rx - ry), c * (s * ry + rx)

        def rhs(t, y):
            x, q, u, v = y[0], y[1], y[2], y[3]
            f, b = at(min(t, T))
            m = m0 - b
            a = f / m
            r2 = x * x + q * q
            r = math.sqrt(r2)
            g = MU_EARTH / r2
            ux, uy = direction(t, x, q, u, v)
            ax, ay = -g * x / r + a * ux, -g * q / r + a * uy
            w = math.hypot(u, v) or 1e-12
            drag = 0.0
            if cda:
                q1, q2 = u + k * q, v - k * x
                d = 0.5 * _density(r - R_EARTH_EQUATORIAL) * cda / m * math.hypot(q1, q2)
                ax, ay = ax - d * q1, ay - d * q2
                drag = d * (q1 * u + q2 * v) / w
            return (u, v, ax, ay, a, g * (x * u + q * v) / (r * w),
                    a * (1.0 - (ux * u + uy * v) / w), drag)
        def ground(_t, y):
            return math.hypot(y[0], y[1]) - R_EARTH_EQUATORIAL
        ground.terminal, ground.direction = True, -1
        ts = np.linspace(0.0, T, n + 1)
        o = solve_ivp(rhs, (0.0, T), np.r_[st, 0.0, 0.0, 0.0, 0.0], method='DOP853',
                      rtol=1e-11, atol=[1e-4, 1e-4, 1e-7, 1e-7] + [1e-7] * 4,
                      t_eval=ts, max_step=T / 25.0, events=ground)
        ys = o.y
        if o.t_events[0].size:                   # yakış bitmeden yere çarptı
            ts = np.r_[o.t, o.t_events[0][0]]
            ys = np.column_stack([o.y, o.y_events[0][0]])
        if not o.success or ys.shape[1] != ts.size or not np.all(np.isfinite(ys)):
            raise _Unreachable('trace')
        pitch = []
        for i, t in enumerate(ts):
            x, q, u, v = ys[:4, i]
            ux, uy = direction(t, x, q, u, v)
            r = math.hypot(x, q)
            pitch.append(math.degrees(math.atan2((ux * x + uy * q) / r, (uy * x - ux * q) / r)))
        return ts, ys, pitch


# --- Yanıt ------------------------------------------------------------------

def _say(code: str, text: str, severity: Optional[str] = None, **params) -> Dict[str, Any]:
    d = {'code': code, 'params': params, 'text': text}
    if severity:
        d['severity'] = severity
    return d


def _r(v, n=6):
    """JSON sayısı: sonsuz ve tanımsız ``None``; anlamlı n+? basamak."""
    if v is None or not math.isfinite(v):
        return None
    return float(f'{v:.{n + 3}g}')


def _fall(el: Dict[str, float]) -> Optional[Tuple[float, float]]:
    """Havasız balistik düşüş: (yakış sonundan süre [s], açı [rad])."""
    if el['rp'] >= R_EARTH_EQUATORIAL or el['r'] <= R_EARTH_EQUATORIAL:
        return None
    e, p = el['e'], el['h'] ** 2 / MU_EARTH
    if not el['bound'] or e < 1e-12 or el['h'] <= 0.0:
        return None
    nu0 = math.atan2(el['vr'] * el['h'] / MU_EARTH, el['h'] * el['vt'] / MU_EARTH - 1.0) % (2 * math.pi)
    c = (p / R_EARTH_EQUATORIAL - 1.0) / e
    if abs(c) > 1.0:
        return None
    nu1 = 2.0 * math.pi - math.acos(c)

    def mean(nu):
        ea = 2.0 * math.atan2(math.sqrt(1.0 - e) * math.sin(nu / 2.0),
                              math.sqrt(1.0 + e) * math.cos(nu / 2.0))
        return (ea - e * math.sin(ea)) % (2.0 * math.pi)
    dm = (mean(nu1) - mean(nu0)) % (2.0 * math.pi)
    return dm * math.sqrt(el['a'] ** 3 / MU_EARTH), nu1 - nu0


def _after(el: Dict[str, float], x, y, fall) -> List[Tuple[float, float]]:
    """Yakış sonrası yol: tam tur, yüzeye düşüş ya da kaçış kolu."""
    e, p = el['e'], el['h'] ** 2 / MU_EARTH
    if el['h'] <= 0.0 or el['r'] <= R_EARTH_EQUATORIAL:
        return []
    phi0 = math.atan2(y, x)
    nu0 = math.atan2(el['vr'] * el['h'] / MU_EARTH, el['h'] * el['vt'] / MU_EARTH - 1.0)
    if fall is not None:
        end = fall[1]
    elif el['bound']:
        end = 2.0 * math.pi
    else:
        c = (p / (6.0 * el['r']) - 1.0) / e
        end = math.acos(max(-1.0, min(1.0, c))) - nu0
    out = []
    for i in range(1, 182):
        d = end * i / 181.0
        r = p / (1.0 + e * math.cos(nu0 + d))
        out.append((r * math.cos(phi0 + d), r * math.sin(phi0 + d)))
    return out


def solve(data: Any, time_limit_s: float = 9.0) -> Dict[str, Any]:
    """``POST /api/orbit-insertion`` gövdesinden yanıt sözlüğü (sözleşme A)."""
    t_start = _time.monotonic()
    q = parse_request(data)
    try:
        eng = engine_model(q['motor_type'], q['results'])
    except OrbitInputError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError,
            ZeroDivisionError, OverflowError) as exc:
        raise OrbitInputError(
            'engine_result_not_usable', 'The engine result in this request cannot be read.',
            [{'field': 'results', 'reason': 'engine_result_not_usable',
              'minimum': None, 'maximum': None}]) from exc
    # Motorun okunması ilk istekte modül yükler; yük aramasına yine de süre kalsın.
    ms = _Mission(q, eng, max(t_start + time_limit_s, _time.monotonic() + 0.6 * time_limit_s))
    m0 = ms.fixed_mass + q['payload']
    el0 = ms.start_el
    if min(el0['rp'] - ms.rp_t, el0['ra'] - ms.ra_t) >= 0.0:
        raise OrbitInputError(
            'already_in_target_orbit', 'The start altitude and speed already meet the target '
            'orbit; no burn is needed.', [{'field': 'start.speed_m_s', 'reason': 'above_maximum',
                                           'minimum': 0.0, 'maximum': None}])
    warnings: List[Dict] = []
    full = ms.burn.T
    j_full, z = ms.reach(m0)
    ok = ms._ok
    # Süzülüş yüksek başlasa da yakış 120 km altına inebilir: sürükleme açılır.
    if not ms.drag_on:
        rmin = ms.fly(ms._grid, full, ms._sol(z[0]).tolist(), z[1], z[2])[4]
        rmin = min(rmin, math.hypot(*ms._sol(z[0])[:2]))
        if rmin < R_EARTH_EQUATORIAL + DRAG_TOP_M:
            ms.drag_on = True
            j_full, z = ms.reach(m0, warm=z)
            ok = ms._ok

    available = ms.burn.ideal(m0, full)
    reached_full = j_full >= 0.0
    T, needed, margin_reason = full, None, None
    if ms.mode == 'auto':
        if reached_full:
            try:
                T_min, z_min = ms.shortest_burn(m0, z, j_full)
                needed = ms.burn.ideal(m0, T_min)
                if ms.cutoff:
                    T, z, ok = T_min, z_min, ms._ok
            except _Unreachable:
                margin_reason = 'not_found'
        else:
            j_full, z = ms.best(m0, full, z, dense=True)
            ok = ms._ok
        if reached_full and not ms.cutoff:
            j_full, z = ms.gentlest(m0, z)
    else:
        cross = ms._crossing(m0)
        ms.setup(m0, full)
        if cross is not None:
            needed = ms.burn.ideal(m0, cross[0])
            z = cross[1]
            if ms.cutoff:
                T = cross[0]
    if needed is None and margin_reason is None:
        needed = ms.needed_dv(m0, z)
        if needed is None:
            margin_reason = ('steering_does_not_reach_target' if ms.mode != 'auto'
                             else 'single_burn_cannot_reach_target')
        ms.setup(m0, full)
    ms._m0 = m0
    try:
        ts, ys, pitch = ms.trace(m0, z, T)
    except _Unreachable:
        raise OrbitInputError('trajectory_not_solved',
                              'The trajectory could not be integrated for these inputs.') from None
    return _answer(q, eng, ms, m0, z, T, ts, ys, pitch, available, needed, margin_reason,
                   ok, warnings)


def _answer(q, eng, ms, m0, z, T, ts, ys, pitch, available, needed, margin_reason, ok, warnings):
    RE = R_EARTH_EQUATORIAL
    tc = z[0]
    coast = ms.coast(m0)[0]
    nc = 60 if tc > 0.0 else 0
    tcs = np.linspace(0.0, tc, nc + 1)[:-1] if nc else np.array([])
    cst = np.array([coast(t) for t in tcs]).reshape(-1, 4)
    r_burn = np.hypot(ys[0], ys[1])
    alt_all = np.r_[np.hypot(cst[:, 0], cst[:, 1]) if nc else np.array([]), r_burn] - RE
    end = len(ts) - 1
    hit = bool(ts[end] < T * (1.0 - 1e-12))

    el = elements(*ys[:4, end])
    fuel_used = float(ms.burn.burned(ts[end]))
    mass_end = m0 - fuel_used
    rp_km, ra_km = (el['rp'] - RE) / 1e3, (el['ra'] - RE) / 1e3
    reached = (not hit and rp_km >= q['target_perigee_km'] - _REACH_TOL_KM
               and ra_km >= q['target_apogee_km'] - _REACH_TOL_KM)
    if hit:
        code = 'impact_before_burnout'
    elif not el['bound']:
        code = 'escape'
    elif rp_km < ENTRY_INTERFACE_KM:
        code = 'suborbital'
    else:
        code = 'orbit' if reached else 'orbit_target_missed'

    ideal, grav, steer, drag = (float(v) for v in ys[4:8, end])
    v0, v1 = math.hypot(*ys[2:4, 0]), el['speed']
    margin = None if needed is None else available - needed
    if margin is None:
        prop_margin = None
    elif margin >= 0.0:
        if ms.cutoff and reached:
            prop_margin = eng['burned'] - fuel_used
        else:                                    # susturulmayan motorda eşdeğer yakıt
            from scipy.optimize import brentq
            prop_margin = eng['burned'] - float(ms.burn.burned(brentq(
                lambda t: ms.burn.ideal(m0, t) - needed, 1e-9 * ms.burn.T, ms.burn.T)))
    else:                                        # aynı Isp ile eksik yakıt
        mf = m0 - eng['burned']
        x = needed / (eng['isp'] * G_0)
        prop_margin = -(mf * math.exp(x) - m0) if x < 50.0 else None
        if prop_margin is not None and -prop_margin > 10.0 * eng['loaded']:
            prop_margin = None                   # on kat yakıt: sayı yol göstermez

    fall = _fall(el) if code == 'suborbital' else None
    apogee_alt = float(alt_all[:nc + end + 1].max())
    if code == 'suborbital' and el['vr'] > 0.0:
        apogee_alt = max(apogee_alt, el['ra'] - RE)
    phi = np.unwrap(np.arctan2(ys[1], ys[0]))
    phi_c = np.unwrap(np.arctan2(cst[:, 1], cst[:, 0])) if nc else np.array([])

    eps = eng['expansion_ratio']
    if eps is not None and eps < HIGH_ALTITUDE_EXPANSION[0]:
        lo, hi, top = HIGH_ALTITUDE_EXPANSION
        warnings.append(_say(
            'expansion_ratio_low', f'Nozzle expansion ratio {eps:.3g}. Nozzles that work at 100 km '
            f'and above typically use {lo:.0f} to {hi:.0f} (Sutton & Biblarz, 9th ed., p. 59); this '
            'one leaves part of the vacuum specific impulse unused.', 'info',
            expansion_ratio=_r(eps), typical_low=lo, typical_high=hi, highest=top))
    if code in ('orbit', 'orbit_target_missed') and rp_km < SHORT_LIFE_ALTITUDE_KM:
        warnings.append(_say(
            'perigee_short_life', f'Perigee {rp_km:.0f} km. Below {SHORT_LIFE_ALTITUDE_KM:.0f} km '
            'most spacecraft re-enter within a few hours.', 'warning',
            perigee_km=_r(rp_km), limit_km=SHORT_LIFE_ALTITUDE_KM))
    if reached and (ra_km is None or ra_km > q['target_apogee_km'] + APOGEE_NOTE_KM):
        warnings.append(_say(
            'apogee_above_target', 'The highest point of the orbit is above the target. The target '
            'is met when the lowest and the highest points are at least as high as asked.', 'info',
            apogee_km=_r(ra_km), target_apogee_km=_r(q['target_apogee_km'])))
    if reached and margin is not None and margin < GUIDANCE_RESERVE_M_S:
        warnings.append(_say(
            'margin_below_reserve', f'Margin {margin:.0f} m/s. Pegasus XL payload figures keep a '
            f'{GUIDANCE_RESERVE_M_S:.0f} m/s guidance reserve.', 'warning',
            margin_m_s=_r(margin), reserve_m_s=GUIDANCE_RESERVE_M_S))
    if reached and not ms.cutoff and margin is not None and margin > 1.0:
        warnings.append(_say(
            'solid_burns_all', 'A solid motor burns all its propellant; the surplus goes into an '
            'orbit higher than the target.', 'info'))
    if end > 0:
        # uzaydaki açı = yerel açı − alınan yol açısı
        in_space = np.unwrap(np.radians(pitch[:end + 1]) - phi[:end + 1])
        rate = float(np.degrees(np.max(np.abs(np.diff(in_space) / np.diff(ts[:end + 1])))))
        if rate > TURN_RATE_NOTE_DEG_S:
            warnings.append(_say(
                'fast_turn', f'This steering turns the stage at up to {rate:.3g} deg/s. Saturn V '
                f'guidance kept its upper stages within {TURN_RATE_NOTE_DEG_S:.0f} deg/s; check that '
                'the stage can turn this fast.', 'warning', rate_deg_s=_r(rate),
                reference_deg_s=TURN_RATE_NOTE_DEG_S))
    if float(alt_all[:nc + end + 1].min()) < MIN_START_ALTITUDE_M:
        warnings.append(_say(
            'dense_atmosphere', 'The path goes below 50 km during the burn. Heating and '
            'aerodynamic loads there are not calculated.', 'critical',
            lowest_altitude_m=_r(float(alt_all[:nc + end + 1].min())), limit_m=MIN_START_ALTITUDE_M))
    if not ok:
        warnings.append(_say(
            'steering_not_converged', 'The steering search did not settle on one answer; a better '
            'steering may exist.', 'warning'))
    if q['delay'] and q['ignition'] != 'start':
        warnings.append(_say('ignition_delay_ignored', 'The ignition delay is used only when '
                             'ignition is measured from the start point.', 'info'))
    if eng['isp_note']:
        warnings.append(_say(
            'vacuum_isp_lower_of_two', 'Sea-level thrust plus the exit-area term gives a higher '
            'vacuum specific impulse than the engine page; the lower one is used.', 'info',
            used_s=_r(eng['isp_note']['engine_page_s']), not_used_s=_r(eng['isp_note']['computed_s'])))
    spare = sum(i['mass_kg'] for i in eng.get('dry_items', []) if i['key'] == 'reserve_propellant')
    if spare > 0.0:
        warnings.append(_say(
            'reserve_propellant_carried', f'{spare:.3g} kg of reserve propellant is carried to the '
            'end of the burn and is counted in the engine dry mass.', 'info', reserve_kg=_r(spare)))
    if eng['dry_estimate']:
        warnings.append(_say('engine_mass_estimate', 'The engine dry mass is an estimate.', 'info',
                             engine_dry_kg=_r(eng['dry'])))

    if code != 'impact_before_burnout' and q['find_max_payload']:
        warm = z if T == ms.burn.T else None
        mp = ms.max_payload(warm)
        ms._m0 = m0
    elif q['find_max_payload']:
        mp = ms.max_payload(None)
        ms._m0 = m0
    else:
        mp = {'kg': None, 'status': 'not_evaluated', 'reason': 'not_requested'}
    if mp['status'] == 'none':
        dv0 = ms.burn.ideal(ms.fixed_mass, ms.burn.T)
        mp['available_without_payload_m_s'] = _r(dv0)
    mp['kg'] = _r(mp['kg'])
    if 'kg_with_reserve' in mp:
        mp['kg_with_reserve'] = _r(mp['kg_with_reserve'])

    keep = range(0, end + 1)
    m_burn = m0 - ms.burn.burned(ts)
    thrust = np.interp(ts, eng['t'], eng['thrust'])
    speeds = [math.hypot(*s[2:]) for s in cst] + [math.hypot(ys[2, i], ys[3, i]) for i in keep]
    gam = ([math.degrees(math.atan2(s[0] * s[2] + s[1] * s[3], s[0] * s[3] - s[1] * s[2])) for s in cst]
           + [math.degrees(math.atan2(ys[0, i] * ys[2, i] + ys[1, i] * ys[3, i],
                                      ys[0, i] * ys[3, i] - ys[1, i] * ys[2, i])) for i in keep])
    series = {
        'time_s': [float(t) for t in tcs] + [tc + float(ts[i]) for i in keep],
        'altitude_m': [float(a) for a in alt_all[:nc + end + 1]],
        'speed_inertial_m_s': speeds, 'flight_path_angle_deg': gam,
        'pitch_deg': [None] * nc + [pitch[i] for i in keep],
        'mass_kg': [m0] * nc + [float(m_burn[i]) for i in keep],
        'thrust_N': [0.0] * nc + [float(thrust[i]) for i in keep],
        'acceleration_g': [0.0] * nc + [float(thrust[i] / m_burn[i] / G_0) for i in keep],
        'downrange_m': [float(p) * RE for p in phi_c] + [float(phi[i]) * RE for i in keep]}
    after = _after(el, ys[0, end], ys[1, end], fall) if code != 'impact_before_burnout' else []
    track = {'x_km': [], 'y_km': [], 'phase': []}
    for pts, ph in (([(s[0], s[1]) for s in cst], 'coast'),
                    ([(ys[0, i], ys[1, i]) for i in keep], 'burn'), (after, 'orbit')):
        for x, y in pts:
            track['x_km'].append(_r(x / 1e3)); track['y_km'].append(_r(y / 1e3)); track['phase'].append(ph)

    st = ys[:4, 0]
    e0 = elements(*st)
    law = {'auto': 'linear_tangent', 'prograde': 'along_velocity', 'fixed': 'constant_inertial_angle'}
    # Motor kütlesinin yayımlanan aralığı (sıvı). En çok yük + kuru kütle sabittir:
    # motor ne kadar ağır çıkarsa yük o kadar azalır (yakış sonu kütlesi değişmez).
    d_kg, rng = None, eng['dry_range'] or {}
    low, mid, high = (fv._num(rng.get(k)) for k in ('low_kg', 'nominal_kg', 'high_kg'))
    if None not in (low, mid, high):
        d_kg = [_r(eng['dry'] + low - mid), _r(eng['dry'] + high - mid)]
        if mp['status'] == 'ok':
            mp['kg_range'] = [_r(max(mp['kg'] - (high - mid), 0.0)), _r(mp['kg'] + (mid - low))]
    assumptions = [
        _say('spherical_earth', 'Spherical Earth with inverse-square gravity; altitudes are '
             'measured from the equatorial radius.', mu_m3_s2=MU_EARTH, radius_km=RE / 1e3),
        _say('vacuum_thrust', 'Thrust at every moment is the vacuum value of the flight thrust '
             'curve.', basis=eng['thrust_basis']),
        _say('mass_flow', 'Propellant is used at the rate of the engine result.',
             basis=eng['mass_flow_basis']),
        _say('single_burn', 'The engine fires once.'),
        _say('stage_start_state_fixed', 'The start altitude and speed stay the same when the '
             'payload changes. A heavier upper stage would leave the lower stage slower.')]
    if ms.cutoff:
        assumptions.append(_say('cutoff_at_target', 'The engine is shut down when the target orbit '
                                'is reached.'))
    if ms.drag_on:
        assumptions.append(_say(
            'drag', 'Drag is included: the path starts or burns below 120 km. The reference area '
            'is that of the widest engine or tank diameter.', drag_coefficient=DRAG_COEFFICIENT,
            diameter_m=_r(eng['diameter'])))
    missing = [
        _say('oblateness', 'The Earth\'s flattening and its effect on the orbit.'),
        _say('attitude_control', 'Turning rate, control propellant and thrust misalignment.'),
        _say('thrust_transients', 'Start-up and shutdown losses beyond the engine curve.'),
        _say('orbit_decay', 'Change of the orbit after burnout.')]
    if not ms.drag_on:
        missing.append(_say('drag', 'Drag: the whole path is above 120 km.'))
    elif eng['diameter'] is None:
        missing.append(_say('drag', 'Drag: the engine diameter is not in the engine result.'))

    cut = {k: [_r(v) for v in a] for k, a in series.items()}
    margin_out = {'delta_v_m_s': _r(margin), 'propellant_kg': _r(prop_margin), 'reason': margin_reason}
    bo_alt = el['r'] - RE
    return {
        'status': 'success', 'schema': SCHEMA,
        'verdict': {'code': code, 'reached_target': bool(reached), 'margin': margin_out},
        'orbit': {'perigee_km': _r(rp_km), 'apogee_km': _r(ra_km), 'eccentricity': _r(el['e']),
                  'semi_major_axis_km': _r(el['a'] / 1e3) if el['bound'] else None,
                  'period_min': (_r(2 * math.pi * math.sqrt(el['a'] ** 3 / MU_EARTH) / 60.0)
                                 if code.startswith('orbit') else None),
                  'inclination_deg': _r(math.degrees(ms.inclination))},
        'suborbital': None if code != 'suborbital' else {
            'highest_altitude_km': _r(apogee_alt / 1e3),
            'fall_time_after_burnout_s': _r(fall[0]) if fall else None,
            'fall_downrange_km': _r((float(phi[end]) + fall[1]) * RE / 1e3) if fall else None,
            'basis': 'fall to the surface without air drag'},
        'ignition': {'mode': q['ignition'], 'time_s': _r(tc), 'altitude_m': _r(e0['r'] - RE),
                     'speed_inertial_m_s': _r(e0['speed']),
                     'flight_path_angle_deg': _r(math.degrees(e0['gamma']))},
        'burnout': {'time_s': _r(tc + float(ts[end])), 'burn_duration_s': _r(float(ts[end])),
                    'cutoff': bool(ms.cutoff and T < ms.burn.T),
                    'altitude_m': _r(bo_alt), 'speed_inertial_m_s': _r(el['speed']),
                    'flight_path_angle_deg': _r(math.degrees(el['gamma'])),
                    'mass_kg': _r(mass_end), 'downrange_m': _r(float(phi[end]) * RE),
                    'propellant_left_kg': _r(max(eng['burned'] - fuel_used, 0.0))},
        'delta_v': {'ideal_m_s': _r(ideal), 'gained_m_s': _r(v1 - v0), 'gravity_loss_m_s': _r(grav),
                    'steering_loss_m_s': _r(steer), 'drag_loss_m_s': _r(drag),
                    'needed_to_target_m_s': _r(needed), 'available_m_s': _r(available)},
        'mass': {'initial_kg': _r(m0), 'payload_kg': _r(q['payload']), 'structure_kg': _r(q['structure']),
                 'engine_dry_kg': _r(eng['dry']), 'engine_dry_range_kg': d_kg,
                 'engine_dry_items': eng.get('dry_items', []),
                 'propellant_kg': _r(eng['loaded']),
                 'propellant_unburnt_kg': _r(max(eng['loaded'] - eng['burned'], 0.0)),
                 'final_kg': _r(mass_end)},
        'engine': {'thrust_vacuum_N': _r(_area(eng['thrust'], eng['t']) / eng['burn_time']),
                   'thrust_vacuum_max_N': _r(float(eng['thrust'].max())),
                   'isp_vacuum_s': _r(eng['isp']), 'isp_vacuum_engine_page_s': _r(eng['isp_engine_page']),
                   'burn_time_s': _r(eng['burn_time']), 'expansion_ratio': _r(eps)},
        'max_payload': mp,
        'steering': {'mode': ms.mode, 'pitch_start_deg': _r(pitch[0]), 'pitch_end_deg': _r(pitch[end]),
                     'law': law[ms.mode],
                     'angle_reference': 'pitch is measured from the local horizontal of each moment'},
        'series': cut, 'track': track, 'assumptions': assumptions, 'not_modelled': missing,
        'warnings': warnings, 'sources': list(SOURCES)}
