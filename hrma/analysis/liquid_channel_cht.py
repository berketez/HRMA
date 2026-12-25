"""Soğutma kanalında eşlenik ısı geçişi: 2B kesit + 1B akışkan (V32/SIVI-KANAL).

Model
-----
* KESİT: bir kanal adımının yarısında (simetri) dikdörtgen kanal + kaburga +
  iç cidar + dış ceket için 2B kararlı iletim, hücre merkezli sonlu hacim.
  Kaburga verimi (tanh(mL)/mL) KULLANILMAZ; sıcaklık alanı çözülür. Sıcak yüz
  Robin (h_g, T_aw), ıslak yüzler Robin (h_c(T_w), T_b), dış yüz adyabatik.
* AKIŞKAN: kanal boyunca 1B kütle/entalpi/momentum yürüyüşü; hücre ortası
  durumla örtük, ısı kapanışı kesin.
* BAĞINTILAR: kaynakları ve bantları işlevlerin yanında. Bant dışı kullanım
  ``issues`` listesine adıyla yazılır; durum ``out_of_range`` olur.

Bilinen sınırlar: kesit düzlemdedir (kaburganın yarıçapla açılması yok, adım
kanal TABANINDA alınır: kaburga en incedir, tutucu); eksenel iletim yok;
kanal içinde yığın sıcaklığı tektir (tabakalaşma yok; yüksek ve dar kanalda
cidarı düşük gösterir); akış tek fazlı marştır.

Birimler SI. Kullanıcıya görünen metin İngilizcedir.
"""
import math

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu

from hrma.analysis.regen_cooling import (
    RP1_COKING_LIMIT_TEMP_K, RP1_COKING_TEMP_K, haaland_friction_factor,
    hydraulic_diameter_rect, jackson_exponent_n, jackson_nu,
    pseudocritical_temperature)

__all__ = ['RP1Table', 'CoolPropLiquid', 'make_fluid', 'nusselt',
           'friction_factor', 'curvature_factor', 'Section', 'solve_conduction',
           'march_tube', 'solve_channel', 'case_from_liquid_result', 'manifold_distribution',
           'contour_curvature', 'gas_side_from_regen', 'CORRELATIONS']


# --------------------------------------------------------------------------
# Akışkan özellikleri
# --------------------------------------------------------------------------
class RP1Table:
    """RP-1 — NASA CR-168277 (1983) Tablo IV (sayfa görüntüsünden okundu).

    Basınç etkisi tabloda yoktur. 256 K yoğunluğunun son hanesi taramada
    okunamadı (84?): 844 alındı, ±%0,6. k, 283 → 300 K arasında 0,126 →
    0,0885'e düşer; bu kaynağın kendi sayısıdır (veri indirgemesi bu tabloyla
    yapıldığı için DÜZELTİLMEDİ). HRMA'nın eski ``_RP1_TABLE``'ı 300 K'de
    k = 0,138 verir (künyesi 'yaklaşık derleme').
    """
    name = 'rp1'
    p_crit, T_crit = 2.20e6, 666.0          # Tablo IV altı
    T_min, T_max = 256.0, 650.0
    _D = np.array([
        # T, cp[kJ/kgK], rho, mu[1e-4], k
        [256, 1.64, 844, 51.85, .133], [283, 1.77, 824, 24.51, .126],
        [300, 2.00, 801, 15.63, .0885], [325, 2.10, 782, 10.87, .0911],
        [350, 2.20, 763, 7.52, .0942], [375, 2.36, 744, 5.42, .0967],
        [400, 2.41, 724, 4.26, .0974], [425, 2.52, 704, 3.51, .0982],
        [450, 2.63, 682, 2.98, .0971], [475, 2.73, 660, 2.56, .0958],
        [500, 2.84, 637, 2.23, .0942], [525, 2.95, 612, 1.90, .0922],
        [550, 3.06, 583, 1.74, .0898], [575, 3.17, 552, 1.54, .0871],
        [600, 3.28, 515, 1.36, .0837], [625, 3.40, 472, 1.21, .0798],
        [650, 3.50, 405, 1.04, .0730]])

    def __init__(self):
        T = self._D[:, 0]
        self._cp = PchipInterpolator(T, self._D[:, 1] * 1e3)
        self._rho = PchipInterpolator(T, self._D[:, 2])
        self._lmu = PchipInterpolator(T, np.log(self._D[:, 3] * 1e-4))
        self._k = PchipInterpolator(T, self._D[:, 4])
        self._H = self._cp.antiderivative()
        self._Tg = np.linspace(self.T_min, self.T_max, 3941)
        self._Hg = self._H(self._Tg)

    def in_range(self, T):
        return self.T_min <= T <= self.T_max

    def props(self, T, p=None):
        t = np.clip(T, self.T_min, self.T_max)
        return {'rho': self._rho(t), 'cp': self._cp(t), 'k': self._k(t),
                'mu': np.exp(self._lmu(t))}

    def h(self, T, p=None):
        return float(self._H(T))

    def T_of_h(self, h, p=None):
        if not self._Hg[0] <= h <= self._Hg[-1]:
            raise ValueError('RP-1 bulk temperature leaves the 256-650 K '
                             'property table of NASA CR-168277')
        return float(np.interp(h, self._Hg, self._Tg))


class CoolPropLiquid:
    """CoolProp akışkanı (su, metan, hidrojen, N2O ...); sabit yedek YOK."""

    def __init__(self, fluid, name):
        try:
            from CoolProp.CoolProp import PropsSI
        except Exception as exc:  # pragma: no cover - ortam bağımlı
            raise RuntimeError(f'CoolProp is required for {name}') from exc
        self._P, self.fluid, self.name = PropsSI, fluid, name
        self.p_crit = PropsSI('Pcrit', fluid)
        self.T_crit = PropsSI('Tcrit', fluid)
        self.T_min, self.T_max = PropsSI('Tmin', fluid), PropsSI('Tmax', fluid)

    def in_range(self, T):
        return self.T_min <= T <= self.T_max

    def T_sat(self, p):
        return (self._P('T', 'P', p, 'Q', 0, self.fluid) if p < self.p_crit
                else None)

    def props(self, T, p):
        t = np.asarray(T, float)
        ts = self.T_sat(p)
        if ts is not None:      # sıvı dalı: cidar viskozitesi doymada tutulur
            t = np.minimum(t, ts - 1e-3)
        t = float(t) if t.ndim == 0 else t
        d = {a: np.asarray(self._P(b, 'T', t, 'P', p, self.fluid)) for a, b in
             (('rho', 'D'), ('cp', 'C'), ('k', 'L'), ('mu', 'V'))}
        return d

    def h(self, T, p):
        return self._P('H', 'T', T, 'P', p, self.fluid)

    def T_of_h(self, h, p):
        return self._P('T', 'H', h, 'P', p, self.fluid)


_FLUIDS = {'water': 'Water', 'methane': 'Methane', 'hydrogen': 'ParaHydrogen',
           'n2o': 'N2O', 'oxygen': 'Oxygen', 'ethanol': 'Ethanol',
           'propane': 'n-Propane'}


def make_fluid(name):
    """Akışkan adı → özellik nesnesi. Tanınmayan ad ``ValueError``."""
    from hrma.analysis.regen_cooling import canonical_coolant_name
    ad = canonical_coolant_name(name) or str(name).lower().replace('-', '')
    if ad == 'rp1':
        return RP1Table()
    if ad in _FLUIDS:
        return CoolPropLiquid(_FLUIDS[ad], ad)
    raise ValueError(f'coolant {name!r} has no property source here; known: '
                     f"rp1, {', '.join(sorted(_FLUIDS))}")


# --------------------------------------------------------------------------
# Bağıntılar
# --------------------------------------------------------------------------
#: ad → (Re bandı, Pr bandı, veri saçılımı, künye)
CORRELATIONS = {
    'rp1_cr168277': ((6e3, 5e6), (0.0, 1e3), 0.30,
                     'NASA CR-168277 (1983) Fig. 33: Nu = 0.044 Re^0.76 '
                     'Pr^0.4 (1 + 2D/x), bulk properties; RP-1 and propane in '
                     'smooth copper/nickel tubes, 82 % of the data within '
                     '+/-30 %'),
    'gnielinski': ((3e3, 5e6), (0.5, 2000.0), 0.20,
                   'Gnielinski 1976 (Incropera 6th ed. Eq. 8.62) with entrance '
                   '(D/x)^(2/3) and (Pr_b/Pr_w)^0.11; scatter +/-20 % is the '
                   'usual textbook statement; original paper not opened '
                   '(source not verified)'),
    'papell_film': ((1e4, 1e6), (0.6, 160.0), 0.20,
                    'NASA TN D-1583 (1963) Eq. 4: Nu = 0.021 Re^0.8 Pr^0.4, '
                    'film temperature'),
    'jackson': ((1e4, 5e6), (0.5, 100.0), 0.25,
                'Jackson & Hall 1979 supercritical correlation '
                '(hrma.analysis.regen_cooling.jackson_nu)'),
    'hines': ((3e3, 5e6), (0.0, 1e3), 0.30,
              'Hines, quoted in Aerojet NASA CR-160874 (1980) p. 36 and '
              'recommended there (p. 38) for supercritical RP-1: Nu = 0.005 '
              'Re^0.95 Pr^0.4, bulk properties, no entrance credit; below all '
              '18 RP-1 points of NASA CR-168277 (mean -18 %). Original '
              'Rocketdyne report not opened; band and scatter are HRMA values'),
    'alrc_lox': ((1e4, 5e6), (0.5, 100.0), 0.30,
                 'Aerojet "LOX" correlation, NASA CR-160874 (1980) p. 35-36: '
                 'Nu = 0.0025 Re Pr^0.4 (rho_b/rho_w)^-0.5 (k_b/k_w)^0.5 '
                 '(cpm/cp_b)^0.67 (p/p_cr)^-0.2 (1 + 2D/x); 95 % of the oxygen '
                 'data within +/-30 %; applied there to methane and propane '
                 'WITHOUT methane data'),
    'conservative': ((1e4, 5e6), (0.0, 1e3), 0.30,
                     'lowest of the sourced correlations: Hines for RP-1, '
                     'min(Jackson, Aerojet LOX) for supercritical methane and '
                     'propane, min(Gnielinski without entrance, Hines) otherwise'),
}

#: Pürüzlü cidarda ısı geçişi artışı (f/f_s)^n, n = 0,68 Pr^0,215, f/f_s <= 4
#: (Norris 1970; Kays & Crawford'da aktarılır). KAYNAK DOĞRULANMADI.
_NORRIS_MAX = 4.0
#: Isıtılan sıvıda sürtünme düzeltmesi (mu_w/mu_b)^n. Ders kitabı üssü 0,25
#: (Kays & Crawford, kaynak doğrulanmadı) CR-168277'nin ısıtılmış RP-1
#: borularında Δp'yi %43 / %28 DÜŞÜK verdi; n = 0 ile fark -%4,5 / +%16,5.
#: n = 0 bu iki koşuyla SEÇİLDİ (bağımsız doğrulama değildir) ve Δp için
#: tutucu yöndedir. Neden ayrılmadı: çekme boru pürüzü ve uç kayıpları
#: ölçülen Δp'nin içindedir, raporda ayrı verilmez.
_FRICTION_VISC_EXP = 0.0


def friction_factor(Re, rel_roughness, mu_w_over_mu_b=1.0):
    """Darcy sürtünme katsayısı: Haaland × ısıtma viskozite düzeltmesi."""
    f = haaland_friction_factor(Re, rel_roughness)
    return f * mu_w_over_mu_b ** _FRICTION_VISC_EXP


def curvature_factor(Re, R_tube, R_curv, surface):
    """Eğrilik çarpanları (h, f). ``surface``: ısınan yüz 'concave'/'convex'.

    NASA TM X-1881 (Taylor 1969) Eş. 7 ve 11: C5 = [Re (R_t/R_c)²]^(±0,05),
    + içbükey (boğaz: ısınan yüz bükümün dış tarafı), - dışbükey (konverjan
    başı dirseği); sürtünme C7 = [Re (R_t/R_c)²]^0,05 (Itō). R_t = D_h/2.
    Grup 1'in altındaysa çarpan 1 (eğrilik yok) alınır: HRMA kesmesi.
    """
    if not R_curv or not math.isfinite(R_curv):
        return 1.0, 1.0
    g = Re * (R_tube / abs(R_curv)) ** 2
    if g <= 1.0:
        return 1.0, 1.0
    return g ** {'concave': 0.05, 'convex': -0.05}[surface], g ** 0.05


def nusselt(corr, Re, Pr, *, x_over_D=None, Pr_w=None, f=None, f_smooth=None):
    """Seçilen bağıntıyla yerel Nu. ``Pr_w`` dizi olabilir (yüz yüz h)."""
    ld = max(x_over_D, 0.25) if x_over_D else None
    if corr == 'rp1_cr168277':
        nu = 0.044 * Re ** 0.76 * Pr ** 0.4 * (1 + 2.0 / ld if ld else 1.0)
        nu = nu * (np.ones_like(Pr_w) if Pr_w is not None else 1.0)
    elif corr == 'gnielinski':
        fs = f_smooth or haaland_friction_factor(max(Re, 3000.0), 0.0)
        a = fs / 8.0
        nu = (a * (Re - 1000.0) * Pr
              / (1 + 12.7 * math.sqrt(a) * (Pr ** (2 / 3) - 1)))
        if ld:
            nu *= 1 + ld ** (-2 / 3)
        if Pr_w is not None:
            nu = nu * (Pr / np.asarray(Pr_w)) ** 0.11
    elif corr == 'hines':
        nu = 0.005 * Re ** 0.95 * Pr ** 0.4
        nu = nu * (np.ones_like(Pr_w) if Pr_w is not None else 1.0)
    else:
        raise ValueError(f'unknown correlation {corr!r}')
    if f and f_smooth and f > f_smooth:
        nu = nu * min(f / f_smooth, _NORRIS_MAX) ** (0.68 * Pr ** 0.215)
    return nu


def _band_issues(corr, Re, Pr, where=''):
    (r0, r1), (p0, p1), _, _ = CORRELATIONS[corr]
    out = []
    if not r0 <= Re <= r1:
        out.append(f'Reynolds number outside the {corr} data band{where}')
    if not p0 <= Pr <= p1:
        out.append(f'Prandtl number outside the {corr} data band{where}')
    return out


class _LocalFilm:
    """Bir istasyonda h_c(T_w): bağıntı + süperkritik bozulma payı."""

    def __init__(self, fluid, corr, T_b, p, G, D, x_over_D, eps, curv=(1., 1.),
                 deterioration=False, rough_heat=False, boiling=True):
        self.fl, self.corr, self.T_b, self.p, self.G, self.D = (
            fluid, corr, T_b, p, G, D)
        b = {k: float(v) for k, v in fluid.props(T_b, p).items()}
        self.b, self.xd, self.eps, self.curv = b, x_over_D, eps, curv
        self.Re = G * D / b['mu']
        self.Pr = b['cp'] * b['mu'] / b['k']
        self.fs = haaland_friction_factor(self.Re, 0.0)
        self.f0 = haaland_friction_factor(self.Re, eps / D)
        self.det, self.boil, self.boil_issues = deterioration, boiling, []
        self.fh = self.f0 if rough_heat else self.fs
        self.super = p >= fluid.p_crit
        self.T_pc = (pseudocritical_temperature(fluid.fluid, p)
                     if corr == 'jackson' or (corr == 'conservative'
                                              and self._gas_like()) else None)

    def _gas_like(self):
        """Süperkritik saf hidrokarbon/kriyojen: cidar özellikli bağıntılar."""
        return self.super and self.fl.name in ('methane', 'propane')

    def h(self, T_w):
        T_w = np.asarray(T_w, float)
        if self.corr == 'conservative':
            return self._conservative(T_w)
        if self.corr in ('jackson', 'alrc_lox'):
            f = (self._jackson if self.corr == 'jackson' else self._alrc)
            return np.vectorize(lambda t: f(float(t)), otypes=[float])(
                T_w) * self.curv[0]
        w = self.fl.props(np.maximum(T_w, self.T_b), self.p)
        Pr_w = w['cp'] * w['mu'] / w['k']
        h = (nusselt(self.corr, self.Re, self.Pr, x_over_D=self.xd, Pr_w=Pr_w,
                     f=self.fh, f_smooth=self.fs) * self.b['k'] / self.D)
        if self.fl.name == 'water' and self.boil:
            from hrma.analysis.liquid_boiling import papell_boiling_h
            h, self.boil_issues = papell_boiling_h(
                T_w, h, self.T_b, self.p, self.G / self.b['rho'])
        if self.det and self.super:
            h = np.where(T_w > self.fl.T_crit,
                         np.minimum(h, self.vapor_film_h(T_w)), h)
        return h * self.curv[0]

    def _conservative(self, T_w):
        """Kaynaklı bağıntıların EN DÜŞÜĞÜ. Giriş, pürüz ve içbükey eğrilik
        artışı sayılmaz; dışbükey dirsekte eğrilik azalması sayılır."""
        if self._gas_like():
            f = lambda t: min(self._jackson(t), self._alrc(t, giris=False))
            h = np.vectorize(lambda t: f(float(t)), otypes=[float])(T_w)
        else:
            nu = nusselt('hines', self.Re, self.Pr)
            if self.fl.name != 'rp1' and self.Re > 3e3:
                w = self.fl.props(np.maximum(T_w, self.T_b), self.p)
                nu = np.minimum(nu, nusselt('gnielinski', self.Re, self.Pr,
                                            Pr_w=w['cp'] * w['mu'] / w['k']))
            h = nu * self.b['k'] / self.D * np.ones_like(T_w)
        return h * min(self.curv[0], 1.0)

    def _alrc(self, t, giris=True):
        t = max(t, self.T_b + 1e-3)
        w = self.fl.props(t, self.p)
        cpm = (self.fl.h(t, self.p) - self.fl.h(self.T_b, self.p)) / (
            t - self.T_b)
        nu = (0.0025 * self.Re * self.Pr ** 0.4
              * (self.b['rho'] / float(w['rho'])) ** -0.5
              * (self.b['k'] / float(w['k'])) ** 0.5
              * (cpm / self.b['cp']) ** 0.67
              * (self.p / self.fl.p_crit) ** -0.2)
        if giris and self.xd:
            nu *= 1 + 2.0 / max(self.xd, 0.25)
        return nu * self.b['k'] / self.D

    def vapor_film_h(self, T_w):
        """NASA SP-125 Eş. 4-25 (s. 106): cidar kritik sıcaklığın üstünde
        iken süperkritik buhar filmi: h = 0.029 cp mu^0.2 / Pr^(2/3)
        (G^0.8/d^0.2)(T_co/T_wc)^0.55, yığın özellikleri."""
        b = self.b
        return (0.029 * b['cp'] * b['mu'] ** 0.2 / self.Pr ** (2 / 3)
                * self.G ** 0.8 / self.D ** 0.2
                * (self.T_b / np.asarray(T_w)) ** 0.55)

    def _jackson(self, t):
        if t <= self.T_b + 1e-6:
            t = self.T_b + 1e-3
        P = self.fl
        w = P.props(t, self.p)
        cpm = (P.h(t, self.p) - P.h(self.T_b, self.p)) / (t - self.T_b)
        n = jackson_exponent_n(self.T_b, t, self.T_pc)
        nu = jackson_nu(self.Re, self.Pr, float(w['rho']) / self.b['rho'],
                        cpm / self.b['cp'], n)
        if self.fh > self.fs:
            nu *= min(self.fh / self.fs, _NORRIS_MAX) ** (0.68 * self.Pr ** .215)
        return nu * self.b['k'] / self.D

    def friction(self, T_wm):
        mu_w = float(self.fl.props(max(T_wm, self.T_b), self.p)['mu'])
        return friction_factor(self.Re, self.eps / self.D,
                               mu_w / self.b['mu']) * self.curv[1]


# --------------------------------------------------------------------------
# 2B kesit iletimi
# --------------------------------------------------------------------------
def solve_conduction(xe, ye, solid, k, robin):
    """Hücre merkezli FV, ∇·(k∇T) = 0; ``robin`` yüzleri dışında adyabatik.

    ``k`` sayı ya da (ny, nx) dizisi (iki malzemeli kesit: seri direnç).
    xe, ye: hücre kenarları; solid: (ny, nx) maske; robin: yüz listesi
    ``(j, i, yön, h, T_ref)`` dizileri (yön: 0=-x, 1=+x, 2=-y, 3=+y).
    Döner: T (sıvıda NaN), yüz sıcaklıkları, yüz ısıları [W/m] (katıya +).
    """
    ny, nx = solid.shape
    dx, dy = np.diff(xe), np.diff(ye)
    no = -np.ones((ny, nx), int)
    no[solid] = np.arange(solid.sum())
    n = int(solid.sum())
    I, J, V = [], [], []
    d = np.zeros(n)
    K = np.broadcast_to(np.asarray(k, float), (ny, nx))
    rx, ry = 0.5 * dx[None, :] / K, 0.5 * dy[:, None] / K
    for a, b, g in (
        (no[:, :-1], no[:, 1:], dy[:, None] / (rx[:, :-1] + rx[:, 1:])),
        (no[:-1], no[1:], dx[None, :] / (ry[:-1] + ry[1:]))):
        m = (a >= 0) & (b >= 0)
        p, q, g = a[m], b[m], np.broadcast_to(g, a.shape)[m]
        I += [p, q]; J += [q, p]; V += [-g, -g]
        np.add.at(d, p, g); np.add.at(d, q, g)
    fj, fi, fd, h, Tr = robin
    alan = np.where(fd < 2, dy[fj], dx[fi])
    yari = np.where(fd < 2, dx[fi], dy[fj]) / 2
    G = alan / (1.0 / h + yari / K[fj, fi])
    c = no[fj, fi]
    rhs = np.zeros(n)
    np.add.at(d, c, G); np.add.at(rhs, c, G * Tr)
    I.append(np.arange(n)); J.append(np.arange(n)); V.append(d)
    A = coo_matrix((np.concatenate(V), (np.concatenate(I), np.concatenate(J))),
                   shape=(n, n)).tocsc()
    t = splu(A).solve(rhs)
    T = np.full((ny, nx), np.nan)
    T[solid] = t
    q = G * (Tr - t[c])                    # katıya giren ısı [W/m]
    return T, Tr - q / (h * alan), q


class Section:
    """Yarım adım kesiti: kanal yarı genişliği + kaburga yarı kalınlığı."""

    def __init__(self, width, height, land, t_hot, t_close, n=(8, 6, 6, 14, 4)):
        if min(width, height, land, t_hot, t_close) <= 0:
            raise ValueError('channel width, height, land, hot wall and '
                             'closeout thickness must be positive')
        nw, nl, nh, nc, no = n
        self.w, self.h, self.land, self.t_hot = width, height, land, t_hot
        self.xe = np.concatenate([np.linspace(0, width / 2, nw + 1),
                                  np.linspace(width / 2, (width + land) / 2,
                                              nl + 1)[1:]])
        self.ye = np.concatenate([
            np.linspace(0, t_hot, nh + 1),
            np.linspace(t_hot, t_hot + height, nc + 1)[1:],
            np.linspace(t_hot + height, t_hot + height + t_close, no + 1)[1:]])
        nx, ny = nw + nl, nh + nc + no
        s = np.ones((ny, nx), bool)
        s[nh:nh + nc, :nw] = False
        self.solid = s
        hot = [(0, i, 2) for i in range(nx)]
        wet = ([(nh - 1, i, 3) for i in range(nw)]            # taban
               + [(j, nw, 0) for j in range(nh, nh + nc)]     # yan
               + [(nh + nc, i, 2) for i in range(nw)])        # tavan
        f = np.array(hot + wet)
        self.fj, self.fi, self.fd = f.T
        self.nhot = nx
        self.bottom = slice(nx, nx + nw)
        self.side = slice(nx + nw, nx + nw + nc)
        self.top = slice(nx + nw + nc, None)
        self.area = np.where(self.fd < 2, np.diff(self.ye)[self.fj],
                             np.diff(self.xe)[self.fi])
        self.pitch = width + land
        self.close = np.zeros((ny, nx), bool)
        self.close[nh + nc:] = True

    def solve(self, k, h_gas, T_aw, T_b, h_cool, T_start=None, tol=1e-6,
              max_iter=100, k_close=None):
        """Doğrusal olmayan h_c(T_w) için Newton: ıslak yüzde q(T_w) teğeti
        Robin koşuluna çevrilir (kaynamada h ~ ΔT^(7/3), Picard ıraksar).
        ``k_close``: dış ceket malzemesi; None ise iç cidarla aynı."""
        nt = self.nhot
        Ts = np.full(self.fj.size - nt, T_b + 50.0) if T_start is None else T_start
        kf = k if callable(k) else (lambda T: k)
        km = kf(T_b)
        ko = k_close if k_close is None or callable(k_close) else (
            lambda T: k_close)
        kd = lambda: (km if ko is None else
                      np.where(self.close, ko(T_b), km))
        for it in range(max_iter):
            hc = np.broadcast_to(np.asarray(h_cool(Ts), float), Ts.shape)
            q0, dl = hc * (Ts - T_b), 0.01
            g = (np.asarray(h_cool(Ts + dl), float) * (Ts + dl - T_b) - q0) / dl
            g = np.where(g > 0.2 * hc, g, hc)
            h = np.concatenate([np.full(nt, h_gas), g])
            Tr = np.concatenate([np.full(nt, T_aw), Ts - q0 / g])
            T, Tf, q = solve_conduction(self.xe, self.ye, self.solid, kd(),
                                        (self.fj, self.fi, self.fd, h, Tr))
            yeni = Tf[nt:]
            fark = float(np.max(np.abs(yeni - Ts)))
            kn = kf(float(np.nanmean(T[~self.close])))
            dk = abs(kn / km - 1)
            Ts, km = (yeni if it < 12 else 0.5 * (yeni + Ts)), kn
            if fark < tol and dk < 1e-9:
                break
        else:
            raise RuntimeError('section wall temperature did not converge')
        a = self.area[nt:]
        qin, qout = float(q[:nt].sum()), float(-q[nt:].sum())
        dt = Ts - T_b
        return {'T': T, 'T_wet': Ts, 'T_hot': Tf[:nt], 'q_face': q,
                'heat_per_channel': 2 * qin, 'closure': abs(qout / qin - 1),
                'T_hot_mean': float((Tf[:nt] * self.area[:nt]).sum()
                                    / self.area[:nt].sum()),
                'T_hot_max': float(Tf[:nt].max()), 'T_wet_max': float(Ts.max()),
                'T_wet_mean': float((Ts * a).sum() / a.sum()),
                'q_wet_max': float((-q[nt:] / a).max()),
                'h_mean': qout / float((dt * a).sum()),
                'share': {n: float(-q[s].sum() / qout) for n, s in
                          (('bottom', self.bottom), ('side', self.side),
                           ('top', self.top))},
                'iterations': it + 1, 'k_wall': km}


# --------------------------------------------------------------------------
# Marşlar
# --------------------------------------------------------------------------
def march_tube(fluid, D, L, mdot, T_in, p_in, q_wall, corr, eps=0.0, n=254):
    """Düzgün ısıtılan boru (deney karşılaştırması): x, T_b, T_w, h, p.

    q cidar akısı verilir; T_w = T_b + q/h(T_w) kökü çözülür.
    """
    A = math.pi * D * D / 4
    G, dx = mdot / A, L / n
    h_b, p = fluid.h(T_in, p_in), p_in
    out = {k: [] for k in ('x', 'T_b', 'T_w', 'h', 'p', 'Re')}
    dh = q_wall * math.pi * D * dx / mdot
    T_w = T_in + 100.0
    rho0 = float(fluid.props(T_in, p_in)['rho'])
    for i in range(n):
        T_b = fluid.T_of_h(h_b + dh / 2, p)
        lf = _LocalFilm(fluid, corr, T_b, p, G, D, (i + .5) * dx / D, eps)
        for _ in range(300):
            y = T_b + q_wall / float(lf.h(T_w))
            if abs(y - T_w) < 1e-6:
                break
            T_w = 0.5 * (T_w + y)
        else:
            raise RuntimeError('tube wall temperature did not converge')
        rho = lf.b['rho']
        for k, v in zip(out, ((i + .5) * dx, T_b, T_w, float(lf.h(T_w)), p,
                              lf.Re)):
            out[k].append(v)
        h_b += dh
        p -= lf.friction(T_w) * dx / D * G * G / (2 * rho)
    T_out = fluid.T_of_h(h_b, p)
    p -= G * G * (1 / float(fluid.props(T_out, p)['rho']) - 1 / rho0)
    res = {k: np.array(v) for k, v in out.items()}
    res.update(T_out=T_out, p_out=p, V_in=G / rho0)
    return res


def contour_curvature(x, r):
    """Cidar konturunun işaretli eğriliği κ = r''/(1+r'²)^1.5 [1/m]."""
    r1 = np.gradient(r, x)
    return np.gradient(r1, x) / (1 + r1 ** 2) ** 1.5


def gas_side_from_regen(regen, **degisen):
    """Bugünkü çözücünün (RegenCooling) istasyonlarını gaz tarafı olarak al.

    Döner: x, r [m] (artan x), h_eff = 1/(1/h_g + R_d), T_aw. h_g o çözücünün
    kendi cidar sıcaklığında donmuştur (Bartz sigma'sı burada yinelenmez).
    """
    sol = regen.solve() if hasattr(regen, 'solve') else regen
    x = np.array(sol['x_mm']) / 1e3
    hg = np.array(sol['h_gas_W_m2K'], float)
    rd = np.array(sol.get('carbon_deposit_resistance_m2K_W')
                  or np.zeros_like(hg), float)
    return {'x': x, 'r': np.array(sol['r_mm']) / 1e3, 'h': 1 / (1 / hg + rd),
            'h_clean': hg, 'R_d': rd, 'T_aw': np.array(sol['T_recovery_K']),
            'x_throat': sol['x_throat_mm'] / 1e3, 'reference': sol}


def case_from_liquid_result(result):
    """Sıvı motor yanıtı (``/calculate_liquid`` JSON'u) → (gaz, girdiler).

    Gaz tarafı bugünkü RP-1/metan istasyon marşının kendi girdileriyle
    yeniden kurulur; dış ceket HRMA'nın kabuk katmanından gelir. Gereken blok
    yoksa ``ValueError``: varsayım KONMAZ.
    """
    from hrma.analysis.regen_cooling import RegenCooling
    from hrma.data.materials_db import get_material

    try:
        mi = result['thermal_protection']['station_march']['march_inputs']
        kap = next(k for k in result['structural_analysis'][
            'chamber_structure']['wall_layers'] if k['role'] == 'closeout')
    except (KeyError, TypeError, StopIteration) as exc:
        raise ValueError('this result has no solved regenerative station march '
                         'with a closeout layer') from exc
    gaz = gas_side_from_regen(RegenCooling(**mi))
    nk = (result.get('nozzle_contour') or {}).get('points')
    if nk:
        nk = np.array(nk, float)
        x, i = np.unique(nk[:, 0], return_index=True)
        gaz['contour'] = (np.r_[gaz['x'][0], x[x > gaz['x'][0]]],
                          np.r_[nk[i[0], 1], nk[i, 1][x > gaz['x'][0]]])

    def iletkenlik(ad):
        m = get_material(ad)
        e = sorted((m.get('k_curve') or {293: m['thermal_conductivity']}).items())
        a, b = zip(*e)
        return lambda T: float(np.interp(T, a, b))

    return gaz, dict(
        fluid=mi['coolant'], mdot_channel=mi['coolant_mdot'] / mi['n_channels'],
        n_channels=mi['n_channels'], width=mi['channel_width'],
        height=mi['channel_height'], t_hot=mi['wall_thickness'],
        t_close=kap.get('chamber_thickness_mm', kap['thickness_mm']) / 1e3, k_wall=iletkenlik(mi['wall_material']),
        k_close=iletkenlik(kap['material_key']), T_in=mi['coolant_inlet_temp'],
        p_in=mi['coolant_inlet_pressure'], roughness=mi['wall_roughness'],
        burn_time=result.get('burn_time'))


def solve_channel(gas, *, fluid, mdot_channel, n_channels, width, height,
                  t_hot, t_close, k_wall, T_in, p_in, roughness=0.0,
                  correlation=None, counterflow=True, n_axial=80,
                  curvature=True, entrance=True, grid=(8, 6, 6, 14, 4),
                  inlet_loss=0.0, exit_loss=0.0, deterioration=False,
                  rough_heat=False, k_close=None, boiling=True,
                  burn_time=None):
    """Eşlenik kanal çözümü. ``gas``: x, r, h, T_aw dizileri (m, W/m²K, K).

    ``mdot_channel`` TEK kanalın debisidir (dağılım ``manifold_distribution``
    ile verilir). Kayıp katsayıları dinamik basınçla çarpılır; 0 ise giriş ve
    dönüş kayıpları hesaba girmez ve bu ``issues`` içinde söylenir.

    ``deterioration=True``: cidar kritik sıcaklığın üstündeyken SP-125 Eş.
    4-25 buhar filmi katsayısına düşülür (KÖTÜMSER uç). Varsayılan KAPALI:
    CR-168277 bağıntısının verisi cidarı 600-800 K, basıncı kritik üstü olan
    koşulardır; Run 1/2'de 675-700 K cidarda o düşüş ÖLÇÜLMEMİŞTİR (açıkken
    18 noktalı h hatası %36, K5 ölçütünü bozar).
    ``rough_heat=True``: pürüzün ısı geçişini artırması (Norris). Kaynağı
    doğrulanmadığı ve İYİMSER yönde olduğu için varsayılan KAPALI; pürüz
    basınç düşümünde her zaman vardır.
    """
    fl = fluid if hasattr(fluid, 'props') else make_fluid(fluid)
    if min(mdot_channel, n_channels, T_in, p_in) <= 0:
        raise ValueError('coolant flow, channel count, inlet temperature and '
                         'pressure must be positive')
    super_ = p_in >= fl.p_crit
    if correlation is None:
        correlation = ('rp1_cr168277' if fl.name == 'rp1' else
                       'jackson' if super_ and fl.name in ('methane', 'hydrogen')
                       else 'gnielinski')
    xs, rs = np.asarray(gas['x'], float), np.asarray(gas['r'], float)
    xe = np.linspace(xs[0], xs[-1], n_axial + 1)
    if 'x_throat' in gas:       # boğaz bir hücre kenarına oturur
        i = int(np.argmin(abs(xe - gas['x_throat'])))
        if 0 < i < n_axial:
            xe[i] = gas['x_throat']
    re_ = np.interp(xe, xs, rs)
    ds = np.hypot(np.diff(xe), np.diff(re_))
    xc = 0.5 * (xe[1:] + xe[:-1])
    r = 0.5 * (re_[1:] + re_[:-1])
    hg, Taw = np.interp(xc, xs, gas['h']), np.interp(xc, xs, gas['T_aw'])
    pitch = 2 * math.pi * (r + t_hot) / n_channels
    land = pitch - width
    if land.min() <= 0:
        raise ValueError('channels do not fit: land thickness is not positive '
                         'at the throat')
    # Eğrilik ince konturdan (varsa) okunur; istasyon ızgarası boğaz yayını
    # yayar. Türev gürültüsü hücre ortalamasıyla süzülür.
    xk, rk = gas.get('contour', (xs, rs))
    kum = np.concatenate([[0], np.cumsum(np.diff(xk) * 0.5 * (
        lambda c: c[1:] + c[:-1])(contour_curvature(np.asarray(xk, float),
                                                    np.asarray(rk, float))))])
    kap = np.diff(np.interp(xe, xk, kum)) / np.diff(xe)
    if not curvature:
        kap = np.zeros_like(kap)
    A, D = width * height, hydraulic_diameter_rect(width, height)
    G = mdot_channel / A
    sira = range(n_axial - 1, -1, -1) if counterflow else range(n_axial)
    alan = ('T_b', 'p', 'T_hot', 'T_hot_mean', 'T_wet', 'q_gas', 'q_wet_max', 'h_c', 'Re',
            'Pr', 'velocity', 'share_side', 'closure', 'f')
    o = {a: np.zeros(n_axial) for a in alan}
    rho_in = float(fl.props(T_in, p_in)['rho'])
    h_b, p, s, Ts = fl.h(T_in, p_in), p_in, 0.0, None
    p -= inlet_loss * G * G / (2 * rho_in)
    h0, Qtop, sorun = h_b, 0.0, []
    for i in sira:
        sec = Section(width, height, land[i], t_hot, t_close, grid)
        hgi = hg[i] * r[i] / (r[i] + t_hot)       # gaz yayı → taban adımı
        Q = 0.0
        for ic in range(40):
            T_b = fl.T_of_h(h_b + Q / (2 * mdot_channel), p)
            lf = _LocalFilm(fl, correlation, T_b, p, G, D,
                            (s + ds[i] / 2) / D if entrance else None,
                            roughness,
                            curvature_factor(G * D / float(
                                fl.props(T_b, p)['mu']), D / 2,
                                1 / kap[i] if kap[i] else None,
                                'concave' if kap[i] > 0 else 'convex')
                            if curvature else (1., 1.), deterioration, rough_heat,
                            boiling)
            c = sec.solve(k_wall, hgi, Taw[i], T_b, lf.h, Ts,
                          k_close=k_close)
            Ts, Qy = c['T_wet'], c['heat_per_channel'] * ds[i]
            if abs(Qy - Q) <= 1e-9 * Qy:
                break
            Q = Qy
        Q = Qy
        rho = lf.b['rho']
        f = lf.friction(c['T_wet_mean'])
        for a, v in zip(alan, (T_b, p, c['T_hot_max'], c['T_hot_mean'],
                               c['T_wet_max'],
                               c['heat_per_channel'] * n_channels
                               / (2 * math.pi * r[i]), c['q_wet_max'],
                               c['h_mean'], lf.Re, lf.Pr, G / rho,
                               c['share']['side'], c['closure'], f)):
            o[a][i] = v
        sorun += _band_issues(correlation, lf.Re, lf.Pr) + lf.boil_issues
        h_b += Q / mdot_channel
        Qtop += Q
        s += ds[i]
        p -= f * ds[i] / D * G * G / (2 * rho)
        if p <= 0:
            raise RuntimeError('coolant pressure is exhausted in the channel')
    T_out = fl.T_of_h(h_b, p)
    rho_out = float(fl.props(T_out, p)['rho'])
    dp_acc = G * G * (1 / rho_out - 1 / rho_in)
    p -= dp_acc + exit_loss * G * G / (2 * rho_out)
    if k_close is None:
        sorun.append('closeout conductivity not given: closeout taken as '
                     'the liner material')
    if inlet_loss == 0 and exit_loss == 0:
        sorun.append('manifold entry/exit losses are not included '
                     '(inlet_loss = exit_loss = 0)')
    Twm = float(o['T_wet'].max())
    if not fl.in_range(Twm):
        sorun.append(f'coolant-side wall reaches {Twm:.0f} K, above the '
                     f'{fl.name} property table ({fl.T_max:.0f} K); wall '
                     'properties are held at the table edge')
    ozet = {
        'fluid': fl.name, 'correlation': correlation,
        'correlation_source': CORRELATIONS[correlation][3],
        'correlation_scatter': CORRELATIONS[correlation][2],
        'T_out_K': T_out, 'p_out_Pa': p, 'dp_Pa': p_in - p,
        'dp_acceleration_Pa': dp_acc, 'heat_W': Qtop * n_channels,
        'T_hot_max_K': float(o['T_hot'].max()), 'T_wet_max_K': Twm,
        'x_hot_max_m': float(xc[int(np.argmax(o['T_hot']))]),
        'q_gas_max_W_m2': float(o['q_gas'].max()),
        'q_wet_max_W_m2': float(o['q_wet_max'].max()),
        'velocity_max_m_s': float(o['velocity'].max()),
        'closure_section': float(o['closure'].max()),
        'closure_march': abs(mdot_channel * (h_b - h0) / Qtop - 1),
        'curvature': bool(curvature)}
    ozet.update(_limits(fl, o, G, D, burn_time))
    return {'x': xc, 'r': r, 'ds': ds, 'land': land, **o, 'summary': ozet,
            'issues': sorted(set(sorun)),
            'status': 'out_of_range' if any('outside the' in t or 'above the ' in t
                                            for t in sorun) else 'solved'}


def _limits(fl, o, G, D, burn_time=None):
    """Kaynama / kritik akı / süperkritik bozulma / koklaşma hükümleri."""
    from hrma.analysis import liquid_boiling as lb
    pmin, Tw = float(o['p'].min()), float(o['T_wet'].max())
    d = {}
    if pmin >= fl.p_crit:
        d['boiling'] = {'status': 'not_applicable', 'reason':
                        'coolant pressure is above critical everywhere'}
        # Eşik: saf akışkanda yerel sözde-kritik sıcaklık, RP-1'de T_kr.
        Tk = np.array([fl.T_crit if fl.name == 'rp1' else
                       pseudocritical_temperature(fl.fluid, float(q))
                       for q in o['p']])
        ust = o['T_wet'] > Tk
        yig = o['T_b'] < Tk
        d['supercritical_film'] = {
            'status': 'deterioration_risk' if (ust & yig).any() else (
                'liquid_like' if not ust.any() else 'gas_like'),
            'T_threshold_K': float(Tk.max()),
            'margin_K': float((Tk - o['T_wet']).min()),
            'stations_at_risk': int((ust & yig).sum()),
            'basis': 'bulk below and wall above the (pseudo)critical '
                     'temperature. NASA SP-125 p. 106: above the critical temperature the '
                     'wall layer turns into a supercritical vapour film '
                     '(Eq. 4-25; used only with deterioration=True)'}
    elif fl.name == 'water':
        i = int(np.argmax(o['q_wet_max']))
        chf = lb.chf_hall_mudawar(G, D, float(o['p'][i]),
                                  h_bulk=fl.h(float(o['T_b'][i]),
                                              float(o['p'][i])))
        ts = fl.T_sat(float(o['p'][i]))
        d['boiling'] = {
            'status': 'boiling' if Tw > ts else 'single_phase', 'T_sat_K': ts,
            'chf': chf, 'chf_ratio': (chf['q_chf'] / float(o['q_wet_max'][i])
                                      if chf['q_chf'] else None),
            'note': 'subcooled boiling is credited through the Papell ratio '
                    '(NASA TN D-1583) where the wall exceeds saturation; the '
                    'bulk stays liquid'}
    else:
        i = int(np.argmax(o['q_wet_max']))
        d['boiling'] = (lb.rp1_qmax_screen(float(o['p'][i]),
                                           float(o['velocity'][i]),
                                           float(o['q_wet_max'][i]))
                        if fl.name == 'rp1' else
                        {'status': 'not_evaluated', 'reason':
                         f'no sourced boiling correlation for {fl.name}'})
        if fl.name in ('rp1', 'methane', 'propane'):
            d['burnout'] = lb.hydrocarbon_burnout(
                float(o['p'][i]), float(o['T_b'][i]), float(o['velocity'][i]),
                float(o['q_wet_max'][i]), fl.name)
    if fl.name == 'rp1':
        d['coking'] = {
            'status': ('exceeds_limit' if Tw > RP1_COKING_LIMIT_TEMP_K else
                       'deposit_risk' if Tw > RP1_COKING_TEMP_K else 'below'),
            'T_limit_K': RP1_COKING_LIMIT_TEMP_K,
            'T_warning_K': RP1_COKING_TEMP_K,
            'margin_to_limit_K': RP1_COKING_LIMIT_TEMP_K - Tw}
        if burn_time:
            d['coking']['deposit'] = lb.rp1_deposit_bound(
                Tw, float(o['q_wet_max'].max()), burn_time)
    return d


# --------------------------------------------------------------------------
# Manifold: kanallar arası debi dağılımı
# --------------------------------------------------------------------------
def manifold_distribution(n, mdot_total, rho, R, A_in, A_out=None, *,
                          D_in=None, D_out=None, spacing=0.0, regain=1.0,
                          collect=1.0, f=0.02, parallel=False, tol=1e-12):
    """Bir uçtan beslenen dağıtıcı (ve toplayıcı) manifoldda n paralel dal.

    R: dal direnci Δp = R ṁ² (kanal çözümünden). Manifold momentumu: dağıtıcıda
    Δp = +regain·ρ(V₁²-V₂²) (statik toparlanma), toplayıcıda
    -collect·ρ(V₂²-V₁²); sürtünme f·spacing/D. ``A_out=None``: eşit çıkış
    basıncı. ``parallel``: toplayıcı akışı dağıtıcıyla aynı yönde (Z), değilse
    ters (U). Momentum katsayıları varsayılan 1 = sürtünmesiz kuram; gerçek
    tee'de deneyle belirlenir (KARAR/ölçüm gerekir).
    """
    if min(n, mdot_total, rho, R, A_in) <= 0:
        raise ValueError('branch count, flow, density, branch resistance and '
                         'manifold area must be positive')
    m = np.full(n, mdot_total / n)
    for it in range(20000):
        Vi = (mdot_total - np.concatenate([[0], np.cumsum(m)])) / (rho * A_in)
        # j. dalın basıncı: önceki dalların ayrılmasından SONRAKİ kesit
        # (dal ayrılırken yarı yarıya: orta değer, 2. mertebe).
        Vj = 0.5 * (Vi[:-1] + Vi[1:])
        pin = regain * rho * (Vi[0] ** 2 - Vj ** 2)
        if D_in and spacing:
            pin -= np.concatenate([[0], np.cumsum(
                f * spacing / D_in * rho * Vi[1:-1] ** 2 / 2)])
        pout = np.zeros(n)
        if A_out:
            if parallel:
                U = np.concatenate([[0], np.cumsum(m)]) / (rho * A_out)
            else:
                U = (mdot_total - np.concatenate([[0], np.cumsum(m)])) / (
                    rho * A_out)
            Uj = 0.5 * (U[:-1] + U[1:])
            pout = -collect * rho * Uj ** 2
            if D_out and spacing:
                s = np.concatenate([[0], np.cumsum(
                    f * spacing / D_out * rho * U[1:-1] ** 2 / 2)])
                pout = pout - s if parallel else pout + s
        w = pin - pout
        # Σ ṁ_j = toplam olacak ortak basınç: ikiye bölme
        lo, hi = -w.min(), -w.min() + 4 * R * mdot_total ** 2 + np.ptp(w)
        for _ in range(200):
            c = 0.5 * (lo + hi)
            t = np.sqrt(np.maximum(w + c, 0) / R).sum()
            lo, hi = (c, hi) if t < mdot_total else (lo, c)
        yeni = np.sqrt(np.maximum(w + c, 0) / R)
        fark = np.max(abs(yeni - m)) / (mdot_total / n)
        m = 0.5 * (m + yeni)
        if fark < tol:
            break
    else:
        raise RuntimeError('manifold distribution did not converge')
    m = m * mdot_total / m.sum()
    ort = mdot_total / n
    return {'mdot': m, 'min_ratio': float(m.min() / ort),
            'max_ratio': float(m.max() / ort), 'iterations': it + 1,
            'manifold_velocity': mdot_total / (rho * A_in)}
