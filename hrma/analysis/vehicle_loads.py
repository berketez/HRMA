# -*- coding: utf-8 -*-
"""Uçuştan gövde boyunca kesit yükleri: eksenel kuvvet, kesme, eğilme.

Soru: 6-DOF çözümünün uçurduğu araçta, uçuşun en ağır anlarında gövdenin her
kesitinden ne kadar yük geçer? Cevap gövde borusunun (``airframe_strength``),
kanadın ve motorun (``motor_lateral_strength``) dayanım hesabına gider.

MODEL — serbest-serbest rijit kiriş, atalet yüküyle dengeli (d'Alembert;
aracın uçuşta mesnedi yoktur). x burun ucundan kuyruğa [m]; yanal yön
aerodinamik normal kuvvetin yönüdür:

    a(x) = N/m + α̈·(x − x_cg),     α̈ = Σ F_i·(x_i − x_cg) / I_cg
    V(x) = ∫₀ˣ (f_aero − m′·a) ds,   M(x) = ∫₀ˣ V ds
    P(x) = −∫₀ˣ (m′·a_s + d′) ds     (basma eksi), a_s = (T − D)/m

``a_s`` yapının duyduğu eksenel ivmedir (yerçekimi bütün kütleye birlikte
etkidiği için kesit kuvveti doğurmaz). Kütle dağılımından hesaplanan m, x_cg
ve I_cg ile iki uçta V = M = 0 kendiliğinden çıkar; çıkmıyorsa
(:data:`CLOSURE_LIMIT`) sayı yayımlanmaz. Türetme: rijit gövdenin iki denge
denklemi (kuvvet, moment) + kiriş dengesi dV/dx = w, dM/dx = V. Aynı denge
NASA-CR-151905'te (Nolte 1976, LOADS programı; NTRS 19790009091, "Shear
Force", "Bending Moment", "Axial Load") istasyon toplamlarıyla yazılıdır.

``P(x)`` kesitin TOPLAM kuvvetidir (cidar + tanktaki sıvı ya da oda gazı).
Sıvı itici yalnız tankın dibini yükler (aynı kaynak); burada sütunun ağırlığı
kendi boyunca birikir, tankın dibinde aynı değere varır. Sütun boyunca
yazılan basma cidarınkinden büyüktür (güvenli taraf).

AERODİNAMİK YÜK çözücününkidir (``BarrowmanAero``; ikinci bir katsayı
yazılmaz): burun payı q·S·C_Nα,burun·α, kanat payı q·S·C_Nα,kanat(M)·α;
toplamları çözücünün normal kuvvetidir. Silindirik gövdenin payı Barrowman
doğrusal kuramında sıfırdır (çözücü de sıfır sayar).

KÜTLE DAĞILIMI isteğin ``mass_layout``udur (``flight_vehicle.mass_layout``):
ağırlık merkezi tablosunu kuran kalemlerin aynısı, uzun parçalar boylarına
yayılmış, sıvı sütunu o andaki yüksekliğiyle. Kuru kütlenin motordan
gelmeyen kısmı gövde boyunca düzgün, faydalı yük noktasaldır (çözücünün
ağırlık merkezi de bu kabulle kurulur).

Sınırlar: :data:`NOT_MODELLED`. Rijit gövde; güdüm ve manevra yoktur.
"""

import hashlib
import json
import logging
import math
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from hrma.constants import G_0, MOTOR_TYPES
from hrma.utils import input_guard

logger = logging.getLogger(__name__)

SCHEMA = 'hrma-vehicle-loads/1'
#: İki uçta kalan |V|, |M| ve |P|'nin en büyük değerlerine oranı bu sınırı
#: aşarsa yük yayımlanmaz (ortak sözleşme, doğrulama ölçütü).
CLOSURE_LIMIT = 1e-6
#: Kirişin toplam kütlesi ile çözücünün o andaki kütlesi arasındaki bağıl
#: pay (kayan nokta; sayfa alanlarının yuvarlaması önceden kapatılır,
#: ``VehicleMassModel``).
MASS_MATCH_REL = 1e-6
#: Kirişin ağırlık merkezi ile çözücünün uçurduğu ağırlık merkezi arasındaki
#: pay [gövde boyu kesri]. Aşılırsa yerleşim uçan araç değildir (kullanıcı
#: ağırlık merkezini elle yazmıştır): yük yayımlanmaz. HRMA seçimi.
CG_MATCH_LENGTH_FRACTION = 5e-3
#: Kesit ızgarasının düzgün aralık sayısı; parça sınırları ve profil
#: düğümleri ayrıca eklenir, integral aralık içinde tam (Gauss 3 nokta).
GRID_INTERVALS = 120
#: Nokta yükün iki yanındaki ızgara noktasının uzaklığı [gövde boyu kesri]
#: (kesme ve eksenel kuvvetteki sıçrama grafikte dik görünsün).
POINT_LOAD_GAP = 1e-6
#: Tepe araması: aday örneğin iki yanındaki aralıkların alt bölme sayısı ve
#: yineleme sayısı.
PEAK_SUBDIVISIONS = 16
PEAK_PASSES = 3
#: En büyük örneğin bu kesrini geçen yerel tepelere de inilir (en çok bu
#: kadarına). 0,1 s'lik adımda ölçülen örnekleme kaybı %1'in altındadır.
PEAK_RIVAL_FRACTION = 0.95
PEAK_RIVALS = 8
#: Kullanıcının yanal ivmesi için denenen uçuş anı sayısı (yakış boyunca,
#: ayrıca süzülmenin havalı bölümünden en çok bu kadar).
USER_LOAD_INSTANTS = 41
#: Kabul edilen en büyük kullanıcı yanal ivmesi [g]. Fizik sınırı değil,
#: girdi kapısıdır (yanlış birimle yazılmış sayıyı yakalar). HRMA seçimi.
USER_LATERAL_LOAD_MAX_G = 100.0
#: Çizilen motorun ağırlık merkezi ile yerleşimdeki arasında kabul edilen fark
#: [motor boyu kesri]. HRMA seçimi (aynı motorda ölçülen fark 1e-4'ün altında).
ENGINE_CG_MATCH = 0.01
#: Çizilen parça listesi önbelleği (aynı motorla yinelenen istekler).
_PARTS_CACHE_SIZE = 4
#: Motorun ya da tankın çevresine ayrı bir gövde borusu sığar mı: yarıçapta
#: en az bu kadar yer gerekir [m] (cidar girilmemişse). HRMA seçimi: 1 mm,
#: sayfadaki gövde çapı alanının adımı.
SEPARATE_TUBE_MIN_WALL_M = 1e-3

#: Uçuşun eylemsizliği yerleşiminkinden bu kesirden fazla ayrıysa yazılır,
#: küçükse uyarılır. %15 eksik eylemsizlik en büyük q·α'yı %3 azaltır.
#: (HRMA seçimi; ölçüm: üç örnek araçta oran 1,4–2,9, en büyük q·α payı +%8–17).
INERTIA_RATIO_TOL = 0.15

#: Sınanan en büyük eğilme, en hızlı anda bundan küçük bir yan hamleye denkse
#: yanal yük sınanmış sayılmaz ve hüküm "uygun" olamaz [m/s]. HRMA seçimi:
#: hiçbir uçuş havası 1 m/s'den sakin sayılmaz.
MIN_COVERED_GUST_M_S = 1.0
#: Uçuştaki en büyük yanal ivme bunun altındaysa yanal yük yok sayılır [g]
#: (rüzgârsız dik uçuşta ölçülen artık 1e-4 g'nin altındadır). HRMA seçimi.
NO_SIDE_LOAD_G = 1e-3

LOAD_PATHS = ('auto', 'airframe', 'motor_case')
#: Yük hâllerinin sırası. ``max_bending`` ve ``max_compression`` yalnız öteki
#: uçuş anlarını :data:`EXTRA_CASE_GAIN` kadar aşarsa eklenir.
CASE_IDS = ('max_q_alpha', 'rail_exit', 'max_lateral', 'max_axial', 'burnout',
            'max_bending', 'max_compression', 'user_lateral')
#: En büyük q·α ya da ivme anı en büyük eğilme anı olmak zorunda değildir
#: (kütle ve basınç merkezi uçuş boyunca kayar). Ölçüm: sıvı örnekte 8 m/s
#: rüzgârda uçuşun en büyük eğilmesi bu anlardakinin 1,85 katıydı.
EXTRA_CASE_GAIN = 0.01
#: Bütün uçuşun taranmasında itici doluluğu düzeyi ve istasyon sayısı (yalnız
#: anı seçmek için; seçilen an tam hesaplanır).
SCAN_FILL_LEVELS = 13
SCAN_STATIONS = 161
SCAN_REFINE_POINTS = 9

#: Barrowman burun basınç merkezi / burun boyu — çözücünün tablosunun aynısı
#: (``BarrowmanAero.__init__``); burun boyu istekte yoksa geri çözmek için.
_NOSE_CP_FACTOR = {'conical': 2.0 / 3.0, 'ogive': 0.466, 'parabolic': 0.5}

SOURCES = (
    'Rigid free-free beam balanced by inertia (d\'Alembert): derived in '
    'hrma/analysis/vehicle_loads.py',
    'W. E. Nolte, LOADS: A Computer Program for Determining the Shear, '
    'Bending Moment and Axial Loads for Fuselage Type Structures, '
    'NASA-CR-151905, 1976 (NTRS 19790009091): the same rigid-body balance',
    'J. S. Barrowman, The Practical Calculation of the Aerodynamic '
    'Characteristics of Slender Finned Vehicles (1967): nose and fin normal '
    'force and centre of pressure, as flown by the 6-DOF solver',
)

#: Modellenmeyenler: kod → İngilizce cümle.
NOT_MODELLED = {
    'wind_gust': 'Wind gusts and wind shear: the flight uses one constant '
                 'horizontal wind.',
    'parachute_opening_shock': 'Parachute opening shock and landing.',
    'ground_wind': 'Ground wind on the vehicle standing on the pad.',
    'vibration': 'Vibration, acoustic load and combustion pressure '
                 'oscillation.',
    'aeroelastic_amplification': 'Bending of the body: the beam is rigid, so '
                                 'dynamic and aeroelastic amplification is '
                                 'not included.',
    'body_crossflow_lift': 'Side force of the cylindrical body at large angle '
                           'of attack (the linear method of the flight gives '
                           'zero).',
    'thrust_misalignment': 'Thrust misalignment and thrust vector control '
                           'side force.',
    'rail_reaction': 'Launch rail and rail button reactions.',
    'propellant_slosh': 'Side force of sloshing propellant: the liquid moves '
                        'with its tank.',
}

_REASONS = {
    'invalid_input': 'The structural load request is not valid.',
    'mass_layout_missing': 'The flight request carries no mass layout, so the '
                           'mass is not known along the body.',
    'engine_envelope_missing': 'The engine length and diameter are missing, '
                               'so the engine cannot be placed in the body.',
    'centre_of_gravity_entered_by_user': (
        'The flight used the centre of gravity you entered; the mass layout '
        'of the engine does not give that centre of gravity, so the load '
        'along the body is not known.'),
    'mass_layout_does_not_match_flight': (
        'The mass layout does not add up to the mass the flight used.'),
    'flight_not_solved': 'The flight was not solved.',
    'no_liftoff': 'The vehicle did not leave the pad.',
    'flight_cut_before_burnout': (
        'The flight ended before the engine burned out, so its highest loads '
        'are not known.'),
    'flight_tumbled': 'The vehicle tumbled: the linear aerodynamics of the '
                      'flight does not give its loads.',
    'statically_unstable': 'The centre of pressure is ahead of the centre of '
                           'gravity: the vehicle turns away from its path and '
                           'its loads are not known.',
    'equilibrium_not_closed': 'Shear and bending moment did not return to '
                              'zero at the two ends of the body.',
    'evaluation_failed': 'The load calculation failed.',
}


class LoadsNotEvaluated(ValueError):
    """Yükler hesaplanamadı: adlı neden + sayılar."""

    def __init__(self, code: str, fields: Optional[List[Dict]] = None,
                 **params):
        super().__init__(_REASONS[code])
        self.code, self.params, self.fields = code, params, fields


def _msg(code: str, text: str, severity: Optional[str] = None,
         **params) -> Dict[str, Any]:
    out = {'code': code, 'params': params, 'text': text}
    if severity is not None:
        out['severity'] = severity
    return out


# ---------------------------------------------------------------------------
# Çizgisel yoğunluk parçaları: (a, b, w(a), w(orta), w(b)) — ikinci derece
# ---------------------------------------------------------------------------

Segment = Tuple[float, float, float, float, float]


def spread(x0: float, x1: float, total: float,
           centroid: Optional[float] = None) -> List[Segment]:
    """``total``u [x0, x1] boyunca, ağırlık merkezi ``centroid`` olacak
    biçimde yayar (doğrusal yoğunluk).

    c = (centroid − x0)/(x1 − x0). Doğrusal yoğunluk 1 + k(s − ½), k = 12c − 6,
    yalnız 1/3 ≤ c ≤ 2/3 iken her yerde artıdır; dışında aynı ağırlık
    merkezini veren üçgen (boyu 3c ya da 3(1 − c)) kullanılır. Eksi kütle
    üretilmez.
    """
    boy = x1 - x0
    c = 0.5 if centroid is None else (centroid - x0) / boy
    if not 0.0 < c < 1.0:
        raise ValueError('ağırlık merkezi parçanın dışında')
    if c < 1.0 / 3.0:
        b = x0 + 3.0 * c * boy
        w = 2.0 * total / (b - x0)
        return [(x0, b, w, 0.5 * w, 0.0)]
    if c > 2.0 / 3.0:
        a = x1 - 3.0 * (1.0 - c) * boy
        w = 2.0 * total / (x1 - a)
        return [(a, x1, 0.0, 0.5 * w, w)]
    w, k = total / boy, 12.0 * c - 6.0
    return [(x0, x1, w * (1.0 - 0.5 * k), w, w * (1.0 + 0.5 * k))]


def _density(segments: List[Segment], x: np.ndarray) -> np.ndarray:
    """Parçaların toplam yoğunluğu; ``x`` parça sınırında olmamalı."""
    w = np.zeros_like(x)
    for a, b, wa, wm, wb in segments:
        icinde = (x > a) & (x < b)
        if icinde.any():
            s = (x[icinde] - a) / (b - a)
            w[icinde] += (wa * (1.0 - s) * (1.0 - 2.0 * s)
                          + 4.0 * wm * s * (1.0 - s) + wb * s * (2.0 * s - 1.0))
    return w


# Üç noktalı Gauss kuralı [0, 1]: beşinci dereceye kadar tam. Aralık içinde
# yük en çok üçüncü derecedir (yoğunluk 2 + ivme 1), moment integrali dördüncü.
_G_S = 0.5 + 0.5 * np.array([-math.sqrt(0.6), 0.0, math.sqrt(0.6)])
_G_W = np.array([5.0, 8.0, 5.0]) / 18.0


class Beam:
    """Kütlesi ve boyu verilen serbest-serbest kiriş."""

    def __init__(self, length_m: float, segments: List[Segment],
                 points: List[Tuple[float, float]],
                 extra_nodes: Optional[List[float]] = None):
        self.L = float(length_m)
        self.segments, self.points = segments, points
        eps = POINT_LOAD_GAP * self.L
        dugum = list(np.linspace(0.0, self.L, GRID_INTERVALS + 1))
        for s in segments:
            dugum += [s[0], s[1]]
        for x in [p[0] for p in points] + list(extra_nodes or []):
            dugum += [x, x + eps] if x + eps < self.L else [self.L - eps]
        x = np.unique(np.clip(np.asarray(dugum, float), 0.0, self.L))
        # Kayan nokta artığı ikiz düğümler tek düğüme iner.
        tut = np.concatenate(([True], np.diff(x) > 1e-3 * eps))
        x = x[tut]
        x[-1] = self.L
        self.x = x
        self.h = np.diff(x)
        self.xg = x[:-1, None] + self.h[:, None] * _G_S      # aralık × 3
        self.wm = self._on_gauss(segments)
        dm = self.h[:, None] * _G_W * self.wm
        pm = np.array([m for _, m in points], float)
        px = np.array([p for p, _ in points], float)
        self.mass = float(dm.sum() + pm.sum())
        self.x_cg = float(((dm * self.xg).sum() + (pm * px).sum()) / self.mass)
        self.inertia = float((dm * (self.xg - self.x_cg) ** 2).sum()
                             + (pm * (px - self.x_cg) ** 2).sum())

    def _on_gauss(self, segments):
        return _density(segments, self.xg.ravel()).reshape(self.xg.shape)

    def running(self, w: np.ndarray, point_loads=()):
        """(V, M): ``w`` Gauss noktalarında yük; V(x) = ∫w, M(x) = ∫V.

        Nokta yük, bulunduğu düğümden sonraki aralığa girer: düğümdeki V
        sıçramadan öncekidir. Kıç uçtaki yük son aralıktadır.
        """
        dV = (self.h[:, None] * _G_W * w).sum(axis=1)
        dM = (self.h[:, None] ** 2 * _G_W * (1.0 - _G_S) * w).sum(axis=1)
        for x, F in point_loads:
            i = int(min(np.searchsorted(
                self.x, x + 1e-3 * POINT_LOAD_GAP * self.L, side='right') - 1,
                self.x.size - 2))
            dV[i] += F
            dM[i] += F * (self.x[i + 1] - x)
        V = np.concatenate(([0.0], np.cumsum(dV)))
        M = np.concatenate(([0.0], np.cumsum(V[:-1] * self.h + dM)))
        return V, M

    def lateral(self, loads: List[Segment],
                point_loads: Optional[List[Tuple[float, float]]] = None):
        """Yanal dış yük altında atalet dengeli V ve M.

        Dönüş: ``{'V', 'M', 'a_cg', 'alpha_ddot', 'force', 'x_force'}``.
        """
        fg = self._on_gauss(loads)
        nokta = list(point_loads or [])
        dF = self.h[:, None] * _G_W * fg
        F = float(dF.sum() + sum(f for _, f in nokta))
        Mcg = float((dF * (self.xg - self.x_cg)).sum()
                    + sum(f * (x - self.x_cg) for x, f in nokta))
        a0 = F / self.mass
        al = Mcg / self.inertia if self.inertia > 0.0 else 0.0
        w = fg - self.wm * (a0 + al * (self.xg - self.x_cg))
        nokta += [(x, -m * (a0 + al * (x - self.x_cg)))
                  for x, m in self.points]
        V, M = self.running(w, nokta)
        return {'V': V, 'M': M, 'a_cg': a0, 'alpha_ddot': al, 'force': F,
                'x_force': self.x_cg + (Mcg / F if F else 0.0)}


# ---------------------------------------------------------------------------
# Araç: kütle dağılımı (mass_layout) ve geometri
# ---------------------------------------------------------------------------

_TANK_PREFIX = 'tank_structure.'
#: Yerleşimde motorun kendisi olan kalemler (``flight_vehicle.mass_layout``):
#: motorun boyuna yayılır, motor borunun içindeyse borunun eksenel yüküne
#: girmez. Öteki kalemler (basınçlandırma şişesi, gazı …) gövdededir.
_ENGINE_ITEMS = ('engine_dry', 'engine_dry_estimate')


class VehicleMassModel:
    """``mass_layout`` + 6-DOF kütleleri → istenen andaki kütle parçaları.

    Kalemler, kapılar ve kabuller ``flight_vehicle.component_cg`` ile aynıdır
    (aynı ``_layout_gate`` / ``_payload_gate``, aynı sıvı sütunu tanımı);
    burada yalnız parçalar noktada değil boylarında durur.
    """

    def __init__(self, request: Dict[str, Any], length_m: float,
                 dry_mass_kg: float, propellant_mass_kg: float,
                 grain_length_m: Optional[float] = None):
        from hrma.analysis import flight_vehicle as fv
        layout = request.get('mass_layout')
        if not isinstance(layout, dict):
            raise LoadsNotEvaluated('mass_layout_missing')
        boy = input_guard.finite_positive(request.get('engine_length_m'))
        cap = input_guard.finite_positive(request.get('engine_od_m'))
        if boy is None or cap is None:
            raise LoadsNotEvaluated('engine_envelope_missing')
        self.L = L = float(length_m)
        self.engine_length, self.engine_od = min(boy, L), cap
        self.engine_x0 = L - self.engine_length
        self.m_dry = float(dry_mass_kg)
        self.m_prop = float(propellant_mass_kg)
        self.grain_length_assumed = False
        #: Çizilen motorun kuru parçaları [(kütle payı, x0, x1)]; boşsa motor
        #: kütlesi boyuna doğrusal yayılır (:meth:`use_engine_parts`).
        self.engine_parts: List[Tuple[float, float, float]] = []
        try:
            kapi = fv._layout_gate(layout, L)
            yuk = fv._payload_gate(request.get('payload_mass'),
                                   request.get('payload_station'), L)
        except fv.CgLayoutRejected as exc:
            raise LoadsNotEvaluated('mass_layout_does_not_match_flight',
                                    layout_code=exc.code) from exc
        self.fixed: List[Dict[str, Any]] = []       # yakışta değişmeyen
        self.burning: List[Dict[str, Any]] = []
        tank_boyu = {}
        for ham, p in zip(layout['propellant'], kapi['propellant']):
            if p['model'] == 'liquid_column':
                tank_boyu[ham.get('key')] = (p['base'], p['base'] + p['l'])
        for ham, k in zip(layout['inert'], kapi['inert']):
            key, m, xc = str(ham.get('key')), k[0], L - k[1]
            tank = tank_boyu.get(key[len(_TANK_PREFIX):]) \
                if key.startswith(_TANK_PREFIX) else None
            motor = key in _ENGINE_ITEMS
            if tank is not None:
                x0, x1 = L - tank[1], L - tank[0]
            elif motor:
                x0, x1 = self.engine_x0, L
            else:                # boyu yayımlanmamış kalem noktasaldır
                yari = 0.5 * (k[2] or 0.0) if len(k) > 2 else 0.0
                yari = min(yari, xc, L - xc)
                x0, x1 = xc - yari, xc + yari
            self.fixed.append(dict(id=key, m=m, x0=x0, x1=x1, xc=xc,
                                   engine=motor))
        for ham, p in zip(layout['propellant'], kapi['propellant']):
            key = str(ham.get('key'))
            if p['model'] == 'fixed':
                # Tane: kendi ağırlık merkezi çevresinde, çizilen boyuyla.
                xc = L - p['x']
                yer = max(2.0 * min(xc - self.engine_x0, L - xc), 0.0)
                boy_t = p.get('l') or grain_length_m
                if not boy_t:
                    boy_t, self.grain_length_assumed = yer, True
                boy_t = min(boy_t, yer)
                self.burning.append(dict(id=key, m0=p['m0'], mb=p['mb'],
                                         x0=xc - 0.5 * boy_t,
                                         x1=xc + 0.5 * boy_t, column=None))
            else:
                self.burning.append(dict(id=key, m0=p['m0'], mb=p['mb'],
                                         x0=L - p['base'] - p['l'],
                                         x1=L - p['base'], column=p))
        self._match_flown_propellant(fv)
        motor = (sum(k['m'] for k in self.fixed)
                 + sum(p['m0'] - p['mb'] for p in self.burning))
        self.payload = yuk if yuk is not None and yuk[0] > 0.0 else None
        ek = self.m_dry - motor - (self.payload[0] if self.payload else 0.0)
        if ek < -max(fv.CG_DRY_MASS_FIELD_TOL_KG, fv.CG_MASS_REL_TOL * motor):
            raise LoadsNotEvaluated('mass_layout_does_not_match_flight',
                                    dry_mass_kg=self.m_dry,
                                    engine_mass_kg=motor)
        self.airframe_mass = max(ek, 0.0)
        if ek < 0.0:
            # Yuvarlanmış kuru kütle motorunkinden en çok alan çözünürlüğü
            # kadar küçük: fark en ağır parçadan düşer, toplam uçan kütledir.
            max(self.fixed, key=lambda k: k['m'])['m'] += ek

    def use_engine_parts(self, parts) -> bool:
        """Motorun kuru kütlesi çizilen parçaların yerinde dursun.

        ``parts``: ``[(kg, kıçtan orta, yarı boy)]``. Toplam, yerleşimdeki motor
        kütlesine ölçeklenir (çizilmeyen pompa ve hatlar parçalara oranlı:
        uçuş da onları aynı ağırlık merkezinde sayar). Ağırlık merkezi
        yerleşiminkinden motor boyunun :data:`ENGINE_CG_MATCH`inden çok
        ayrılıyorsa başka bir motordur, kullanılmaz; kalan küçük fark
        kaydırılarak kapatılır, uçan ağırlık merkezi değişmez."""
        motor = next((k for k in self.fixed if k['engine']), None)
        top = sum(m for m, _c, _h in parts)
        if motor is None or not top > 0.0:
            return False
        fark = motor['xc'] - sum(
            m * (self.L - c) for m, c, _h in parts) / top
        if abs(fark) > ENGINE_CG_MATCH * self.engine_length:
            return False
        out = []
        for m, c, yari in parts:
            x = self.L - c + fark
            if not 0.0 <= x <= self.L:
                return False
            yari = min(yari, x, self.L - x)
            if 2.0 * yari < 10.0 * POINT_LOAD_GAP * self.L:
                yari = 0.0
            out.append((m / top, x - yari, x + yari))
        self.engine_parts = out
        return True

    def _match_flown_propellant(self, fv) -> None:
        """Sayfa itici kütlesini 3 haneyle gönderir, yerleşim yuvarlanmamıştır
        (``component_cg`` aynı farkı kabul eder). Uçan kütle çözücününkidir:
        fark yanan kısma, kalemlerin oranında eklenir; kalan değişmez."""
        yanan = sum(p['mb'] for p in self.burning)
        if abs(self.m_prop - yanan) > max(
                fv.CG_PROPELLANT_MASS_FIELD_TOL_KG,
                fv.CG_MASS_REL_TOL * max(self.m_prop, yanan)):
            raise LoadsNotEvaluated('mass_layout_does_not_match_flight',
                                    layout_propellant_kg=yanan,
                                    flight_propellant_kg=self.m_prop)
        if yanan > 0.0:
            for p in self.burning:
                fark = p['mb'] * (self.m_prop / yanan - 1.0)
                p['mb'] += fark
                p['m0'] += fark

    def _column(self, p: Dict[str, Any], m: float) -> Tuple[List[Segment],
                                                            float]:
        """Sıvı sütunu: (parçalar, üst yüzeyin x'i). Doluluk tanımı ve kökü
        ``tank_mass_properties`` (ağırlık merkezi tablosuyla aynı)."""
        from hrma.analysis import flight_vehicle as fv
        from hrma.analysis import tank_mass_properties as tmp
        c = p['column']
        prof = np.asarray(c.get('profile')
                          or fv._tank_liquid_profile(c['d'], c['l']), float)
        h = float(tmp.doluluk_yuksekligi(
            prof, m / (c['rho'] * tmp.ic_hacim(prof))))
        z = np.unique(np.concatenate(
            ([0.0, h], [q for q in prof[:, 1] if 0.0 < q < h])))
        parca, taban = [], self.L - c['base']
        for za, zb in zip(z[:-1], z[1:]):
            # Yarıçap düğümde iki değerli olabilir (yatay profil parçası):
            # uçlar aralığın içinden, doğrusal uzatmayla okunur.
            r1, r2 = (tmp.kesit_yaricapi(prof, za + f * (zb - za))
                      for f in (0.25, 0.75))
            ra, rb = 1.5 * r1 - 0.5 * r2, 1.5 * r2 - 0.5 * r1
            w = [math.pi * c['rho'] * r * r
                 for r in (rb, 0.5 * (ra + rb), ra)]
            parca.append((taban - zb, taban - za, *w))
        top = sum((b - a) * (wa + 4.0 * wm + wb) / 6.0
                  for a, b, wa, wm, wb in parca)
        k = m / top                    # doluluk kökünün payı; kütle tam kalır
        return [(a, b, k * wa, k * wm, k * wb)
                for a, b, wa, wm, wb in parca], taban - h

    def items(self, remaining_kg: float) -> List[Dict[str, Any]]:
        """O andaki parçalar: ``[{'id', 'mass_kg', 'x0_m', 'x1_m', 'engine',
        'segments', 'points'}]``; ``points`` noktasal kütleler [(x, kg)]."""
        f = min(max(1.0 - remaining_kg / self.m_prop, 0.0), 1.0) \
            if self.m_prop > 0.0 else 1.0
        out = []
        for k in self.fixed:
            if k['m'] <= 0.0:
                continue
            x0, x1, seg, nok = k['x0'], k['x1'], [], []
            if k['engine'] and self.engine_parts:
                for oran, a, b in self.engine_parts:
                    if b > a:
                        seg += spread(a, b, oran * k['m'])
                    else:
                        nok.append((a, oran * k['m']))
            elif x0 < k['xc'] < x1:
                seg = spread(x0, x1, k['m'], k['xc'])
            else:                        # istasyonu kendi zarfının dışında
                x0 = x1 = k['xc']
                nok = [(x0, k['m'])]
            out.append(dict(id=k['id'], mass_kg=k['m'], x0_m=x0, x1_m=x1,
                            engine=k['engine'], segments=seg, points=nok))
        for p in self.burning:
            m = p['m0'] - p['mb'] * f
            if m <= 0.0:
                continue
            x0 = p['x0']
            if p['column'] is not None:
                seg, x0 = self._column(p, m)
            else:
                seg = spread(x0, p['x1'], m) if p['x1'] > x0 else []
            out.append(dict(id=p['id'], mass_kg=m, x0_m=x0, x1_m=p['x1'],
                            engine=p['column'] is None, segments=seg,
                            points=[] if seg else [(x0, m)]))
        if self.airframe_mass > 0.0:
            out.append(dict(id='airframe', mass_kg=self.airframe_mass,
                            x0_m=0.0, x1_m=self.L, engine=False, points=[],
                            segments=spread(0.0, self.L, self.airframe_mass)))
        if self.payload:
            m, x = self.payload
            out.append(dict(id='payload', mass_kg=m, x0_m=x, x1_m=x,
                            engine=False, segments=[], points=[(x, m)]))
        return out

    @staticmethod
    def beam(items, length_m, extra_nodes=None) -> Beam:
        return Beam(length_m, [s for k in items for s in k['segments']],
                    [q for k in items for q in k['points']], extra_nodes)


_parts_lock = threading.Lock()
_parts_cache: 'OrderedDict[str, Any]' = OrderedDict()


def drawn_engine_parts(motor_type: Optional[str], results: Any):
    """Çizilen motorun kuru parçaları: ``[(kg, kıçtan orta [m], yarı boy [m])]``
    ya da ``None`` (motor sonucu yok / montaj kurulamadı).

    Motor kütlesi boyunca düzgün değildir: kapaklar, flanşlar ve nozul
    uçlarda toplanır. ÖLÇÜLDÜ (örnek motorlar): boya yayılan kütle gövdenin en
    büyük eğilmesini katıda %19, hibritte %24 büyük, bazı kesitlerde ise
    küçük veriyordu. Kütleler ve yerler programın kendi montajındandır
    (``assembly_mass``); burada ölçü üretilmez.
    """
    if motor_type not in MOTOR_TYPES or not isinstance(results, dict):
        return None
    eng = results.get('motor') if (motor_type == 'hybrid' and isinstance(
        results.get('motor'), dict)) else results
    ozet = motor_type + hashlib.sha1(json.dumps(
        eng, sort_keys=True, default=str).encode('utf-8')).hexdigest()
    with _parts_lock:
        if ozet in _parts_cache:
            _parts_cache.move_to_end(ozet)
            return _parts_cache[ozet]
    from hrma.export.assembly_envelope import assembly_stations
    from hrma.export.assembly_full import draw_true_curves, size_full_motor
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_model import build_models
    try:
        modeller = build_models(draw_true_curves(
            size_full_motor(eng, motor_type)), drop_invalid=True)
        kutle = mass_properties(modeller, motor_type, eng)
        kic = float(assembly_stations(modeller, kutle,
                                      motor_type)['aft_end_mm'])
        out = []
        for kimlik, k in kutle['parts'].items():
            m = input_guard.finite_positive((k or {}).get('mass_kg'))
            if m is None or modeller[kimlik].cls == 'propellant':
                continue
            orta = float(k['centroid_mm'][0])
            a, b = modeller[kimlik].x_range
            yari = max(min(orta - float(a), float(b) - orta), 0.0)
            out.append((m, (kic - orta) / 1000.0, yari / 1000.0))
        out = out or None
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError,
            IndexError, StopIteration):
        logger.warning('Motor montajı kurulamadı; kütle boya yayılır',
                       exc_info=True)
        out = None
    with _parts_lock:
        _parts_cache[ozet] = out
        while len(_parts_cache) > _PARTS_CACHE_SIZE:
            _parts_cache.popitem(last=False)
    return out


def _public_items(items) -> List[Dict[str, Any]]:
    return [{k: it[k] for k in ('id', 'mass_kg', 'x0_m', 'x1_m')}
            for it in items]


def _fin_geometry(aero, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Uçan kanadın ölçüleri ya da ``None`` (kanat yok / geri çözülemedi).

    Kanat kuraldan boyutlandıysa istek açıklığı taşımaz. Kök, uç ve süpürme
    çözücüye giden kuralın kendisinden (``fin_planform_by_rule``), açıklık
    çözücünün sakladığı en-boy oranından (AR = s²/A, A = s(c_r + c_t)/2),
    konum saklanan basınç merkezinden gelir. Bulunan geometriyle kurulan
    ``BarrowmanAero`` aynı C_Nα'yı vermiyorsa sonuç kullanılmaz.
    """
    from hrma.analysis.launch_site_flight import fin_planform_by_rule
    from hrma.analysis.six_dof_trajectory import BarrowmanAero
    if not aero.cn_alpha_fins > 0.0 or aero._fin_aspect is None:
        return None

    def _al(ad):
        return input_guard.finite_number(request.get(ad)) \
            if request.get(ad) is not None else None
    cr, ct, m = (_al(k) for k in ('fin_root_chord', 'fin_tip_chord',
                                  'fin_sweep'))
    if request.get('fin_geometry_rule') is not None:
        pl = fin_planform_by_rule(aero.d, cr, ct, m)
        cr, ct, m = (pl[k][0] for k in ('fin_root_chord', 'fin_tip_chord',
                                        'fin_sweep'))
    if None in (cr, ct, m) or cr + ct <= 0.0:
        return None
    s = 0.5 * aero._fin_aspect * (cr + ct)
    rel = (m * (cr + 2.0 * ct)) / (3.0 * (cr + ct)) \
        + (cr + ct - cr * ct / (cr + ct)) / 6.0
    xf = aero._xcp_fins - rel
    for n in range(1, 13):
        b = BarrowmanAero(aero.d, 0.0, aero.L, fin_count=n, fin_root_chord=cr,
                          fin_tip_chord=ct, fin_span=s, fin_sweep=m,
                          fin_position=xf)
        if math.isclose(b.cn_alpha_fins, aero.cn_alpha_fins, rel_tol=1e-6):
            return {'count': n, 'root_chord_m': cr, 'tip_chord_m': ct,
                    'span_m': s, 'sweep_m': m, 'position_m': xf}
    return None


# ---------------------------------------------------------------------------
# Uçuşun herhangi bir anı
# ---------------------------------------------------------------------------

class FlightInstants:
    """Çözülmüş uçuşun anları: durum (örnekler arası kübik eğri) ve
    çözücünün KENDİ ifadeleriyle o andaki kuvvetler."""

    def __init__(self, solver, res):
        from hrma.analysis import six_dof_trajectory as sd
        self._sd, self.s = sd, solver
        self.t = np.asarray(res['time'], float)
        sira = list(sd._OUTPUT_ROW_ORDER)            # (N,E,U) → (E,N,U)
        self.r = np.asarray(res['position'], float)[sira]
        self.v = np.asarray(res['velocity'], float)[sira]
        self.q = np.asarray(res['quaternion'], float)
        self.t_burn = float(solver.t_burn)
        i = sd.rail_exit_sample(self.t, self.r, solver.rail_length,
                                solver.t_burn)
        self.rail = sd.rail_exit_state(
            self.t, self.r, self.v, np.asarray(res['altitude'], float),
            self.q, solver._wind_i, np.asarray(res['alpha_deg'], float),
            solver.rail_length, solver.t_burn)
        if i is None:                 # ray yakış içinde aşılmadı
            d = np.linalg.norm(self.r, axis=0)
            j = np.nonzero(d >= solver.rail_length)[0]
            i = int(j[0]) if j.size else None
        self.i_free = i
        self._egri: Dict[bool, Any] = {}
        self._ornek: Optional[List[Dict[str, float]]] = None

    def _state(self, t):
        """Durum: serbest uçuşun yakış ve süzülme bölümü ayrı eğrilerdir
        (itki yakış sonunda süreksiz)."""
        from scipy.interpolate import CubicSpline
        k_b = int(np.searchsorted(self.t, self.t_burn * (1.0 - 1e-12)))
        yakis = bool(t <= self.t_burn and k_b > self.i_free)
        if yakis not in self._egri:
            a, b = (self.i_free, k_b + 1) if yakis else (
                max(min(k_b, self.t.size - 1), self.i_free), self.t.size)
            y = np.vstack([self.r, self.v, self.q])[:, a:b]
            tt = self.t[a:b]
            self._egri[yakis] = (
                CubicSpline(tt, y, axis=1) if tt.size >= 4 else
                (lambda s, tt=tt, y=y: np.array(
                    [np.interp(s, tt, satir) for satir in y])))
        y = self._egri[yakis](t)
        return y[0:3], y[3:6], y[6:10]

    def at(self, t: float, before_cutoff: bool = False) -> Dict[str, float]:
        """``t`` anındaki yük durumu (serbest uçuş)."""
        r, v, q = self._state(t)
        return self._load_state(t, r[2], v, q, before_cutoff)

    def rail_exit(self) -> Optional[Dict[str, float]]:
        """Aracın raydan kurtulduğu an (çözücünün ``rail_exit_state`` okuması):
        ray ucuna denk gelen örnek ya da rayın tutumuyla ara değer."""
        if self.rail is None:
            return None
        if self.rail['time_s'] == float(self.t[self.i_free]):
            return self.at(self.rail['time_s'])
        q0 = self.q[:, max(self.i_free - 1, 0)]
        v = self.rail['speed_m_s'] * self._sd._quat_to_dcm(
            q0 / np.linalg.norm(q0))[:, 0]
        return self._load_state(self.rail['time_s'], self.rail['altitude_m'],
                                v, q0, False)

    def _load_state(self, t, alt, v, q, before_cutoff):
        sd, s = self._sd, self.s
        h = s.launch_altitude + max(float(alt), 0.0)
        rho, a = sd._atmosphere(h)
        u = sd._quat_to_dcm(q / np.linalg.norm(q)).T @ (v - s._wind_i)
        V = float(np.linalg.norm(u))
        mach, qbar, S = V / a, 0.5 * rho * V * V, s.aero.S_ref
        alpha = math.atan2(math.hypot(u[1], u[2]), abs(u[0]))
        cn, x_cp = s.aero.at_mach(mach)
        D = float(qbar * S * sd.drag_coefficient_mach(
            mach, s.cd0, s.drag_curve) * np.sign(u[0]))
        # Yakıt sonu: son yanma anı. Çözücü t = t_burn'de itkiyi 0 sayar;
        # ondan önceki ilk sayı itki eğrisinin son değerini verir.
        t_itki = float(np.nextafter(t, 0.0)) if before_cutoff else t
        T = float(s._thrust_at_altitude(t_itki, sd._pressure_at(h)))
        m = float(s.m_dry if before_cutoff else s._mass_at(t))
        N = float(qbar * S * cn * alpha)
        return {'t': float(t), 'alt_msl': float(h), 'speed': V,
                'mach': float(mach), 'q': float(qbar), 'alpha': alpha,
                'cn': float(cn), 'x_cp': float(x_cp), 'N': N, 'D': D, 'T': T,
                'm': m, 'a_ax': (T - D) / m, 'a_lat': N / m,
                'q_alpha': float(qbar * alpha)}

    def samples(self) -> List[Dict[str, float]]:
        """Serbest uçuşun çözüm örneklerindeki yük durumları."""
        if self._ornek is None:
            self._ornek = [self.at(t) for t in self.t[self.i_free:]]
        return self._ornek

    def peak(self, key: str, extra=()) -> Dict[str, float]:
        """|key|'in serbest uçuştaki en büyüğü: çözüm örnekleri (ve ``extra``
        anlar) taranır, en büyüğün iki yanında alt bölmeyle inilir."""
        t0, t1 = float(self.t[self.i_free]), float(self.t[-1])
        aday = self.samples() + [self.at(x) for x in extra if t0 < x < t1]
        # Yakış sonunda eksenel ivme sıçrar: son yanma anı da adaydır.
        if t0 < self.t_burn:
            aday = aday + [self.at(self.t_burn, before_cutoff=True)]
        aday.sort(key=lambda s: s['t'])
        y = [abs(s[key]) for s in aday]
        # Örnek aralığı salınım tepesini kaçırabilir; yarışan iki tepeden
        # yanlışını seçmemek için en büyüğe yakın bütün yerel tepelere inilir.
        tepeler = [k for k in range(len(y))
                   if y[k] >= PEAK_RIVAL_FRACTION * max(y)
                   and y[k] >= y[max(k - 1, 0)]
                   and y[k] >= y[min(k + 1, len(y) - 1)]]
        tepeler.sort(key=lambda k: -y[k])
        en = aday[tepeler[0]]
        for k in tepeler[:PEAK_RIVALS]:
            a, b = (aday[max(k - 1, 0)]['t'],
                    aday[min(k + 1, len(aday) - 1)]['t'])
            for _ in range(PEAK_PASSES):
                alt = [self.at(x) for x in
                       np.linspace(a, b, 2 * PEAK_SUBDIVISIONS + 1)]
                j = max(range(len(alt)), key=lambda i: abs(alt[i][key]))
                if abs(alt[j][key]) > abs(en[key]):
                    en = alt[j]
                a, b = (alt[max(j - 1, 0)]['t'],
                        alt[min(j + 1, len(alt) - 1)]['t'])
        return en


# ---------------------------------------------------------------------------
# Kesit yükleri
# ---------------------------------------------------------------------------

class SectionLoads:
    """Bir aracın yük hâllerini kurar (geometri + yük yolu bir kez)."""

    def __init__(self, model: VehicleMassModel, aero, nose_length: float,
                 fins: Optional[Dict[str, Any]], load_path: str,
                 thrust_x_m: float):
        self.model, self.aero, self.L = model, aero, model.L
        self.nose, self.fins = float(nose_length), fins
        self.load_path, self.thrust_x = load_path, float(thrust_x_m)

    def _aero_loads(self, st: Dict[str, float], N: float):
        """Normal kuvvet: ``(yayılı parçalar, nokta yükler, liste)``. Pay ve
        yer çözücünün ``BarrowmanAero``sundandır; burnunki burun boyuna,
        kanadınki kök veterine, ağırlık merkezi parçanın basınç merkezi
        olacak biçimde yayılır (konik burunda üçgen, parabolikte düzgün:
        narin cisim kuramı dN/dx ∝ dA/dx'in kendisi; ojivde yaklaşık)."""
        a = self.aero
        pay = a.cn_alpha_nose / st['cn']
        xb, xk = float(a._xcp_nose), min(float(a._xcp_fins), self.L)
        seg, nokta = [], []
        liste = [{'part': 'nose', 'force_N': N * pay, 'x_m': xb}]
        if 0.0 < xb < self.nose:
            seg += spread(0.0, self.nose, N * pay, xb)
        else:
            nokta.append((xb, N * pay))
        if a.cn_alpha_fins > 0.0:
            Nk = N - N * pay
            x0 = x1 = xk
            if self.fins:
                x0 = max(self.fins['position_m'], 0.0)
                x1 = min(self.fins['position_m'] + self.fins['root_chord_m'],
                         self.L)
            if x0 < xk < x1:
                seg += spread(x0, x1, Nk, xk)
            else:
                nokta.append((xk, Nk))
            liste.append({'part': 'fins', 'force_N': Nk, 'x_m': xk})
        return seg, nokta, liste

    def evaluate(self, st: Dict[str, float],
                 lateral_force: Optional[float] = None) -> Dict[str, Any]:
        """Bir anın kesit yükleri. ``lateral_force`` verilirse normal kuvvet
        odur (kullanıcının yanal ivmesi); dağılımı ve yeri çözücününkidir."""
        kalan = st['m'] - self.model.m_dry
        items = self.model.items(kalan)
        N = st['N'] if lateral_force is None else float(lateral_force)
        seg, nokta, liste = self._aero_loads(st, N)
        dugum = [self.thrust_x, self.nose] + [x for x, _ in nokta]
        for s in seg:
            dugum += [s[0], s[1]]
        kiris = self.model.beam(items, self.L, dugum)
        y = kiris.lateral(seg, nokta)
        # Eksenel. Motor borunun içindeyken (yük yolu 'airframe') motorun
        # kütlesi borudan geçmez: motor bağlandığı yerde boruyu T − m_motor·a_s
        # kadar iter. Kasa gövdenin kendisiyken bütün kütle kesittedir.
        ayri = self.load_path == 'airframe'
        motor = sum(k['mass_kg'] for k in items if k['engine']) if ayri else 0.
        tasinan = [k for k in items if not (ayri and k['engine'])]
        a_s = st['a_ax']
        w = -a_s * kiris._on_gauss([s for k in tasinan for s in k['segments']])
        nok = [(x, -a_s * m) for k in tasinan for x, m in k['points']]
        if 0.0 < float(self.aero._xcp_nose) < self.nose:
            w = w - kiris._on_gauss(spread(0.0, self.nose, st['D'],
                                           float(self.aero._xcp_nose)))
        else:
            nok.append((0.0, -st['D']))
        nok.append((self.thrust_x, st['T'] - motor * a_s))
        P, _ = kiris.running(w, nok)
        return {'beam': kiris, 'items': items, 'P': P, 'V': y['V'],
                'M': y['M'], 'aero': liste, 'state': st, 'N': N,
                'a_cg': y['a_cg'], 'alpha_ddot': y['alpha_ddot'],
                'x_force': y['x_force'], 'propellant_kg': kalan}


def closure(c: Dict[str, Any]) -> Dict[str, float]:
    """İki uçta kalan kesme, moment ve eksenel kuvvetin bağıl büyüklüğü."""
    def oran(y):
        en = float(np.max(np.abs(y)))
        return abs(float(y[-1])) / en if en > 0.0 else 0.0
    return {'shear_rel': oran(c['V']), 'moment_rel': oran(c['M']),
            'axial_rel': oran(c['P'])}


def equivalent_compression(c: Dict[str, Any], radius_m: float) -> float:
    """Kesitlerin en büyük eşdeğer basma kuvveti [N]: |P| + 2|M|/R.

    İnce cidarlı daire kesitte eğilmenin en dış lifteki birim çevre yükü
    M/(πR²), eksenel kuvvetinki P/(2πR); ikisinin toplamını veren tek
    eksenel kuvvet P + 2M/R'dir (kesit özelliklerinden, A = 2πRt,
    I = πR³t).
    """
    return float(np.max(np.maximum(-c['P'], 0.0)
                        + 2.0 * np.abs(c['M']) / radius_m))


# ---------------------------------------------------------------------------
# İstek kapısı
# ---------------------------------------------------------------------------

def _options(options: Dict[str, Any], geometry: Dict[str, float]
             ) -> Dict[str, Any]:
    """İsteğin ``structural_loads`` bloğu; geçersiz alanların hepsi adıyla
    (gövde ve kanat alanlarının sınırları ``airframe_strength``ındır)."""
    from hrma.analysis import airframe_strength
    kusur = []

    def _blok(ad):
        return options.get(ad) if isinstance(options.get(ad), dict) else {}

    def _sayi(blok, alan, ad, ust=None):
        v = blok.get(alan)
        if v is None or v == '':
            return None
        x = input_guard.finite_number(v) if input_guard.is_json_number(v) \
            else None
        if x is None or not x > 0.0 or (ust is not None and x > ust):
            kusur.append({'field': 'structural_loads.' + ad,
                          'reason': 'out_of_range' if x is not None
                          else 'not_a_number', 'minimum': 0.0,
                          'maximum': ust})
            return None
        return x
    n = _sayi(options, 'user_lateral_load_g', 'user_lateral_load_g',
              USER_LATERAL_LOAD_MAX_G)
    govde, kanat, motor = _blok('airframe'), _blok('fins'), _blok('motor')
    cidar = _sayi(govde, 'wall_thickness_mm', 'airframe.wall_thickness_mm')
    yol = govde.get('load_path') or 'auto'
    tur = motor.get('motor_type')
    for deger, ad, kume in ((yol, 'airframe.load_path', LOAD_PATHS),
                            (tur, 'motor.motor_type', MOTOR_TYPES)):
        if deger is not None and deger not in kume:
            kusur.append({'field': 'structural_loads.' + ad,
                          'reason': 'not_in_allowed_set',
                          'minimum': None, 'maximum': None,
                          'allowed': list(kume)})
    gorulen = {k['field'] for k in kusur}
    kusur += [k for k in airframe_strength.validate_options(
        geometry, {'airframe': govde, 'fins': kanat})
        if k['field'] not in gorulen]
    if kusur:
        raise LoadsNotEvaluated('invalid_input', fields=kusur)
    sonuc = motor.get('results')
    return {'lateral_g': n, 'airframe': govde, 'fins': kanat, 'motor': motor,
            'wall_mm': cidar, 'load_path': yol, 'motor_type': tur,
            'results': sonuc if isinstance(sonuc, dict) else None}


def _grain_length_m(motor_type, results) -> Optional[float]:
    """Motorun yayımladığı tane boyu [m] (katı ve hibrit)."""
    if not isinstance(results, dict) or motor_type not in ('solid', 'hybrid'):
        return None
    eng = results.get('motor') if (motor_type == 'hybrid' and isinstance(
        results.get('motor'), dict)) else results
    geo = eng.get('motor_geometry')
    return input_guard.finite_positive(
        geo.get('grain_length') if isinstance(geo, dict) else None)


def _tube_fits(body_d: float, inner_od: float, wall_mm: Optional[float]
               ) -> bool:
    """Gövde borusu ile içindeki parça arasında bir cidarlık yer var mı."""
    cidar = wall_mm / 1000.0 if wall_mm else SEPARATE_TUBE_MIN_WALL_M
    # Kayan nokta artığı: 0,127 − 0,125 = 2,0000000000000018 mm.
    return 0.5 * (body_d - inner_od) >= cidar * (1.0 - 1e-9)


def resolve_load_path(choice: str, motor_type: Optional[str], body_d: float,
                      engine_od: float, wall_mm: Optional[float]
                      ) -> Tuple[str, str]:
    """(yük yolu, neden). KURAL (HRMA seçimi): kullanıcının seçimi önce gelir.
    Sıvı motor gövdeyi taşımaz (itki çatısına asılıdır). Katı ve hibritte
    motorun en geniş yeri ile gövde dış çapı arasına, yarıçapta bir boru
    cidarı sığıyorsa motor gövde borusunun içindedir; sığmıyorsa motor kasası
    gövdenin kendisidir."""
    if choice != 'auto':
        return choice, 'user_choice'
    if motor_type == 'liquid':
        return 'airframe', 'liquid_engine_on_thrust_frame'
    if _tube_fits(body_d, engine_od, wall_mm):
        return 'airframe', 'tube_fits_around_motor'
    return 'motor_case', 'no_room_for_tube'


def _check_flight(res: Dict[str, Any], t_burn: float) -> None:
    h = (res.get('flight_verdict') or {}).get('flight')
    if not res.get('converged') or h == 'solver_failed':
        raise LoadsNotEvaluated('flight_not_solved')
    if not res.get('lifted_off'):
        raise LoadsNotEvaluated('no_liftoff')
    if h == 'tumble':
        raise LoadsNotEvaluated('flight_tumbled')
    if float(res['time'][-1]) < t_burn * (1.0 - 1e-9):
        raise LoadsNotEvaluated('flight_cut_before_burnout',
                                end_s=float(res['time'][-1]), burn_s=t_burn)
    if not (res['static_margin_full'] > 0.0
            and res['static_margin_empty'] > 0.0):
        raise LoadsNotEvaluated(
            'statically_unstable',
            static_margin_full_cal=res['static_margin_full'],
            static_margin_empty_cal=res['static_margin_empty'])


# ---------------------------------------------------------------------------
# Birleştirme
# ---------------------------------------------------------------------------

def _empty(code: str, params: Optional[Dict] = None,
           fields: Optional[List[Dict]] = None) -> Dict[str, Any]:
    bos = {'status': 'not_evaluated', 'reason': code}
    out = {'status': 'not_evaluated', 'reason': code,
           'reason_detail': _msg(code, _REASONS[code], **(params or {})),
           'schema': SCHEMA, 'cases': [], 'x_m': [], 'axial_N': {},
           'shear_N': {}, 'moment_Nm': {},
           'envelope': {'moment_Nm': [], 'axial_N': [], 'shear_N': [],
                        'case': []},
           'mass_items': [], 'airframe': dict(bos), 'fins': dict(bos),
           'motor': dict(bos),
           'verdict': dict(bos, minimum_safety_factor=None, target=None,
                           where=None, case=None, not_evaluated_parts=[]),
           'not_modelled': [_msg(k, v) for k, v in NOT_MODELLED.items()],
           'assumptions': [], 'warnings': [], 'sources': list(SOURCES)}
    if fields:
        out['invalid_fields'] = fields
    return out


def from_flight(solver, res, request, options):
    """6-DOF çözümünden kesit yükleri + gövde, kanat ve motor dayanımı.

    Ortak sözleşme ``hrma-vehicle-loads/1``. Yük hesaplanamıyorsa
    ``status = 'not_evaluated'`` ve adlı ``reason``; hiçbir durumda istisna
    yükseltmez (uçuş yanıtı bozulmaz).
    """
    try:
        return _from_flight(solver, res, request, options or {})
    except LoadsNotEvaluated as exc:
        return _empty(exc.code, exc.params, exc.fields)
    except Exception:      # noqa: BLE001 - uçuş yanıtı bu bloktan bağımsızdır
        logger.exception('Kesit yükleri hesaplanamadı')
        return _empty('evaluation_failed')


def flight_cases(kesit: SectionLoads, anlar: FlightInstants,
                 lateral_g: Optional[float], radius_m: float
                 ) -> List[Tuple[str, Dict[str, Any]]]:
    """Uçuşun yük hâlleri: ``[(id, kesit yükleri)]``."""
    s = anlar.s
    hava, yanal = anlar.peak('q_alpha'), anlar.peak('a_lat')
    if yanal['a_lat'] < NO_SIDE_LOAD_G * G_0:
        # Rüzgârsız dik uçuş: hücum açısı yalnız sayısal artıktır; onun
        # tepesi bir uçuş anı değildir. En büyük dinamik basınç anı okunur.
        hava = yanal = anlar.peak('q')
    out = [('max_q_alpha', kesit.evaluate(hava))]
    ray = anlar.rail_exit()
    if ray is not None:
        out.append(('rail_exit', kesit.evaluate(ray)))
    out.append(('max_lateral', kesit.evaluate(yanal)))
    out.append(('max_axial', kesit.evaluate(
        anlar.peak('a_ax', extra=s._t_thrust))))
    out.append(('burnout', kesit.evaluate(
        anlar.at(anlar.t_burn, before_cutoff=True))))
    out += _heaviest_instants(kesit, anlar, radius_m, out)
    if lateral_g is not None:
        out.append(('user_lateral',
                    user_case(kesit, anlar, lateral_g, radius_m)))
    return out


def _heaviest_instants(kesit, anlar, radius_m, haller):
    """Uçuşun en büyük eğilmesini ve en büyük eşdeğer basmasını veren anlar,
    ``haller``dekileri :data:`EXTRA_CASE_GAIN` kadar aşıyorsa.

    Kesit yükleri anın beş sayısında doğrusaldır (burun kuvveti, kanat
    kuvveti, a_s, D, T); katsayı eğrileri yalnız itici doluluğuna bağlıdır.
    Birim yüklerin eğrileri birkaç dolulukta bir kez kurulur, bütün örnekler
    onlarla taranır; bulunan anın çevresinde tam hesapla tepeye inilir.
    """
    model, a = kesit.model, kesit.aero
    x = np.linspace(0.0, model.L * (1.0 - 1e-9), SCAN_STATIONS)
    duzey = np.linspace(0.0, max(model.m_prop, 1e-9), SCAN_FILL_LEVELS)

    def _birim(kalan, cn, a_ax, D, T):
        c = kesit.evaluate({'m': model.m_dry + kalan, 'cn': cn, 'a_ax': a_ax,
                            'D': D, 'T': T, 'N': 1.0}, 1.0)
        return (np.interp(x, c['beam'].x, c['M']),
                np.interp(x, c['beam'].x, c['P']))
    burun, kanat, ivme = [], [], []
    for m in duzey:
        M, P = _birim(m, a.cn_alpha_nose, 1.0, 0.0, 0.0)
        burun.append(M)
        ivme.append(P)
        kanat.append(_birim(m, math.inf, 0.0, 0.0, 0.0)[0]
                     if a.cn_alpha_fins > 0.0 else np.zeros_like(x))
    surukleme = _birim(0.0, a.cn_alpha_nose, 0.0, 1.0, 0.0)[1]
    itki = _birim(0.0, a.cn_alpha_nose, 0.0, 0.0, 1.0)[1]
    aday = anlar.samples() + [anlar.at(anlar.t_burn, before_cutoff=True)]
    aday.sort(key=lambda s: s['t'])
    m, N, cn, a_s, D, T = (np.array([s[k] for s in aday])[:, None] for k in
                           ('m', 'N', 'cn', 'a_ax', 'D', 'T'))
    yer = np.clip((m - model.m_dry) / duzey[1], 0.0, SCAN_FILL_LEVELS - 1.0)
    i = np.minimum(yer.astype(int), SCAN_FILL_LEVELS - 2)
    w, i = yer - i, i[:, 0]

    def _ara(egri):
        e = np.array(egri)
        return (1.0 - w) * e[i] + w * e[i + 1]
    Nb = N * a.cn_alpha_nose / cn
    M = np.abs(Nb * _ara(burun) + (N - Nb) * _ara(kanat))
    P = a_s * _ara(ivme) + D * surukleme + T * itki
    es = np.maximum(-P, 0.0) + 2.0 * M / radius_m

    def _egilme(c):
        return float(np.max(np.abs(c['M'])))

    def _basma(c):
        return equivalent_compression(c, radius_m)
    out = []
    yanal = max(abs(s['a_lat']) for s in aday) >= NO_SIDE_LOAD_G * G_0
    for ad, y, olc in (('max_bending', M.max(axis=1), _egilme),
                       ('max_compression', es.max(axis=1), _basma)):
        k = int(np.argmax(y))
        en = kesit.evaluate(aday[k])
        t0, t1 = aday[max(k - 1, 0)]['t'], aday[min(k + 1,
                                                    len(aday) - 1)]['t']
        for t in np.linspace(t0, t1, SCAN_REFINE_POINTS):
            c = kesit.evaluate(anlar.at(t))
            if olc(c) > olc(en):
                en = c
        eski = max(olc(c) for _, c in haller + out)
        if (yanal or ad != 'max_bending') \
                and olc(en) > (1.0 + EXTRA_CASE_GAIN) * eski:
            out.append((ad, en))
    return out


def user_case(kesit, anlar, n_g: float, radius_m: float) -> Dict[str, Any]:
    """Kullanıcının yanal ivmesi: N = n·m·g, kuvvet basınç merkezinde. An,
    eşdeğer basma kuvvetini (:func:`equivalent_compression`) en büyük yapan
    andır; ray çıkışından yakış sonuna ve süzülmenin havalı bölümüne bakılır.
    """
    t0 = float(anlar.t[anlar.i_free])
    aday = [anlar.at(t) for t in np.linspace(
        t0, anlar.t_burn, USER_LOAD_INSTANTS)[:-1]] \
        if anlar.t_burn > t0 else []
    aday.append(anlar.at(anlar.t_burn, before_cutoff=True))
    ray = anlar.rail_exit()
    if ray is not None:
        aday.append(ray)
    suz = [s for s in anlar.samples() if s['t'] > anlar.t_burn]
    esik = anlar._sd.ALPHA_VALID_Q_FRACTION * max(
        s['q'] for s in anlar.samples())
    suz = [s for s in suz if s['q'] > esik]
    aday += suz[::max(len(suz) // USER_LOAD_INSTANTS, 1)]
    return max((kesit.evaluate(s, n_g * G_0 * s['m']) for s in aday),
               key=lambda c: equivalent_compression(c, radius_m))


def _from_flight(solver, res, request, options):
    aero = solver.aero
    L, d = float(aero.L), float(aero.d)
    geometri = {'body_diameter_m': d, 'body_length_m': L}
    opt = _options(options, geometri)
    _check_flight(res, float(solver.t_burn))
    model = VehicleMassModel(
        request, L, solver.m_dry, solver.m_prop,
        _grain_length_m(opt['motor_type'], opt['results']))
    parcalar = drawn_engine_parts(opt['motor_type'], opt['results'])
    motor_cizili = parcalar is not None and model.use_engine_parts(parcalar)
    fins = _fin_geometry(aero, request)
    burun = input_guard.finite_number(request.get('nose_length')) \
        if request.get('nose_length') is not None else None
    if burun is None:
        burun = aero._xcp_nose / _NOSE_CP_FACTOR.get(
            request.get('nose_type') or 'ogive', _NOSE_CP_FACTOR['ogive'])
    yol, yol_nedeni = resolve_load_path(
        opt['load_path'], opt['motor_type'], d, model.engine_od,
        opt['wall_mm'])
    # İtkinin gövdeye girdiği yer: sıvı motorda itki çatısı (motorun ön ucu);
    # katı ve hibritte motorun kıç ucu. Kasa gövdenin kendisiyken toplam
    # kesit kuvveti (cidar + oda gazı) nozula kadar basmadır; motor borunun
    # içindeyken kıçtaki dayanma halkası borunun tamamını basmaya çalıştırır
    # (öndeki bağlantıdan güvenli taraf).
    itki_x = model.engine_x0 if opt['motor_type'] == 'liquid' else L
    kesit = SectionLoads(model, aero, burun, fins, yol, itki_x)
    anlar = FlightInstants(solver, res)
    if anlar.i_free is None:
        raise LoadsNotEvaluated('no_liftoff')
    haller = flight_cases(kesit, anlar, opt['lateral_g'], 0.5 * d)

    # Bütün hâller tek ızgarada: her hâlin kendi düğümleri birleşir.
    x = np.unique(np.concatenate([c['beam'].x for _, c in haller]))
    x = x[np.concatenate(([True], np.diff(x) > 1e-3 * POINT_LOAD_GAP * L))]
    cases, P, V, M = [], {}, {}, {}
    for ad, c in haller:
        k = _checked_closure(ad, c, solver, L)
        P[ad] = np.interp(x, c['beam'].x, c['P'])
        V[ad] = np.interp(x, c['beam'].x, c['V'])
        M[ad] = np.interp(x, c['beam'].x, c['M'])
        cases.append(_case_row(ad, c, k, aero))
    if not all(np.isfinite(y).all() for g in (P, V, M) for y in g.values()):
        raise LoadsNotEvaluated('evaluation_failed')
    adlar = [ad for ad, _ in haller]
    mutlak = np.abs(np.array([M[a] for a in adlar]))
    zarf = {'moment_Nm': mutlak.max(axis=0).tolist(),
            'axial_N': np.abs([P[a] for a in adlar]).max(axis=0).tolist(),
            'shear_N': np.abs([V[a] for a in adlar]).max(axis=0).tolist(),
            'case': [adlar[i] for i in mutlak.argmax(axis=0)]}

    dolu = model.items(solver.m_prop)
    tanklar = _tanks(model, opt, d)
    yukler = {'cases': cases, 'x_m': x.tolist(),
              'axial_N': {a: y.tolist() for a, y in P.items()},
              'shear_N': {a: y.tolist() for a, y in V.items()},
              'moment_Nm': {a: y.tolist() for a, y in M.items()},
              'mass_items': _public_items(dolu),
              # Kesit yükünde kullanılan motor parçaları (boşsa motor kuru
              # kütlesi boyuna, ağırlık merkezini verecek biçimde yayıldı).
              'engine_mass_parts': [
                  {'mass_kg': o * m['mass_kg'], 'x0_m': a, 'x1_m': b}
                  for m in dolu if m['id'] in _ENGINE_ITEMS
                  for o, a, b in model.engine_parts]}
    ic = dict(yukler,
              case_mass_items={ad: _public_items(c['items'])
                               for ad, c in haller},
              engine={'x0_m': model.engine_x0, 'x1_m': L,
                      'carries_airframe_moment': yol == 'motor_case',
                      'thrust_x_m': itki_x, 'load_path': yol,
                      'tanks': tanklar,
                      'mass_kg': sum(k['mass_kg'] for k in dolu
                                     if k['engine'])})
    geometri = dict(geometri, fins=fins, nose_length_m=float(burun),
                    engine_x0_m=_tube_end(model, yol, tanklar),
                    engine_od_m=model.engine_od, load_path=yol,
                    entered_airframe_mass_kg=model.airframe_mass,
                    tube_spans_m=_tube_spans(model, yol, tanklar))
    # Kanat çırpınması uçuşun bütün serisiyle sınanır (en kötü an ses hızı
    # geçişi, en büyük q ya da en büyük hız olabilir).
    boru = _airframe(
        geometri, ic, {'airframe': dict(opt['airframe'], load_path=yol),
                       'fins': opt['fins'],
                       'mach': np.asarray(res['mach'], float).tolist(),
                       'altitude_m': (np.asarray(res['altitude'], float)
                                      + solver.launch_altitude).tolist()})
    govde, kanat = _part_result(boru, 'airframe'), _part_result(boru, 'fins')
    if fins is None and aero.cn_alpha_fins > 0.0:
        kanat = {'status': 'not_evaluated',
                 'reason': 'fin_geometry_not_resolved'}
    motor_cevap = _motor(opt, ic, geometri)
    motor = _part_result(motor_cevap, 'motor')
    ek = [y for y in (boru, motor_cevap) if isinstance(y, dict)]
    eylemsizlik = _inertia_ratio(solver, model)
    hamle = _gust(kesit, anlar.peak('q'), max(zarf['moment_Nm']))
    hukum = _verdict(govde, kanat, motor,
                     (hamle['covered_gust_m_s'] or 0.0) >= MIN_COVERED_GUST_M_S)
    return dict(
        {'status': 'ok', 'reason': None, 'schema': SCHEMA}, **yukler,
        envelope=zarf,
        load_path={'path': yol, 'reason': yol_nedeni,
                   'engine_x0_m': model.engine_x0, 'thrust_x_m': itki_x},
        gust_at_max_q=hamle,
        airframe=govde, fins=kanat, motor=motor, verdict=hukum,
        heating=boru.get('heating') if isinstance(boru, dict) else None,
        not_modelled=_joined([_msg(k, v) for k, v in NOT_MODELLED.items()
                              if k != 'propellant_slosh' or tanklar],
                             ek, 'not_modelled'),
        assumptions=_assumptions(model, yol, yol_nedeni, itki_x, eylemsizlik,
                                 motor_cizili),
        warnings=_joined(_warnings(cases, solver, res, opt, model,
                                   eylemsizlik, hamle), ek, 'warnings'),
        sources=_joined(list(SOURCES), ek, 'sources'))


def _inertia_ratio(solver, model) -> float:
    """Uçuşun kullandığı yunuslama eylemsizliği / kütle yerleşiminin verdiği
    (dolu araç). Çözücü yerleşimin eylemsizliğini almadıysa kütleyi boya
    düzgün yayar. Oran 1'den büyükse hesaplanan salınım gerçektekinden yavaş
    ve en büyük q·α büyüktür (yük güvenli tarafta); küçükse tersi."""
    m = solver.m_dry + solver.m_prop
    b = model.beam(model.items(solver.m_prop), model.L)
    # Kesitin kendi eylemsizliği (3r²/12): çözücünün teriminin aynısı.
    kesit = m * 3.0 * (0.5 * solver.aero.d) ** 2 / 12.0
    return float(solver._inertia(m, solver.x_cg_full)[1]
                 / (b.inertia + kesit))


def _joined(liste, bloklar, anahtar):
    """Dayanım modüllerinin uyarı/sınır/kaynak satırları, yinelemesiz."""
    out = list(liste)
    for b in bloklar:
        for satir in b.get(anahtar) or []:
            kod = satir.get('code') if isinstance(satir, dict) else None
            if satir not in out and not (
                    anahtar == 'not_modelled' and kod in
                    {k.get('code') for k in out}):
                out.append(satir)
    return out


def _tube_end(model, yol, tanklar) -> float:
    """Yükü motorun kendisinin taşıdığı bölümün ön ucu: motorun ön ucu;
    kasa gövdenin kendisiyse onun önünde gövdenin kendisi olan tanklar da
    bu bölümdedir."""
    x0 = model.engine_x0
    if yol == 'motor_case':
        x0 = min([x0] + [t['x0_m'] for t in tanklar
                         if t['carries_airframe_moment']])
    return x0


def _tube_spans(model, yol, tanklar) -> List[List[float]]:
    """Ayrı gövde borusunun yük taşıdığı aralıklar [m, burundan]: gövdenin
    kendisi olan tankların ve kasanın boyu dışarıda."""
    dolu = sorted((t['x0_m'], t['x1_m']) for t in tanklar
                  if t['carries_airframe_moment'])
    if yol == 'motor_case':
        dolu.append((model.engine_x0, model.L))
    out, x = [], 0.0
    for a, b in dolu:
        if a - x > 1e-9:
            out.append([x, a])
        x = max(x, b)
    if model.L - x > 1e-9:
        out.append([x, model.L])
    return out


def _checked_closure(ad, c, solver, L) -> Dict[str, float]:
    """Denge ve uçan araçla aynılık; tutmuyorsa yük yayımlanmaz."""
    k = closure(c)
    m = c['state']['m']
    k['mass_rel'] = abs(c['beam'].mass - m) / m
    kalan = c['propellant_kg']
    if solver._cg_tablo is not None:
        cg = float(np.interp(kalan, *solver._cg_tablo))
    else:
        cg = solver.x_cg_empty + (solver.x_cg_full - solver.x_cg_empty) \
            * kalan / max(solver.m_prop, 1e-9)
    k['cg_offset_m'] = c['beam'].x_cg - cg
    if k['mass_rel'] > MASS_MATCH_REL:
        raise LoadsNotEvaluated('mass_layout_does_not_match_flight',
                                layout_mass_kg=c['beam'].mass,
                                flight_mass_kg=m)
    if abs(k['cg_offset_m']) > CG_MATCH_LENGTH_FRACTION * L:
        raise LoadsNotEvaluated('centre_of_gravity_entered_by_user',
                                flight_x_cg_m=cg,
                                layout_x_cg_m=c['beam'].x_cg)
    if max(k['shear_rel'], k['moment_rel'], k['axial_rel']) > CLOSURE_LIMIT:
        raise LoadsNotEvaluated('equilibrium_not_closed', case=ad, **k)
    return k


def _case_row(ad, c, k, aero) -> Dict[str, Any]:
    st, kiris = c['state'], c['beam']
    alfa = math.degrees(st['alpha'])
    if ad == 'user_lateral':
        # Girilen ivmenin o andaki hızda istediği hücum açısı; doğrusal
        # model 90 dereceyi aşan açıyı tanımlamaz.
        payda = st['q'] * aero.S_ref * st['cn']
        a = math.degrees(c['N'] / payda) if payda > 0.0 else math.inf
        alfa = a if a <= 90.0 else None
    i = int(np.argmax(np.abs(c['M'])))
    return {'id': ad, 'time_s': st['t'], 'mach': st['mach'],
            'dynamic_pressure_Pa': st['q'], 'alpha_deg': alfa,
            'mass_kg': st['m'], 'thrust_N': st['T'],
            'axial_acceleration_g': st['a_ax'] / G_0,
            'lateral_acceleration_g': c['a_cg'] / G_0,
            'pitch_acceleration_rad_s2': c['alpha_ddot'],
            'aero': c['aero'], 'closure': k,
            'altitude_m': st['alt_msl'], 'speed_m_s': st['speed'],
            'drag_N': st['D'], 'normal_force_N': c['N'],
            'x_cg_m': kiris.x_cg,
            'x_cp_m': c['x_force'] if c['N'] else st['x_cp'],
            'pitch_inertia_kg_m2': kiris.inertia,
            'propellant_kg': c['propellant_kg'],
            'max_moment_Nm': float(abs(c['M'][i])),
            'max_moment_x_m': float(kiris.x[i])}


def _gust(kesit, st, checked_moment: float) -> Dict[str, Any]:
    """En büyük dinamik basınçta 1 m/s'lik keskin yan hamlenin karşılığı:
    Δα = w/V, ΔN = q·S·C_Nα·w/V. Kullanıcının kendi hamle hızını yanal
    ivmeye çevirmesi içindir; hamle hızı önerilmez.

    ``covered_gust_m_s``: sınanan hâllerdeki en büyük eğilmeyi o anda tek
    başına doğuran hamle hızı. Sabit rüzgârlı uçuşta araç rüzgâra döndüğü
    için en hızlı anda hücum açısı küçüktür; bu sayı sınamanın ne kadar
    hamleyi kapsadığını söyler.
    """
    N1 = st['q'] * kesit.aero.S_ref * st['cn'] / st['speed']
    M1 = float(np.max(np.abs(kesit.evaluate(st, N1)['M'])))
    return {'time_s': st['t'], 'mach': st['mach'],
            'dynamic_pressure_Pa': st['q'], 'speed_m_s': st['speed'],
            'lateral_g_per_m_s': N1 / st['m'] / G_0,
            'max_moment_Nm_per_m_s': M1,
            'covered_gust_m_s': checked_moment / M1 if M1 > 0.0 else None}


def _tanks(model, opt, body_d) -> List[Dict[str, Any]]:
    """Tankların yeri ve kütlesi. Tank gövdenin kendisi mi: motorun
    yayımladığı dış çapla, motor kasasıyla aynı kural (:func:`_tube_fits`);
    dış çap bilinmiyorsa ``None``."""
    from hrma.analysis import flight_vehicle as fv
    kolon = [p for p in model.burning if p['column'] is not None]
    if not kolon:
        return []
    dis = {}
    if opt['results'] is not None and opt['motor_type'] is not None:
        try:
            arac = fv.normalize(opt['motor_type'], opt['results'])
            dis = {t.get('key'): fv.tank_outer_diameter_m(t)
                   for t in arac.get('propellant_tanks') or []}
        except (ValueError, KeyError, TypeError, AttributeError):
            logger.exception('Tank dış çapı okunamadı')
    yapi = {k['id'][len(_TANK_PREFIX):]: k['m'] for k in model.fixed
            if k['id'].startswith(_TANK_PREFIX)}
    out = []
    for p in kolon:
        od = dis.get(p['id'])
        out.append({'id': p['id'], 'x0_m': p['x0'], 'x1_m': p['x1'],
                    'mass_kg': p['m0'] + yapi.get(p['id'], 0.0),
                    'structure_mass_kg': yapi.get(p['id']),
                    'propellant_loaded_kg': p['m0'],
                    'propellant_consumed_kg': p['mb'],
                    'outer_diameter_m': od,
                    'carries_airframe_moment': (
                        None if od is None
                        else not _tube_fits(body_d, od, opt['wall_mm']))})
    return out


def _part_result(blok: Any, anahtar: str) -> Dict[str, Any]:
    """Dayanım modülünün cevabından parça; biçim beklenmedikse adlı boşluk."""
    if isinstance(blok, dict) and isinstance(blok.get(anahtar), dict) \
            and blok[anahtar].get('status'):
        return blok[anahtar]
    neden = blok.get('reason') if isinstance(blok, dict) else None
    return {'status': 'not_evaluated', 'reason': neden or 'evaluation_failed'}


def _airframe(geometri, yukler, opt):
    from hrma.analysis import airframe_strength
    try:
        return airframe_strength.evaluate(geometri, yukler, opt)
    except Exception:      # noqa: BLE001 - yük tablosu yine yayımlanır
        logger.exception('Gövde dayanımı hesaplanamadı')
        return None


def _motor(opt, yukler, geometri):
    from hrma.analysis import motor_lateral_strength
    if opt['results'] is None or opt['motor_type'] is None:
        return {'motor': {'status': 'not_evaluated',
                          'reason': 'motor_results_missing'}}
    try:
        return motor_lateral_strength.evaluate(
            opt['motor_type'], opt['results'], yukler,
            {'motor': {k: v for k, v in opt['motor'].items()
                       if k != 'results'},
             'airframe': opt['airframe'], 'fins': opt['fins'],
             'geometry': geometri})
    except Exception:      # noqa: BLE001
        logger.exception('Motorun yanal dayanımı hesaplanamadı')
        return None


def _warnings(cases, solver, res, opt, model, eylemsizlik, hamle
              ) -> List[Dict[str, Any]]:
    from hrma.analysis.six_dof_trajectory import ALPHA_LINEAR_LIMIT_DEG
    out = []
    kapsanan = hamle['covered_gust_m_s'] or 0.0
    if kapsanan < MIN_COVERED_GUST_M_S:
        out.append(_msg(
            'no_lateral_load', 'Almost no side load acts on the body in this '
            'flight. Enter the wind or a lateral acceleration before trusting '
            'the strength result.', 'critical',
            covered_gust_m_s=kapsanan, limit_m_s=MIN_COVERED_GUST_M_S,
            max_lateral_g=max(abs(c['lateral_acceleration_g'])
                              for c in cases)))
    else:
        out.append(_msg(
            'gust_not_included', 'The flight has no wind gusts. The largest '
            'bending checked here equals a side gust of this speed at the '
            'highest dynamic pressure; for a stronger gust enter its lateral '
            'acceleration.',
            'warning' if opt['lateral_g'] is None else 'info',
            covered_gust_m_s=kapsanan,
            lateral_g_per_m_s=hamle['lateral_g_per_m_s']))
    if not any(c['id'] == 'rail_exit' for c in cases):
        out.append(_msg(
            'rail_exit_not_resolved', 'The vehicle did not leave the rail '
            'while the engine was burning; the rail exit case is not given.',
            'info'))
    for c in cases:
        if c['alpha_deg'] is None or c['alpha_deg'] > ALPHA_LINEAR_LIMIT_DEG:
            out.append(_msg(
                'alpha_above_linear_limit', 'The angle of attack of this case '
                'is above the limit of the linear aerodynamics; its side load '
                'is an estimate.', 'warning', case=c['id'],
                alpha_deg=c['alpha_deg'], limit_deg=ALPHA_LINEAR_LIMIT_DEG))
    if res.get('stable') is False:
        out.append(_msg('flight_not_stable', 'The flight did not pass the '
                        'stability check; its loads change with the fins.',
                        'warning'))
    if eylemsizlik < 1.0 - INERTIA_RATIO_TOL:
        out.append(_msg('flight_inertia_below_layout', 'The flight used a '
                        'smaller pitch inertia than your mass layout gives; '
                        'the side loads may be higher than shown.', 'warning',
                        ratio=eylemsizlik))
    if model.grain_length_assumed:
        out.append(_msg('grain_length_not_published', 'The grain length was '
                        'not sent; the grain is spread around its centre of '
                        'gravity as far as the engine length allows.',
                        'info'))
    return out


def _assumptions(model, yol, neden, itki_x, eylemsizlik, motor_cizili
                 ) -> List[Dict[str, Any]]:
    out = [
        _msg('rigid_free_free_beam', 'The vehicle is a rigid beam without '
             'supports, balanced by its own inertia.'),
        _msg('airframe_mass_uniform', 'Dry mass that is neither engine nor '
             'payload is spread evenly along the body.',
             mass_kg=model.airframe_mass),
        _msg('engine_mass_at_drawn_parts', 'The engine dry mass sits at the '
             'parts of the drawn engine.') if motor_cizili else
        _msg('engine_mass_spread', 'The engine could not be drawn from the '
             'request; its dry mass is spread along its length around its '
             'centre of gravity.'),
        _msg('drag_on_nose', 'All drag acts on the nose, so the whole body '
             'carries it in compression (upper bound).'),
        _msg('thrust_station', 'Thrust enters the body at this station.',
             x_m=itki_x),
        _msg('load_path', 'Load path of the engine section.', path=yol,
             reason=neden)]
    if abs(eylemsizlik - 1.0) > INERTIA_RATIO_TOL:
        out.append(_msg(
            'flight_uniform_inertia', 'The flight spreads the mass evenly '
            'when it computes the pitch inertia; the ratio compares it with '
            'the inertia of your mass layout (above 1: side loads on the '
            'high side).', ratio=eylemsizlik))
    if model.payload:
        out.append(_msg('payload_point_mass', 'The payload is a point mass at '
                        'its station.', mass_kg=model.payload[0],
                        x_m=model.payload[1]))
    return out


_ORDER = ('airframe', 'fins', 'motor')
#: Eksik değil, araçta olmayan parçalar: hükmü boş bırakmaz.
_NOT_PRESENT = ('no_fins', 'no_tube_between_nose_and_engine')


def _verdict(govde, kanat, motor, lateral_checked: bool) -> Dict[str, Any]:
    """Tek hüküm. Sıra: kırılan parça > hedefin altı > değerlendirilemeyen >
    uygun. En küçük pay, emniyet katsayısının kendi hedefine oranıdır (gövde,
    kanat ve motorun hedefleri ayrı olabilir). Yanal yükü sınanmamış sayılan
    uçuş (:data:`MIN_COVERED_GUST_M_S`) "uygun" hükmü alamaz."""
    bloklar = [(ad, b) for ad, b in zip(_ORDER, (govde, kanat, motor))
               if b.get('reason') not in _NOT_PRESENT]
    satir = []
    for ad, b in bloklar:
        sf = input_guard.finite_number(b.get('minimum_safety_factor'))
        hedef = input_guard.finite_positive(b.get('target'))
        if sf is not None and hedef is not None:
            satir.append((sf / hedef, sf, hedef, ad, _governing_case(b)))
    durum = {ad: b.get('status') for ad, b in bloklar}
    # Hükmü veren parça kendi durumunu taşır: kıran parça varken en küçük
    # oran başka bir parçadan okunmaz.
    en_kotu = next((h for h in ('fails', 'below_target')
                    if h in durum.values()), None)
    secim = [r for r in satir if en_kotu is None or durum[r[3]] == en_kotu]
    en = min(secim or satir, default=None, key=lambda r: r[0])
    bos = [ad for ad, s in durum.items()
           if s not in ('ok', 'below_target', 'fails')]
    # Hesaplanan bir parçanın içinde sınanamayan birleşim ve kesitler:
    # hükmü boşaltmaz ama adıyla görünür.
    ic = [f"{ad}.{k['part']}" for ad, b in bloklar if ad not in bos
          for k in b.get('not_evaluated') or []
          if isinstance(k, dict) and k.get('part')]
    hukum, neden = en_kotu, None
    if hukum is None and bos:
        hukum, neden = 'not_evaluated', 'part_not_evaluated'
    elif hukum is None and not lateral_checked:
        hukum, neden = 'not_evaluated', 'no_lateral_load'
    elif hukum is None:
        hukum = 'ok'
    return {'status': hukum, 'reason': neden,
            'minimum_safety_factor': en[1] if en else None,
            'target': en[2] if en else None, 'where': en[3] if en else None,
            'case': en[4] if en else None,
            'not_evaluated_parts': bos + sorted(set(ic))}


def _governing_case(b: Dict[str, Any]) -> Optional[str]:
    """Parçanın en küçük emniyet katsayısını veren yük hâli."""
    if b.get('governing_case') or b.get('case'):
        return b.get('governing_case') or b.get('case')
    for p in b.get('parts') or []:
        if isinstance(p, dict) and p.get('id') == b.get('governing_part'):
            return p.get('case')
    x = input_guard.finite_number(b.get('governing_x_m'))
    for s in b.get('sections') or []:
        if x is not None and isinstance(s, dict) \
                and s.get('x0_m') is not None and s['x0_m'] <= x <= s['x1_m']:
            return s.get('case')
    return None
