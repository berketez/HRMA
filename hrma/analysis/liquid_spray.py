"""Püskürtme: damla boyu ve buharlaşma uzunluğu (V32/SIVI-KANAL).

Damla boyu bağıntılarının her biri kendi eleman tipine ve bandına kapılıdır;
bant dışında ``D_mass_median`` None döner. Buharlaşma, log-normal dağılımın
beş eşit kütleli grubunu oda boyunca yürütür (Priem, NACA TN 4098 modeli):
gaz hızı buharlaşan kesirle artar, damla sürüklenmeyle hızlanır, ısınır ve
buharlaşır; yanma buharlaşmaya göre sonsuz hızlıdır.

Kaynaklar (22 Ara 2026'da açıldı):
  * NASA SP-8089 (1976) s. 21-22, 25: Eş. 2 (benzemez ikili, 60°), Eş. 3
    (özellik düzeltmesi, 1/4 üssü), Eş. 4 (benzer ikili, 60°), Eş. 7 (açı).
  * NASA SP-194 (1972) s. 54 Eş. 2.2.3-23 (Mayer; gaz akışıyla sıyırma,
    B ≈ 0,3): eş eksenli eleman. s. 55: damla parçalanma ölçütü (yarıçapla
    We = 6, yani çapla 12).
  * NACA TN 4098 (Priem 1957): model, beş grup, n-heptan sonuçları.
  * Gaz taşınım özellikleri: Bartz yaklaşımı (NASA SP-125 Eş. 4-15/4-16):
    mu = 46,6e-10 M^0,5 T^0,6 lb/in s, Pr = 4γ/(9γ-5).
  * NACA TN 3985 (Priem 1957) Eş. 1-11: Ranz-Marshall Nu = Sh =
    2 + 0,6 Re^0,5 Pr^(1/3), Stefan düzeltmesi α, ısı geri taşıma Z, C_D.
"""
import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.special import erfinv

from hrma.constants import P_SEA_LEVEL_PA, R_UNIVERSAL

__all__ = ['smd_ingebo_impinging', 'smd_unlike_doublet', 'smd_like_doublet', 'smd_coaxial',
           'smd_showerhead', 'smd_triplet', 'lognormal_groups', 'sauter_from_median',
           'gas_transport', 'Liquid', 'vaporize', 'length_at']

_IN, _FT = 0.0254, 0.3048
_LBM_FT_S = 1.4881639436          # lbm/(ft s) → Pa s
_LBM_FT3 = 16.018463374
#: Shellwax 270 (SP-8089 s. 22): mu [lbm/ft s], sigma [dyn/cm], rho [lbm/ft³]
_WAX = 2.69e-3 * 17.0 / 47.7
WE_CRIT = 12.0                    # çapla (SP-194 s. 55: yarıçapla 6)
#: Bağıntıların türetildiği delik çapları SP-8089'da VERİLMEZ; aynı belge
#: metni 0,020-0,1 in enjektör deliklerinden söz eder. HRMA kapısı:
D_ORIFICE_BAND = (0.015 * _IN, 0.12 * _IN)
#: Fuller-Schettler-Giddings (1966) atom/molekül difüzyon hacimleri (Poling
#: vd. 5. bs. Tablo 11-1; kitap açılmadı, KAYNAK DOĞRULANMADI). Yanma gazı
#: H2O 13,1 / CO 18,0 / CO2 26,9 arası için 16 alınır.
DIFFUSION_VOLUME = {'n-Heptane': 148.3, 'Oxygen': 16.3, 'Water': 13.1,
                    'Methane': 25.1, 'Ethanol': 51.8, 'n-Propane': 66.2,
                    'NitrousOxide': 35.9, 'N2O': 35.9, 'n-Dodecane': 250.9}
_GAS_DIFF_VOLUME = 16.0
SIGMA_G_ROCKET = 2.3              # TN 4098 s. 8: enjektörlerde ~2,5; 2,3 eğrisi


def _kprop(mu, sigma, rho):
    x = mu / _LBM_FT_S * sigma * 1e3 / (rho / _LBM_FT3)
    return (x / _WAX) ** 0.25


def _sonuc(D, yontem, sorun, **ek):
    return {'D_mass_median': None if sorun else D, 'D_unchecked': D,
            'method': yontem, 'issues': sorun,
            'status': 'out_of_range' if sorun else 'evaluated', **ek}


def _delik_kapisi(*d):
    return ([] if all(D_ORIFICE_BAND[0] <= x <= D_ORIFICE_BAND[1] for x in d)
            else ['orifice diameter outside 0.015-0.12 in'])


def smd_unlike_doublet(d, d_other, V, V_other, rho, rho_other, mu, sigma,
                       angle_deg=60.0, profile=1.0):
    """SP-8089 Eş. 2: benzemez ikilide bu jetin kütle-medyan damla çapı [m].

    ``profile`` = P_c/P_j (jet ekseni/ortalama dinamik basınç): düz profil 1.
    Eş. 2 yakıt jeti için verilir; oksitleyiciye uygulanması HRMA kabulüdür.
    """
    s = _delik_kapisi(d, d_other)
    if not 55 <= angle_deg <= 65:
        s.append('included impingement angle is not 60 deg')
    PD = rho * V * V / (rho_other * V_other * V_other)
    D = (2.9e4 * (V / _FT) ** -0.766 * profile ** -0.65 * (d / _IN) ** 0.293
         * PD ** 0.165 * (d_other / d) ** 0.023 * _kprop(mu, sigma, rho)) * 1e-6
    return _sonuc(D, 'NASA SP-8089 Eq. 2 (unlike doublet, 60 deg)', s,
                  dynamic_pressure_ratio=PD)


def smd_like_doublet(d, V, rho, mu, sigma, angle_deg=60.0, profile=1.0):
    """SP-8089 Eş. 4 + Eş. 7 (açı): benzer ikili, kütle-medyan çap [m]."""
    s = _delik_kapisi(d)
    if not 60 <= angle_deg <= 90:
        s.append('included impingement angle outside 60-90 deg')
    D = (1.6e5 / (V / _FT) * profile ** -0.10 * (d / _IN) ** 0.57
         * _kprop(mu, sigma, rho) * (1.44 - 0.00734 * angle_deg)) * 1e-6
    return _sonuc(D, 'NASA SP-8089 Eq. 4/7 (like doublet)', s)


#: Ingebo dağılımı (Nukiyama-Tanasawa, hacim ~ D^5 e^{-3,915 D/D30}): medyan
#: ve Sauter çapı D30 cinsinden (gamma, k = 6).
INGEBO_MEDIAN_OVER_D30 = 5.670161 / 3.915
INGEBO_SMD_OVER_D30 = 5.0 / 3.915


def smd_ingebo_impinging(d, V, dV_gas, fluid='n-heptane', angle_deg=90.0):
    """NACA TN 4222 Eş. 10b: D_j/D30 = 2,64 (D_j V_j)^½ + 0,97 D_j ΔV.

    D [in], V [ft/s]. Ölçüm: n-heptan, 90° çift, 1 atm hava; delik 0,029-
    0,089 in, V 30-100 ft/s, ΔV 0-235 ft/s. Bant dışı/başka akışkan: sayı
    yalnız ``D_unchecked`` alanındadır.
    """
    di, v, dv = d / _IN, V / _FT, abs(dV_gas) / _FT
    s = [n for n, k in (
        ('orifice diameter outside 0.029-0.089 in', 0.0289 <= di <= 0.0891),
        ('jet velocity outside 30-100 ft/s', 29.9 <= v <= 100.1),
        ('gas velocity difference outside 0-235 ft/s', dv <= 235.1),
        ('impingement angle is not 90 deg', abs(angle_deg - 90) <= 5),
        ('liquid is not n-heptane', fluid == 'n-heptane')) if not k]
    D30 = d / (2.64 * math.sqrt(di * v) + 0.97 * di * dv)
    return _sonuc(D30 * INGEBO_MEDIAN_OVER_D30, 'NACA TN 4222 Eq. 10b', s,
                  D30=D30, D32=D30 * INGEBO_SMD_OVER_D30)


#: NACA TN 4098 s. 8: LOX/heptan üçlü (O-F-O) enjektörün c* ölçümüne uyan
#: kütle-medyan damla YARIÇAPI 70 µm (paralel jet 280, paralel levha 150), geo-
#: metrik standart sapma ~2,5.
TRIPLET_MEDIAN_DIAMETER = 2 * 70e-6
TRIPLET_SIGMA_G = 2.5
#: Değerin sınandığı yakıt deliği aralığı [m]: TM-79319 üçlüleri 1,40-1,57 mm.
#: TN 4098'deki enjektörün (NACA RM E55C22) çarpışan jet delik çapı metinde
#: verilmez; damla boyu delikle ÖLÇEKLENMEZ, bant dışı işaretlenir.
TRIPLET_FUEL_ORIFICE_BAND = (1.35e-3, 1.60e-3)


def smd_triplet(d_fuel, *, sigma_g=TRIPLET_SIGMA_G):
    """Üçlü (O-F-O) elemanda YAKIT damlasının kütle-medyan çapı [m].

    Üçlüde iki oksitleyici jet yakıt jetini iki yandan parçalar; ikili
    bağıntısı (SP-8089 Eş. 2) damlayı ~1,7 kat iri verir ve NASA TM-79319
    üçlülerinin buharlaşan kesrini 2,8/4,1 puan düşük gösterir. Bu değerle
    fark 0,4/0,8 puandır; hiç ayar görmediği öbür boylarda (12,57-17,07 in) ve
    sıvı metanda da en çok 0,9 puandır. Tek sayıdır: delik çapı, hız ve
    özellik bağımlılığı KAYNAKTA YOKTUR.
    """
    if d_fuel <= 0:
        raise ValueError('orifice diameter must be positive')
    a, b = TRIPLET_FUEL_ORIFICE_BAND
    s = [] if a <= d_fuel <= b else [
        'fuel orifice outside 1.35-1.60 mm: the triplet drop size is a single '
        'measured value and is not scaled with the orifice']
    return _sonuc(TRIPLET_MEDIAN_DIAMETER, 'NACA TN 4098 p. 8 (triplet '
                  'injector, 70 um mass-median radius)', s, sigma_g=sigma_g,
                  D32=sauter_from_median(TRIPLET_MEDIAN_DIAMETER, sigma_g))


def smd_coaxial(d_liquid, V_liquid, V_gas, rho_liquid, rho_gas, mu, sigma):
    """SP-194 Eş. 2.2.3-23 (Mayer): gaz akışıyla sıyrılan sıvı jet [m]."""
    dv = abs(V_gas - V_liquid)
    We = rho_gas * dv * dv * d_liquid / sigma
    s = [] if We >= 40.3 else ['gas Weber number below 40: stripping '
                               'atomization is not established']
    D = (9 * math.pi * 16 ** (1 / 3) * 0.3
         * (mu * math.sqrt(sigma / rho_liquid) / (rho_gas * dv * dv)) ** (2 / 3)
         if dv > 0 else math.inf)
    if D > d_liquid:
        s.append('predicted drop is larger than the jet')
    return _sonuc(D, 'NASA SP-194 Eq. 2.2.3-23 (Mayer)', s, gas_weber=We)


def smd_showerhead(d, V, V_gas, rho, rho_gas, mu, sigma):
    """Duş başlığı (çarpışmasız jet): gaz Weber rejimine göre çap [m].

    We_g < 0,4: Rayleigh kopması, 1,89 d. We_g > 40,3: Mayer sıyırması.
    Arada (rüzgâr etkili bölge) bağıntı YOK: yalnız üst sınır (jet çapı).
    Rejim sınırları Reitz/Lefebvre künyelidir; KAYNAK DOĞRULANMADI.
    """
    dv = abs(V - V_gas)
    We = rho_gas * dv * dv * d / sigma
    if We < 0.4:
        return _sonuc(1.89 * d, 'Rayleigh jet breakup (1.89 d)', [],
                      gas_weber=We)
    if We > 40.3:
        r = smd_coaxial(d, V, V_gas, rho, rho_gas, mu, sigma)
        r['method'] += ' applied to a free jet'
        return r
    return _sonuc(d, 'upper bound: jet diameter', [
        'wind-induced breakup (gas Weber 0.4-40): no sourced drop size'],
        gas_weber=We)


def sauter_from_median(D_m, sigma_g):
    """Log-normal kütle dağılımı: D32 = D_m exp(-ln²σ_g/2) (Hatch-Choate)."""
    return D_m * math.exp(-0.5 * math.log(sigma_g) ** 2)


def lognormal_groups(D_m, sigma_g, n=5):
    """Eşit kütleli n grubun çapları (TN 4098: %10, 30, 50, 70, 90)."""
    R = (np.arange(n) + 0.5) / n
    return D_m * np.exp(math.log(sigma_g) * math.sqrt(2) * erfinv(2 * R - 1))


def gas_transport(T, M, gamma):
    """Yanma gazı mu, cp, Pr, k (Bartz; SP-125 Eş. 4-15/4-16). M [g/mol]."""
    mu = 46.6e-10 * math.sqrt(M) * (T * 1.8) ** 0.6 * 17.857967
    Pr = 4 * gamma / (9 * gamma - 5)
    cp = gamma / (gamma - 1) * R_UNIVERSAL / M
    return {'mu': mu, 'cp': cp, 'Pr': Pr, 'k': mu * cp / Pr}


def diffusivity(T, p, M_a, M_b, v_a, v_b=_GAS_DIFF_VOLUME):
    """İkili gaz difüzyonu [m²/s], Fuller vd. (T [K], p [Pa], M [g/mol])."""
    return (1.0e-7 * T ** 1.75 * math.sqrt(1 / M_a + 1 / M_b)
            / (p / P_SEA_LEVEL_PA * (v_a ** (1 / 3) + v_b ** (1 / 3)) ** 2))


class Liquid:
    """Damla sıvısı. CoolProp akışkanı ya da 'rp1' (CR-168277 tablosu)."""

    def __init__(self, name, p, T0, T_gas):
        self.name, self.p, self.T0, self.diff = name, p, T0, None
        if name == 'rp1':
            from hrma.analysis.liquid_channel_cht import RP1Table
            self.t = RP1Table()
            self.Tc, self.pc, self.M = self.t.T_crit, self.t.p_crit, 170.0
            # Buhar cp'si: n-dodekan vekili (RP-1 buharı verisi yok).
            self.cpv = self._cp0('n-Dodecane', 0.5 * (T_gas + self.Tc))
            self.super = p >= self.pc
            if not self.super:
                raise ValueError('RP-1 vapour pressure is not available: '
                                 'subcritical vaporization is not evaluated')
            self.dh = self.t.h(650.0) - self.t.h(T0) + 3500.0 * (self.Tc - 650)
        else:
            from CoolProp.CoolProp import PropsSI
            self.P = PropsSI
            self.Tc, self.pc = PropsSI('Tcrit', name), PropsSI('Pcrit', name)
            self.M = PropsSI('M', name) * 1e3
            self.super = p >= self.pc
            if not self.super and name not in DIFFUSION_VOLUME:
                raise ValueError(f'no diffusion volume for {name}')
            self.vd = DIFFUSION_VOLUME.get(name)
            g = np.linspace(max(T0, PropsSI('Tmin', name) + 1), self.Tc - 0.5, 160)
            f = lambda a, q: np.asarray(PropsSI(a, 'T', g, 'Q', np.full(g.size, q),
                                                name))
            self.g, self.ps, self.rl, self.cl = g, f('P', 0), f('D', 0), f('C', 0)
            self.hv = f('H', 1) - f('H', 0)
            self.cl = np.minimum(self.cl, 4 * self.cl[0])
            self.cpv = self._cp0(name, 0.5 * (T_gas + 0.9 * self.Tc))
            if self.super:
                self.dh = PropsSI('H', 'T', self.Tc, 'P', p, name) - PropsSI(
                    'H', 'T', T0, 'P', p, name)

    @staticmethod
    def _cp0(name, T):
        """Buharın ideal gaz cp'si FİLM sıcaklığında (CoolProp cp0; akışkanın
        Tmax'ının üstünde Planck-Einstein terimleriyle dışa uzatma)."""
        from CoolProp.CoolProp import PropsSI
        return PropsSI('Cp0mass', 'T', T, 'P', 10.0, name)

    def at(self, T):
        if self.name == 'rp1':
            q = self.t.props(T)
            return float(q['rho']), float(q['cp']), 0.0, 0.0
        i = lambda y: float(np.interp(T, self.g, y))
        return i(self.rl), i(self.cl), i(self.hv), i(self.ps)


def _cd(Re):
    """Buharlaşan damla sürüklenmesi: 27 Re^-0,84 (Ingebo, NACA TN 3762;
    TN 3985 Eş. 11), HER Re'de. Re < 1'de Stokes. Katı küre eğrisi yüksek
    Re'de ~8 kat büyüktür: damla gaza çabuk uyar, buharlaşma kuyruğu uzar ve
    TN 4098 sonuçları tutmaz (%90 boyu 4,85 in, yayımlanan 2,95 in)."""
    if Re < 1e-6:
        return 0.0
    return 24 / Re if Re < 1 else 27 * Re ** -0.84


def vaporize(streams, *, p, T_gas, M_gas, gamma, U_final, area=None, L=1.0,
             transport=None, rtol=1e-5, method='BDF',
             quiescent=False, reynolds_radius='current'):
    """Buharlaşan spreyi oda boyunca yürüt.

    streams: [{'liquid': ad, 'T0', 'V0', 'D_m', 'sigma_g', 'share'}...];
    ``share`` toplam debideki pay. U_final: her şey buharlaşınca gaz hızı
    (silindirde). ``area(x)``: kesit/silindir kesiti oranı (konverjan için).
    ``quiescent``: bağıl hız yok sayılır (d² yasası denetimi).
    ``reynolds_radius``: 'current' damlanın o anki çapı (fiziksel, varsayılan);
    'initial' BAŞLANGIÇ çapı. TN 3985 Ek A Re'yi 2·r0·U·ρ_m/μ_m diye tanımlar:
    yayımlanan tek damla eğrisi yalnız böyle üretilir (%60-%99 noktaları
    -%7,5...+%2,8; 'current' ile kuyruk %26 uzar). Yani S3 farkı modelin
    değil, kaynağın Re tanımının izidir; yalnız kıyas için kullanılır.
    Döner: x, akış başına ve toplam buharlaşan kesir.
    """
    if reynolds_radius not in ('current', 'initial'):
        raise ValueError("reynolds_radius must be 'current' or 'initial'")
    if min(p, T_gas, M_gas, U_final, L) <= 0 or gamma <= 1:
        raise ValueError('gas state, final velocity and length must be positive')
    liq = [Liquid(s['liquid'], p, s['T0'], T_gas) for s in streams]
    G = [(i, D) for i, s in enumerate(streams)
         for D in lognormal_groups(s['D_m'], s['sigma_g'])]
    idx = np.array([i for i, _ in G])
    D0 = np.array([D for _, D in G])
    ng = D0.size
    pay = np.array([streams[i]['share'] / 5 for i in idx])
    m0 = np.array([math.pi / 6 * liq[i].at(streams[i]['T0'])[0] * D ** 3
                   for i, D in G])
    R = R_UNIVERSAL
    tr = transport or (lambda T: gas_transport(T, M_gas, gamma))
    A = area or (lambda x: 1.0)
    son = 1e-5                      # bu kütle kesrinin altı buharlaşmış sayılır

    def rhs(x, y):
        z, T, V = y[:ng], y[ng:2 * ng], y[2 * ng:]     # z = (m/m0)^(2/3)
        kes = np.clip(z, 0, 1) ** 1.5
        U = U_final * float((pay * (1 - kes)).sum()) / A(x)
        dz, dT, dV = np.zeros(ng), np.zeros(ng), np.zeros(ng)
        for j in range(ng):
            if z[j] <= son ** (2 / 3):
                continue
            lq = liq[idx[j]]
            Tl = min(max(T[j], lq.T0), lq.Tc - 0.5)
            rl, cl, hv, ps = lq.at(Tl)
            m = m0[j] * kes[j]
            d = (6 * m / (math.pi * rl)) ** (1 / 3)
            v = max(V[j], 0.3)
            Tf = 0.5 * (T_gas + Tl)
            f = tr(Tf)
            rf = p * M_gas / (R * Tf)
            dv = 0.0 if quiescent else U - v
            Re = (rf * abs(dv) * (D0[j] if reynolds_radius == 'initial'
                                  else d) / f['mu'])
            Nu = 2 + 0.6 * math.sqrt(Re) * f['Pr'] ** (1 / 3)
            if lq.super:
                # Kritik üstü: gizli ısı yok; yüzey T_c'ye gelir, gazlaşmayı
                # T0 → T_c entalpisi sınırlar (ln(1+B) film kuramı).
                B = lq.cpv * (T_gas - lq.Tc) / lq.dh
                w = math.pi * d * Nu * f['k'] / lq.cpv * math.log(1 + B)
                Tdot = 0.0
            else:
                pv = min(ps, 0.9999 * p)
                Dv = lq.diff or diffusivity(Tf, p, lq.M, M_gas, lq.vd)
                Sh = 2 + 0.6 * math.sqrt(Re) * (f['mu'] / (rf * Dv)) ** (1 / 3)
                w = (math.pi * d * Sh * Dv * lq.M / (R * Tf) * p
                     * math.log(p / (p - pv)))
                kz = w * lq.cpv / (math.pi * d * Nu * f['k'])
                Z = kz / math.expm1(kz) if kz > 1e-8 else 1.0
                q = math.pi * d * Nu * f['k'] * (T_gas - Tl) * Z
                Tdot = (q - w * hv) / (m * cl)
            dz[j] = -(2 / 3) * z[j] / m * w / v
            dT[j] = Tdot / v
            dV[j] = 0.75 * _cd(Re) * rf * dv * abs(dv) / (rl * d) / v
        return np.concatenate([dz, dT, dV])

    y0 = np.concatenate([np.ones(ng), [streams[i]['T0'] for i in idx],
                         [streams[i]['V0'] for i in idx]])
    bit = lambda x, y: float(np.max(y[:ng])) - 1.5 * son ** (2 / 3)
    bit.terminal = True
    c = solve_ivp(rhs, (0, L), y0, method=method, rtol=rtol, atol=1e-7,
                  events=bit, max_step=L / 50, first_step=1e-7 * L)
    if not c.success:
        raise RuntimeError('vaporization march failed: ' + c.message)
    kes = 1 - np.clip(c.y[:ng], 0, 1) ** 1.5
    top = np.array([(pay[:, None] * kes)[idx == i].sum(0)
                    / pay[idx == i].sum() for i in range(len(streams))])
    return {'x': c.t, 'fraction': top, 'total': (pay[:, None] * kes).sum(0),
            'T': c.y[ng:2 * ng], 'V': c.y[2 * ng:], 'group_D': D0,
            'z': c.y[:ng],
            'supercritical': [q.super for q in liq],
            'status': ('supercritical_estimate' if any(q.super for q in liq)
                       else 'evaluated')}


def length_at(x, fraction, hedef):
    """Buharlaşan kesrin ``hedef``e ulaştığı boy; ulaşmazsa None."""
    if fraction[-1] < hedef:
        return None
    i = int(np.argmax(fraction >= hedef))
    return float(np.interp(hedef, fraction[max(i - 1, 0):i + 1],
                           x[max(i - 1, 0):i + 1]))
