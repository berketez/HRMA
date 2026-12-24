"""Besleme hattı doğal frekansları — uzay çerçeve kiriş FE (V35 BESLEME).

M1: ``feed_route`` merkez çizgisi iki düğümlü, 12 serbestlikli
Euler-Bernoulli kiriş elemanlarına bölünür; tutarlı kütle matrisi, borunun
ve içindeki durgun sıvının kütlesi, vana gibi toplu kütleler.
``K·φ = ω²·M·φ`` yoğun çözücüyle çözülür.

M2: motorun gimbal ekseni etrafında tek serbestlikli rijit sallanması::

    f = (1/2π)·sqrt((n·k_a·r_a² + k_hat) / I_pivot)

Kabuller
--------
* Sıvı kütlesi bütün öteleme yönlerinde boruyla birlikte hareket eder (düz
  boruda eksenel yönde bu fazladır: frekansı düşürür); burulmada katılmaz.
* Kesme deformasyonu ve dönme ataleti yoktur: L/D küçük parçalarda yüksek
  modların frekansı olduğundan büyük çıkar.
* Dirsek ovalleşmesi eğilme rijitliğini k = 1,65/h kadar düşürür
  (h = t·R/r_ort²). Kaynak: Clark & Reissner (1951) asimptotu, B31.3 Ek D
  (KAYNAK DOĞRULANMADI: metinler açılamadı; sayı testte von Kármán'ın
  birinci yaklaşımıyla kıyaslanır). İç basıncın dirseği yeniden
  sertleştirmesi SAYILMAZ, bu yüzden dirsekli hatta frekans alttan
  kestirilir.
* Uçlar verilen desteklerle tutulur; motor ve gövde rijittir.

Matrisler: Przemieniecki, "Theory of Matrix Structural Analysis" (1968)
Böl. 5 ve 11 (KAYNAK DOĞRULANMADI: kitap açılamadı; matrisler kübik
Hermite alanından standart biçimleridir ve testte kapalı biçim kiriş,
çubuk ve mil frekanslarıyla doğrulanır).

Mod şeklinin büyüklüğü FİZİKSEL DEĞİLDİR (en büyük öteleme 1'e
ölçeklenir). Kullanıcıya görünen metinler İngilizcedir.
"""

import math
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.linalg import eigh, eigvalsh

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive,
                                         require_whole_number)
from hrma.analysis.feed_route import discretize_route, not_computed
from hrma.analysis.pipe_stress import bend_characteristic, pipe_section
from hrma.data.materials_db import get_material

__all__ = [
    'NOT_MODELLED',
    'SUPPORT_KINDS',
    'bend_flexibility_factor',
    'beam_matrices',
    'assemble_frame',
    'natural_modes',
    'analyze_line_modal',
    'rocking_frequency_hz',
]

#: Dirsek esneklik katsayısı k = 1,65/h.
BEND_FLEXIBILITY_COEFFICIENT = 1.65

#: Destek türü -> tutulan serbestlikler (u_x, u_y, u_z, θ_x, θ_y, θ_z).
SUPPORT_KINDS = {
    'fixed': (0, 1, 2, 3, 4, 5),
    'pinned': (0, 1, 2),
}

DEFAULT_MODE_COUNT = 6
#: Açınım boyu başına kiriş elemanı (sayısal ayar; ağ denetimi yayımlanır).
DEFAULT_ELEMENTS_PER_LINE = 60
DEFAULT_BEND_ELEMENTS = 8
#: Ölçeklenmiş K'nin en küçük/en büyük özdeğer oranı bunun altındaysa yapı
#: mekanizmadır (tekil K yuvarlamada ~1e-16 verir; 200 elemanlı tutulu hat
#: ~1e-9). Sayısal ayar.
SINGULAR_STIFFNESS_RATIO = 1e-13

NOT_MODELLED = {
    'flowing_fluid': (
        'Coriolis and centrifugal effects of the flowing fluid are NOT in '
        'the equations; the ratio of flow velocity to the divergence '
        'velocity of the longest straight leg is reported instead.'),
    'fluid_acoustics': (
        'Acoustic modes of the propellant column and pogo coupling are NOT '
        'modelled.'),
    'damping_and_response': (
        'Damping, forced response and dynamic stress are NOT modelled; mode '
        'shapes are normalised and carry no physical amplitude.'),
    'engine_modes': (
        'Thrust chamber and turbopump elastic modes are NOT modelled; the '
        'line ends are attached to rigid structure.'),
    'bend_pressure_stiffening': (
        'Pressure stiffening of the bends is NOT credited, so frequencies '
        'of a pressurised bent line are underestimated.'),
}


def bend_flexibility_factor(wall_thickness_m: float, bend_radius_m: float,
                            inner_diameter_m: float) -> float:
    """Dirsek eğilme esnekliği çarpanı k = 1,65/h, en az 1."""
    h = bend_characteristic(wall_thickness_m, bend_radius_m,
                            inner_diameter_m)
    return max(1.0, BEND_FLEXIBILITY_COEFFICIENT / h)


# ===========================================================================
# Eleman matrisleri
# ===========================================================================
def beam_matrices(length_m: float, *, e_a: float, g_j: float, e_i: float,
                  mass_per_length: float, polar_inertia_per_length: float):
    """Yerel eksende 12x12 rijitlik ve tutarlı kütle matrisi.

    Serbestlik sırası: (u, v, w, θx, θy, θz) düğüm 1, sonra düğüm 2; x
    eleman ekseni. Kesit dairesel olduğundan iki eğilme düzlemi aynıdır.
    """
    boy = require_positive(length_m, 'length_m', '[m]')
    k = np.zeros((12, 12))
    m = np.zeros((12, 12))
    # Eksenel ve burulma: doğrusal çubuk.
    for i, rijit, kutle in ((0, e_a, mass_per_length),
                            (3, g_j, polar_inertia_per_length)):
        ix = np.ix_((i, i + 6), (i, i + 6))
        k[ix] += rijit / boy * np.array([[1.0, -1.0], [-1.0, 1.0]])
        m[ix] += kutle * boy / 6.0 * np.array([[2.0, 1.0], [1.0, 2.0]])
    # Eğilme: kübik Hermite; ikinci düzlemde dönmenin işareti ters.
    kb = e_i / boy ** 3 * np.array([
        [12.0, 6.0 * boy, -12.0, 6.0 * boy],
        [6.0 * boy, 4.0 * boy ** 2, -6.0 * boy, 2.0 * boy ** 2],
        [-12.0, -6.0 * boy, 12.0, -6.0 * boy],
        [6.0 * boy, 2.0 * boy ** 2, -6.0 * boy, 4.0 * boy ** 2]])
    mb = mass_per_length * boy / 420.0 * np.array([
        [156.0, 22.0 * boy, 54.0, -13.0 * boy],
        [22.0 * boy, 4.0 * boy ** 2, 13.0 * boy, -3.0 * boy ** 2],
        [54.0, 13.0 * boy, 156.0, -22.0 * boy],
        [-13.0 * boy, -3.0 * boy ** 2, -22.0 * boy, 4.0 * boy ** 2]])
    for dof, isaret in (((1, 5, 7, 11), 1.0), ((2, 4, 8, 10), -1.0)):
        s = np.diag([1.0, isaret, 1.0, isaret])
        ix = np.ix_(dof, dof)
        k[ix] += s @ kb @ s
        m[ix] += s @ mb @ s
    return k, m


def _rotation(p1: np.ndarray, p2: np.ndarray) -> np.ndarray:
    x = (p2 - p1) / np.linalg.norm(p2 - p1)
    yardimci = np.eye(3)[int(np.argmin(np.abs(x)))]
    y = np.cross(yardimci, x)
    y /= np.linalg.norm(y)
    r = np.vstack([x, y, np.cross(x, y)])
    t = np.zeros((12, 12))
    for i in range(4):
        t[3 * i:3 * i + 3, 3 * i:3 * i + 3] = r
    return t


def assemble_frame(nodes_m: np.ndarray, *, e_modulus: float,
                   g_modulus: float, density: float, section: Dict,
                   fluid_density: float,
                   bend_factors: Sequence[float],
                   point_masses: Optional[Dict[int, float]] = None):
    """Genel eksende K ve M (yoğun, 6 serbestlik/düğüm)."""
    nodes = np.asarray(nodes_m, dtype=float)
    n_el = len(nodes) - 1
    if len(bend_factors) != n_el:
        raise ValueError('bend_factors needs one entry per element')
    m_b = (density * section['metal_area_m2']
           + fluid_density * section['flow_area_m2'])
    k_g = np.zeros((6 * len(nodes), 6 * len(nodes)))
    m_g = np.zeros_like(k_g)
    for i in range(n_el):
        k, m = beam_matrices(
            float(np.linalg.norm(nodes[i + 1] - nodes[i])),
            e_a=e_modulus * section['metal_area_m2'],
            g_j=g_modulus * section['torsion_constant_m4'],
            e_i=e_modulus * section['second_moment_m4'] / bend_factors[i],
            mass_per_length=m_b,
            polar_inertia_per_length=(density
                                      * section['torsion_constant_m4']))
        t = _rotation(nodes[i], nodes[i + 1])
        ix = slice(6 * i, 6 * i + 12)
        k_g[ix, ix] += t.T @ k @ t
        m_g[ix, ix] += t.T @ m @ t
    for dugum, kutle in (point_masses or {}).items():
        for j in range(3):
            m_g[6 * dugum + j, 6 * dugum + j] += kutle
    return k_g, m_g


def natural_modes(k_g: np.ndarray, m_g: np.ndarray,
                  fixed_dofs: Sequence[int], count: int):
    """En düşük ``count`` mod: (frekans [Hz], şekiller, serbestlikler).

    M·φ = μ·K·φ çözülür (μ = 1/ω²): aranan alçak modlar en büyük μ'lerdir
    ve yuvarlama hatası onlara göre ölçeklenir. K·φ = ω²·M·φ biçiminde hata
    en yüksek moda göre ölçeklenirdi. K tekilse (mekanizma)
    ``numpy.linalg.LinAlgError``.
    """
    serbest = np.setdiff1d(np.arange(len(k_g)), np.asarray(fixed_dofs, int))
    n = min(int(count), len(serbest))
    ix = np.ix_(serbest, serbest)
    # Öteleme ve dönme satırları aynı büyüklüğe getirilir (koşullanma).
    d = 1.0 / np.sqrt(np.diag(k_g)[serbest])
    olcek = np.outer(d, d)
    son = len(serbest) - 1
    k_s = k_g[ix] * olcek
    oz = eigvalsh(k_s)
    if oz[0] <= SINGULAR_STIFFNESS_RATIO * oz[-1]:
        raise np.linalg.LinAlgError('the restrained structure is a mechanism')
    mu, psi = eigh(m_g[ix] * olcek, k_s, subset_by_index=[son - n + 1, son])
    mu, psi = mu[::-1], psi[:, ::-1]
    tam = np.zeros((len(k_g), n))
    tam[serbest] = d[:, None] * psi / np.sqrt(mu)
    return 1.0 / (2.0 * math.pi * np.sqrt(mu)), tam, serbest


# ===========================================================================
# Hat düzeyi
# ===========================================================================
def _solve(route, el_boy, istasyonlar, kesit, e, g, rho, rho_f, k_dirsek,
           kutleler, destekler, sayi, bukme_el):
    ag = discretize_route(route, max_element_m=el_boy,
                          stations_m=istasyonlar, bend_elements=bukme_el)
    s = ag['s_m']

    def dugum(s_m):
        return int(np.argmin(np.abs(s - s_m)))

    tutulan = set()
    for d in destekler:
        tutulan.update(6 * dugum(d['s_m']) + j
                       for j in SUPPORT_KINDS[d['kind']])
    noktasal: Dict[int, float] = {}
    for q in kutleler:
        i = dugum(q['s_m'])
        noktasal[i] = noktasal.get(i, 0.0) + q['mass_kg']
    k_g, m_g = assemble_frame(
        ag['nodes_m'], e_modulus=e, g_modulus=g, density=rho, section=kesit,
        fluid_density=rho_f, point_masses=noktasal,
        bend_factors=[k_dirsek if t == 'bend' else 1.0
                      for t in ag['element_kind']])
    f, phi, _ = natural_modes(k_g, m_g, sorted(tutulan), sayi)
    return ag, k_g, m_g, f, phi


def analyze_line_modal(*, route: Optional[Dict] = None,
                       inner_diameter_m: Optional[float] = None,
                       wall_thickness_m: Optional[float] = None,
                       material: Optional[str] = None,
                       fluid_density_kg_m3: Optional[float] = None,
                       point_masses: Sequence[Dict] = (),
                       supports: Optional[Sequence[Dict]] = None,
                       include_bend_flexibility: bool = True,
                       excitations_hz: Optional[Dict[str, float]] = None,
                       required_separation: Optional[float] = None,
                       flow_velocity_m_s: Optional[float] = None,
                       pressure_bar: Optional[float] = None,
                       mode_count: int = DEFAULT_MODE_COUNT,
                       elements_per_line: int = DEFAULT_ELEMENTS_PER_LINE,
                       bend_elements: int = DEFAULT_BEND_ELEMENTS) -> Dict:
    """Sıvı dolu hattın ilk modları ve uyarma frekanslarına uzaklığı.

    ``point_masses``: ``{'s_m', 'mass_kg', 'name'}`` kayıtları (vana kütlesi
    kullanıcı girdisidir; verilmezse sıfırdır ve bu yazılır).
    ``supports``: ``{'s_m', 'kind'}`` kayıtları; verilmezse güzergâhın iki
    ankastre ucu. ``required_separation`` verilmezse frekans ayrımı için
    HÜKÜM verilmez, yalnız oran yayımlanır: ölçüt için kaynak bulunamadı.
    """
    eksik = [ad for ad, v in (
        ('route', route), ('inner_diameter_m', inner_diameter_m),
        ('wall_thickness_m', wall_thickness_m), ('material', material),
        ('fluid_density_kg_m3', fluid_density_kg_m3)) if v is None]
    if eksik:
        return not_computed('the line modes need a route, a pipe section, a '
                            'material and the fluid density', eksik)
    if route.get('status') != 'computed':
        return not_computed('the route was not computed: '
                            f"{route.get('reason')}", ['route'])
    try:
        mal = get_material(material)
    except KeyError as exc:
        return not_computed(str(exc), ['material'])
    kesit = pipe_section(inner_diameter_m, wall_thickness_m)
    rho_f = require_non_negative(fluid_density_kg_m3, 'fluid_density_kg_m3',
                                 '[kg/m^3]')
    sayi = require_whole_number(mode_count, 'mode_count', '[-]')
    n_el = require_whole_number(elements_per_line, 'elements_per_line',
                                '[-]')
    if sayi < 1 or n_el < 2:
        raise ValueError('mode_count must be >= 1 and elements_per_line >= 2')
    boy = route['length_m']
    destekler = [dict(d) for d in (route['support_points']
                                   if supports is None else supports)]
    kutleler = [dict(q) for q in point_masses]
    for d in destekler:
        if d.get('kind') not in SUPPORT_KINDS:
            raise ValueError('support kind must be one of '
                             f'{sorted(SUPPORT_KINDS)}')
    for q in destekler + kutleler:
        if require_non_negative(q.get('s_m'), 's_m', '[m]') > boy * (
                1.0 + 1e-9):
            raise ValueError('a support or mass lies beyond the line length')
    for q in kutleler:
        q['mass_kg'] = require_positive(q.get('mass_kg'), 'mass_kg', '[kg]')
    e = float(mal['elastic_modulus'])
    g = e / (2.0 * (1.0 + float(mal['poisson_ratio'])))
    rho = float(mal['density'])
    k_dirsek = 1.0
    if include_bend_flexibility and route['elbow_count']:
        k_dirsek = bend_flexibility_factor(
            wall_thickness_m, route['bend_radius_m'], inner_diameter_m)
    ist = [q['s_m'] for q in destekler + kutleler]
    ortak = (ist, kesit, e, g, rho, rho_f, k_dirsek, kutleler, destekler,
             sayi, bend_elements)
    try:
        ag, k_g, m_g, f, phi = _solve(route, boy / n_el, *ortak)
        f_kaba = _solve(route, 2.0 * boy / n_el, *ortak)[3]
    except np.linalg.LinAlgError:
        return not_computed('the line is a mechanism with these supports',
                            ['supports'])

    toplam = np.array([
        r @ m_g @ r for r in (np.tile(np.eye(6)[j], len(ag['nodes_m']))
                              for j in range(3))])
    modlar = []
    for i in range(len(f)):
        u = phi[:, i].reshape(-1, 6)[:, :3]
        genlik = np.linalg.norm(u, axis=1)
        tepe = int(np.argmax(genlik))
        carpan = [float(np.tile(np.eye(6)[j], len(u)) @ m_g @ phi[:, i])
                  for j in range(3)]
        # Baskın yön: mod şeklindeki yer değiştirme karelerinin payı.
        pay = (u ** 2).sum(axis=0) / (u ** 2).sum()
        modlar.append({
            'mode': i + 1,
            'frequency_hz': float(f[i]),
            'shape': (u / genlik[tepe]).tolist(),
            'displacement_share_xyz': pay.tolist(),
            'effective_mass_fraction_xyz': [
                float(c * c / t) for c, t in zip(carpan, toplam)],
            'max_displacement_s_m': float(ag['s_m'][tepe]),
            'coarse_mesh_change': (
                float((f_kaba[i] - f[i]) / f[i]) if i < len(f_kaba)
                else None),
        })
    m_boy = (rho * kesit['metal_area_m2'] + rho_f * kesit['flow_area_m2'])
    return {
        'status': 'computed',
        'modes': modlar,
        'nodes_m': ag['nodes_m'].tolist(),
        'node_s_m': ag['s_m'].tolist(),
        'shape_note': ('mode shapes are normalised to a largest translation '
                       'of 1; the amplitude has no physical meaning'),
        'mesh': {'elements': len(ag['element_kind']),
                 'degrees_of_freedom': 6 * len(ag['nodes_m'])},
        'line_mass_kg_m': m_boy,
        'point_masses': kutleler,
        'supports': destekler,
        'bend_flexibility_factor': k_dirsek,
        'excitation_check': _excitation_check(f, excitations_hz,
                                              required_separation),
        'neglected_effects': _neglected(route, kesit, e, rho_f,
                                        flow_velocity_m_s, pressure_bar),
        'warnings': ([] if kutleler else [
            'no valve or fitting mass was supplied: only the pipe and the '
            'fluid are included, so the real frequencies are lower']),
        'not_modelled': dict(NOT_MODELLED),
    }


def _excitation_check(f, excitations_hz, required_separation) -> Dict:
    if not excitations_hz:
        return {'status': 'not_evaluated',
                'reason': 'no excitation frequency was supplied',
                'missing_inputs': ['excitations_hz']}
    esik = (None if required_separation is None
            else require_positive(required_separation,
                                  'required_separation', '[-]'))
    satirlar = []
    for ad, deger in excitations_hz.items():
        if deger is None:
            satirlar.append({'source': ad, 'status': 'not_evaluated',
                             'reason': 'this frequency is not published'})
            continue
        fe = require_positive(deger, f'excitations_hz[{ad}]', '[Hz]')
        ayrim = np.abs(f / fe - 1.0)
        i = int(np.argmin(ayrim))
        satirlar.append({
            'source': ad, 'frequency_hz': fe, 'nearest_mode': i + 1,
            'nearest_mode_hz': float(f[i]), 'separation': float(ayrim[i]),
            'status': ('ratio_only' if esik is None else
                       'separated' if ayrim[i] >= esik else 'too_close')})
    return {
        'status': 'evaluated', 'required_separation': esik,
        'rows': satirlar,
        'note': ('separation = |f_mode/f_excitation - 1| for the modes '
                 'listed. No verdict is given unless the caller supplies a '
                 'required separation: no sourced criterion was found '
                 '(NASA SP-8123 gives none).'),
    }


def _neglected(route, kesit, e, rho_f, hiz, basinc) -> Dict:
    """Akış ve basıncın kiriş üstündeki ihmal edilen etkisinin büyüklüğü.

    En uzun düz parça iki ucu ankastre kiriş sayılır: burkulma yükü
    P_cr = 4π²·E·I/l², ıraksama hızı v_cr = (2π/l)·sqrt(E·I/(ρ_f·A_i)).
    """
    boy = max(route['straight_lengths_m'])
    if boy <= 0.0:
        return {'status': 'not_evaluated',
                'reason': 'the line has no straight leg'}
    p_cr = 4.0 * math.pi ** 2 * e * kesit['second_moment_m4'] / boy ** 2
    a_i = kesit['flow_area_m2']
    out = {'status': 'evaluated', 'longest_straight_leg_m': boy,
           'flow_velocity_to_divergence': None,
           'pressure_thrust_to_buckling_load': None}
    if hiz is not None and rho_f > 0.0:
        out['flow_velocity_to_divergence'] = require_non_negative(
            hiz, 'flow_velocity_m_s', '[m/s]') / math.sqrt(
                p_cr / (rho_f * a_i))
    if basinc is not None:
        out['pressure_thrust_to_buckling_load'] = require_non_negative(
            basinc, 'pressure_bar', '[bar]') * 1e5 * a_i / p_cr
    out['_basis'] = ('longest straight leg treated as a clamped-clamped '
                     'beam; both effects lower the frequency by roughly '
                     '1 - sqrt(1 - ratio), with the ratio squared for the '
                     'velocity')
    return out


# ===========================================================================
# M2 — motorun rijit gövde sallanması
# ===========================================================================
def rocking_frequency_hz(*, actuator_stiffness_N_m: Optional[float] = None,
                         actuator_arm_m: Optional[float] = None,
                         pivot_inertia_kg_m2: Optional[float] = None,
                         duct_torsional_stiffness_N_m_rad: float = 0.0,
                         actuators_per_axis: int = 1) -> Dict:
    """Motorun gimbal ekseni etrafındaki sallanma frekansı."""
    eksik = [ad for ad, v in (
        ('actuator_stiffness_N_m', actuator_stiffness_N_m),
        ('actuator_arm_m', actuator_arm_m),
        ('pivot_inertia_kg_m2', pivot_inertia_kg_m2)) if v is None]
    if eksik:
        return not_computed('the rocking mode needs the actuator stiffness, '
                            'its arm and the engine inertia about the pivot',
                            eksik)
    n = require_whole_number(actuators_per_axis, 'actuators_per_axis', '[-]')
    if n < 1:
        raise ValueError('actuators_per_axis must be at least 1')
    k = (n * require_positive(actuator_stiffness_N_m,
                              'actuator_stiffness_N_m', '[N/m]')
         * require_positive(actuator_arm_m, 'actuator_arm_m', '[m]') ** 2
         + require_non_negative(duct_torsional_stiffness_N_m_rad,
                                'duct_torsional_stiffness_N_m_rad',
                                '[N.m/rad]'))
    i_p = require_positive(pivot_inertia_kg_m2, 'pivot_inertia_kg_m2',
                           '[kg.m^2]')
    return {
        'status': 'computed',
        'rocking_mode_hz': math.sqrt(k / i_p) / (2.0 * math.pi),
        'rotational_stiffness_N_m_rad': k,
        '_basis': ('single rigid-body degree of freedom about the gimbal '
                   'axis; vehicle structure, actuator fluid compressibility '
                   'and bearing friction are not included'),
    }
