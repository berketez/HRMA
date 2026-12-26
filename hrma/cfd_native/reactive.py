# -*- coding: utf-8 -*-
"""Yanmalı akış koşusu: hibrit port ve gaz–gaz tek eleman (yerel ``RxSolver``).

İş ``hrma.utils.job_process`` ile ayrı süreçte koşar::

    ProcessJob('hrma.cfd_native.reactive:run', {'request': gövde, 'field_path': yol}, …)

İki vaka
--------
``hybrid_port``
    Motorun gerçek portu (çap, boy, oksitleyici debisi, oda basıncı). Duvardan
    C₂H₄ üflenir (HTPB'nin başlıca piroliz ürünü). Üfleme VERİLMEZ; duvarın ısı
    dengesinden bulunur: ṁ″ h_v = q_w, ışınım yok. Ağ ve sınır koşulları
    ``native/cfd/tools/yanma/gercek_port.py`` ile aynıdır (A19 kulvarı); ilerletme
    radyal satır örtüktür (``rx_line_implicit.hpp``) ve sıfırdan yakınsar.
``reference_element``
    TUM tek eleman deney odası (gaz metan / gaz oksijen, 20 bar). Motorun
    enjektörü DEĞİLDİR: çözücüde sıvı püskürtme ve damla buharlaşması yoktur.
    Ağ ve sınırlar ``native/cfd/tools/yanma/tum_tek_eleman.py`` ile aynıdır.

İki vaka da çözümlemeli tahminden başlar, radyal satır örtük adımla yakınsar ve
aynı taşınan türbülans modelini (Spalart–Allmaras, ``rx_transport_turb.hpp``)
kullanır.

Kimyanın kapsamı
----------------
İki mekanizma da GRI-Mech 3.0'dan indirgenmiştir. Hedef listesi (http://combustion.
berkeley.edu/gri-mech/version30/text30.html, 25 Ara 2026'da okundu) doğal gaz
deneyleridir: alev hızı hedefi en çok 19,7 atm (F5–F6, metan–hava), tutuşma hedefi
34,6–83,9 atm (IG.St4, argonla seyreltik metan–oksijen). Etilen–N₂O alevi listede yok.
İki IG.St4 noktasında HRMA'nın ``ch4o2_gri30`` kümesi ölçülen gecikmenin 0,668 ve
1,132 katını verir (``tests/test_v310_yg_y9_gri_kapsami.py``); ekran bunu yazar.

Yayımlanmayan
-------------
Hesaplanan yakıt gerileme hızı ve yakıt debisi (karar 22 Ara 2026 21:55): port
çözümü ölçüme dayalı yasanın altında kalıyor. Motorun gerilemesi deney
yasasından gelir; yasa istekle gelir ve yanıtta adıyla durur.

Yakınsama hükmü
---------------
``LIMITS``: kütle, öğe ve enerji kapanışı ile duvar ısısının durulması, son
``HOLD_SLICES`` dilimin hepsinde. Biri tutmazsa ``status`` ``not_converged`` olur
ve skaler sonuçlar ``None`` kalır; alan yalnız ``converged: false`` damgasıyla
verilir, ekran onu örtüsüz çizmez.
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import time

import numpy as np

from hrma.cfd_native import NotAvailable, load

SCHEMA = 'hrma-reactive-run/1'
FIELD_SCHEMA = 'hrma-reactive-field/1'
CASES = ('hybrid_port', 'reference_element')
#: Ağ (eksenel, radyal). Kaynak: A19 koşuları; ince düzey kaba alandan başlar.
LEVELS = {
    'hybrid_port': {'coarse': (18, 32), 'fine': (36, 44)},
    'reference_element': {'coarse': (48, 32), 'fine': (72, 48)},
}
#: Kayıtlı koşular (A19): yalnız ekranın örneği ve sınamalar. Koşular her zaman
#: çözümlemeli tahminden başlar; ince portta iki kök ölçüldü, kayıttan başlamak
#: sonucu kaydın geçmişine bağlardı.
RECORDS = {
    ('hybrid_port', 'coarse'): 'gercek_port_18x32_alan.npz',
    ('hybrid_port', 'fine'): 'gercek_port_36x44_alan.npz',
    ('reference_element', 'coarse'): 'tum_72x48_pr0.9_alan.npz',
    ('reference_element', 'fine'): 'tum_72x48_pr0.9_alan.npz',
}
#: Kayıtlı portun koşulları (gercek_port.py): P [Pa], G [kg/m² s], T_ox [K].
RECORD_PORT = {'P': 30.0e5, 'G': 250.0, 'T_ox': 700.0}
#: Varsayılan süre bütçesi [s] (vaka, düzey; aşılırsa "yakınsamadı"). ÖLÇÜLDÜ
#: (24 Ara 2026, M4 Max, 2 iş parçacığı, yüklü makine): kaba port 5–40 s, ince
#: port 40–60 s; TUM elemanı kaba 45 s, ince 150 s.
TIME_BUDGET_S = {'hybrid_port': {'coarse': 900.0, 'fine': 1800.0},
                 'reference_element': {'coarse': 900.0, 'fine': 1800.0}}
THREADS = 2

#: Yakınsama sınırları (OLCUT.md U6; kütle ve öğe A19'un ölçütüyle aynı).
LIMITS = {'mass': 1.0e-2, 'element': 1.0e-2, 'energy': 2.0e-2,
          'wall_heat_drift': 2.0e-2}
HOLD_SLICES = 10
#: Üfleme güncellemesinin duvar ısı dengesinden sapması (yalnız port).
BLOWING_LIMIT = 5.0e-2

T_REFERENCE_K = 298.15               # K; enerji kapanışının ölçeği

# --- hibrit port (gercek_port.py ile aynı) ------------------------------------
PORT_MECHANISM = 'n2o_c2h4_skeletal21'
#: Kaynak yalnız HTPB için var: Cai, Thakre, Yang 2008 (piroliz ürünü).
PORT_FUELS = {'htpb': 'C2H4'}
PORT_OXIDIZERS = ('n2o',)
#: VARSAYIM: N₂O porta gaz olarak ve bu sıcaklıkta girer (A19).
OXIDIZER_INLET_K = 700.0
FIRST_CELL_M, FIRST_CELL_FLUX = 8.0e-6, 250.0
#: En az adım ve dilim (dilim sonunda üfleme duvar ısısına göre yenilenir).
PORT_RAMP, PORT_SLICE = 200, 20
BLOWING_RELAXATION = 0.3
#: Türbülans. Karışım uzunluğunda sonuç sınır tabaka kenarının tanımına bağlıdır
#: (örnek portta duvar ısısı 0,59 ya da 1,06 MW/m²); taşınan ν̃'de böyle bir seçim
#: yoktur. SA düz levhada NASA TMR'den +%4, boruda Prandtl–Kármán'dan ≤ %5 (G9).
TURBULENCE = 'sa'
#: Satır örtük adımın CFL'si: ilk değer, tavan ve inebileceği en küçük tavan.
#: ÖLÇÜLDÜ: 5 ile örnek port kalıntıyı 1e-9'a indiriyor; uzun ve yüksek basınçlı
#: portta (97 bar, 2,8 m) 5 ve 2 sönmeyen salınım, 1 yakınsıyor. Kalıntı
#: STALL_SLICES dilimde STALL_DROP kat düşmezse tavan yarılanır.
CFL_START, CFL_MAX, CFL_FLOOR = 0.01, 5.0, 1.0
STALL_SLICES, STALL_DROP = 15, 3.0
#: Sınırlar tuttuktan sonra kalıntı buna inene dek sürülür (en çok
#: SETTLE_STEPS adım): üfleme ile duvar ısısı ≤ %1 kapanır.
PORT_RESIDUAL, SETTLE_STEPS = 1.0e-4, 600
#: Girdi aralıkları: çözücü bir tek noktada (30 bar, 250 kg/m² s) sınandı;
#: aralık roket portlarının olağan aralığıdır, doğruluk iddiası değildir.
PORT_RANGE = {
    'chamber_pressure_pa': (5.0e5, 1.0e7), 'port_diameter_m': (0.008, 0.4),
    'grain_length_m': (0.05, 4.0), 'oxidizer_mass_flow_kg_s': (1.0e-3, 200.0),
    'oxidizer_inlet_temperature_k': (500.0, 900.0),
}
PORT_FLUX_RANGE = (50.0, 1000.0)     # kg/(m² s)

# --- tek eleman (tum_tek_eleman.py ile aynı) ----------------------------------
ELEMENT_MECHANISM = 'ch4o2_skeletal17'
_ROOT = pathlib.Path(__file__).resolve().parents[2]
_DATA = _ROOT / 'data' / 'cfd_reaktif'
MM = 1.0e-3
CHAMBER_SIDE_M = 12.0 * MM
ELEMENT_RADIUS_M = CHAMBER_SIDE_M / math.sqrt(math.pi)      # eşit alanlı daire
R_O2, R_POST, R_CH4 = 2.0 * MM, 2.5 * MM, 3.0 * MM
Z_CHAMBER, Z_THROAT, Z_END = 0.290, 0.300, 0.310
ELEMENT_U_REF = 250.0                # m/s; AUSM⁺-up kesme hızı
ELEMENT_WALL_CELLS = {32: (2.0e-6, 1.45), 48: (1.0e-6, 1.32)}
ELEMENT_RAMP, ELEMENT_SLICE = 400, 40
#: Yoğunluk kalıntısı bunun altında dengeler ≤ 1e-3 kapanır; altına inmeyebilir
#: (enjektör dudağında küçük salınım), o zaman SETTLE_STEPS kadar sürülür.
ELEMENT_RESIDUAL = 1.0e-2
ELEMENT_P_START_PA = 18.5e5
TURBULENT_PRANDTL = 0.9
#: TUM-08 Tablo 1: sekiz kodun kullandığı aralık (olcut_reaktif.json süpürmesi).
ELEMENT_PRANDTL_RANGE = (0.6, 0.9)


def record_path(name):
    """Kayıtlı koşu dosyası: ürün verisi, yoksa depodaki koşu çıktısı."""
    for folder in (_DATA / 'ornek',
                   _ROOT / 'native' / 'cfd' / 'tools' / 'yanma' / 'cikti'):
        if (folder / name).is_file():
            return folder / name
    return None


class RunRefused(ValueError):
    """Koşu başlamadı. ``code`` makine adı; ``reason_*`` varsa kullanıcı metni."""

    def __init__(self, code, message, field=None, reasons=None):
        super().__init__(message)
        self.code, self.field, self.reasons = code, field, reasons


# ---------------------------------------------------------------------------
# Girdi
# ---------------------------------------------------------------------------
def _number(request, key, low, high):
    raw = request.get(key)
    if raw is None or raw == '':
        raise RunRefused('missing_input', f"'{key}' is required.", key)
    if isinstance(raw, bool):
        raise RunRefused('invalid_input', f"'{key}' must be a number.", key)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise RunRefused('invalid_input', f"'{key}' must be a number.",
                         key) from None
    if not (math.isfinite(value) and low <= value <= high):
        raise RunRefused('out_of_range',
                         f"'{key}' = {value:g} is outside [{low:g}, {high:g}].",
                         key)
    return value


def regression_law(request):
    """Motorun gerileme yasası (yalnız aktarım; burada hesap yapılmaz)."""
    raw = request.get('regression_law')
    if not isinstance(raw, dict):
        return None
    law = {}
    for key in ('law', 'citation', 'origin'):
        value = raw.get(key)
        law[key] = value[:400] if isinstance(value, str) and value else None
    for key in ('a_si', 'n'):
        value = raw.get(key)
        law[key] = (float(value) if isinstance(value, (int, float))
                    and not isinstance(value, bool) and math.isfinite(value)
                    else None)
    return law if law['law'] else None


def parse(request):
    """İstek → doğrulanmış girdiler; hatada :class:`RunRefused`."""
    if not isinstance(request, dict):
        raise RunRefused('invalid_input', 'The request must be an object.')
    case = request.get('case')
    if case not in CASES:
        raise RunRefused('invalid_input', f"'case' must be one of {list(CASES)}.",
                         'case')
    level = request.get('level', 'coarse')
    if level not in LEVELS[case]:
        raise RunRefused('invalid_input',
                         f"'level' must be one of {list(LEVELS[case])}.", 'level')
    out = {'case': case, 'level': level}
    if case == 'reference_element':
        out['turbulent_prandtl'] = (
            TURBULENT_PRANDTL if request.get('turbulent_prandtl') in (None, '')
            else _number(request, 'turbulent_prandtl', *ELEMENT_PRANDTL_RANGE))
        return out
    fuel = str(request.get('fuel') or '').strip().lower()
    oxidizer = str(request.get('oxidizer') or '').strip().lower()
    if fuel not in PORT_FUELS:
        raise RunRefused('fuel_not_supported',
                         f"No sourced pyrolysis product for fuel '{fuel}'; only "
                         f'{sorted(PORT_FUELS)} can be run.', 'fuel')
    if oxidizer not in PORT_OXIDIZERS:
        raise RunRefused('oxidizer_not_supported',
                         f"The reduced mechanism covers {list(PORT_OXIDIZERS)}, "
                         f"not '{oxidizer}'.", 'oxidizer')
    count = request.get('port_count')
    if count is None:
        raise RunRefused('missing_input', "'port_count' is required.",
                         'port_count')
    if count != 1:
        raise RunRefused('multi_port',
                         'The axisymmetric solver covers a single port.',
                         'port_count')
    for key, (low, high) in PORT_RANGE.items():
        out[key] = _number(request, key, low, high)
    area = 0.25 * math.pi * out['port_diameter_m'] ** 2
    flux = out['oxidizer_mass_flow_kg_s'] / area
    if not PORT_FLUX_RANGE[0] <= flux <= PORT_FLUX_RANGE[1]:
        raise RunRefused('out_of_range',
                         f'Oxidizer mass flux {flux:.0f} kg/(m2 s) is outside '
                         f'{list(PORT_FLUX_RANGE)}.', 'oxidizer_mass_flow_kg_s')
    out.update(fuel=fuel, oxidizer=oxidizer, port_count=1,
               oxidizer_flux_kg_m2_s=flux)
    return out


# ---------------------------------------------------------------------------
# Kimya
# ---------------------------------------------------------------------------
class Gas:
    """Mekanizma + öğe matrisi. Bütün kimya yerel çekirdektedir."""

    def __init__(self, native, name):
        from hrma.chemistry import load_mechanism, native_mechanism
        self.name = name
        self.document = load_mechanism(name)
        table = native_mechanism(self.document)
        self.chemistry = native.chem.Chemistry(table)
        self.species = [s['name'] for s in table['species']]
        self.elements = list(table['elements'])
        weight = np.array([s['weight'] for s in table['species']])
        atoms = np.array([s['atoms'] for s in table['species']])
        #: öğe kütlesi / tür kütlesi, (öğe, tür)
        self.element_mass = (atoms * np.array(table['element_weights'])
                             / weight[:, None]).T
        self.weight = dict(zip(self.species, weight))
        self.h_reference = np.array(
            [self.chemistry.enthalpy_species(s, T_REFERENCE_K)
             for s in range(len(self.species))])

    def pure(self, name):
        y = np.zeros(len(self.species))
        y[self.species.index(name)] = 1.0
        return y

    def index(self, name):
        return self.species.index(name)

    def equilibrium(self, h, p, y):
        """Sabit h, p dengesi: (T, Y)."""
        y = np.ascontiguousarray(np.clip(y, 0.0, None) / np.sum(y))
        d = self.chemistry.equilibrium('hp', float(h), float(p), y, 2500.0)
        out = np.clip(np.asarray(d['Y'], float), 0.0, None)
        return float(d['T']), out / out.sum()

    def provenance(self):
        doc = self.document
        used = {t for s in doc['species']
                for t in (s['thermo'].get('source'),
                          s.get('transport', {}).get('source'))}
        used |= {r.get('source') for r in doc['reactions']}
        return {'name': self.name, 'species_count': len(self.species),
                'reaction_count': len(doc['reactions']),
                'sources': [{'id': k, 'text': doc['sources'][k]}
                            for k in sorted(doc['sources']) if k in used]}


# ---------------------------------------------------------------------------
# Ağ
# ---------------------------------------------------------------------------
def geometric(n, length, first):
    """İlk hücresi ``first`` olan geometrik dizi (n + 1 düğüm)."""
    from scipy.optimize import brentq
    if abs(first * n / length - 1.0) < 1e-9:
        return np.linspace(0.0, length, n + 1)
    q = brentq(lambda q: first * (q ** n - 1) / (q - 1) - length, 1 + 1e-9, 5.0)
    x = np.concatenate([[0.0], np.cumsum(first * q ** np.arange(n))])
    x[-1] = length
    return x


def _wall_clustered(n, length, first, growth):
    """Duvardan büyüyen, sonra eşit boylu hücreler."""
    from scipy.optimize import brentq

    def size(h):
        return np.minimum(first * growth ** np.arange(n), h)
    h = brentq(lambda h: size(h).sum() - length, first, length)
    x = np.concatenate([[0.0], np.cumsum(size(h))])
    x[-1] = length
    return x


class Mesh:
    """z = sabit istasyonlar, r = R_duvar(z)·η; eksenel simetrik metrikler."""

    def __init__(self, z, eta, wall_radius):
        self.z, self.eta = np.asarray(z, float), np.asarray(eta, float)
        self.wall_radius = np.asarray(wall_radius, float)
        self.ni, self.nj = len(self.z) - 1, len(self.eta) - 1
        Z = np.repeat(self.z[:, None], self.nj + 1, 1)
        R = self.wall_radius[:, None] * self.eta[None, :]
        face_i = np.zeros((self.ni + 1, self.nj, 2))
        face_i[..., 0] = np.pi * (R[:, 1:] ** 2 - R[:, :-1] ** 2)
        dz, dr = np.diff(Z, axis=0), np.diff(R, axis=0)
        mean = 0.5 * (R[1:] + R[:-1])
        face_j = 2.0 * np.pi * mean[..., None] * np.stack([-dr, dz], axis=-1)
        dz1 = dz[:, 0][:, None]
        planar = 0.5 * dz1 * ((R[:-1, 1:] - R[:-1, :-1])
                              + (R[1:, 1:] - R[1:, :-1]))

        def cone(a, b):                              # kesik koni hacmi / dz
            return np.pi / 3.0 * (a * a + a * b + b * b)
        volume = dz1 * (cone(R[:-1, 1:], R[1:, 1:])
                        - cone(R[:-1, :-1], R[1:, :-1]))
        self.metrics = tuple(np.ascontiguousarray(a, dtype=float) for a in
                             (face_i, face_j, volume, planar, Z, R))
        self.zc = 0.25 * (Z[1:, 1:] + Z[:-1, 1:] + Z[1:, :-1] + Z[:-1, :-1])
        self.rc = 0.25 * (R[1:, 1:] + R[:-1, 1:] + R[1:, :-1] + R[:-1, :-1])
        self.wall_c = 0.5 * (self.wall_radius[1:] + self.wall_radius[:-1])


# ---------------------------------------------------------------------------
# Vakalar
# ---------------------------------------------------------------------------
class _Case:
    """Ortak: durum kurma, karışım kesri, alandan aktarım, sözde adım denetimi."""

    def __init__(self):
        self.cfl, self.cfl_max, self.residuals = CFL_START, CFL_MAX, []

    def settings(self, step):
        return dict(implicit='radial_line', sweeps=2, adaptive=True,
                    cfl=self.cfl_max, cfl_start=min(self.cfl, self.cfl_max),
                    step_offset=step, precondition=True, tol=0.0,
                    rho_scale=self.rho_scale, energy_scale=self.energy_scale)

    def pace(self, d):
        """Kalıntı takıldıysa CFL tavanını yarılar (kararlı kök değişmez)."""
        self.cfl = float(d['cfl'])
        self.residuals.append(float(np.asarray(d['rho_residual'])[-1]))
        old = self.residuals[-1 - STALL_SLICES:-STALL_SLICES]
        if (old and self.cfl_max > CFL_FLOOR and self.residuals[-1]
                > max(old[0] / STALL_DROP, self.residual_target)):
            self.cfl_max = max(CFL_FLOOR, 0.5 * self.cfl_max)
            self.residuals.clear()

    def state(self, p, T, uz, Y, ur=0.0):
        shape = (self.mesh.ni, self.mesh.nj)
        fields = [np.ascontiguousarray(
            np.broadcast_to(np.asarray(a, float), shape).copy())
            for a in (p, T, uz, ur)]
        y = np.broadcast_to(np.asarray(Y, float),
                            shape + (len(self.gas.species),)).copy()
        y = np.clip(y, 0.0, None)
        y /= y.sum(axis=-1, keepdims=True)
        return self.solver.state(*fields, np.ascontiguousarray(y))

    def mixture_fraction(self, Y):
        """Karbon öğesinden: Z = Y_C / Y_C(yakıt)."""
        carbon = self.gas.element_mass[self.gas.elements.index('C')]
        return np.asarray(Y) @ carbon / (carbon @ self.fuel_Y)

    def transfer(self, saved):
        """Başka ağdaki alandan (z, η) düzleminde ikili doğrusal aktarım."""
        from scipy.interpolate import RegularGridInterpolator
        source, w, mu_t = saved['mesh'], saved['primitives'], saved['mu_t']
        z0 = source.zc[:, 0]
        eta0 = 0.5 * (source.eta[1:] + source.eta[:-1])
        eta = np.broadcast_to(0.5 * (self.mesh.eta[1:] + self.mesh.eta[:-1]),
                              (self.mesh.ni, self.mesh.nj))
        points = np.stack([np.clip(self.mesh.zc, z0[0], z0[-1]),
                           np.clip(eta, eta0[0], eta0[-1])], axis=-1)

        def pick(a):
            return RegularGridInterpolator((z0, eta0), np.asarray(a))(points)
        U, RY = self.state(pick(w['p']), pick(w['T']), pick(w['uz']),
                           pick(w['Y']), pick(w['ur']))
        self.solver.set_mu_t(np.ascontiguousarray(pick(mu_t)))
        if saved.get('blowing') is not None:
            self.blowing = np.interp(self.mesh.zc[:, 0], z0, saved['blowing'])
        return U, RY


class HybridPort(_Case):
    slice_steps, ramp = PORT_SLICE, PORT_RAMP
    residual_target, turbulence = PORT_RESIDUAL, TURBULENCE
    fuel_name, oxidizer_name = 'C2H4', 'N2O'
    mechanism = PORT_MECHANISM

    def __init__(self, native, inputs, level):
        from hrma.analysis.hybrid_regression_models import FUEL_SURFACE
        super().__init__()
        self.inputs = inputs
        self.gas = Gas(native, PORT_MECHANISM)
        surface = FUEL_SURFACE[inputs['fuel']]
        self.h_v, self.T_s = (surface.heat_of_gasification_j_kg,
                              surface.surface_temperature_k)
        self.surface_source = surface.source
        self.P, self.G = (inputs['chamber_pressure_pa'],
                          inputs['oxidizer_flux_kg_m2_s'])
        self.T_ox = inputs['oxidizer_inlet_temperature_k']
        self.radius = 0.5 * inputs['port_diameter_m']
        self.length = inputs['grain_length_m']
        k = self.gas.chemistry
        self.fuel_Y = self.gas.pure('C2H4')
        self.ox_Y = self.gas.pure('N2O')
        self.h_f = k.enthalpy(self.T_s, self.fuel_Y)
        self.h_o = k.enthalpy(self.T_ox, self.ox_Y)
        rho = self.P / (k.gas_constant(self.ox_Y) * self.T_ox)
        self.u_in = self.G / rho
        self.mu = k.transport(self.T_ox, self.P, self.ox_Y)[0]
        w = self.gas.weight                          # C₂H₄ + 6 N₂O
        self.z_st = 1.0 / (1.0 + 6.0 * w['N2O'] / w['C2H4'])
        nz, nr = LEVELS['hybrid_port'][level]
        # Duvar biriminde aynı ilk hücre: u_τ ~ G^0,9 (Blasius sürtünmesi).
        first = FIRST_CELL_M * (FIRST_CELL_FLUX / self.G) ** 0.9
        z = geometric(nz, self.length, 0.35 * self.length / nz)
        r = self.radius - geometric(nr, self.radius, first)[::-1]
        r[0] = 0.0
        self.mesh = Mesh(z, r / self.radius, np.full(nz + 1, self.radius))
        x = np.maximum(self.mesh.zc[:, 0], 0.01)
        # Yalnız BAŞLANGIÇ üflemesi: ışınımsız Marxman bağıntısı.
        self.blowing_number = self._blowing_number()
        self.blowing = (0.036 * self.G * (self.G * x / self.mu) ** -0.2
                        * self.blowing_number ** 0.23)
        n = self.mesh.nj
        self.solver = native.RxSolver(
            *self.mesh.metrics, chemistry=k, viscous=True, flux_form='ausm_up',
            limiter='van_albada', shock_sensor=False, u_ref=self.u_in,
            turbulence=self.turbulence, Pr_t=TURBULENT_PRANDTL,
            Sc_t=TURBULENT_PRANDTL,
            inlet=dict(kind='mass_flux', G=np.full(n, self.G),
                       T=np.full(n, self.T_ox), Y=np.tile(self.ox_Y, (n, 1))),
            outlet=dict(kind='pressure', pb=self.P),
            wall=dict(kind='noslip', T=np.full(self.mesh.ni, self.T_s),
                      mdot=self.blowing,
                      Y=np.tile(self.fuel_Y, (self.mesh.ni, 1))))
        self.rho_scale = self.G / self.length
        self.energy_scale = self.rho_scale * 3.0e6

    def _blowing_number(self):
        y = self.z_st * self.fuel_Y + (1 - self.z_st) * self.ox_Y
        h = self.z_st * self.h_f + (1 - self.z_st) * self.h_o
        T, Ye = self.gas.equilibrium(h, self.P, y)
        k = self.gas.chemistry
        return (k.enthalpy(T, np.ascontiguousarray(Ye))
                - k.enthalpy(self.T_s, np.ascontiguousarray(Ye))) / self.h_v

    def equilibrium_peak(self):
        """Isı kaybı olmayan karışımın en yüksek denge sıcaklığı."""
        return max(self.gas.equilibrium(
            z * self.h_f + (1 - z) * self.h_o, self.P,
            z * self.fuel_Y + (1 - z) * self.ox_Y)[0]
            for z in np.linspace(0.6, 1.8, 25) * self.z_st)

    def start(self):
        m, B = self.mesh, self.blowing_number
        Zt = np.linspace(0.0, 1.0, 121) ** 1.5
        T, Y = np.full(len(Zt), np.nan), []
        for i, z in enumerate(Zt):
            y = z * self.fuel_Y + (1 - z) * self.ox_Y
            if 0.01 < z < 0.45:
                T[i], y = self.gas.equilibrium(
                    z * (self.h_f - self.h_v) + (1 - z) * self.h_o, self.P, y)
            Y.append(y)
        Y, good = np.array(Y), np.isfinite(T)
        T = np.interp(Zt, np.concatenate([[0], Zt[good], [1]]),
                      np.concatenate([[self.T_ox], T[good], [self.T_s]]))
        y, x = self.radius - m.rc, np.maximum(m.zc, 0.01)
        delta = np.minimum(0.37 * x * (self.G * x / self.mu) ** -0.2 * 1.5,
                           0.9 * self.radius)
        u = np.clip(y / delta, 1e-4, 1.0) ** (1.0 / 7.0)
        Z = B / (1.0 + B) * (1.0 - u)
        field = np.stack([np.interp(Z, Zt, Y[:, s]) for s in range(Y.shape[1])],
                         axis=-1)
        return self.state(self.P, np.interp(Z, Zt, T), self.u_in * u, field)

    def seed(self, path):
        """Kayıtlı porttan başlangıç: sınır tabaka kalınlığıyla ölçeklenir.

        z' = z L₀/L; y' = y δ₀(z')/δ(z), δ ~ z^0,8 (G/μ)^−0,2; hız giriş hızıyla,
        üfleme G^0,8 L^−0,2 ile. Aynı motorda kaydın kendisidir.
        """
        from scipy.interpolate import RegularGridInterpolator
        with np.load(path) as f:
            k = {a: np.array(f[a]) for a in ('Z', 'R', 'zc', 'rc', 'p', 'T',
                                             'uz', 'ur', 'Y', 'mu_t', 'mdot')}
        self.cfl = 1.0                       # yakınsamış alandan başlanıyor
        gas, old = self.gas.chemistry, RECORD_PORT
        mu0 = gas.transport(old['T_ox'], old['P'], self.ox_Y)[0]
        u0 = old['G'] * gas.gas_constant(self.ox_Y) * old['T_ox'] / old['P']
        L0, R0 = float(k['Z'][-1, 0]), float(k['R'][0, -1])
        z0, y0 = k['zc'][:, 0], R0 - k['rc'][0, ::-1]
        z = self.mesh.zc[:, 0]
        zs = z * L0 / self.length
        stretch = ((zs / z) ** 0.8 * ((old['G'] / mu0)
                                      / (self.G / self.mu)) ** -0.2)[:, None]
        y = (self.radius - self.mesh.rc) * stretch
        points = np.stack([np.broadcast_to(np.clip(zs, z0[0], z0[-1])[:, None],
                                           y.shape),
                           np.clip(y, y0[0], y0[-1])], axis=-1)

        def pick(a):
            return RegularGridInterpolator((z0, y0), a[:, ::-1])(points)
        Y = np.clip(pick(k['Y']), 0.0, None)
        core = Y[..., self.gas.index('N2O')]
        speed = self.u_in / u0
        U, RY = self.state(self.P * pick(k['p']) / old['P'],
                           pick(k['T']) + core * (self.T_ox - old['T_ox']),
                           speed * pick(k['uz']), Y, speed * pick(k['ur']))
        flux = self.G / old['G']
        self.solver.set_mu_t(np.ascontiguousarray(
            np.maximum(pick(k['mu_t']), 0.0) * flux / stretch))
        self.blowing = (np.interp(zs, z0, k['mdot']) * flux ** 0.8
                        * (self.length / L0) ** -0.2)
        return U, RY

    def before(self):
        self.solver.set_blowing(self.blowing)

    def after(self, d):
        """Üflemeyi duvar ısı dengesine götürür; sapmayı döndürür."""
        need = np.maximum(d['wall']['q_W_m2'], 0.0) / self.h_v
        gap = float(np.max(np.abs(need - self.blowing)[2:]
                           / np.maximum(self.blowing[2:], 1e-9)))
        target = np.clip(need, 0.5 * self.blowing, 2.0 * self.blowing)
        self.blowing = (self.blowing
                        + BLOWING_RELAXATION * (target - self.blowing))
        return gap

    def mean_wall_heat(self, q):
        return float(np.sum(q * np.diff(self.mesh.z)) / self.length)


class ReferenceElement(_Case):
    slice_steps, ramp = ELEMENT_SLICE, ELEMENT_RAMP
    residual_target, turbulence = ELEMENT_RESIDUAL, TURBULENCE
    fuel_name, oxidizer_name = 'CH4', 'O2'
    mechanism = ELEMENT_MECHANISM
    blowing = None

    def __init__(self, native, inputs, level):
        super().__init__()
        self.inputs = inputs
        self.gas = Gas(native, ELEMENT_MECHANISM)
        self.test = experiment()
        if self.test is None:
            raise RunRefused('reference_data_missing',
                             'The TUM single-element data file is not in this '
                             'copy of HRMA.')
        run_ = self.test['isletim']
        self.m_o2, self.m_ch4 = run_['gox_kg_s'], run_['gch4_kg_s']
        self.T_o2, self.T_ch4 = run_['gox_K'], run_['gch4_K']
        self.fuel_Y, self.ox_Y = self.gas.pure('CH4'), self.gas.pure('O2')
        k, w = self.gas.chemistry, self.gas.weight
        self.h_f, self.h_o = (k.enthalpy(self.T_ch4, self.fuel_Y),
                              k.enthalpy(self.T_o2, self.ox_Y))
        self.z_st = 1.0 / (1.0 + 2.0 * w['O2'] / w['CH4'])      # CH₄ + 2 O₂
        self.P = ELEMENT_P_START_PA
        nz, nr = LEVELS['reference_element'][level]
        self.mesh, r = self._mesh(nz, nr)
        self.solver = native.RxSolver(
            *self.mesh.metrics, chemistry=k, viscous=True, flux_form='ausm_up',
            limiter='van_albada', shock_sensor=False, u_ref=ELEMENT_U_REF,
            turbulence=self.turbulence, Pr_t=inputs['turbulent_prandtl'],
            Sc_t=inputs['turbulent_prandtl'], inlet=self._inlet(r),
            outlet=dict(kind='extrapolate'),
            wall=dict(kind='noslip', T=self._wall_temperature()))
        G = (self.m_o2 + self.m_ch4) / (np.pi * ELEMENT_RADIUS_M ** 2)
        self.rho_scale = G / Z_THROAT
        self.energy_scale = self.rho_scale * 1.0e7

    @staticmethod
    def wall_radius(z):
        h = np.interp(z, [0, Z_CHAMBER, Z_THROAT, Z_END],
                      [12.0, 12.0, 4.8, 8.0]) * MM
        return np.sqrt(h * CHAMBER_SIDE_M / np.pi)

    def _mesh(self, nz, nr):
        nn = max(4, nz // 8)
        z = np.concatenate([geometric(nz - 2 * nn, Z_CHAMBER, 0.048 / nz),
                            np.linspace(Z_CHAMBER, Z_THROAT, nn + 1)[1:],
                            np.linspace(Z_THROAT, Z_END, nn + 1)[1:]])
        n1, n2 = nr * 3 // 16, nr // 12 + (nr % 12 > 0)
        n4 = nr - n1 - 2 * n2
        wall = _wall_clustered(n4, ELEMENT_RADIUS_M - R_CH4,
                               *ELEMENT_WALL_CELLS[nr])
        r = np.concatenate([np.linspace(0, R_O2, n1 + 1),
                            np.linspace(R_O2, R_POST, n2 + 1)[1:],
                            np.linspace(R_POST, R_CH4, n2 + 1)[1:],
                            (ELEMENT_RADIUS_M - wall[::-1])[1:]])
        return Mesh(z, r / ELEMENT_RADIUS_M, self.wall_radius(z)), r

    def _inlet(self, r):
        rm = 0.5 * (r[1:] + r[:-1])
        G = np.where(rm < R_O2, self.m_o2 / (np.pi * R_O2 ** 2), 0.0)
        G = np.where((rm > R_POST) & (rm < R_CH4),
                     self.m_ch4 / (np.pi * (R_CH4 ** 2 - R_POST ** 2)), G)
        core = rm < 0.5 * (R_O2 + R_POST)
        return dict(kind='mass_flux', G=G,
                    T=np.where(core, self.T_o2, self.T_ch4),
                    Y=np.where(core[:, None], self.ox_Y, self.fuel_Y))

    def _wall_temperature(self):
        d = self.test['duvar_sicakligi']
        return np.interp(self.mesh.zc[:, 0], d['z_yuzden_m'], d['T_K'])

    def equilibrium_peak(self):
        return max(self.gas.equilibrium(
            z * self.h_f + (1 - z) * self.h_o, self.P,
            z * self.fuel_Y + (1 - z) * self.ox_Y)[0]
            for z in np.linspace(0.6, 1.8, 25) * self.z_st)

    def start(self):
        """Oda genel karışımın yanmış gazıyla dolu; 1B nozul akışı."""
        from scipy.optimize import brentq
        z_all = self.m_ch4 / (self.m_o2 + self.m_ch4)
        T0, Y = self.gas.equilibrium(
            z_all * self.h_f + (1 - z_all) * self.h_o, self.P,
            z_all * self.fuel_Y + (1 - z_all) * self.ox_Y)
        c = self.gas.chemistry
        Y = np.ascontiguousarray(Y)
        R = c.gas_constant(Y)
        cp = c.cp(T0, Y)
        g, m = cp / (cp - R), self.mesh
        zc = m.zc[:, 0]
        wall = self.wall_radius(zc)
        area = (wall / self.wall_radius(Z_THROAT)) ** 2

        def ratio(M, a):
            return ((2 / (g + 1) * (1 + (g - 1) / 2 * M * M))
                    ** ((g + 1) / (2 * (g - 1))) / M - a)
        M = np.array([brentq(ratio, *((1e-3, 1.0) if z < Z_THROAT
                                      else (1.0, 5.0)),
                             args=(max(a, 1 + 1e-9),))
                      for a, z in zip(area, zc)])
        s = 1 + (g - 1) / 2 * M * M
        T, p = T0 / s, self.P / s ** (g / (g - 1))
        u = M * np.sqrt(g * R * T0 / s)
        shape = np.clip((wall[:, None] - m.rc) / (0.2 * ELEMENT_RADIUS_M),
                        1e-6, 1.0) ** (1.0 / 7.0)
        Tw = self._wall_temperature()[:, None]
        return self.state(np.repeat(p[:, None], m.nj, 1),
                          Tw + (T[:, None] - Tw) * shape, u[:, None] * shape, Y)

    def seed(self, path):
        """Aynı odanın kayıtlı alanından (başka ağ olabilir) aktarım."""
        with np.load(path) as f:
            k = {a: np.array(f[a]) for a in ('Z', 'R', 'p', 'T', 'uz', 'ur',
                                             'Y', 'mu_t')}
        source = Mesh(k['Z'][:, 0], k['R'][0] / k['R'][0, -1], k['R'][:, -1])
        return self.transfer({'mesh': source, 'primitives': k,
                              'mu_t': k['mu_t'], 'blowing': None})

    def before(self):
        pass

    def after(self, d):
        return None

    def mean_wall_heat(self, q):
        """Oda ortalaması: boğazdan −0,28 … −0,02 m (deneyle aynı pencere)."""
        x = np.linspace(-0.28, -0.02, 261)
        return float(np.mean(np.interp(x, self.mesh.zc[:, 0] - Z_THROAT, q)))


_CASE = {'hybrid_port': HybridPort, 'reference_element': ReferenceElement}


# ---------------------------------------------------------------------------
# Kapanışlar
# ---------------------------------------------------------------------------
def closures(case, d):
    """Sınır bütçesinden kütle, öğe ve enerji kapanışı (işaretli).

    Akılar dışa pozitiftir: giren = ``flux_in`` − ``flux_wall`` (üfleme),
    çıkan = ``flux_out``. Enerji açığı, yanmanın açığa çıkardığı ısıya
    (oluşum entalpilerinin farkı, 298,15 K) bölünür.
    """
    inlet, outlet, wall = (np.asarray(d[k], float)
                           for k in ('flux_in', 'flux_out', 'flux_wall'))
    out = {'mass': float((outlet[0] + wall[0]) / inlet[0] - 1.0)}
    A = case.gas.element_mass
    e_in, e_out, e_wall = (A @ f[4:] for f in (inlet, outlet, wall))
    supply = np.maximum(e_in, 0.0) + np.maximum(-e_wall, 0.0)
    worst, name = 0.0, None
    for k, element in enumerate(case.gas.elements):
        if supply[k] <= 1e-9 * supply.max():
            continue
        gap = float((e_out[k] + e_wall[k] - e_in[k]) / supply[k])
        if name is None or abs(gap) > abs(worst):
            worst, name = gap, element
    out.update(element=worst, element_name=name)
    released = float(case.gas.h_reference @ (inlet - outlet - wall)[4:])
    gap = float(outlet[3] + wall[3] - inlet[3])
    out.update(energy=gap / released if released > 0.0 else math.nan,
               heat_release_w=released)
    return out


def judge(history, minimum_steps):
    """Son dilimlerde bütün sınırlar kesintisiz tuttu mu → (bool, tablo)."""
    last = history[-1]
    span = [h for h in history
            if h['step'] >= last['step'] - 0.2 * (last['step']
                                                  - history[0]['step'])]
    heat = [h['wall_heat_w_m2'] for h in span]
    drift = ((max(heat) - min(heat)) / abs(heat[-1])
             if len(span) > 2 and heat[-1] else math.inf)
    held = history[-HOLD_SLICES:]
    table = {}
    for key, limit in LIMITS.items():
        if key == 'wall_heat_drift':
            value, met = drift, drift <= limit
        else:
            value = last[key]
            met = (len(held) == HOLD_SLICES
                   and all(abs(h[key]) <= limit for h in held))
        table[key] = {'value': float(value) if math.isfinite(value) else None,
                      'limit': limit, 'met': bool(met)}
    table['element']['element'] = last['element_name']
    gap = last.get('blowing_gap')
    if gap is not None:
        table['wall_balance'] = {'value': gap, 'limit': BLOWING_LIMIT,
                                 'met': bool(gap <= BLOWING_LIMIT)}
    ok = (last['step'] > minimum_steps and len(held) == HOLD_SLICES
          and all(row['met'] for row in table.values()))
    return ok, table


# ---------------------------------------------------------------------------
# Alan
# ---------------------------------------------------------------------------
def _rounded(a, digits):
    return np.round(np.asarray(a, float), digits).tolist()


def field_document(case, w, *, converged, final, step):
    """Hücre merkezli alanlar + düğüm koordinatları (z, R_duvar, η), JSON."""
    m, g = case.mesh, case.gas
    Y = np.asarray(w['Y'])
    fuel, ox = g.index(case.fuel_name), g.index(case.oxidizer_name)
    return {
        'schema': FIELD_SCHEMA, 'case': case.inputs['case'],
        'converged': bool(converged), 'final': bool(final), 'step': int(step),
        'frame': {'axis': '+z along the flow', 'origin': (
            'port inlet' if case.inputs['case'] == 'hybrid_port'
            else 'injector face'), 'length_unit': 'm'},
        'z_nodes_m': _rounded(m.z, 9),
        'wall_radius_nodes_m': _rounded(m.wall_radius, 9),
        'eta_nodes': _rounded(m.eta, 9),
        'temperature_k': _rounded(w['T'], 1),
        'fuel': _rounded(Y[..., fuel], 6),
        'oxidizer': _rounded(Y[..., ox], 6),
        'products': _rounded(Y[..., g.index('H2O')] + Y[..., g.index('CO2')], 6),
        'mixture_fraction': _rounded(case.mixture_fraction(Y), 6),
        'stoichiometric_mixture_fraction': float(case.z_st),
        'species': {'fuel': case.fuel_name, 'oxidizer': case.oxidizer_name,
                    'products': ['H2O', 'CO2']},
    }


def flame_line(case, Y):
    """Eksenel istasyon başına duvara en yakın Z = Z_st noktası: (z, r)."""
    Z, m, out = case.mixture_fraction(Y), case.mesh, []
    for i in range(m.ni):
        s = Z[i] - case.z_st
        k = np.flatnonzero(s[1:] * s[:-1] < 0)
        if not len(k):
            continue
        j = int(k[-1])
        t = s[j] / (s[j] - s[j + 1])
        out.append((float(m.zc[i, 0]),
                    float(m.rc[i, j] + t * (m.rc[i, j + 1] - m.rc[i, j])),
                    float(m.wall_c[i])))
    return out


def _write_atomic(path, document):
    partial = f'{path}.part'
    with open(partial, 'w', encoding='utf-8') as handle:
        json.dump(document, handle, allow_nan=False)
    os.replace(partial, path)


# ---------------------------------------------------------------------------
# Doğrulama kaydı
# ---------------------------------------------------------------------------
def _json(path):
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def experiment():
    """TUM tek eleman deney dosyası; yoksa ``None``."""
    return _json(_DATA / 'deney' / 'tum_tek_eleman.json')


#: Hüküm kaydı ürünün kullandığı türbülans modeliyle koşulmuştur.
VALIDATION_RECORD = 'tum_tek_eleman_sa.json'


def validation(case_name):
    """TUM kıyasının kayıtlı hükmü. Kayıt yoksa ``not_evaluated``."""
    record = _json(_DATA / 'sonuc' / VALIDATION_RECORD)
    status = {'sağlandı (sınırlı)': 'limited', 'sağlanmadı': 'failed'}.get(
        (record or {}).get('hukum'), 'not_evaluated')
    out = {'experiment': 'TUM single element, GCH4/GOX, 20 bar',
           'status': status, 'applies_to_case': case_name == 'reference_element',
           'record': f'data/cfd_reaktif/sonuc/{VALIDATION_RECORD}' if record
           else None, 'grid': None, 'heat_ratio': None, 'criteria_met': None,
           'criteria_total': None}
    if record and status != 'not_evaluated':
        rows = record.get('satirlar') or []
        run_ = (record.get('kosular') or {}).get('orta') or {}
        ratios = [v.get('F2') for v in (record.get('supurme') or {}).values()
                  if isinstance(v.get('F2'), (int, float))]
        out.update(criteria_met=sum(1 for r in rows if r.get('tuttu')),
                   criteria_total=len(rows),
                   grid=[run_.get('nz'), run_.get('nr')],
                   heat_ratio=[min(ratios), max(ratios)] if ratios else None)
    return out


def maturity(case_name, converged=True):
    """Ekran etiketi: ``limited_validation`` yalnız deneyi olan vakada (TUM), kayıtlı
    hüküm sınırlı sağlandıysa ve koşu yakınsadıysa; öteki her hâl ``preliminary``."""
    record = validation(case_name)
    return ('limited_validation' if converged and record['applies_to_case']
            and record['status'] == 'limited' else 'preliminary')


ASSUMPTIONS = {
    'hybrid_port': ('fuel_is_ethylene', 'oxidizer_enters_as_gas',
                    'blowing_from_wall_heat', 'spalart_allmaras',
                    'no_radiation', 'axisymmetric'),
    'reference_element': ('equal_area_circle', 'measured_wall_temperature',
                          'spalart_allmaras', 'no_radiation', 'axisymmetric'),
}
NOT_MODELLED = {
    'hybrid_port': ('turbulence_chemistry', 'soot', 'liquid_oxidizer',
                    'port_growth', 'inlet_turbulence'),
    'reference_element': ('turbulence_chemistry', 'soot', 'square_corners',
                          'spray'),
}


# ---------------------------------------------------------------------------
# Koşu
# ---------------------------------------------------------------------------
def _solve(case, start, *, budget_s, progress, field_path):
    """Dilim dilim ilerler; (U, RY, d, history, ok, tablo)."""
    U, RY = start
    history, step, clock = [], 0, time.monotonic()
    met_at = None                             # sınırların ilk tuttuğu adım
    while True:
        case.before()
        d = case.solver.steady(U, RY, case.slice_steps, **case.settings(step))
        U, RY, step = d['U'], d['rhoY'], step + int(d['steps'])
        case.pace(d)
        row = {'step': step,
               'residual': float(np.asarray(d['rho_residual'])[-1]),
               'wall_heat_w_m2': case.mean_wall_heat(
                   np.asarray(d['wall']['q_W_m2'])), **closures(case, d)}
        gap = case.after(d)
        if gap is not None:
            row['blowing_gap'] = gap
        history.append(row)
        ok, table = judge(history, case.ramp)
        if progress is not None:
            progress('solve', step, None, {
                'residual': row['residual'], 'mass': row['mass'],
                'element': row['element'], 'element_name': row['element_name'],
                'energy': row['energy'], 'elapsed_s': time.monotonic() - clock,
                'snapshot_step': step if field_path else None})
        out_of_time = time.monotonic() - clock > budget_s
        met_at = (met_at if met_at is not None else step) if ok else None
        settled = ok and (row['residual'] <= case.residual_target
                          or step - met_at >= SETTLE_STEPS)
        if field_path and not (settled or out_of_time):
            _write_atomic(field_path, field_document(
                case, case.solver.primitives(U, RY), converged=False,
                final=False, step=step))
        if settled or out_of_time:
            return U, RY, d, history, ok, table


def run(request, field_path=None, progress=None, time_budget_s=None,
        threads=THREADS):
    """Bir vakayı koşar ve yayımlanacak sözlüğü döndürür (JSON)."""
    begin = time.monotonic()
    try:
        inputs = parse(request)
        if progress is not None:
            progress('prepare')
        try:
            native = load('cfd')
        except NotAvailable as exc:
            raise RunRefused('native_core_' + exc.code, exc.reason_en, None,
                             {'tr': exc.reason_tr, 'en': exc.reason_en}) from exc
        if not hasattr(native, 'RxSolver'):
            raise RunRefused('native_core_outdated',
                             'The installed native core has no reacting-flow '
                             'solver.')
        name, level = inputs['case'], inputs['level']
        budget = float(time_budget_s or TIME_BUDGET_S[name][level])
        law = regression_law(request) if name == 'hybrid_port' else None
        base = {'schema': SCHEMA, 'case': name, 'level': level,
                'maturity': 'preliminary', 'inputs': inputs,
                'validation': validation(name),
                'mechanism': Gas(native, _CASE[name].mechanism).provenance(),
                'assumptions': list(ASSUMPTIONS[name]),
                'not_modelled': list(NOT_MODELLED[name]),
                'regression': {'published': False,
                               'reason_code': 'below_measured_law',
                               'motor_law': law}
                if name == 'hybrid_port' else None}
        failures = tuple(getattr(native, k) for k in (
            'RxNonPhysicalStateError', 'RxSpeciesError', 'RxChemistryError'))
    except RunRefused as exc:
        return {'schema': SCHEMA, 'status': 'rejected',
                'refused': {'code': exc.code, 'message': str(exc),
                            'field': exc.field, 'reasons': exc.reasons}}
    try:
        case = _CASE[name](native, inputs, level)
        case.solver.set_threads(threads)
        base['start'] = {'kind': 'analytic', 'record': None}
        U, RY, d, history, ok, table = _solve(
            case, case.start(), budget_s=budget, progress=progress,
            field_path=field_path)
    except failures as exc:
        return dict(base, status='failed', failure={
            'code': 'solver_diverged', 'message': str(exc)[:400]},
            closure=None, temperature=None, wall=None, flame=None,
            timing_s={'total': time.monotonic() - begin})
    return dict(base, **_answer(case, U, RY, d, history, ok, table, field_path),
                steps=history[-1]['step'],
                timing_s={'total': time.monotonic() - begin})


def _answer(case, U, RY, d, history, ok, table, field_path):
    w = case.solver.primitives(U, RY)
    m = case.mesh
    if field_path:
        _write_atomic(field_path, field_document(
            case, w, converged=ok, final=True, step=history[-1]['step']))
    keys = ('step', 'residual', 'mass', 'element', 'energy', 'wall_heat_w_m2')
    out = {'status': 'converged' if ok else 'not_converged', 'closure': table,
           'maturity': maturity(case.inputs['case'], ok),
           'grid': {'axial': m.ni, 'radial': m.nj, 'cells': m.ni * m.nj,
                    'first_cell_m': float(m.wall_radius[0]
                                          * (1.0 - m.eta[-2]))},
           'history': [[float(f'{h[k]:.4g}') for k in keys] for h in history],
           'history_columns': list(keys), 'residual': history[-1]['residual'],
           'temperature': None, 'wall': None, 'flame': None}
    if not ok:
        return out
    T = np.asarray(w['T'])
    i, j = np.unravel_index(int(np.argmax(T)), T.shape)
    line = flame_line(case, w['Y'])
    gap = np.array([rw - r for _, r, rw in line])
    out['temperature'] = {
        'peak_k': float(T[i, j]), 'peak_z_m': float(m.zc[i, j]),
        'peak_wall_distance_m': float(m.wall_c[i] - m.rc[i, j]),
        'equilibrium_peak_k': case.equilibrium_peak(),
        'equilibrium_basis': ('constant enthalpy and pressure, highest over the '
                              'mixture fraction, no heat loss'),
        'pressure_pa': case.P}
    q = np.asarray(d['wall']['q_W_m2'])
    out['wall'] = {
        'z_m': _rounded(m.zc[:, 0], 7), 'heat_flux_w_m2': _rounded(q, 1),
        'mean_heat_flux_w_m2': case.mean_wall_heat(q),
        'mean_window': ('whole port' if case.inputs['case'] == 'hybrid_port'
                        else 'throat -0.28 to -0.02 m'),
        'temperature_k': [float(np.min(d['wall']['T_K'])),
                          float(np.max(d['wall']['T_K']))]}
    if case.inputs['case'] == 'reference_element':
        t = case.test['duvar_isi_akisi']
        zt = np.array(t['z_bogazdan_m']) + Z_THROAT
        qt = np.array(t['q_MW_m2']) * 1.0e6
        x = np.linspace(-0.28, -0.02, 261) + Z_THROAT
        out['wall']['experiment'] = {
            'z_m': _rounded(zt, 5), 'heat_flux_w_m2': _rounded(qt, 0),
            'mean_ratio': case.mean_wall_heat(q)
            / float(np.mean(np.interp(x, zt, qt))),
            'source': case.test['kaynaklar']['TUM-08']}
    out['flame'] = {
        'stoichiometric_mixture_fraction': float(case.z_st),
        'z_m': [round(z, 7) for z, _, _ in line],
        'radius_m': [round(r, 9) for _, r, _ in line],
        'wall_distance_m': None if not len(gap) else {
            'first': round(float(gap[0]), 9), 'largest': round(float(gap.max()), 9),
            'middle': round(float(np.interp(0.5 * m.z[-1], [p[0] for p in line],
                                            gap)), 9)}}
    return out
