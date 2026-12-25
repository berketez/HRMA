"""Soğutma kanallı astarın ateşleme çevrimi (V310 / A8 ASTAR ÖMRÜ, karar K11).

Kesit ``cases_channel_wall`` ile AYNIDIR (yarım adım, kanal tabanında ρ
filetosu, astar + dış kabuk); çözücü ``plasticity3d`` (genelleştirilmiş
düzlem birim uzama, 6 düğümlü üçgen, J2 kinematik pekleşme).

ÇEVRİM: soğuk (T_soğuk, basınçsız) → soğutma başı → ateşleme rampası → tam
yük → kapanış rampası → soğutucu akarken soğuma → soğuk. Sıcaklık alanı
zamana bağlı ısı iletimiyle çözülür (örtük Euler; k(T), ρc(T)); ince sıcak
astar ile yavaş ısınan dış kabuk arasındaki geçici fark birim uzama
aralığını belirler. Mekanik yol sıcaklık anlarını sırayla izler.

GİRDİ OLARAK KALANLAR (motor yanıtında yok): ateşleme rampası, kapanış
süresi, soğutucunun gazdan önce/sonra akma süresi, köşe yarıçapı.
MODELLENMEYEN: sünme ve gevşeme, boyuna eğrilik, kaplama, kabarma/pürüzlenme
ile ısı akısı artışı, malzemenin çevrimle değişmesi (oturmuş eğri kullanılır).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Optional

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from hrma.fea3d.cases_channel_wall import CaseError, ChannelWallCase, _kesit
from hrma.fea3d.plasticity3d import (LoadPoint, SectionModel, _sekil,
                                     equivalent_strain_range, nodal_average,
                                     solve_path, tri6_mesh)

__all__ = ['FiringCycle', 'LinerSection', 'section_from_case', 'solve_cycles',
           'steady_temperature', 'cycle_temperatures']

#: Isı iletiminin zaman adımı sayıları (HRMA seçimi; K7 yakınsama ölçümü
#: docs/scofield/raw/OH/V310/astar-omru): faz başına geometrik artan adım.
N_STEPS = {'prechill': 6, 'ramp': 4, 'start': 14, 'shutdown': 4,
           'cooldown': 12}
#: Kaydedilen (mekanik) her adım ısıl çözümde bu kadar alt adıma bölünür:
#: örtük Euler'in zaman hatası mekanik çözümü pahalılaştırmadan düşer.
THERMAL_SUBSTEPS = 6
PICARD_ITERS = 12
PICARD_TOL_K = 0.05


@dataclass(frozen=True)
class FiringCycle:
    """Çevrim tanımı [s, K]. ``steady`` True → tam yük fazının sonunda
    kararlı sıcaklık alanı kullanılır (yanma süresi ısıl süreden uzun)."""
    T_cold_K: float
    ramp_s: float
    burn_s: float
    shutdown_s: float
    cooldown_s: float
    T_coolant_cold_K: float
    p_coolant_cold_pa: float = 0.0
    p_gas_cold_pa: float = 0.0
    h_coolant_cold_w_m2k: Optional[float] = None
    prechill_s: float = 0.0
    steady: bool = True
    #: Çevrimin bittiği hâl: ``'rest'`` düzgün T_soğuk, basınçsız (oda);
    #: ``'coolant'`` soğutucu akarken (art arda ateşlenen silindir).
    end: str = 'rest'
    #: Film katsayısının oda basıncına bağlılığı h ∝ p^0,8 (Bartz üssü).
    h_exponent: float = 0.8
    #: Soğutucu filmi yerel duvar sıcaklığına bağlı: h = h_b·(T_w/T_b)^−n.
    #: 0 → çevre boyunca sabit (RP-1; programın hesabı). Sıvı hidrojende
    #: n = 0,55 (Taylor, NASA TN D-4332, 1968 sınıfı bağıntı): soğuk dış
    #: kabuk ve kaburga, sıcak kanal tabanından birkaç kat iyi soğur.
    coolant_wall_exponent: float = 0.0


@dataclass
class LinerSection:
    case: ChannelWallCase
    model: SectionModel
    edges: dict
    therm: dict = field(default_factory=dict)
    probes: dict = field(default_factory=dict)


def _tablo_al(t, T):
    t = np.asarray(t, float)
    if t.ndim == 0:
        return np.full(np.shape(T), float(t))
    return np.interp(T, t[:, 0], t[:, 1])


def section_from_case(c: ChannelWallCase, materials: dict, h: float = 0.35e-3,
                      h_fillet: float = None, seed: int = 0) -> LinerSection:
    """``materials``: {'LINER': {...}, 'CLOSEOUT': {...}} — her biri
    ``{'table': ElastoPlasticTable, 'k': tablo, 'rho_c': [(T, ρc)]}``."""
    pm, t1, _ = _kesit(c, h, h_fillet, True, seed)
    X, T6, ken = tri6_mesh(pm)
    rg, rb, rt, ro = c.radii
    be = c.beta
    mr = X[T6[:, :3]].mean(axis=1)
    bol = np.where(np.hypot(mr[:, 0], mr[:, 1]) > rt, 'CLOSEOUT', 'LINER')
    say = lambda t: np.unique(ken[t])                       # noqa: E731
    m = SectionModel(X, T6, ken, {k: v['table'] for k, v in materials.items()},
                     bol, mirrors=[(say('SYMB'), (-math.sin(be),
                                                  math.cos(be)))],
                     fixed=[(say('SYM0'), 1)])
    s = LinerSection(c, m, ken)
    s.therm = {k: {'k': v['k'], 'rho_c': v['rho_c']}
               for k, v in materials.items()}
    r = np.hypot(X[:, 0], X[:, 1])
    ilk = lambda q: int(np.argmin(q))                       # noqa: E731
    w2, rho = c.w_channel_m / 2, c.corner_radius_m
    cf = np.array([math.sqrt((rb + rho)**2 - (w2 - rho)**2), w2 - rho])
    s.probes = {
        'mid_gas': ilk(np.hypot(X[:, 0] - rg, X[:, 1])),
        'mid_channel': ilk(np.hypot(X[:, 0] - rb, X[:, 1])),
        'land_gas': ilk(np.hypot(X[:, 0] - rg * math.cos(be),
                                 X[:, 1] - rg * math.sin(be))),
        'root_tangent': np.asarray(t1), 'fillet_center': cf}
    g = m.xg - cf
    # Köşe bölgesi: fileto merkezine 2ρ'dan yakın Gauss noktaları (yerel
    # yığılma; köşe yarıçapı programda olmadığından hükme girmez).
    s.probes['corner'] = np.hypot(g[..., 0], g[..., 1]) < 2.0 * rho
    s.probes['liner'] = np.broadcast_to((bol == 'LINER')[:, None],
                                        s.probes['corner'].shape)
    th = np.arctan2(m.xg[..., 1], m.xg[..., 0])
    rr = np.hypot(m.xg[..., 0], m.xg[..., 1])
    s.probes['ligament'] = (s.probes['liner'] & (rr < rb)
                            & (rr * np.sin(th) < w2) & ~s.probes['corner'])
    s.probes['node_r'] = r
    return s


# ---------------------------------------------------------------------------
# Isı iletimi (aynı ağ, 6 düğümlü üçgen)
# ---------------------------------------------------------------------------
def _film(X, ken, h=None):
    """Kenar matrisi ve yükü (3 noktalı Gauss); ``h`` (kenar sayısı,)
    göreli film katsayısı (yoksa 1)."""
    gx, gw = np.polynomial.legendre.leggauss(3)
    N = np.stack([gx * (gx - 1) / 2, gx * (gx + 1) / 2, 1 - gx**2], 1)
    dN = np.stack([gx - 0.5, gx + 0.5, -2 * gx], 1)
    n = X.shape[0]
    x = X[ken]
    J = np.linalg.norm(np.einsum('qa,eai->eqi', dN, x), axis=2) * gw
    if h is not None:
        J = J * h[:, None]
    M = np.einsum('eq,qa,qb->eab', J, N, N)
    I = np.repeat(ken, 3, axis=1).ravel()
    K = np.tile(ken, (1, 3)).ravel()
    A = sp.csr_matrix((M.ravel(), (I, K)), shape=(n, n))
    return A, np.asarray(A.sum(axis=1)).ravel()


_G6 = None


def _altili():
    """6 noktalı (derece 4) üçgen kuralı — kütle matrisi için (Dunavant)."""
    global _G6
    if _G6 is None:
        a, b = 0.445948490915965, 0.091576213509771
        wa, wb = 0.223381589678011, 0.109951743655322
        L = np.array([[1 - 2 * a, a, a], [a, 1 - 2 * a, a], [a, a, 1 - 2 * a],
                      [1 - 2 * b, b, b], [b, 1 - 2 * b, b], [b, b, 1 - 2 * b]])
        _G6 = L, np.array([wa] * 3 + [wb] * 3)
    return _G6


class _Isi:
    def __init__(self, s: LinerSection, wall_exponent=0.0):
        m = s.model
        self.s, self.m, self.n_w = s, m, float(wall_exponent)
        L, w = _altili()
        self.N, dN = _sekil(L)
        J = np.einsum('qia,maj->mqij', dN, m.X[m.T6])
        det = J[..., 0, 0] * J[..., 1, 1] - J[..., 0, 1] * J[..., 1, 0]
        inv = np.empty_like(J)
        inv[..., 0, 0] = J[..., 1, 1] / det
        inv[..., 1, 1] = J[..., 0, 0] / det
        inv[..., 0, 1] = -J[..., 0, 1] / det
        inv[..., 1, 0] = -J[..., 1, 0] / det
        self.dN = np.einsum('mqij,qja->mqia', inv, dN)
        self.w = 0.5 * det * w
        self.I = np.repeat(m.T6, 6, axis=1).ravel()
        self.J = np.tile(m.T6, (1, 6)).ravel()
        self.gas = _film(m.X, s.edges['GAS'])
        self.cool = _film(m.X, s.edges['CHANNEL'])

    def _al(self, ad, T):
        Tg = np.einsum('qa,ma->mq', self.N, T[self.m.T6])
        out = np.empty_like(Tg)
        for k, e in self.m.grup.items():
            out[e] = _tablo_al(self.s.therm[k][ad], Tg[e])
        return out

    def matrisler(self, T, kutle):
        n = self.m.n
        k = self._al('k', T) * self.w
        K = np.einsum('mq,mqia,mqib->mab', k, self.dN, self.dN)
        A = sp.csr_matrix((K.ravel(), (self.I, self.J)), shape=(n, n))
        if not kutle:
            return A, None
        c = self._al('rho_c', T) * self.w
        C = np.einsum('mq,qa,qb->mab', c, self.N, self.N)
        return A, sp.csr_matrix((C.ravel(), (self.I, self.J)), shape=(n, n))

    def adim(self, T0, dt, hg, Tg, hc, Tc):
        """Örtük Euler adımı (dt None → kararlı hâl); özellikler Picard."""
        T = T0.copy()
        tavan = PICARD_ITERS * (5 if self.n_w else 1)
        for _ in range(tavan):
            cool = self.cool
            if self.n_w:
                ken = self.s.edges['CHANNEL']
                Tw = np.maximum(T[ken] @ np.array([1, 1, 4.0]) / 6.0, Tc)
                cool = _film(self.m.X, ken, (Tw / Tc) ** -self.n_w)
            F = hg * Tg * self.gas[1] + hc * Tc * cool[1]
            A_f = hg * self.gas[0] + hc * cool[0]
            K, C = self.matrisler(T, dt is not None)
            A, b = K + A_f, F
            if dt is not None:
                A, b = A + C / dt, b + C @ T0 / dt
            y = splu(A.tocsc()).solve(b)
            d = float(np.max(np.abs(y - T)))
            # Sıcaklığa bağlı film Picard'ı salındırır: yarı gevşetme.
            T = 0.5 * (T + y) if self.n_w and d > 1.0 else y
            if d < PICARD_TOL_K:
                return T
        if d > 1.0:
            raise CaseError(f'ısıl adım yakınsamadı (ΔT = {d:.2g} K)')
        return T


def steady_temperature(s: LinerSection, T_guess=600.0,
                       coolant_wall_exponent=0.0) -> np.ndarray:
    c = s.case
    return _Isi(s, coolant_wall_exponent).adim(
        np.full(s.model.n, float(T_guess)), None, c.h_gas_w_m2k, c.T_aw_K,
        c.h_coolant_w_m2k, c.T_coolant_K)


def _geo(toplam, n, ilk):
    """``n`` artan adım: ilki ``ilk``, toplamı ``toplam`` (geometrik)."""
    if n * ilk >= toplam:
        return np.full(n, toplam / n)
    lo, hi = 1.0, 1e3
    for _ in range(200):
        q = 0.5 * (lo + hi)
        t = ilk * ((q**n - 1) / (q - 1) if q > 1 + 1e-12 else n)
        lo, hi = (q, hi) if t < toplam else (lo, q)
    d = ilk * q ** np.arange(n)
    return d * toplam / d.sum()


def cycle_temperatures(s: LinerSection, cy: FiringCycle, T_init=None,
                       refine: int = 1, substeps: int = None) -> list:
    """Bir çevrimin (ad, zaman, T alanı, p_gaz, p_soğutucu) anları."""
    alt = THERMAL_SUBSTEPS if substeps is None else int(substeps)
    c, q = s.case, _Isi(s, cy.coolant_wall_exponent)
    hc1, hc0 = c.h_coolant_w_m2k, cy.h_coolant_cold_w_m2k
    hc0 = hc1 if hc0 is None else hc0
    T = np.full(s.model.n, float(cy.T_cold_K)) if T_init is None \
        else np.array(T_init, float)
    out, t = [], 0.0
    n = {k: v * refine for k, v in N_STEPS.items()}

    def yaz(ad, yuk):
        pg = cy.p_gas_cold_pa + yuk * (c.p_gas_pa - cy.p_gas_cold_pa)
        pc = cy.p_coolant_cold_pa + yuk * (c.p_coolant_pa
                                           - cy.p_coolant_cold_pa)
        out.append((ad, t, T.copy(), pg, pc))

    def ilerle(dt, y1, y0=None):
        """dt kadar ilerle; yük y0'dan y1'e doğrusal (y0 yoksa sabit)."""
        y0 = y1 if y0 is None else y0
        A = T
        for j in range(alt):
            y = y0 + (y1 - y0) * (j + 1) / alt
            g = max(y, 0.0) ** cy.h_exponent
            Tc = cy.T_coolant_cold_K + y * (c.T_coolant_K
                                            - cy.T_coolant_cold_K)
            A = q.adim(A, dt / alt, c.h_gas_w_m2k * g, c.T_aw_K,
                       hc0 + y * (hc1 - hc0), Tc)
        return A

    if cy.prechill_s > 0:
        for dt in _geo(cy.prechill_s, n['prechill'], cy.prechill_s / 60):
            T, t = ilerle(dt, 0.0), t + dt
        yaz('coolant_on', 0.0)
    for k in range(n['ramp']):
        dt = cy.ramp_s / n['ramp']
        T, t = ilerle(dt, (k + 1) / n['ramp'], k / n['ramp']), t + dt
        yaz('ramp', (k + 1) / n['ramp'])
    kal = cy.burn_s - cy.ramp_s
    if kal <= 0:
        raise CaseError('yanma süresi rampadan uzun olmalı')
    # Kararlı hâl kullanılacaksa geçici rejim en çok 20 s izlenir.
    sur = min(kal, 20.0) if cy.steady else kal
    for dt in _geo(sur, n['start'], min(cy.ramp_s / n['ramp'], sur / 40)):
        T, t = ilerle(dt, 1.0), t + dt
        yaz('start', 1.0)
    if cy.steady:
        T = q.adim(T, None, c.h_gas_w_m2k, c.T_aw_K, hc1, c.T_coolant_K)
        t = max(t, cy.burn_s)
        yaz('steady', 1.0)
    for k in range(n['shutdown']):
        dt = cy.shutdown_s / n['shutdown']
        y = 1.0 - (k + 1) / n['shutdown']
        T, t = ilerle(dt, y, y + 1.0 / n['shutdown']), t + dt
        yaz('shutdown', y)
    for dt in _geo(cy.cooldown_s, n['cooldown'], cy.shutdown_s
                   / n['shutdown']):
        T, t = ilerle(dt, 0.0), t + dt
        yaz('cooldown', 0.0)
    if cy.end == 'rest':
        T = np.full(s.model.n, float(cy.T_cold_K))
        t += 1.0
        out.append(('rest', t, T.copy(), 0.0, 0.0))
    return out


# ---------------------------------------------------------------------------
# Çevrimli çözüm ve okuma
# ---------------------------------------------------------------------------
def solve_cycles(s: LinerSection, cy: FiringCycle, n_cycles: int = 3,
                 temps: list = None, T_init_K: float = None,
                 T_stress_free_K: float = 293.15, refine: int = 1) -> dict:
    """``n_cycles`` ateşleme. ``temps`` verilirse ısıl çözüm atlanır (aynı ağ
    ve aynı ısıl özellik: yalnız akma tablosu değişen koşular paylaşır).

    Dönüş ``cycles``: çevrim başına Δε_eş alanı (Gauss) ve okumalar;
    ``state``, ``temps``, ``summary``."""
    c, m = s.case, s.model
    if temps is None:
        T0 = None if T_init_K is None else np.full(m.n, float(T_init_K))
        temps = cycle_temperatures(s, cy, T0, refine)
        if cy.end == 'coolant':              # periyodik ısıl hâl: bir tur daha
            temps = cycle_temperatures(s, cy, temps[-1][2], refine)
    F = c.axial_force_n / (2.0 * c.n_channels)
    yol = []
    if cy.end == 'coolant':
        yol.append(LoadPoint('chill', temps[-1][2], {
            'GAS': temps[-1][3], 'CHANNEL': temps[-1][4]}, 0.0, 0.0))
    tur = temps[-1][1]
    for k in range(n_cycles):
        for ad, t, T, pg, pc in temps:
            y = (pg - cy.p_gas_cold_pa) / (c.p_gas_pa - cy.p_gas_cold_pa) \
                if ad != 'rest' else 0.0
            yol.append(LoadPoint(ad, T, {'GAS': pg, 'CHANNEL': pc}, F * y,
                                 k * tur + t))
    st = solve_path(m, yol, LoadPoint('initial', T_stress_free_K,
                                      {'GAS': 0.0, 'CHANNEL': 0.0}))
    bas = 1 if cy.end == 'coolant' else 0
    nt = len(temps)
    E, nu = np.empty((m.m, 3)), np.empty((m.m, 3))
    out = []
    for k in range(n_cycles):
        # Çevrimin anları + bir önceki soğuk hâl (aralığın öteki ucu)
        i0, i1 = bas + k * nt, bas + (k + 1) * nt
        ix = list(range(i0, i1))
        if i0 > 0:
            ix = [i0 - 1] + ix
        for a, e in m.grup.items():
            t = m.materials[a]
            nu[e] = t.nu
            Tm = np.einsum('qa,kma->kmq', m.N, st.T[ix][:, m.T6[e]])
            E[e] = t.at(Tm.mean(axis=0))['E']
        de, cift = equivalent_strain_range(st.eps[ix], st.sig[ix], E,
                                           nu[..., None][..., 0])
        out.append(_oku(s, st, k, i0, i1 - 1, ix, de, cift))
    son = out[-1]
    ozet = dict(son)
    if n_cycles > 1:
        a, b = out[-2], out[-1]
        ozet['ratchet'] = {
            'thinning_per_cycle_m': a['ligament_thickness_m']
            - b['ligament_thickness_m'],
            'bulge_per_cycle_m': b['bulge_m'] - a['bulge_m'],
            'strain_per_cycle': float(np.max(np.abs(
                b['_cold_eqp'] - a['_cold_eqp'])[s.probes['ligament']])),
            'hoop_strain_per_cycle': b['hoop_plastic_mid_cold']
            - a['hoop_plastic_mid_cold']}
    ozet = {k: v for k, v in ozet.items() if k[0] != '_'}
    ozet['solver'] = {k: st.info[k] for k in (
        'newton', 'steps', 'bisections', 'outside_material_table')}
    ozet['n_nodes'], ozet['n_elements'] = m.n, m.m
    return {'state': st, 'temps': temps, 'cycles': out, 'summary': ozet}


def _oku(s, st, k, i0, i1, ix, de, cift):
    """Çevrim k'nın sayıları: en büyük Δε_eş (astar, köşe hariç / köşe),
    ligament kalınlığı ve şişmesi (soğuk son hâl)."""
    m, pr = s.model, s.probes
    X = m.X
    u = st.u[i1]
    a, b = pr['mid_gas'], pr['mid_channel']
    Tc = st.T[i1][a]
    t0 = X[b, 0] - X[a, 0]
    eth = float(m.materials['LINER'].at(Tc)['eth'])
    lig = t0 + (u[b, 0] - u[a, 0]) - t0 * eth
    sis = -(u[a, 0] - u[pr['land_gas']] @ np.array(
        [math.cos(s.case.beta), math.sin(s.case.beta)]))
    out = {'cycle': k + 1, 'ligament_thickness_m': float(lig),
           'bulge_m': float(sis), 'T_hot_max_K': float(
               max(st.T[i][s.edges['GAS']].max() for i in range(i0, i1 + 1)))}
    esas = pr['liner'] & ~pr['corner']
    for ad, mask in (('governing', esas), ('ligament', pr['ligament']),
                     ('corner', pr['liner'] & pr['corner'])):
        d = np.where(mask, de, -1.0)
        j = np.unravel_index(int(np.argmax(d)), d.shape)
        i, jj = cift[j]
        out[ad] = {
            'strain_range': float(de[j]), 'x_m': float(m.xg[j][0]),
            'y_m': float(m.xg[j][1]), 'location': _yer(s, m.xg[j]),
            'phase_a': st.names[ix[i]], 'phase_b': st.names[ix[jj]],
            'time_a_s': float(st.times[ix[i]]),
            'time_b_s': float(st.times[ix[jj]]),
            'plastic_increment': float(st.p[i1][j] - (
                st.p[i0 - 1][j] if i0 > 0 else 0.0))}
    dn = nodal_average(m.T6, m.n, de)
    out['mid_gas_strain_range'] = float(dn[a])
    out['mid_channel_strain_range'] = float(dn[b])
    ep = nodal_average(m.T6, m.n, st.eps_p[i1])
    out['hoop_plastic_mid_cold'] = float(ep[a, 1])
    out['_cold_eqp'] = np.sqrt(2.0 / 3.0 * np.einsum(
        '...i,i,...i->...', st.eps_p[i1],
        np.array([1, 1, 1, 2, 2, 2.0]), st.eps_p[i1]))
    out['_field'] = de
    return out


def _yer(s, x):
    c = s.case
    r, th = math.hypot(*x), math.atan2(x[1], x[0])
    e = (r - c.r_gas_m) / c.t_liner_m
    yan = 'channel_mid' if r * math.sin(th) < 0.25 * c.w_channel_m else (
        'channel_edge' if r * math.sin(th) < 0.5 * c.w_channel_m else 'land')
    kal = 'gas_side' if e < 0.35 else ('mid_wall' if e < 0.65 else (
        'coolant_side' if e <= 1.0 else 'rib'))
    return f'{yan}/{kal}'
