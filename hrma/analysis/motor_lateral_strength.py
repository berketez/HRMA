# -*- coding: utf-8 -*-
"""Motorun yanal yük altındaki dayanımı (kasa ya da oda, nozul, birleşim, tank,
tane, bağlantı).

Soru: motorun basınca göre boyutlanan parçaları, uçuşun getirdiği yanal yükle
birlikte de tutuyor mu? Motorun kendi hesabı DEĞİŞMEZ; burada onun yayımladığı
ölçü, malzeme ve emniyet okunur, üstüne kesit yükleri eklenir.

Yük (``vehicle_loads``). İki durum:

* ``carries_airframe_moment``: kasa gövdenin kendisidir; M, V ve eksenel kuvvet
  aracın kesit yükleridir.
* Motor gövdenin içindedir: yalnız kendi ataletini taşır. Tutma yeri çizilmediği
  için bir ucundan tutulmuş sayılır (iki uçtan hangisi kötüyse); iki ucundan
  merkezlenen motorda moment bunun altındadır. Sıvı motor kafasından asılıdır.

Silindirik cidar (iç yarıçap a, dış b, A = π(b²−a²), I = π(b⁴−a⁴)/4)::

    σ_θ(r) = p·a²/(b²−a²)·(1 + b²/r²),  σ_r(r) = p·a²/(b²−a²)·(1 − b²/r²)
    σ_x(r,φ) = (p·π·a² + N)/A + M·r·cosφ/I
    τ(φ) = k·V/A·sinφ,  k = (4/3)(a² + ab + b²)/(a² + b²)   (ince halkada 2)

N kesitin TOPLAM eksenel kuvvetidir (cidar + gaz; basma eksi). En büyük von
Mises kesit çevresinde ve iki yüzde aranır. İtki varken hem basınçlı hem
basınçsız (itkinin sönmesi) hâl, itki yokken yalnız basınçsız hâl çözülür.

Burkulma (basınçsız hâl): NASA/SP-8007-2020/REV 2 denk. 7, 9, 10 (basma), 14
(eğilme), 41–43 (R_c + R_b = 1) ve uzun borunun ovalleşmesi (denk. 16); sınır
gerilmeler akmayı aşamaz, eksenel sınır ayrıca sütun burkulmasıyla kesilir.

Birleşimler. Çizilen birleşimin KENDİ kaydı okunur (``checks.joints``); ikinci
bir cıvata modeli yoktur. Moment halkada ve kaynakta eşdeğer basınca
(``thrust_frame_flange.equivalent_pressure_mpa``), cıvatada ek çekmeye
``4M/(n·D_cd)`` çevrilir; ön yük yayımlanan sıkma torkundaki değerinde kalır.
Birleşimi ayıran kuvvet ``p·A_conta − F + m_arka·a_x``tir: nozulu tutan kapakta (kapağa
etkiyen net kuvvet budur) ve kafasından bağlı sıvı motorun baş flanşında itki
düşülür; tutma yeri bilinmeyen ön kapakta düşülmez.

``safety_factor_pressure_only`` motorun yayımladığı emniyettir.
``safety_factor_combined`` onunla birleşik yükün emniyetinin küçüğüdür: yanal
yük basıncın yönettiği yerde sayıyı değiştirmez, hiçbir zaman yükseltmez.
Hesaplanamayan parça ``not_evaluated`` listesinde nedeniyle durur.
"""

import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from hrma.constants import G_0

__all__ = ['evaluate', 'wall_stress', 'buckling_state', 'bolt_circle_tension',
           'bonded_grain_state', 'snug_grain_state', 'resting_ring_stress',
           'SOURCES']

log = logging.getLogger(__name__)

SOURCES = (
    'Thick-walled cylinder (Lame) with axial force, bending and transverse '
    'shear, von Mises; shear peak of a circular ring from VQ/(I b). Derived '
    'here, checked by section equilibrium in the tests',
    'NASA/SP-8007-2020/REV 2, eq. 7, 9, 10 (axial compression), 14 '
    '(bending), 16 (ovalization of long tubes), 41-43 (R_c + R_b = 1); '
    'text read: https://ntrs.nasa.gov/citations/20205011530',
    'Column buckling: Euler, and the Johnson parabola above half of yield '
    '(Shigley, Mechanical Engineering Design, 10th ed., ch. 4; page not '
    'verified)',
    'Bolt circle under a moment: largest bolt tension 4M/(n D), rigid flange '
    'turning about its centre line; derived here',
    'Equivalent pressure 16M/(pi G^3): hrma.analysis.thrust_frame_flange '
    '(M. W. Kellogg, Design of Piping Systems; the book was not opened)',
    'Grain: plane-strain elasticity of an annulus under a transverse body '
    'force, bonded to a rigid case or resting in it without clearance '
    '(frictionless one-sided contact); derived here, checked by equilibrium '
    'and an independent ring solution in the tests. Acceptance by strain '
    'capability: NASA SP-8073 eq. 46')

#: Kodların İngilizce karşılığı (Türkçesi ekran sözlüğündedir).
TEXTS = {
    'motor_result_missing': 'There is no engine result to check.',
    'load_cases_missing': 'The flight gives no load case.',
    'load_tables_missing': 'The section loads along the body are missing for '
                           'every load case.',
    'engine_station_missing': 'The position of the engine in the vehicle is '
                              'not known.',
    'engine_drawing_not_available': 'The engine could not be drawn from this '
                                    'result, so its sections and masses are '
                                    'not known.',
    'motor_lateral_solution_failed': 'The side load check did not complete.',
    'part_solution_failed': 'The check of this part did not complete.',
    'case_record_incomplete': 'The engine result does not publish the wall, '
                              'the material or the safety factor of this '
                              'part.',
    'chamber_record_incomplete': 'The engine result does not publish the wall '
                                 'layers and their safety factors.',
    'wall_strength_withheld': 'The engine result gives no valid wall '
                              'strength: the wall is hotter than the strength '
                              'data of its material.',
    'nozzle_record_incomplete': 'The engine result publishes no safety factor '
                                'for the nozzle shell.',
    'wall_section_not_readable': 'The wall section could not be read from the '
                                 'drawing.',
    'joint_not_drawn': 'This joint is not drawn, so its bolts and flange are '
                       'not known.',
    'joint_not_sized': 'HRMA found no bolt plan for this joint, so there is '
                       'nothing to check.',
    'joint_record_incomplete': 'The joint record is incomplete.',
    'one_piece_wall_no_joint': 'Chamber and nozzle are one piece; there is no '
                               'joint to check.',
    'welded_head_carries_no_bending': 'The forward head is welded to the case '
                                      'and carries no side load.',
    'welded_head_airframe_attachment_not_drawn':
        'The case carries the body, but the ring that joins the front body to '
        'the case is not drawn and is not checked. The case wall itself is.',
    'mount_not_drawn': 'The part that ties the engine to the vehicle is not '
                       'drawn and is not checked.',
    'mount_record_incomplete': 'The mount record is incomplete.',
    'tank_not_sized_by_engine': 'The engine result sizes no pressure vessel '
                                'for this tank.',
    'tank_not_placed_in_vehicle': 'The tank has no position and mass in the '
                                  'vehicle.',
    'tank_record_incomplete': 'The tank record is incomplete.',
    'grain_strain_not_published': 'The engine result gives no bore strain for '
                                  'this port shape, so a side load cannot be '
                                  'added to it.',
    'grain_record_incomplete': 'The engine result does not publish the grain '
                               'dimensions and mass.',
    'fuel_strength_not_known': 'HRMA has no sourced strength for this fuel.',
    'web_not_shown_without_side_load':
        'The webs between the ports are not shown to hold even without a side '
        'load: this check uses the upper bound of the pressure difference '
        'between ports. See the grain page; a thicker residual web raises the '
        'factor.',
    'web_not_checked': 'The webs between the ports could not be checked.',
    'bond_strength_not_known': 'The strength of the bond between grain and '
                               'case is not known. The bond must carry at '
                               'least the listed stress times your safety '
                               'factor.',
    'motor_lateral_tables_missing': 'Some load cases have no section loads '
                                    'along the body and were skipped.',
    'motor_lateral_case_is_airframe': 'The case is the body itself and '
                                      'carries the section loads of the '
                                      'vehicle.',
    'motor_lateral_held_at_one_end': 'The engine sits inside the body, '
                                     'carries only its own inertia and is '
                                     'held at one end. Held at both ends it '
                                     'bends far less.',
    'motor_lateral_full_propellant_mass': 'The grain and the tanks are '
                                          'counted full in every case.',
    'motor_lateral_local_attachment_stress':
        'Local stress where the body or a mount bolts to the engine.',
    'motor_lateral_thermal_bending': 'Bending from uneven heating of the '
                                     'wall.',
}
#: Bu parçalar okunamazsa motor "uygun" hükmü alamaz …
_CORE_PARTS = ('motor', 'case', 'chamber', 'nozzle', 'forward_closure',
               'aft_closure', 'tank_oxidizer', 'tank_fuel')
#: … bu neden dışında: çizilmeyen bağlantı bileziği kullanıcının parçasıdır
#: (listede adıyla durur).
_NOT_A_GAP = ('welded_head_airframe_attachment_not_drawn',)
#: Eksik değil, bu motorda olmayan denetim: ayrı listede durur.
_NOT_APPLICABLE = ('welded_head_carries_no_bending', 'one_piece_wall_no_joint')
#: Hesaba katılmayanlar.
NOT_MODELLED = ('motor_lateral_local_attachment_stress',
                'motor_lateral_thermal_bending')
#: Çevrede aranan açılar (0…π, 1° adım): sayısal ayar; tepe değerin kaçırılan
#: payı 1e-4'ün altındadır.
_PHI = np.linspace(0.0, math.pi, 181)
#: Çevresel gerilmesi yöneten cidarda eklenen eksenel σ'nın von Mises'e girişi:
#: ``s² = s₀² + C·s₀·σ + σ² + 3τ²``, C = max|2σ_x − σ_θ − σ_r|/s₀. σ_x/σ_θ
#: 0…1 ve p ≤ 0,2·|σ_θ| için en büyüğü 1,31 (iki işarette, test tarar);
#: gerilme hâli bilinmiyorsa C = 2 (norm eşitsizliği: s ≤ s₀ + σ).
HOOP_DOMINATED_COUPLING, ANY_STATE_COUPLING = 1.31, 2.0
#: Hedefin bu kadar altı hükmü çevirmez: hedefe tam boyutlanan cidar, azami
#: işletme basıncı tasarım basıncının 1e-5 üstünde diye 2,49997 okunur.
TARGET_ROUNDING = 1e-3
#: Yalnız ön yükle belirlenen iki ölçüt (kanıt yükü, pul ezilmesi) ancak bu
#: kadar aşılınca hükme girer: birleşimin ön yükü zaten tam o sınıra dayanarak
#: seçilir (kayıtta 1,000), en küçük moment onu 0,9999'a iter. Sıkma torkunun
#: ±%25 saçılması ölçütün içindedir; %1 HRMA seçimidir.
PRELOAD_LIMIT_ROUNDING = 0.01
#: Sütun boyu çarpanı: bir ucu tutulan 2, iki ucu mafsallı 1.
COLUMN_K_CANTILEVER, COLUMN_K_PINNED = 2.0, 1.0
#: Kendi sınırına göre yazılan ölçütler: hedefleri 1'dir (tasarım emniyeti
#: sınırın içindedir).
_ON_LIMIT = '_on_limit'
_BOLT_ON_LIMIT = ('proof_at_max_preload', 'washer_bearing_yield')

#: Motor başına kasa borusu ve nozul gövdesi (montaj planı kimlikleri). Sıvıda
#: L07 rejeneratif ceket, L05 oda duvarı, L10 ayrı çizilen nozul kabuğudur.
_CASE_PART = {'solid': 'S01', 'hybrid': 'H01', 'liquid': 'L07'}
_NOZZLE_PART = {'solid': 'S09', 'hybrid': 'H10'}
_AFT_PARTS = ('S09', 'H10', 'L10', 'L07', 'L05')
_JOINT_PART = {'forward_closure': 'forward_closure',
               'head_end': 'forward_closure', 'aft_closure': 'aft_closure'}
_TANK_PART = {'oxidizer_tank': 'tank_oxidizer',
              'tank_oxidizer': 'tank_oxidizer',
              'fuel_tank': 'tank_fuel', 'tank_fuel': 'tank_fuel'}


# --- küçük yardımcılar --------------------------------------------------------

def _num(v) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _pos(v) -> Optional[float]:
    f = _num(v)
    return f if f is not None and f > 0.0 else None


def _get(d, *path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _finite(v) -> Optional[float]:
    return float(v) if v is not None and math.isfinite(v) else None


def _msg(code: str, severity: Optional[str] = None, **params) -> Dict:
    out = {'code': code, 'params': params, 'text': TEXTS[code]}
    return dict(out, severity=severity) if severity else out


def _ratio(a: float, b: float) -> float:
    return a / b if b > 0.0 else math.inf


# --- 1. Silindirik cidar ------------------------------------------------------

def tube_section(a: float, b: float) -> Tuple[float, float, float]:
    """Halka kesit: alan, eylemsizlik momenti, kesme tepe katsayısı ``k``."""
    return (math.pi * (b * b - a * a), math.pi / 4.0 * (b ** 4 - a ** 4),
            4.0 / 3.0 * (a * a + a * b + b * b) / (a * a + b * b))


def wall_stress(a: float, b: float, p: float, N, M, V,
                biaxial: float = 0.0) -> Dict[str, Any]:
    """Kesitin en büyük von Mises gerilmesi [Pa] (N, M, V dizi olabilir).

    ``biaxial``: motorun yayımladığı ısıl gerilme (dış yüzde +, iç yüzde −;
    çevresel ve eksenel eşit)."""
    A, I, k = tube_section(a, b)
    N, M, V = (np.atleast_1d(np.asarray(q, float))[:, None] for q in (N, M, V))
    c = p * a * a / (b * b - a * a)
    axial = (p * math.pi * a * a + N) / A
    tau = k * np.abs(V) / A * np.sin(_PHI)
    vm, hoop = [], []
    for r, sign in ((a, -1.0), (b, 1.0)):
        s_t = c * (1.0 + b * b / (r * r)) + sign * biaxial
        s_r = c * (1.0 - b * b / (r * r))
        s_x = axial + np.abs(M) * r / I * np.cos(_PHI) + sign * biaxial
        vm.append(np.sqrt(0.5 * ((s_t - s_x) ** 2 + (s_x - s_r) ** 2
                                 + (s_r - s_t) ** 2) + 3.0 * tau ** 2))
        hoop.append(s_t)
    return {'von_mises': np.max(np.concatenate(vm, axis=1), axis=1),
            'axial': axial[:, 0], 'bending': (np.abs(M) * b / I)[:, 0],
            'shear': (k * np.abs(V) / A)[:, 0], 'hoop': max(hoop, key=abs)}


def buckling_state(a: float, b: float, e: float, nu: float, sy: float,
                   compression, M, length: Optional[float] = None,
                   k_column: float = COLUMN_K_PINNED) -> Dict[str, Any]:
    """``1/(R_c + R_b)`` ve sınır gerilmeler [Pa]. ``compression`` basma [N]
    (eksi verilirse çekmedir, sayılmaz)."""
    A, I, _k = tube_section(a, b)
    t, r = b - a, 0.5 * (a + b)
    phi = math.sqrt(r / t) / 16.0
    s_cl = e / math.sqrt(3.0 * (1.0 - nu * nu)) * t / r
    s_shell = (1.0 - 0.901 * (1.0 - math.exp(-phi))) * s_cl
    s_bend = min((1.0 - 0.731 * (1.0 - math.exp(-phi))) * s_cl,
                 0.987 * e * t / (math.pi * r * math.sqrt(1.0 - nu * nu)))
    s_col = None
    if length:
        euler = math.pi ** 2 * e * I / (A * (k_column * length) ** 2)
        s_col = euler if euler <= sy / 2.0 else sy * (1.0 - sy / (4.0 * euler))
    s_c = min(q for q in (s_shell, s_col, sy) if q is not None)
    s_b = min(s_bend, sy)
    r_c = np.maximum(np.asarray(compression, float), 0.0) / A / s_c
    r_b = np.abs(np.asarray(M, float)) * b / I / s_b
    total = np.atleast_1d(r_c + r_b)
    sf = np.array([_ratio(1.0, q) for q in total])
    return {'safety_factor': sf, 'critical_axial': s_c,
            'critical_bending': s_b, 'shell_axial': s_shell,
            'shell_bending': s_bend, 'column': s_col,
            'elastic': bool(s_c < sy or s_b < sy)}


# --- 2. Çizilen motor: kütle dağılımı ve kesitler -----------------------------

class _Drawn:
    """Montaj planı (x: enjektör yüzünden çıkışa). Uzunluklar metredir; plan
    ve kütle programın kendi montajındandır, burada ölçü üretilmez."""

    def __init__(self, engine: Dict, motor_type: str, engine_dry_kg):
        from hrma.export.assembly_full import size_full_motor
        from hrma.export.assembly_mass import mass_properties
        from hrma.export.assembly_model import build_models
        self.plan = size_full_motor(engine, motor_type)
        models = build_models(self.plan, drop_invalid=True)
        masses = mass_properties(models, motor_type, engine)
        self.parts = {p['id']: p for p in self.plan['parts']}
        self.checks = self.plan.get('checks') or {}
        self.joints = self.checks.get('joints') or {}
        self._weigh_missing(masses, motor_type)
        dry = sum(r['mass_kg'] for k, r in masses['parts'].items() if _pos(
            (r or {}).get('mass_kg')) and k in models
            and models[k].cls != 'propellant')
        # Çizilmeyen kuru kütle (turbopompa, hat, vana) çizilen parçalara
        # orantılı dağıtılır: uçuş modeli de onu aynı ağırlık merkezinde sayar.
        self.scale = max(1.0, (engine_dry_kg or 0.0) / dry) if dry else 1.0
        rows, self.ids = [], []
        for pid, rec in masses['parts'].items():
            m = _pos((rec or {}).get('mass_kg'))
            if m is None or pid not in models:
                continue
            c = rec['centroid_mm'][0] / 1e3
            x0, x1 = (q / 1e3 for q in models[pid].x_range)
            h = max(min(c - x0, x1 - c), 0.0)    # birinci moment tam kalır
            k = 1.0 if models[pid].cls == 'propellant' else self.scale
            rows.append((m * k, c - h, c + h))
            self.ids.append(pid)
        self.rows = np.array(rows, float).reshape(-1, 3)
        self.mass_kg = float(self.rows[:, 0].sum())
        self.aft_m = max(models[k].x_range[1] for k in _AFT_PARTS
                         if k in models) / 1e3

    def _weigh_missing(self, masses, motor_type):
        """Malzemesi yazılmamış gövde parçası (ayrı çizilen nozul kabuğu) kasa
        malzemesinin yoğunluğuyla tartılır; O-ringler atlanır."""
        ref = masses['parts'].get(_CASE_PART[motor_type]) or masses[
            'parts'].get('L05') or {}
        rho = _pos(ref.get('density_kg_m3'))
        for pid, rec in masses['parts'].items():
            hacim = _pos((rec or {}).get('volume_mm3'))
            ad = str(_get(self.parts.get(pid), 'name'))
            if rec and rho and hacim and not _pos(rec.get('mass_kg')) \
                    and not ad.startswith('oring'):
                rec['mass_kg'] = hacim * 1e-9 * rho

    def side(self, x: float, aft: bool = True, skip: str = '',
             field: Tuple[float, float] = (1.0, 0.0)) -> Tuple[float, float]:
        """x'in bir yanının kesme kuvveti ve x'e göre momenti (mutlak).

        ``field``: ivme alanı ``A + B·ξ`` (ξ motor istasyonu); varsayılan
        birim ivme, yani kütle [kg] ve birinci moment [kg·m]. Parça kendi
        aralığında düzgün çubuktur. ``skip``: bu kimlikle başlayan parçalar
        sayılmaz."""
        m, s, e = self.rows.T
        if skip:
            m = m * [not i.startswith(skip) for i in self.ids]
        lo, hi = (np.maximum(s, x), e) if aft else (s, np.minimum(e, x))
        width = e - s
        point = (s > x) if aft else (s <= x)
        part = np.clip(hi - lo, 0.0, None)
        m = m * np.where(width > 1e-9, part / np.maximum(width, 1e-9),
                         point.astype(float))
        c = 0.5 * (lo + hi)
        a = field[0] + field[1] * c
        return (abs(float((m * a).sum())), abs(float(
            (m * (a * (c - x) + field[1] * part ** 2 / 12.0)).sum())))

    def box(self, pid: str) -> Optional[Tuple[float, float]]:
        b = _get(self.parts.get(pid), 'bbox_mm', 'x_mm')
        return (b[0] / 1e3, b[1] / 1e3) if b else None

    def radii(self, pid: str, x: float) -> Optional[Tuple[float, float]]:
        """Parça profilinin x kesitindeki en iç ve en dış yarıçapı [m]."""
        prof = _get(self.parts.get(pid), 'geometry', 'profile_rz_mm')
        if not prof or len(prof) < 3:
            return None
        xm, hits = x * 1e3, []
        for (x0, r0), (x1, r1) in zip(prof, prof[1:] + prof[:1]):
            if (x0 - xm) * (x1 - xm) <= 0.0 and x0 != x1:
                hits.append(r0 + (r1 - r0) * (xm - x0) / (x1 - x0))
        if len(hits) < 2 or max(hits) - min(hits) <= 1e-6:
            return None
        return min(hits) / 1e3, max(hits) / 1e3


# --- 3. Yükler ----------------------------------------------------------------

class _Loads:
    """``vehicle_loads`` sözlüğünün okunuşu; eksik alan ``None``."""

    def __init__(self, loads: Any):
        d = loads if isinstance(loads, dict) else {}
        x = [_num(q) for q in d.get('x_m') or []]
        self.x = np.array(x, float) if x and None not in x else np.zeros(0)
        self.tables = {k: d.get(n) if isinstance(d.get(n), dict) else {}
                       for k, n in (('N', 'axial_N'), ('V', 'shear_N'),
                                    ('M', 'moment_Nm'))}
        self.engine = d.get('engine') if isinstance(d.get('engine'), dict) \
            else {}
        self.items = [i for i in d.get('mass_items') or []
                      if isinstance(i, dict)]
        self.cases = [c for c in d.get('cases') or []
                      if isinstance(c, dict) and c.get('id')
                      and _num(c.get('lateral_acceleration_g')) is not None]

    def table(self, name: str, case: Dict) -> Optional[np.ndarray]:
        v = self.tables[name].get(case['id'])
        if v is None or not len(self.x) or len(v) != len(self.x):
            return None
        out = [_num(q) for q in v]
        return None if None in out else np.array(out, float)

    def tables_at(self, case: Dict, xs) -> Optional[Dict[str, np.ndarray]]:
        t = {k: self.table(k, case) for k in ('N', 'V', 'M')}
        if any(v is None for v in t.values()):
            return None
        return {k: np.interp(xs, self.x, v) for k, v in t.items()}

    def cg(self, case: Dict) -> Optional[float]:
        x = _num(case.get('x_cg_m'))
        if x is not None:
            return x
        rows = [(_pos(i.get('mass_kg')), _num(i.get('x0_m')),
                 _num(i.get('x1_m'))) for i in self.items]
        rows = [r for r in rows if None not in r]
        m = sum(r[0] for r in rows)
        return sum(r[0] * 0.5 * (r[1] + r[2]) for r in rows) / m if m else None

    def field(self, case: Dict, x0: float, x1: float) -> Tuple[float, float]:
        """Yanal ivme alanı ``a(x) = a_am + α̈·(x − x_am)`` [m/s²] → (sabit,
        eğim), x araç istasyonu. Ağırlık merkezi bilinmiyorsa aralığın her
        yerinde üst sınır (kol gövdenin bütün boyu)."""
        a = _num(case.get('lateral_acceleration_g')) * G_0
        w = _num(case.get('pitch_acceleration_rad_s2')) or 0.0
        if w == 0.0:
            return a, 0.0
        cg = self.cg(case)
        if cg is None:
            return abs(a) + abs(w) * max(abs(x1), abs(x1 - x0)), 0.0
        return a - w * cg, w

    def lateral(self, case: Dict, x0: float, x1: float) -> float:
        """Aralıktaki en büyük yanal ivme [m/s²]."""
        a, w = self.field(case, x0, x1)
        return max(abs(a + w * x0), abs(a + w * x1))


def _thrust(case) -> float:
    return max(_num(case.get('thrust_N')) or 0.0, 0.0)


def _axial(case) -> float:
    return (_num(case.get('axial_acceleration_g')) or 0.0) * G_0


def _state(case, p, N, M, V, x=None):
    M = np.atleast_1d(np.asarray(M, float))
    return {'case': case['id'], 'p': p, 'M': M,
            'N': np.broadcast_to(np.asarray(N, float), M.shape),
            'V': np.broadcast_to(np.asarray(V, float), M.shape),
            'x': None if x is None else np.atleast_1d(x)}


# --- 4. Parça hükümleri -------------------------------------------------------

def _candidate(sf, target, governing, case=None, **extra):
    return dict(sf=float(sf), target=float(target), governing=governing,
                case=case, **extra)


def _worst(candidates: List[Dict]) -> Dict:
    return min(candidates, key=lambda c: c['sf'] / c['target'])


def _status(c: Dict) -> str:
    """Emniyet 1'in altındaysa tutmaz. Kendi sınırına göre yazılan ölçüt
    (hedefi 1: kanıt yükü, pul ezilmesi, ikincil gerilme) aşılınca parça
    kopmaz, hedefini tutmaz."""
    if c['sf'] >= c['target'] * (1.0 - TARGET_ROUNDING):
        return 'ok'
    return 'fails' if c['sf'] < 1.0 and c['target'] > 1.0 \
        or c['governing'] in ('strain', 'bond') else 'below_target'


def _part(pid: str, published: Optional[Dict], candidates: List[Dict],
          note: Optional[str] = None, **extra) -> Dict:
    """Sözleşme satırı: yayımlanan emniyet ile birleşik emniyetin küçüğü."""
    lateral = _worst(candidates)
    best = _worst(([published] if published else []) + [lateral])
    s = lateral.get('stress') or {}
    out = {
        'id': pid, 'case': lateral['case'],
        'safety_factor_pressure_only': None if published is None
        else published['sf'],
        'safety_factor_combined': _finite(best['sf']),
        'target': best['target'], 'governing': best['governing'],
        'governed_by_pressure': best is published,
        'status': _status(best),
        'stress_MPa': {k: None if s.get(k) is None else float(s[k]) / 1e6
                       for k in ('axial', 'bending', 'hoop', 'shear',
                                 'von_mises')},
        'lateral': {
            'case': lateral['case'], 'safety_factor': _finite(lateral['sf']),
            'target': lateral['target'], 'governing': lateral['governing'],
            'pressurized': lateral.get('pressurized'),
            'x_m': lateral.get('x')},
        'note_code': note}
    if 'criterion' in best:
        out['criterion'] = best['criterion']
        out['lateral']['criterion'] = lateral.get('criterion')
    out.update(extra)
    return out


def _both_ends(p: Dict, both: Dict) -> None:
    """İki ucundan merkezlenen motorun sayısı, satırın yanına."""
    p['held_at_both_ends'] = {k: both[k] for k in (
        'safety_factor_combined', 'target', 'governing', 'status', 'case')}
    if p['status'] != 'ok' and both['status'] == 'ok':
        p['note_code'] = 'motor_lateral_ok_if_held_at_both_ends'


def _cylinder(sec: Dict, states: List[Dict], target: float,
              length: Optional[float], k_column: float,
              ultimate: Optional[Tuple[float, float]] = None) -> List[Dict]:
    """Bütün hâllerde akma, basınçsız hâlde burkulma. ``ultimate`` (kopma
    dayanımı, katsayı): basınçlı kapta yargıç kopmadır, motorun yayımladığı
    sayı da odur; akma kendi (kanıt basıncı) katsayısını tutmazsa öne çıkar."""
    out = []
    a, b, sy = sec['a'], sec['b'], sec['yield']
    for st in states:
        q = wall_stress(a, b, st['p'], st['N'], st['M'], st['V'],
                        sec.get('biaxial', 0.0) if st['p'] > 0.0 else 0.0)

        def at(i):
            return {'case': st['case'], 'pressurized': st['p'] > 0.0,
                    'x': None if st['x'] is None else float(st['x'][i]),
                    'stress': {'axial': q['axial'][i], 'bending':
                               q['bending'][i], 'shear': q['shear'][i],
                               'hoop': q['hoop'],
                               'von_mises': q['von_mises'][i]}}
        i = int(np.argmax(q['von_mises']))
        vm = float(q['von_mises'][i])
        akma = _candidate(_ratio(sy, vm), sec.get('yield_target', target),
                          'yield', **at(i))
        if not ultimate or akma['sf'] < akma['target'] * (1.0 - 1e-9):
            out.append(akma)
        if ultimate:
            out.append(_candidate(_ratio(ultimate[0], vm), ultimate[1],
                                  'burst', **at(i)))
        if st['p'] <= 0.0:
            bk = buckling_state(a, b, sec['E'], sec['nu'], sy, -st['N'],
                                st['M'], length, k_column)
            j = int(np.argmin(bk['safety_factor']))
            if bk['elastic']:         # akma sınırındaysa akma ölçütü yargılar
                out.append(_candidate(bk['safety_factor'][j], target,
                                      'buckling', **at(j)))
    return out


# --- 5. Motor sonucunun okunuşu -----------------------------------------------

def _case_record(engine: Dict, motor_type: str) -> Dict:
    """Kasa / oda cidarı: ölçü, malzeme, basınç ve yayımlanan emniyet."""
    from hrma.data.materials_db import get_material
    sa = engine.get('structural_analysis') or {}
    if motor_type == 'solid':
        c = sa.get('case_analysis') or {}
        ps = _get(engine, 'safety_analysis', 'pressure_safety') or {}
        key = c.get('case_material') or ps.get('case_material')
        sfs = [q for q in (_pos(c.get('safety_factor')),
                           _pos(ps.get('safety_factor'))) if q]
        ps_p = _pos(ps.get('max_operating_pressure_bar')) or 0.0
        rec = {'a': _pos(_get(engine, 'case_bore', 'case_inner_diameter_mm'))
               or _pos(_get(engine, 'cad_design', 'case_design',
                            'inner_diameter')),
               't': _pos(c.get('wall_thickness_mm')),
               'yield': _pos(c.get('yield_strength_mpa')),
               'target': _pos(c.get('design_safety_factor')),
               'p': max(_pos(engine.get('chamber_pressure')) or 0.0, ps_p),
               'sf': min(sfs) if sfs else None, 'biaxial': 0.0}
    else:
        c = sa.get('chamber_analysis') or {}
        dp = sa.get('design_parameters') or {}
        key = dp.get('material') or engine.get('chamber_material')
        rec = {'a': _pos(c.get('diameter')),
               't': _pos(c.get('wall_thickness_used_mm')),
               'yield': _pos(c.get('yield_strength_used_MPa')),
               'target': _pos(c.get('design_safety_factor_target')),
               'p': _pos(dp.get('design_pressure')),
               'sf': _pos(c.get('earned_safety_factor')),
               'biaxial': abs(_num(c.get('thermal_hoop_stress')) or 0.0) * 1e6}
    missing = [k for k in ('a', 't', 'yield', 'target', 'p', 'sf')
               if not rec.get(k)]
    try:
        mat = get_material(key) if key else None
    except Exception:                                  # noqa: BLE001
        mat = None
    if missing or mat is None:
        return {'missing': missing or ['material']}
    a = rec['a'] / 2e3
    return {'a': a, 'b': a + rec['t'] / 1e3, 'yield': rec['yield'] * 1e6,
            'target': rec['target'], 'p': rec['p'] * 1e5,
            'published': rec['sf'], 'biaxial': rec['biaxial'],
            'E': float(mat['elastic_modulus']),
            'nu': float(mat.get('poisson_ratio') or 0.3)}


# --- 6. Birleşimler -----------------------------------------------------------

def bolt_circle_tension(moment_nm: float, count: int, circle_m: float) \
        -> float:
    """En yüklü cıvatanın momentten gelen çekmesi ``4M/(n·D)`` [N]."""
    return 4.0 * abs(moment_nm) / (count * circle_m)


def _loaded_bolt(proof: float, ultimate: float, crush: float, c: float,
                 low: float, high: float, load: float) -> Dict[str, float]:
    """Ön yükü ``low … high`` arasında olan cıvatanın emniyetleri [N].

    ``part_flange_joint.evaluate_bolts`` ile aynı bağıntılar; ayrımı, ön
    yükün yükle yeniden SEÇİLMEMESİdir: kullanıcı cıvatayı kayıttaki torkla
    sıkar. Cıvata ``C·P`` alır, sıkma ``(1−C)·P`` azalır; ayrılmadan sonra
    cıvatanın yükü dış yükün kendisidir."""
    from hrma.analysis.bolted_joint import bolt_force_after_separation
    top = bolt_force_after_separation(high + c * load, load)
    return {'separation_at_min_preload': _ratio(low, (1.0 - c) * load),
            'ultimate': _ratio(ultimate, load),
            'proof_at_max_preload': proof / top,
            'washer_bearing_yield': crush / top}


def _member_materials(joint: Dict, plan_parts: Dict, case_id: str) -> List[str]:
    """Sıkılan parçaların malzemeleri: cıvata dairesi bu olan flanşlar;
    çizilmemişlerse flanşın yapıldığı kasa."""
    circle = _pos(joint.get('bolt_circle_diameter_mm'))
    found = {_get(q, 'material', 'key') for q in plan_parts.values()
             if circle and _get(q, 'dims', 'thickness_mm', 'value') and _get(
                 q, 'dims', 'bolt_circle_diameter_mm', 'value') == circle}
    found.discard(None)
    return sorted(found) or [plan_parts[case_id]['material']['key']]


def _bolt_factors(joint: Dict, members: List[str], p_ratio: float,
                  moment_nm: float, shear_n: float = 0.0) \
        -> Tuple[Dict[str, float], Dict]:
    """Çizilen birleşimin cıvataları, dış yükü değişince. Dayanımlar ve ön yük
    kaydın kendi emniyetlerinden geri okunur; moment çekmesi basınç yükünün
    kaldıraç oranıyla büyür. Kesmeyi yalnız sıkmanın sürtünmesi taşır
    (``part_mount`` ile aynı katsayı); moment sıkmayı bir yandan öbür yana
    aktarır, toplamını değiştirmez."""
    from hrma.analysis.bolted_joint import BoltedJointAnalyzer
    from hrma.analysis.part_mount import FAYING_FRICTION
    n, size, cls = re.match(r'(\d+) x (M\d+) x [\d.]+ - (\S+)',
                            joint['designation']).groups()
    n, circle = int(n), joint['bolt_circle_diameter_mm']
    sf0 = joint['bolt_safety_factors']
    p0 = joint['bolt_load_with_prying_n'] / n
    pry = joint['bolt_load_with_prying_n'] / joint['separating_force_n']
    dt = bolt_circle_tension(moment_nm, n, circle / 1e3)
    load = p0 * p_ratio + pry * dt
    joints = [BoltedJointAnalyzer(
        size=size, property_class=cls, bolt_count=n,
        grip_length_mm=joint['grip_mm'], member_material=k,
        temperature_k=joint.get('bolt_temperature_k')) for k in members]
    c = max(q.stiffness()['joint_constant_C'] for q in joints)
    proof = joints[0].A_t_mm2 * joints[0].props['S_p'] / 1e6
    top0 = proof / sf0['proof_at_max_preload']       # en yüksek ön yük + C·P0
    low = sf0['separation_at_min_preload'] * p0 * (1.0 - c)
    out = _loaded_bolt(proof, sf0['ultimate'] * p0,
                       sf0['washer_bearing_yield'] * top0, c, low,
                       top0 - c * p0, load)
    clamp = n * max(low - (1.0 - c) * p0 * p_ratio, 0.0)
    out['faying_face_slip'] = _ratio(FAYING_FRICTION * clamp, abs(shear_n))
    return out, {'bolt_tension_from_moment_N': dt, 'bolt_load_N': load,
                 'joint_constant_C': c, 'clamping_force_N': clamp}


def _pick(factors: Dict, target: float, case, **extra) -> Dict:
    """Hedefe göre en kötü ölçüt. Kendi sınırına göre yazılan ölçüt (hedefi 1)
    yalnız tutmazsa yarışır: 1,04 / 1,0 tutar, 2,5'lik hedefle kıyaslanacak
    bir sayı değildir."""
    def limit(q):
        return 1.0 if q.endswith(_ON_LIMIT) or q in _BOLT_ON_LIMIT else target
    sf = {k: v for k, v in factors.items() if v is not None}
    kume = [k for k in sf if limit(k) != 1.0 or sf[k] < 1.0 - (
        PRELOAD_LIMIT_ROUNDING if k in _BOLT_ON_LIMIT
        else TARGET_ROUNDING)] or list(sf)
    ad = min(kume, key=lambda q: sf[q] / limit(q))
    return _candidate(sf[ad], limit(ad), {
        'separation_at_min_preload': 'separation',
        'faying_face_slip': 'slip'}.get(ad, 'yield'), case, criterion=ad,
        **extra)


def _joint_factors(joint: Dict, target: float) -> Dict[str, float]:
    """Kaydın yapısal emniyetleri. Boru dibinin sınırı ``1,5·σ_akma/SF``dir
    (``part_flange_joint.junction_limits``): kaydın sınıra oranı hedefle
    çarpılınca ``1,5·σ_akma``ya karşı emniyet olur ve hedefi öbürleriyle
    aynıdır."""
    out = {}
    for k, v in (joint.get('structural_safety_factors') or {}).items():
        if _pos(v):
            hub = k.endswith('hub' + _ON_LIMIT)
            out[k[:-len(_ON_LIMIT)] if hub else k] = float(v) * (
                target if hub else 1.0)
    return out


def _sustained_bar(plan_parts: Dict, design_bar: float) -> float:
    """Ön birleşimin SÜREKLİ basıncı [bar]: kayıttaki toplam gerilme ölçütü
    (``…total_on_limit``) boyutlandırma basıncıyla değil bununla yazılır
    (``part_flange_joint._flange_thickness`` ``p_sustained``). Kubbenin ya da
    plakanın kendi yük kaydından; yoksa boyutlandırma basıncı."""
    for pid in ('H04', 'L02', 'L01'):
        hal = _get(plan_parts.get(pid), 'safety', 'load_cases') or {}
        p = _pos(_get(hal, 'steady', 'pressure_bar')) or _pos(
            _get(hal, 'start_shutdown', 'load_bar'))
        if p:
            return min(p, design_bar)
    return design_bar


def _total_over_hub_limit(material: str, target: float) -> float:
    """Boru dibinin iki sınırının oranı: ``3·S_m / (1,5·σ_akma/SF)``
    (``part_flange_joint.junction_limits``; ikisi de akmayla orantılıdır)."""
    from hrma.analysis import part_flange_joint as pf
    from hrma.data.materials_db import get_material
    props = get_material(material)
    y = float(props['yield_strength']) / 1e6
    hub, total = pf.junction_limits(props, y, y / target)
    return total / hub


def _joint_part(pid: str, joint: Dict, members: List[str], tube_d_m: float,
                rows: List[Dict], sustained_bar: float) -> Dict:
    """``rows``: hâl başına ``{'case', 'M', 'V', 'p_bar', 'relief_N'}``;
    ``relief_N`` ayırıcı kuvvetten düşülen itkidir."""
    from hrma.analysis.thrust_frame_flange import equivalent_pressure_mpa
    target = float(joint['target_safety_factor'])
    pb, g = (float(joint[k]) for k in ('design_pressure_bar',
                                       'seal_diameter_mm'))
    structural = _joint_factors(joint, target)
    bolts = joint.get('bolt_safety_factors')
    published = _pick(dict(structural, **(bolts or {})), target, 'pressure')
    oran = min(_total_over_hub_limit(k, target) for k in members)
    cands = []
    for row in rows:
        M, p = abs(row['M']), row['p_bar']
        # Boru cidarındaki çizgisel yük M/(πr²), basınçtan p·G²/(8r): conta
        # çapı borudan büyükse eşitlik G/D_boru kadar büyük basınç ister.
        p_eq = 10.0 * equivalent_pressure_mpa(M * 1e3, g) \
            * max(1.0, g / (tube_d_m * 1e3))
        # İtki eksenel kuvveti düşürür; cidarın basınçla şişmesini (toplam
        # gerilme ölçütü) düşürmez.
        net = max(p - row['relief_N'] / (math.pi / 4e6 * g * g) / 1e5, 0.0)
        sf = {q: _ratio(v, (net + p_eq) / pb) for q, v in structural.items()
              if not q.endswith(_ON_LIMIT)}
        for q, v in structural.items():
            if q.endswith(_ON_LIMIT):
                # Toplam = basınçtaki toplam + momentin zar ve dönme payı.
                # Moment boruyu şişirmez: engellenen genişleme büyümez.
                hub = structural.get(q[:-len(_ON_LIMIT)].replace(
                    'total', 'hub'))
                pay = p_eq / pb / (hub / target * oran) if hub else \
                    p_eq / sustained_bar / v
                sf[q] = _ratio(1.0, (1.0 / v if p > 0.0 else 0.0) + pay)
        ek = {}
        if bolts:
            f, ek = _bolt_factors(joint, members, net / pb, M, row['V'])
            sf.update(f)
        cands.append(_pick(sf, target, row['case'], pressurized=p > 0.0,
                           detail=dict(ek, moment_Nm=M, shear_N=abs(row['V']),
                                       equivalent_pressure_bar=p_eq,
                                       pressure_bar=p,
                                       net_pressure_bar=net, all_factors={
                                           q: _finite(v)
                                           for q, v in sf.items()})))
    return _part(pid, published, cands, joint=dict(
        _worst(cands)['detail'], designation=joint.get('designation'),
        design_pressure_bar=pb,
        published_criterion=published['criterion']))


def _joint_pressure_bar(engine, motor_type, fwd, pb, joint) -> float:
    """Yanal yükle AYNI ANDA birleşimdeki basınç [bar].

    Hibritin ön kapağı ateşleme sıçramasına göre boyutlanır; o tepe uçuş
    yüküyle aynı anda değildir. Uçuşta ön kapak enjektörün besleme basıncını
    görür. Öteki birleşimlerde boyutlandırma basıncının kendisi alınır."""
    q = _pos(_get(engine, 'structural_analysis', 'end_cap_analysis',
                  'head_pressure_bar')) if motor_type == 'hybrid' and fwd \
        else None
    return min(q, pb) if q else pb


# --- 7. Tane ------------------------------------------------------------------

def _annulus(a: float, b: float, nu: float, n: int, body: float,
             outer: Tuple[str, float], nodes: int = 28) -> Dict[str, float]:
    """Halkanın n. harmoniği (düzlem gerinim, E = 1): ``u_r = U(r)·cos nθ``,
    ``u_θ = W(r)·sin nθ``. İç yüz serbest; dış yüz ``('bonded', 0)`` ya da
    ``('pressure', q)``. ``body``: x yönünde kütle kuvveti (yalnız n = 1).

    Denge ve sınır koşulları Chebyshev noktalarında kurulur. n = 1'de basınçlı
    dış yüzün rijit ötelenmesi serbesttir: U(b) = 0 ile sabitlenir, kayma
    gerilmesi dengeden kendiliğinden sıfır çıkar."""
    k = np.arange(nodes + 1)
    x = np.cos(np.pi * k / nodes)
    c = np.where((k == 0) | (k == nodes), 2.0, 1.0) * (-1.0) ** k
    X = np.tile(x[:, None], (1, nodes + 1))
    E = np.eye(nodes + 1)
    D = np.outer(c, 1.0 / c) / (X - X.T + E)
    D = (D - np.diag(D.sum(axis=1))) * 2.0 / (b - a)
    r = 0.5 * (b - a) * (x + 1.0) + a             # r[0] = b, r[-1] = a
    R, Z = np.diag(1.0 / r), np.zeros_like(E)
    G = 1.0 / (2.0 * (1.0 + nu))
    lam = nu / ((1.0 + nu) * (1.0 - 2.0 * nu))
    m = lam + 2.0 * G
    s_r = np.hstack([m * D + lam * R, n * lam * R])
    s_t = np.hstack([m * R + lam * D, n * m * R])
    tau = np.hstack([-n * G * R, G * (D - R)])
    eq = np.vstack([D @ s_r + R @ (s_r - s_t + n * tau),
                    D @ tau + 2.0 * R @ tau - n * R @ s_t])
    N1 = nodes + 1
    rhs = np.concatenate([np.full(N1, -body), np.full(N1, body)])
    U0 = np.concatenate([E[0], Z[0]])
    kosul = [(nodes, s_r[-1], 0.0), (N1 + nodes, tau[-1], 0.0)]
    if outer[0] == 'bonded':
        kosul += [(0, U0, 0.0), (N1, np.concatenate([Z[0], E[0]]), 0.0)]
    else:
        kosul += [(0, s_r[0], -outer[1]),
                  (N1, U0 if n == 1 else tau[0], 0.0)]
    for row, satir, v in kosul:
        eq[row], rhs[row] = satir, v
    sol = np.linalg.solve(eq, rhs)
    return {'bore_hoop': float(s_t[-1] @ sol), 'outer_radial':
            float(s_r[0] @ sol), 'outer_shear': float(tau[0] @ sol),
            'outer_u': float(sol[0])}


def bonded_grain_state(a: float, b: float, e: float, nu: float,
                       body_force: float) -> Dict[str, float]:
    """Dış yüzü rijit kasaya yapışık tane, yanal ataletle (``ρ·a`` [N/m³]).

    Delik çevre gerinimi ve yapışma yüzündeki en büyük çekme ile kayma [Pa].
    Yüz çekişlerinin bileşkesi tanenin ataletidir: ``π·b·(τ − σ_r) =
    ρ·a·π·(b² − a²)`` (test)."""
    q = _annulus(a, b, nu, 1, body_force, ('bonded', 0.0))
    return {'bore_strain': abs(q['bore_hoop']) * (1.0 - nu * nu) / e,
            'bore_hoop_pa': abs(q['bore_hoop']),
            'bond_normal_pa': q['outer_radial'],
            'bond_shear_pa': q['outer_shear']}


def snug_grain_state(a: float, b: float, e: float, nu: float,
                     body_force: float, nodes: int = 60) -> Dict[str, float]:
    """Kovana boşluksuz ve YAPIŞMADAN oturan tane, yanal ataletle.

    Sürtünmesiz tek yanlı temas: dış yüzde ``q(θ) ≥ 0``, radyal yer
    değiştirme kovanı geçemez, ikisinin çarpımı sıfırdır. Halkanın dış basınca
    esnekliği harmonik harmonik :func:`_annulus`tan gelir; n > 20'de yarım
    düzlem sınırı ``2(1−ν²)·b/(E·n)``. Bileşke tanenin ataletidir. Dönen:
    deliğin en büyük çevresel çekmesi [Pa], temasın yarı açısı."""
    th = (np.arange(nodes) + 0.5) * math.pi / nodes
    n = np.arange(0, 2 * nodes)
    ebar, r2 = 1.0 / (1.0 - nu * nu), (b * b + a * a) / (b * b - a * a)
    C, H = np.zeros(len(n)), np.zeros(len(n))
    C[0] = b / ebar * (r2 - nu / (1.0 - nu))
    H[0] = -2.0 * b * b / (b * b - a * a)
    for k in n[2:]:
        if k <= 20:
            q = _annulus(a, b, nu, int(k), 0.0, ('pressure', 1.0))
            C[k], H[k] = -q['outer_u'], q['bore_hoop']
        else:
            C[k] = 2.0 * b / (ebar * k)
    cos = np.cos(np.outer(n, th))                   # (harmonik, açı)
    ac = 2.0 / nodes * cos
    ac[0] *= 0.5                                    # q_n = ac @ q
    A = cos.T @ (C[:, None] * ac)
    hedef, aktif, q = np.cos(th), th < 0.5 * math.pi, np.zeros(nodes)
    for _ in range(nodes):
        q = np.zeros(nodes)
        ix = np.nonzero(aktif)[0]
        q[ix] = np.linalg.solve(A[np.ix_(ix, ix)], hedef[ix])
        yeni = (q > 0.0) | (~aktif & (A @ q < hedef - 1e-12))
        if (yeni == aktif).all():
            break
        aktif = yeni
    qn = ac @ q
    # Bileşke: π·b·q₁ = ρ·a·π·(b² − a²).
    q1 = body_force * (b * b - a * a) / b
    qn *= q1 / qn[1]
    own = _annulus(a, b, nu, 1, body_force, ('pressure', q1))['bore_hoop']
    H[1] = own / q1 if q1 else 0.0
    hoop = np.cos(np.outer(np.linspace(0.0, math.pi, 181), n)) @ (H * qn)
    return {'bore_hoop_pa': float(hoop.max()), 'contact_half_angle_deg':
            math.degrees(th[aktif].max() + 0.5 * math.pi / nodes),
            'bore_strain': float(np.abs(hoop).max()) / ebar / e}


def resting_ring_stress(a: float, b: float, body_force: float) -> float:
    """Kovanda BOŞLUKLU duran, dibe tek çizgide oturan halkanın kendi
    ataletinden en büyük çevresel gerilmesi [Pa] (üst sınır).

    Dipte ``M = 1,5·w·R²`` (w: birim çevre yükü; ince halka, test sayısal
    çözer), eğri kiriş (Winkler) iç yüz gerilmesi, artı en büyük halka
    kuvveti ``(π/2)·w·R``."""
    h, R = b - a, 0.5 * (a + b)
    w = body_force * h
    r_n = h / math.log(b / a)
    return 1.5 * w * R * R * (r_n - a) / (h * (R - r_n) * a) \
        + 0.5 * math.pi * w * R / h


def _multi_port_web(parts, skip, results, engine, L, x0, x1):
    """Çok portlu hibritte portlar arası web: Tane sayfasının hesabı
    (``hybrid_web_strength``), yanal ve eksenel ivmeyle. Yük üst sınırdır:
    port basınç farkı + web'in kendi ataleti."""
    import dataclasses

    from hrma import api_hibrit_tane as tane
    response, fuel, oxidizer, req, law = tane._context({
        'response': results, 'of_basis': 'average', 'residual_web_mm': None})
    basinc = 1e5 * float(engine['chamber_pressure'])
    gas = tane.flame_gas(fuel, oxidizer, basinc)
    c_star = tane.c_star_function(response, fuel, oxidizer)[0]
    load = tane.web_load({'cross_web_pressure_kpa': None,
                          'axial_acceleration_g': None,
                          'required_safety_factor': 1.0}, fuel, basinc, gas)
    own, flow = tane._own_port(response, req), tane._flow(response, gas)

    def coz(yanal, eksenel):
        q = tane._own_in_same_model(own, req, law, c_star, dataclasses.replace(
            load, lateral_acceleration_g=yanal,
            axial_acceleration_g=eksenel), flow)
        return _pos(q.get('web_safety_factor'))
    en = max(L.cases, key=lambda c: L.lateral(c, x0, x1))
    sf0 = coz(0.0, None)
    sf = sf0 and coz(L.lateral(en, x0, x1) / G_0,
                     max(abs(_axial(c)) for c in L.cases) / G_0)
    if not sf0 or not sf:
        skip('grain', 'web_not_checked')
    elif sf0 < 1.0:
        skip('grain', 'web_not_shown_without_side_load', case=en['id'],
             safety_factor_without_side_load=sf0,
             safety_factor_with_side_load=sf)
    else:
        parts.append(_part('grain', _candidate(sf0, 1.0, 'yield', 'pressure',
                                               criterion='web_between_ports'),
                           [_candidate(sf, 1.0, 'yield', en['id'],
                                       criterion='web_between_ports')],
                           note='motor_lateral_grain_webs'))


def _grain(parts, skip, engine, motor_type, L, options, x0, x1,
           results=None):
    """Tane: yanal ivmede delik gerinimi / web gerilmesi ve yapışma yüzü."""
    if motor_type == 'liquid':
        return
    gd = engine.get('grain_design') or {}
    istek = _get(options, 'motor') or {}
    tau_b = _pos(istek.get('bond_shear_strength_MPa'))
    sig_b = _pos(istek.get('bond_tensile_strength_MPa'))
    bonded, published, cands = False, None, []
    if motor_type == 'solid':
        gs = _get(engine, 'structural_analysis', 'grain_structural') or {}
        a, b = (_pos(gd.get(k)) for k in ('inner_diameter_mm',
                                          'outer_diameter_mm'))
        rho = _pos(engine.get('density'))
        cap = _pos(gs.get('strain_capability_percent'))
        eps0 = abs(_num(gs.get('bore_strain_percent')) or 0.0)
        sf0 = _pos(gs.get('strain_safety_factor'))
        E, nu = (_pos(gs.get(k)) for k in ('grain_elastic_modulus_mpa',
                                           'grain_poisson_ratio'))
        boy = _pos(gd.get('grain_length_mm'))
        bonded = gs.get('grain_support') == 'case_bonded'
        if sf0 is None or None in (a, b, rho, cap, E, nu) or not eps0:
            skip('grain', 'grain_strain_not_published')
        else:
            published = _candidate(sf0, 1.0, 'strain', 'pressure',
                                   criterion='bore_strain')
    else:
        from hrma.analysis.hybrid_web_strength import FUEL_STRENGTH
        a, b = (_pos(gd.get(k)) for k in ('port_diameter_initial_mm',
                                          'grain_outer_diameter_mm'))
        boy = _pos(gd.get('grain_length_mm'))
        kutle = _pos(engine.get('fuel_mass_loaded'))
        n_port = int(_num(engine.get('port_count')) or 1)
        fuel = FUEL_STRENGTH.get(str(engine.get('fuel_type') or '').lower())
        rho = None
        if n_port > 1:
            _multi_port_web(parts, skip, results, engine, L, x0, x1)
        elif None in (a, b, boy, kutle):
            skip('grain', 'grain_record_incomplete')
        else:
            rho = kutle / (math.pi / 4e9 * (b * b - a * a) * boy)
            if fuel is None:
                skip('grain', 'fuel_strength_not_known')
    if None in (a, b, rho, boy) or not b > a:
        return
    a, b = a / 2e3, b / 2e3
    if motor_type == 'hybrid':
        E = fuel.elastic_modulus_pa / 1e6 if fuel else None
        nu = fuel.poisson_ratio if fuel else None
    # Poisson 0,5'te düzlem gerinim denklemi tekildir; 0,4995 üstü sınırlanır.
    nu = min(nu, 0.4995) if nu else nu
    bond, loose = [], []
    # Çözüm kütle kuvvetiyle doğru orantılıdır: birim kuvvetle bir kez çözülür.
    birim = {} if not E else (bonded_grain_state if bonded else
                              snug_grain_state)(a, b, E * 1e6, nu, 1.0)
    for c in L.cases:
        f = rho * L.lateral(c, x0, x1)
        q = {k: v * f for k, v in birim.items()}
        shear_ax = rho * abs(_axial(c)) * (b * b - a * a) / (2.0 * b)
        if bonded and E:
            bond.append((c['id'], abs(q['bond_normal_pa']), math.hypot(
                q['bond_shear_pa'], shear_ax)))
        else:
            # Yapışma varsa bütün yanal kuvveti yalnız kayma ya da yalnız
            # çekme taşısa: F/(π·b·L); ikisi de üst sınırdır.
            y = f * (b * b - a * a) / b
            bond.append((c['id'], y, math.hypot(y, shear_ax)))
        gevsek = resting_ring_stress(a, b, f)
        if published is not None:
            def olcut(eps):
                return cap / (eps0 + 100.0 * eps), 1.0, 'strain', c['id']
            cands.append(_candidate(*olcut(q['bore_strain']),
                                    criterion='bore_strain'))
            loose.append(olcut(gevsek / (E * 1e6))[0])
        elif motor_type == 'hybrid' and fuel is not None:
            target = _pos(engine.get('design_safety_factor')) or 1.0
            t = q['bore_hoop_pa']
            cands.append(_candidate(
                _ratio(fuel.tensile_low_pa, t), target, 'yield', c['id'],
                criterion='web_tension', stress={'hoop': t, 'von_mises': t}))
            loose.append(_ratio(fuel.tensile_low_pa, gevsek))
    en = max(bond, key=lambda q: max(q[1], q[2]))
    gerek = {'case': en[0], 'bond_tension_MPa': en[1] / 1e6,
             'bond_shear_MPa': en[2] / 1e6}
    if cands:
        parts.append(_part('grain', published, cands, note=(
            'motor_lateral_grain_bonded' if bonded else
            'motor_lateral_grain_snug_fit'), bond_demand=gerek,
            loose_fit_safety_factor=None if bonded else _finite(min(loose))))
    if tau_b is not None:
        hedef = _pos(engine.get('design_safety_factor')) or _pos(_get(
            engine, 'structural_analysis', 'case_analysis',
            'design_safety_factor')) or 1.0
        parts.append(_part('grain', None, [_candidate(
            min(_ratio(tau_b * 1e6, t), _ratio(sig_b * 1e6, s) if sig_b
                else math.inf), hedef, 'bond', cid, criterion='bond_shear')
            for cid, s, t in bond], bond_demand=gerek))
    elif bonded or motor_type == 'hybrid':
        skip('grain_bond', 'bond_strength_not_known', **gerek)


# --- 8. Motorun tamamı --------------------------------------------------------

class _Solver:
    def __init__(self, motor_type: str, results: Dict, loads, options):
        self.type = motor_type
        self.results = results
        self.engine = results.get('motor') if motor_type == 'hybrid' \
            and isinstance(results.get('motor'), dict) else results
        self.L = _Loads(loads)
        self.options = options if isinstance(options, dict) else {}
        self.parts: List[Dict] = []
        self.skipped: List[Dict] = []
        self.not_applicable: List[Dict] = []
        self.warnings: List[Dict] = []
        self.carries = bool(self.L.engine.get('carries_airframe_moment'))
        self.drawn: Optional[_Drawn] = None

    def skip(self, part, reason, **params):
        row = {'part': part, 'reason': reason, 'params': params,
               'text': TEXTS[reason]}
        if reason in _NOT_APPLICABLE:
            self.not_applicable.append(row)
            return
        self.skipped.append(row)

    # -- yükler, motor istasyonunda (x: enjektör yüzünden, m) --

    def station(self, x):
        """Motor istasyonu → araç istasyonu (burundan kuyruğa)."""
        return self.x1 - (self.drawn.aft_m - x)

    def motor_field(self, case):
        """Yanal ivme alanı, motor istasyonuyla (ξ)."""
        a, w = self.L.field(case, self.x0, self.x1)
        return a + w * (self.x1 - self.drawn.aft_m), w

    def own(self, case, x, aft_only=False, skip=''):
        """Kendi ataletinden M, V: bir ucundan tutulmuş, kötü yan."""
        f = self.motor_field(case)
        v1, m1 = self.drawn.side(x, True, skip, f)
        if aft_only or self.type == 'liquid':
            return m1, v1
        v2, m2 = self.drawn.side(x, False, skip, f)
        return max(m1, m2), max(v1, v2)

    def held_at_both_ends(self, case, xs, box):
        """Aynı atalet, kasanın iki ucundan merkezlenmiş (basit kiriş)."""
        a, w = self.motor_field(case)
        m, s, e = self.drawn.rows.T
        c, h2 = 0.5 * (s + e), (e - s) ** 2 / 12.0
        q = m * (a + w * c)
        r2 = float((q * (c - box[0]) + m * w * h2).sum()) / (box[1] - box[0])
        r1 = float(q.sum()) - r2
        out = []
        for x in xs:
            hi = np.minimum(e, x)
            pay = np.clip(hi - s, 0.0, None)
            k = m * np.where(e - s > 1e-9, pay / np.maximum(e - s, 1e-9),
                             (s <= x).astype(float))
            cc = 0.5 * (s + hi)
            f = k * (a + w * cc)
            out.append((abs(r1 * (x - box[0]) - float(
                (f * (x - cc) - k * w * pay ** 2 / 12.0).sum())),
                abs(r1 - float(f.sum()))))
        return np.array(out)

    def vehicle(self, case, xs):
        """Aracın kesit yükleri (N, M, V) motor istasyonlarında. Motorun
        içinde toplam eksenel kuvvet, motorun hemen önündeki kuvvetten motorun
        kendi eksenel ataletiyle sürdürülür (itkinin nereye konduğundan
        bağımsız)."""
        q = self.L.tables_at(case, [self.station(x) for x in xs])
        if q is None:
            return None
        n0 = float(self.L.tables_at(case, [self.x0 - 1e-6])['N'][0])
        ax = _axial(case)
        N = np.array([n0 - ax * self.drawn.side(x, False)[0] for x in xs])
        return N, np.abs(q['M']), np.abs(q['V'])

    # -- parçalar --

    def case(self):
        """Katıda kasa, hibritte yanma odası."""
        if self.type == 'liquid':
            return
        pid = 'case' if self.type == 'solid' else 'chamber'
        sec, box = _case_record(self.engine, self.type), self.drawn.box(
            _CASE_PART[self.type])
        if 'missing' in sec or box is None:
            self.skip(pid, 'case_record_incomplete',
                      fields=sec.get('missing') or ['drawing'])
            return
        xs = np.linspace(box[0], box[1], 41)
        if self.carries:                 # tepe moment yük tablosunun noktasında
            kok = self.L.x - self.station(0.0)
            xs = np.union1d(xs, kok[(kok > box[0]) & (kok < box[1])])
        xv = [self.station(x) for x in xs]
        states, both, missing = [], [], []
        for c in self.L.cases:
            F = _thrust(c)
            for p in ((sec['p'], 0.0) if F > 0.0 else (0.0,)):
                if self.carries:
                    q = self.vehicle(c, xs)
                    if q is None:
                        missing.append(c['id'])
                        break
                    states.append(_state(c, p, q[0], q[1], q[2], xv))
                    continue
                mv = np.array([self.own(c, x) for x in xs])
                # Gövdenin içinde itki kasadan geçebilir de geçmeyebilir de:
                # iki sınır da yargılanır.
                n = max(F, abs(_axial(c)) * self.drawn.mass_kg)
                iki = self.held_at_both_ends(c, xs, box)
                for N in (0.0, -n):
                    states.append(_state(c, p, N, mv[:, 0], mv[:, 1], xv))
                    both.append(_state(c, p, N, iki[:, 0], iki[:, 1], xv))
        if missing:
            self.warnings.append(_msg('motor_lateral_tables_missing',
                                      severity='warning', cases=missing))
        if not states:
            self.skip(pid, 'load_tables_missing')
            return
        boy = float(np.ptp(self.L.x)) if self.carries else box[1] - box[0]
        taban = _candidate(sec['published'], sec['target'], 'yield',
                           'pressure')
        p = _part(pid, taban, _cylinder(
            sec, states, sec['target'], boy, COLUMN_K_PINNED
            if self.carries else COLUMN_K_CANTILEVER))
        # Motorun sayısı çevresel gerilmeyledir (ince cidarda pr/t); kalın
        # cidarda aynı basıncın Lamé + von Mises emniyeti ondan küçük çıkar.
        yalniz = _ratio(sec['yield'], float(wall_stress(
            sec['a'], sec['b'], sec['p'], 0.0, 0.0, 0.0, sec['biaxial'])[
                'von_mises'][0]))
        p['pressure_only_von_mises_safety_factor'] = yalniz
        if yalniz < sec['published'] * (1.0 - 1e-9):
            p['note_code'] = 'motor_lateral_published_factor_is_hoop_only'
        if not self.carries:
            _both_ends(p, _part(pid, taban, _cylinder(
                sec, both, sec['target'], boy, COLUMN_K_PINNED)))
        self.parts.append(p)

    def _added(self, pid, layers, xs, target, basma, coupling, note):
        """Motorun yayımladığı gerilmeye yanal yükünki eklenir (üst sınır,
        ``HOOP_DOMINATED_COUPLING``). ``layers(x)``: katman başına (ad, SF,
        akma, E, a, b)."""
        cands, taban = [], {}
        for x in xs:
            hs = layers(float(x))
            if not hs:
                continue
            ea = sum(h[3] * tube_section(h[4], h[5])[0] for h in hs)
            ei = sum(h[3] * tube_section(h[4], h[5])[1] for h in hs)
            for c in self.L.cases:
                M, V = self.own(c, float(x), aft_only=True)
                for ad, sf0, y, E, a, b in hs:
                    taban[ad] = sf0
                    s_b, s_n = E * M * b / ei, E * basma(c) / ea
                    tau = E * tube_section(a, b)[2] * V / ea
                    s0, s1 = y / sf0, s_b + s_n
                    s = math.sqrt(s0 * s0 + coupling * s0 * s1 + s1 * s1
                                  + 3.0 * tau * tau)
                    cands.append(_candidate(
                        y / s, target, 'yield', c['id'],
                        x=self.station(float(x)), pressurized=_thrust(c) > 0.0,
                        layer=ad, stress={'axial': -s_n, 'bending': s_b,
                                          'shear': tau, 'von_mises': s}))
                if hs[-1][0] in ('wall', 'closeout'):
                    # Basınçsız hâl: dış kabuk eğilmeyi tek başına taşır.
                    ad, _sf, y, E, a, b = hs[-1]
                    bk = buckling_state(a, b, E, 0.3, y, basma(c), M)
                    if bk['elastic']:
                        cands.append(_candidate(
                            bk['safety_factor'][0], target, 'buckling',
                            c['id'], x=self.station(float(x)), layer=ad,
                            pressurized=False))
        if not cands:
            self.skip(pid, 'wall_section_not_readable')
            return
        self.parts.append(_part(
            pid, _candidate(min(taban.values()), target, 'yield', 'pressure'),
            cands, note=note, layer=_worst(cands)['layer']))

    def liquid_wall(self):
        """Sıvı motorun odası ve boğazdan çıkışa nozulu."""
        if self.type != 'liquid':
            return
        from hrma.data.materials_db import get_material
        cs = _get(self.engine, 'structural_analysis', 'chamber_structure') \
            or {}
        d_t, l_c, d_c = (_pos(self.engine.get(k)) for k in (
            'throat_diameter_mm', 'chamber_length_mm', 'chamber_diameter_mm'))
        target = _pos(cs.get('safety_factor'))
        tek = not cs.get('wall_layers')
        katman = []
        try:
            for q in cs.get('wall_layers') or [dict(
                    role='wall', material_key=cs['material_key'],
                    safety_factor=cs.get('hoop_safety_factor'),
                    throat_station=cs.get('throat_meridional_check'),
                    yield_at_temperature_MPa=cs.get(
                        'yield_strength_at_wall_temp'),
                    thickness_mm=cs.get('wall_thickness'))]:
                sf = _pos(q.get('safety_factor'))
                katman.append(dict(
                    role=q['role'], sf=sf, throat=_pos(_get(
                        q, 'throat_station', 'safety_factor')) or sf,
                    y=_pos(q.get('yield_at_temperature_MPa')),
                    t=_pos(q.get('thickness_mm')),
                    E=float(get_material(q['material_key'])[
                        'elastic_modulus'])))
        except Exception:                              # noqa: BLE001
            katman = []
        eksik = None in (d_t, l_c, d_c, target) or not katman or any(
            None in k.values() for k in katman)
        if cs.get('verdict_withheld') or eksik:
            for pid in ('chamber', 'nozzle'):
                self.skip(pid, 'chamber_record_incomplete'
                          if not cs.get('verdict_withheld')
                          else 'wall_strength_withheld')
            return
        en_ince = min([_pos(q.get('throat_thickness_mm')) or math.inf
                       for q in cs.get('wall_layers') or []] or [math.inf])
        radii = self.drawn.radii

        def layers(alan):
            def oku(x):
                """Astarda kanal dişleri taşıyıcı sayılmaz; tek cidarda et
                motorun hesapladığı ettir."""
                ic = radii('L05', x) or radii('L10', x)
                ceket = radii('L07', x)
                if ic is None:
                    return None
                out = []
                for k in katman:
                    a, b = ic[0], ic[0] + k['t'] / 1e3
                    if k['role'] == 'closeout':
                        a, b = ceket or (
                            ic[1] - min(k['t'], en_ince) / 1e3, ic[1])
                    out.append((k['role'], k[alan], k['y'] * 1e6, k['E'],
                                a, b))
                return out
            return oku

        g = _pos(self.engine.get('gamma')) or 1.2
        pc = (_pos(self.engine.get('chamber_pressure')) or 0.0) * 1e5
        A_t, A_c = (math.pi * (d / 2e3) ** 2 for d in (d_t, d_c))
        bogaz = (1.0 + g) * (2.0 / (g + 1.0)) ** (g / (g - 1.0)) * pc * A_t
        l_c /= 1e3
        # Odada uç basıncı p·A_c itkiden büyükse cidar eksenel çekmededir;
        # çevresel çekmenin von Mises'ini artırmaz ve eklenmez. Boğazdan
        # sonra ıraksak kısmın itkisi cidardan basma olarak geçer; tek
        # cidarlı motorun boğaz sayısında bu kuvvet zaten vardır.
        self._added('chamber', layers('sf'), np.linspace(1e-4, l_c - 1e-4, 21),
                    target, lambda c: max(_thrust(c) - pc * A_c, 0.0),
                    HOOP_DOMINATED_COUPLING,
                    'motor_lateral_added_to_published_stress')
        self._added('nozzle', layers('throat'),
                    np.linspace(l_c + 1e-4, self.drawn.aft_m - 1e-4, 81),
                    target, lambda c: 0.0 if tek
                    else max(_thrust(c) - bogaz, 0.0),
                    ANY_STATE_COUPLING if tek else HOOP_DOMINATED_COUPLING,
                    'motor_lateral_added_to_published_stress')

    def nozzle(self):
        """Katı ve hibritte nozul gövdesi: arka kapaktan asılı."""
        if self.type == 'liquid':
            return
        nc = _get(self.engine, 'nozzle_geometry', 'nozzle_construction') or {}
        rec = nc.get('housing') or nc.get('drawn') or {}
        y = _pos(_get(nc, 'drawn', 'yield_strength_warm_MPa')) or _pos(
            rec.get('yield_strength_warm_MPa'))
        sf0, target = (_pos(rec.get(k)) for k in ('safety_factor',
                                                  'safety_factor_target'))
        pid = _NOZZLE_PART[self.type]
        box = self.drawn.box(pid)
        if None in (sf0, target, y, box):
            self.skip('nozzle', 'nozzle_record_incomplete')
            return

        def layers(x):
            r = self.drawn.radii(pid, x)
            return r and [('housing', sf0, y * 1e6, 1.0, r[0], r[1])]
        self._added('nozzle', layers, np.linspace(*box, 82)[1:-1], target,
                    lambda c: 0.0, ANY_STATE_COUPLING,
                    'motor_lateral_added_to_published_stress')

    def joints(self):
        """Baş ve arka kapak birleşimleri, çizilen kayıtlarıyla."""
        case = _CASE_PART[self.type]
        if case not in self.drawn.parts and self.type == 'liquid':
            case = 'L05'
        box = self.drawn.box(case)
        gimbal = sum(abs(_num(v.get('moment_n_m')) or 0.0)
                     for v in self.drawn.checks.values()
                     if isinstance(v, dict) and str(v.get('function')).endswith(
                         'check_dome_flange'))
        done = set()
        for name, joint in self.drawn.joints.items():
            pid = _JOINT_PART.get(name)
            if pid is None or box is None:
                continue
            done.add(pid)
            if joint.get('ok') is False and not _pos(joint.get(
                    'design_pressure_bar')):
                self.skip(pid, 'joint_not_sized', detail=joint.get('reason'))
                continue
            fwd = pid == 'forward_closure'
            x = 0.0 if fwd else box[1]
            r = self.drawn.radii(case, box[0] + 2e-3 if fwd else box[1] - 2e-3)
            try:
                p_run = _joint_pressure_bar(
                    self.engine, self.type, fwd,
                    float(joint['design_pressure_bar']), joint)
                rows, both = [], []
                for c in self.L.cases:
                    # Arka kapak kendinden arkasını taşır; kasaya kaynaklı
                    # halka kapağın değil kasanın üstündedir.
                    M, V = self.own(c, x, aft_only=not fwd,
                                    skip='' if fwd else case)
                    if self.carries and self.type != 'liquid':
                        q = self.vehicle(c, [x])
                        if q is None:
                            continue
                        # Kasa gövdenin kendisiyken motorun ataleti kesit
                        # yüklerinin içindedir; ön birleşimde konsol momenti
                        # yoktur. Arka kapak kendi arkasını da taşır.
                        tut = (0.0, 0.0) if fwd else (M, V)
                        M, V = max(tut[0], q[1][0]), max(tut[1], q[2][0])
                    on = _thrust(c) > 0.0
                    # Birleşimi ayıran kuvvet p·A − F + m_arka·a_x.
                    m_aft = self.drawn.side(x, True, '' if fwd else case)[0]
                    rows.append({
                        'case': c['id'], 'V': V, 'p_bar': p_run if on else 0.0,
                        'M': M + (gimbal if fwd and on else 0.0),
                        'relief_N': _thrust(c) - m_aft * _axial(c)
                        if not fwd or self.type == 'liquid' else 0.0})
                    if fwd and not self.carries and self.type != 'liquid':
                        # Birleşimin tam üstü uçtur: 1 mm içerisi okunur.
                        iki = self.held_at_both_ends(c, [x + 1e-3], box)[0]
                        both.append(dict(rows[-1], M=iki[0], V=iki[1]))
                if not rows:
                    self.skip(pid, 'load_tables_missing')
                    continue
                pb = float(joint['design_pressure_bar'])

                def coz(satirlar):
                    return _joint_part(
                        pid, joint, _member_materials(
                            joint, self.drawn.parts, case), r[0] + r[1],
                        satirlar, _sustained_bar(self.drawn.parts, pb)
                        if fwd else pb)
                p = coz(rows)
                if both:
                    _both_ends(p, coz(both))
                self.parts.append(p)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                self.skip(pid, 'joint_record_incomplete',
                          error=type(exc).__name__)
        if 'forward_closure' not in done:
            # Katının bombe kapağı boruya kaynaklıdır: moment onun değil
            # borunun üstünden geçer; gövdeyi bağlayan bilezik çizilmez.
            self.skip('forward_closure', 'joint_not_drawn' if self.type !=
                      'solid' else 'welded_head_airframe_attachment_not_drawn'
                      if self.carries else 'welded_head_carries_no_bending')
        if 'aft_closure' not in done:
            self.skip('aft_closure', 'one_piece_wall_no_joint'
                      if self.type == 'liquid' else 'joint_not_drawn')

    def mount(self):
        """Sıvı motorun kafa üstündeki montaj gövdesi (gimbalsız)."""
        from hrma.analysis import part_flange_joint as pf
        from hrma.analysis.bolted_joint import BoltedJointAnalyzer
        from hrma.analysis.part_mount import FAYING_FRICTION
        from hrma.data.materials_db import get_material
        m = self.drawn.checks.get('mount')
        stub, fl = (self.drawn.parts.get(k) for k in ('L13-stub', 'L13'))
        if self.type != 'liquid' or not (isinstance(m, dict) and stub and fl):
            self.skip('engine_mount', 'mount_not_drawn')
            return
        try:
            target = float(m['target_safety_factor'])
            sf0 = {k: float(v) for k, v in
                   m['structural_safety_factors'].items() if _pos(v)}
            y = float(get_material(stub['material']['key'])['yield_strength'])
            a = stub['dims']['bore_diameter_mm']['value'] / 2e3
            b = a + stub['dims']['wall_thickness_mm']['value'] / 1e3
            r_bc = fl['dims']['bolt_circle_diameter_mm']['value'] / 2e3
            n = int(fl['dims']['bolt_count']['value'])
            t_f = fl['dims']['thickness_mm']['value']
            F = float(m['axial_n'])
            size, cls = re.match(r'\d+ x (M\d+) x [\d.]+ - (\S+)',
                                 m['bolt_designation']).groups()
            x_root = stub['bbox_mm']['x_mm'][1] / 1e3
            x_face = fl['bbox_mm']['x_mm'][0] / 1e3
        except (KeyError, TypeError, ValueError, AttributeError):
            self.skip('engine_mount', 'mount_record_incomplete')
            return
        foot = m.get('seat_head_bending') or {}
        A, I, k = tube_section(a, b)
        # Yanal yük yokken seçilen ön yük: flanşın kendi cıvata planı.
        kavrama = 2.0 * t_f + 2.0 * pf.ft.PLAIN_WASHER[size]['h']
        g = pf.evaluate_bolts(size, cls, n, kavrama, 0.0, [(
            fl['material']['key'], y / 1e6, 0.0)], target)
        an = BoltedJointAnalyzer(
            size=size, property_class=cls, bolt_count=n,
            grip_length_mm=kavrama, member_material=fl['material']['key'])
        sacilim = an.TORQUE_PRELOAD_UNCERTAINTY
        bolt = (an.A_t_mm2 * an.props['S_p'] / 1e6,
                an.A_t_mm2 * an.props['S_u'] / 1e6,
                g['member_crushing_load_n'], g['joint_constant_c'],
                (1.0 - sacilim) * g['preload_n'],
                (1.0 + sacilim) * g['preload_n'])
        cands = []
        for c in self.L.cases:
            M, V = self.own(c, x_root)
            M_f, _v = self.own(c, x_face)
            # Motoru gövdeye bastıran net kuvvet: itki − motorun ataleti.
            T = _thrust(c) - _axial(c) * self.drawn.mass_kg
            N = abs(T)
            s_n, s_b, tau = N / A, M * b / I, k * V / A
            vm = math.hypot(s_n + s_b, math.sqrt(3.0) * tau)
            sf = {'stub_root': _ratio(y, vm)}
            # Çizgisel yük N/(2πr) + M/(πr²); kayıttakine oranla.
            if 'flange_bending' in sf0:
                sf['flange_bending'] = sf0['flange_bending'] * _ratio(
                    F, N + 2.0 * M_f / r_bc)
            if 'head_under_stub' in sf0 and _pos(foot.get('foot_radius_mm')):
                # Düz kapakta itki basınca karşı bastırır: ikisinin büyüğü
                # (``part_mount`` kuralı); momentin payı iki modelde de eklenir.
                r_f = foot['foot_radius_mm'] / 1e3
                fs, ps = foot['foot_stress_mpa'], foot['pressure_stress_mpa']
                taban = max(fs * N / F, ps) if foot.get('model') \
                    == 'flat_plate' else fs * N / F + ps
                sf['head_under_stub'] = foot['yield_mpa'] / (
                    taban + fs * 2.0 * M / r_f / F)
            sf.update(_loaded_bolt(*bolt, max(bolt_circle_tension(
                M_f, n, 2.0 * r_bc) - T / n, 0.0)))
            sf['faying_face_slip'] = _ratio(FAYING_FRICTION * max(
                n * bolt[4] + T, 0.0), V)
            cands.append(_pick(sf, target, c['id'], pressurized=True, stress={
                'axial': -s_n, 'bending': s_b, 'shear': tau,
                'von_mises': vm}))
        self.parts.append(_part('engine_mount', _pick(
            sf0, target, 'thrust'), cands, bolts=m['bolt_designation']))

    def tanks(self):
        """İtici tankları: basınç, eksenel ivme ve eğilme."""
        if self.type == 'solid':
            return
        from hrma.data.materials_db import get_material
        verilen = {_TANK_PART[t['id']]: t for t in
                   self.L.engine.get('tanks') or []
                   if isinstance(t, dict) and t.get('id') in _TANK_PART}
        kayit = {_TANK_PART[t['key']]: t for t in
                 self.record.get('propellant_tanks') or []
                 if t.get('key') in _TANK_PART}
        for pid, key in (('tank_oxidizer', 'oxidizer_tank'),
                         ('tank_fuel', 'fuel_tank')):
            if self.type == 'hybrid' and pid == 'tank_fuel':
                continue
            pv = _get(self.engine, 'oxidizer_tank_pressure_vessel',
                      'pressure_vessel') if self.type == 'hybrid' else _get(
                self.engine, 'propellant_tanks', key, 'pressure_vessel')
            t = verilen.get(pid) or {}
            m = _pos(t.get('mass_kg'))
            if pid not in kayit or not isinstance(pv, dict):
                self.skip(pid, 'tank_not_sized_by_engine')
                continue
            if m is None:
                self.skip(pid, 'tank_not_placed_in_vehicle')
                continue
            inp, dr = pv.get('inputs') or {}, pv.get('derating') or {}
            rec = [_pos(q) for q in (
                inp.get('inner_diameter_mm'), pv.get('wall_thickness_used_mm'),
                dr.get('derated_yield_strength_Pa'),
                dr.get('derated_ultimate_strength_Pa'), inp.get('meop_bar'),
                pv.get('burst_margin_vs_meop'),
                pv.get('required_burst_pressure_bar'),
                pv.get('proof_pressure_bar'), kayit[pid].get('length_m'))]
            try:
                mat = get_material(pv.get('material'))
            except Exception:                          # noqa: BLE001
                mat = None
            if mat is None or None in rec:
                self.skip(pid, 'tank_record_incomplete')
                continue
            d, w, y, u, meop, burst, need, proof, boy = rec
            a = d / 2e3
            sec = {'a': a, 'b': a + w / 1e3, 'yield': y,
                   'E': float(mat['elastic_modulus']),
                   'nu': float(mat.get('poisson_ratio') or 0.3),
                   'yield_target': proof / meop}
            hacim = _pos(kayit[pid].get('volume_m3'))
            rho = m / hacim if hacim else 0.0
            x0, x1 = _num(t.get('x0_m')), _num(t.get('x1_m'))
            tasir = bool(t.get('carries_airframe_moment')) \
                and None not in (x0, x1)
            if None in (x0, x1):
                x0, x1 = 0.0, boy
            states = []
            for c in self.L.cases:
                lat, ax = self.L.lateral(c, x0, x1), abs(_axial(c))
                # Sıvının ivmeyle artan basıncı tank basıncında yoktur.
                p = meop * 1e5 + rho * (ax * boy + lat * 2.0 * a)
                basinc = (p, 0.0) if _thrust(c) > 0.0 else (0.0,)
                if tasir:
                    xs = np.union1d(np.linspace(x0, x1, 41), self.L.x[
                        (self.L.x > x0) & (self.L.x < x1)])
                    q = self.L.tables_at(c, xs)
                    if q is not None:
                        states += [_state(c, pp, np.minimum(q['N'], 0.0),
                                          np.abs(q['M']), np.abs(q['V']), xs)
                                   for pp in basinc]
                    continue
                states += [_state(c, pp, N, 0.5 * m * lat * boy, m * lat)
                           for pp in basinc for N in (-m * ax, m * ax)]
            if not states:
                self.skip(pid, 'load_tables_missing')
                continue
            hedef = need / meop
            self.parts.append(_part(
                pid, _candidate(burst, hedef, 'burst', 'pressure'),
                _cylinder(sec, states, hedef, float(np.ptp(self.L.x))
                          if tasir else boy, COLUMN_K_PINNED if tasir
                          else COLUMN_K_CANTILEVER, ultimate=(u, hedef)),
                carries_airframe_moment=tasir))

    # -- akış --

    def run(self) -> None:
        from hrma.analysis import flight_vehicle as fv
        if not self.L.cases:
            self.skip('motor', 'load_cases_missing')
            return
        self.x0, self.x1 = (_num(self.L.engine.get(k)) for k in ('x0_m',
                                                                 'x1_m'))
        if self.carries and None in (self.x0, self.x1):
            self.skip('motor', 'engine_station_missing')
            return
        self.record = fv.normalize(self.type, self.results)
        dry = _pos(self.record.get('engine_inert_mass')) or 0.0
        for it in self.record.get('engine_inert_mass_items') or []:
            if it.get('key') in ('tank_structure', 'reserve_propellant'):
                dry -= _pos(it.get('mass_kg')) or 0.0   # tankla birlikte durur
        try:
            self.drawn = _Drawn(self.engine, self.type, dry)
        except Exception as exc:                       # noqa: BLE001
            log.exception('motor lateral strength: drawing')
            self.skip('motor', 'engine_drawing_not_available',
                      error=type(exc).__name__)
        if None in (self.x0, self.x1):
            self.x0, self.x1 = 0.0, self.drawn.aft_m if self.drawn else 0.0
        if self.drawn is not None:
            govde = 'case' if self.type == 'solid' else 'chamber'
            self.step(govde, self.case)
            self.step(govde, self.liquid_wall)
            self.step('nozzle', self.nozzle)
            self.step('forward_closure', self.joints)
            self.step('engine_mount', self.mount)
        self.step('tank_oxidizer', self.tanks)
        self.step('grain', lambda: _grain(self.parts, self.skip, self.engine, self.type,
                                 self.L, self.options, self.x0, self.x1,
                                 self.results))

    def step(self, part, adim):
        """Bir parçanın hatası ötekilerin sonucunu düşürmez."""
        try:
            adim()
        except Exception as exc:                       # noqa: BLE001
            log.exception('motor lateral strength: %s', part)
            self.skip(part, 'part_solution_failed', error=type(exc).__name__)

    def publish(self) -> Dict:
        judged = [p for p in self.parts
                  if p['safety_factor_combined'] is not None]
        en = min(judged, key=lambda p: p['safety_factor_combined']
                 / p['target']) if judged else None
        durum = [p['status'] for p in self.parts]
        bosluk = [q['reason'] for q in self.skipped if q['part'] in _CORE_PARTS
                  and q['reason'] not in _NOT_A_GAP]
        hukum = next((s for s in ('fails', 'below_target') if s in durum),
                     'ok' if durum and not bosluk else 'not_evaluated')
        return {
            'status': hukum,
            'reason': next(iter(bosluk), None) if hukum == 'not_evaluated'
            else None,
            'carries_airframe_moment': self.carries, 'parts': self.parts,
            'minimum_safety_factor': en and en['safety_factor_combined'],
            'target': en and en['target'],
            'governing_part': en and en['id'], 'case': en and en['case'],
            'governed_by_pressure': en and en['governed_by_pressure'],
            'not_evaluated': self.skipped,
            'not_applicable': self.not_applicable,
            'assumptions': [_msg(k) for k in (
                'motor_lateral_case_is_airframe' if self.carries
                else 'motor_lateral_held_at_one_end',
                'motor_lateral_full_propellant_mass')]}

    def answer(self) -> Dict:
        """Sözleşme sarmalı; uyarı ve kaynaklar yük modülünün ortak
        listelerine katılır."""
        return {'motor': self.publish(), 'warnings': self.warnings,
                'not_modelled': [_msg(k) for k in NOT_MODELLED],
                'sources': list(SOURCES)}


def evaluate(motor_type, results, loads, options=None) -> Dict[str, Any]:
    """Sözleşme B/N5: ``{'motor': {...}, 'warnings', 'not_modelled',
    'sources'}``. İstisna fırlatmaz; okunamayan girdi ``not_evaluated`` +
    nedendir."""
    mt = str(motor_type or '').strip().lower()
    s = _Solver(mt if mt in _CASE_PART else 'solid',
                results if isinstance(results, dict) else {}, loads, options)
    if mt not in _CASE_PART or not isinstance(results, dict) or not results:
        s.skip('motor', 'motor_result_missing')
        return s.answer()
    try:
        s.run()
    except Exception as exc:                           # noqa: BLE001
        log.exception('motor lateral strength')
        s.parts = []
        s.skip('motor', 'motor_lateral_solution_failed',
               error=type(exc).__name__)
    return s.answer()
