# hrma/cfd — oda içi akış: giriş halkaları, üfleyen duvar, ısı bölgesi, SST (CFD-R0)
"""Enjektör yüzünden boğaza kadar odanın içindeki akış (2B eksenel simetrik).

ÇÖZÜCÜ: yerel çekirdeğin çok türlü çözücüsünün kalıntısı (``RxTestSolver``), DEĞİŞTİRİLMEDEN;
kararlı kök burada sözde zamanlı Newton ile bulunur (``newton_march``).
Giriş yüzünde hücre başına kütle akısı alır (``G = 0``: enjektör yüzü), duvardan
kütle üfler. Türbülans Menter SST-2003m'dir (``sst.SstOperator``): μ_t akışla
sırayla güncellenir (her Newton adımından önce birkaç türbülans adımı).

GAZ: odanın denge gazı (motor yanıtının γ, molekül ağırlığı, T_c'si), sabit c_p.

KARIŞIM KESRİ Z (1 = yakıt akımı, 0 = oksitleyici) korunan skalerdir ve bu kipte akışı
etkilemez: yakınsamış akışta ayrıca çözülür (``mixture_fraction``). Çözücüye iki tür
olarak girer (aynı gaz, iki iz); T(Z), O/F(Z) ve c*(Z) CEA tablosundan son işlemdir.

ISI BÖLGESİ (``heat_release='zone'``): püskürtülen akım, serbest jet boyu kadar yolda oda
sıcaklığına ulaşır: q = ρ(c_pT_c − c_pT₀)/τ. Yanmanın karışmaya bağlı HIZI modellenmez;
gazın genleşmesi, hızlanması ve oda basıncı doğru kurulur. τ beyanlıdır (çağıran verir).
``heat_release='none'``: bütün akış T_c'dedir.
KARIŞIM SINIRLI YANMA (isteğe bağlı, ``couple_mixing``): buluşan yanar; ısı, Z'nin
taşınımından hesaplanıp akışa geri beslenir, akış ile Z dönüşümlü çözülür. Yavaştır.

MOMENTUM EŞDEĞERİ GAZ JETİ: püskürtü ve buharlaşma çözülmez. Her halka, sıvıyla
aynı debiyi ve aynı eksenel momentum akısını (ṁ v cosθ) gaz olarak taşır. Alan
belli olduğundan yoğunluk ρ = ṁ/(v A) çıkar; giriş sıcaklığı T = p/(ρR) yalnız bu
yoğunluğu veren sayıdır, püskürtülen akışkanın sıcaklığı DEĞİLDİR.

BİRİMLER SI. Motor yanıtı ``/calculate_liquid`` ya da ``/calculate`` gövdesidir.
"""

from __future__ import annotations

import time

import numpy as np

from hrma.cfd import chamber_grid as cg
from hrma.cfd.chamber_grid import ChamberInputError
from hrma.cfd.gas_transport import PRANDTL_TURBULENT
from hrma.constants import R_UNIVERSAL

#: Türbülanslı Prandtl ve Schmidt sayısı, ikisi eşit (Le_t = 1). BEYAN: kaynak
#: doğrulanmadı; TUM kör testinin sekiz koduna ait değerler 0,6–0,9'dur
#: (data/cfd_reaktif/deney/tum_tek_eleman.json, "[TUM-08] Tablo 1").
SCHMIDT_TURBULENT = 0.7
#: Türbülans adımının CFL sayısı.
SST_CFL = 10.0
#: Girişte türbülans: şiddet ve bandın genişliğine oranla boy ölçeği. BEYAN (tam
#: gelişmiş boru akışı için kullanılan alışılmış değerler; kaynak doğrulanmadı).
INLET_INTENSITY = 0.05
INLET_LENGTH_SHARE = 0.07
#: Yanmış gaz payının köşesini yuvarlayan ε; tasarım karışımında p = 1/(1 + √ε).
CORNER = 1.0e-3
#: Karışım sınırlı yanmada ısı alanının gevşetmesi (0,5 ilk çevrimde 9000 K verip kaldı,
#: 0,12 oturuyor; TUM vakası, ölçüldü) ve çevrim ölçütü.
COUPLING_RELAX, COUPLING_RELAX_MAX, COUPLING_TOL = 0.12, 0.3, 0.02
#: Yakınsama, art arda üç adımda birlikte: (1) Newton adımından sonraki kalıntı, (2) μ_t
#: yenilenince beliren kalıntı (türbülansın akışa etkisi hâlâ değişiyor mu), (3) kütle
#: dengesi. Kalıntı hücre başına açığın toplam debiye oranının karekök ortalamasıdır.
RESIDUAL_TOL = 1.0e-4
#: Yakınsadıktan sonra donmuş μ_t ile en çok bu kadar Newton adımı: Z'nin dengesi hücre
#: başına kütle açığıyla sınırlı olduğundan (mixture_fraction) o açık küçültülür.
POLISH_STEPS = 6
BALANCE_TOL = 1.0e-6
#: Türbülans boy ölçeğinin üst sınırı: ℓ = √k/(β*^¼ ω) ≤ bu pay × yerel yarıçap. Dolu
#: boruda karışım uzunluğunun eksendeki değeri 0,14 R'dir (Nikuradse bağıntısı,
#: native/cfd/src/rx_turb.hpp'deki künyeyle; kaynak doğrulanmadı). Sınır ω'yı alttan
#: tutar: geçici rejimde ω → 0 olup μ_t'nin patlamasını önler. Kararlı alanda sınırın
#: çalıştığı hacim payı ``length_limited`` olarak ölçülür ve yayımlanır.
LENGTH_SHARE = 0.14
SPECIES = ('yakit_izi', 'oksitleyici_izi')
#: Newton önce türevi sürekli sınırlayıcıyla (van Albada) yürür, oturunca minmod'a geçer
#: ve YAYIMLANAN çözüm minmod'unkidir: van Albada'da Z [0, 1] dışına 1,8e-2 taşıyordu,
#: minmod'da 2e-5 (sıvı oda, ölçüldü). Z ile akış AYNI sınırlayıcıyı kullanmalıdır; farklı
#: olunca kütle akıları uyuşmuyor, Z'ye sahte kaynak giriyordu (taşma 0,16).
SMOOTH_LIMITER, LIMITER = 'van_albada', 'minmod'

NOT_MODELLED = {
    'spray': ('sıvı püskürtü, damla ve buharlaşma çözülmez; halkalar aynı debi ve eksenel '
              'momentumla gaz jetidir',
              'liquid spray, droplets and evaporation are not solved; each ring is a gas jet with '
              'the same mass flow and axial momentum'),
    'finite_rate_chemistry': ('kimya hızı, tutuşma ve sönme yok: buluşan yanar',
                              'no finite-rate chemistry, ignition or extinction: mixed is burnt'),
    'three_dimensional_elements': ('tek tek delikler halkaya yayılır; çarpışan jetlerin delik '
                                   'yakınındaki karışması yok',
                                   'individual holes are smeared into rings; near-hole mixing of '
                                   'impinging jets is missing'),
    'film': ('film soğutma cidar dibinde gaz jetidir: sıvı filmin tutunması, buharlaşması ve cidarı '
             'soğutması çözülmez',
             'film cooling is a gas jet along the wall: the attached liquid film, its evaporation '
             'and its cooling of the wall are not solved'),
    'radiation': ('ışınım yok', 'no radiation'),
}


def native():
    from hrma.cfd_native import load
    return load('cfd')


# ---------------------------------------------------------------------------
# Gaz
# ---------------------------------------------------------------------------
class ChamberGas:
    """Odanın denge gazı: γ, R, T_c, p_c, μ(T) ve tasarım karışım kesri."""

    def __init__(self, gamma, R, T_c, p_c, of_design, mu_c, viscosity_exponent, prandtl):
        for name, v in (('gamma', gamma), ('R', R), ('T_c', T_c), ('p_c', p_c),
                        ('O/F', of_design), ('mu', mu_c), ('Pr', prandtl)):
            if not (np.isfinite(v) and v > 0.0):
                raise ChamberInputError('bad_gas', f'oda gazı geçersiz: {name} = {v}',
                                        f'invalid chamber gas: {name} = {v}')
        self.gamma, self.R, self.T_c, self.p_c = float(gamma), float(R), float(T_c), float(p_c)
        self.cp = self.gamma * self.R / (self.gamma - 1.0)
        self.Z_t = 1.0 / (1.0 + float(of_design))
        self.mu_c, self.n, self.Pr = float(mu_c), float(viscosity_exponent), float(prandtl)

    @classmethod
    def from_motor(cls, motor, motor_type):
        from hrma.cfd.gas_transport import resolve_gas_transport
        need = cg._need
        T = need(motor.get('chamber_temperature'), 'chamber_temperature')
        g = need(motor.get('gamma'), 'gamma')
        W = need(motor.get('molecular_weight'), 'molecular_weight')
        of = motor.get('mixture_ratio') if motor_type == 'liquid' else motor.get('of_ratio')
        t = resolve_gas_transport(gamma=g, T_ref=T, molecular_weight=W)
        return cls(g, R_UNIVERSAL / W, T, need(motor.get('chamber_pressure'), 'chamber_pressure') * 1e5,
                   need(of, 'O/F'), t.viscosity(T), t.viscosity_exponent, t.prandtl)

    def viscosity(self, T):
        return self.mu_c * (np.asarray(T, float) / self.T_c) ** self.n

    @property
    def c_star(self):
        g = self.gamma
        return np.sqrt(self.R * self.T_c / g) * ((g + 1) / 2) ** ((g + 1) / (2 * (g - 1)))

    def table(self):
        """RxTestSolver'ın ``gas`` sözlüğü: iki iz, ikisi de odanın gazı."""
        return dict(names=list(SPECIES), R=[self.R] * 2, cp=[self.cp] * 2, hf=[0.0] * 2,
                    Sc=[self.Pr] * 2, mu0=self.mu_c, T_mu=self.T_c, n=self.n, Pr=self.Pr,
                    T_ref=298.15, T_min=5.0, T_max=9000.0)


def tagged(Z):
    """Z'nin çözücüdeki bileşimi: Y_F = ¼ + ½Z. İki tür aynı gazdır, akış Z'den bağımsızdır;
    afin eşleme Z'nin [0, 1] dışına küçük taşmasını hataya çevirmeden ÖLÇTÜRÜR."""
    Z = np.asarray(Z, float)
    return np.stack([0.25 + 0.5 * Z, 0.75 - 0.5 * Z], axis=-1)


def burnt_share(Z, Z_t):
    """Buluşanın hepsi yanınca yanmış gazın payı p: min(Z/Z_t, (1−Z)/(1−Z_t))'nin düzgün biçimi.

    (1 − ε)p² − (a + b)p + ab = 0'ın küçük kökü: p ≤ min(a, b), uçlarda tam 0; ε = ``CORNER``.
    """
    Z = np.clip(np.asarray(Z, float), 0.0, 1.0)
    a, b = Z / Z_t, (1.0 - Z) / (1.0 - Z_t)
    return 2.0 * a * b / (a + b + np.sqrt((a - b) ** 2 + 4.0 * CORNER * a * b))


# ---------------------------------------------------------------------------
# Türbülans: donmuş akışta SST taşınımı
# ---------------------------------------------------------------------------
class SstField:
    """k ve ω; ``update`` verilen akışta bir satır örtük adım atar, μ_t döndürür.

    Kütle akısı hücre değerlerinden kurulur ve ayrık ıraksaması sıfır değildir;
    taşınım bu yüzden φ·Σṁ eklenerek ilerlemeli biçime çevrilir (sahte kaynak
    kalmaz). G = 0 olan giriş yüzünde (enjektör yüzü) k ve ω sıfır gradyanlıdır.
    """

    def __init__(self, grid, gas, inlet_G, wall_mdot=None):
        from hrma.cfd.wall_distance import wall_distance_field
        nat = native()
        a = np.ascontiguousarray
        self.nat, self.g, self.gas = nat, grid, gas
        # Merkez dört köşenin ortasıdır (ağırlık merkezi değil): ince duvar hücresinde ağırlık
        # merkezi eksenel yönde hücre kalınlığından çok kayar ve çekirdek ağı reddeder.
        mid = lambda q: a(0.25 * (q[1:, 1:] + q[1:, :-1] + q[:-1, 1:] + q[:-1, :-1]))
        op = nat.ViscousOperator(*(a(getattr(grid, k)) for k in (
            'Z', 'R', 'volume', 'area_planar', 'face_i', 'face_j')), mid(grid.Z), mid(grid.R))
        self.op = nat.sst.SstOperator(op)
        self.tr = nat.GasTransport(gamma=gas.gamma, T_ref=gas.T_c, mu_ref=gas.mu_c, cp=gas.cp,
                                   prandtl=gas.Pr, prandtl_turbulent=PRANDTL_TURBULENT,
                                   viscosity_exponent=gas.n)
        self.y = a(wall_distance_field(grid))
        self.G = np.asarray(inlet_G, float)
        self.wall_mdot = np.zeros(grid.ni) if wall_mdot is None else np.asarray(wall_mdot, float)
        self.k = self.w = self.k_in = self.w_in = None
        self.relax = 0.5
        self.l_max = LENGTH_SHARE * 0.5 * (grid.R[1:, -1] + grid.R[:-1, -1])[:, None]
        self.change = self.length_limited = np.nan
        # Değişim odada ölçülür: boğaz çevresinin duvar türbülansı odayı etkilemez.
        rw = self.l_max[:, 0]
        t = int(np.argmin(rw))
        self.room = (np.arange(grid.ni) < t) & (rw > 1.3 * rw[t]) if t else np.ones(grid.ni, bool)

    def start(self, w):
        u = np.hypot(w['uz'], w['ur'])
        nu = self.gas.viscosity(w['T']) / w['rho']
        ref = float(np.sqrt(np.average(u ** 2, weights=self.g.volume * w['rho'])))
        self.k = np.full(u.shape, 1.5 * (INLET_INTENSITY * ref) ** 2)
        self.w = np.maximum(self.k / (100.0 * nu), self.floor(self.k))

    def floor(self, k):
        """Boy ölçeği sınırının verdiği en küçük ω."""
        return np.sqrt(k) / (self.nat.sst.constants()['beta_star'] ** 0.25 * self.l_max)

    def set_inlet(self, u_in, width):
        """Bant hücrelerinde şiddet ve boy ölçeği; ötekilerde önceki adımın hücre değeri."""
        k = 1.5 * (INLET_INTENSITY * np.asarray(u_in, float)) ** 2
        self.k_in = np.maximum(k, 1e-12)
        bs = self.nat.sst.constants()['beta_star']
        self.w_in = np.sqrt(self.k_in) / (bs ** 0.25 * INLET_LENGTH_SHARE * np.asarray(width, float))

    def gradients(self, w):
        """(u_z,z  u_z,r  u_r,z  u_r,r): hücre merkezinde, duvar ve eksen değerleri dahil."""
        g = self.g
        def pad(f, axis_sign, wall):
            e = np.empty((g.ni, g.nj + 2))
            e[:, 1:-1], e[:, 0], e[:, -1] = f, axis_sign * f[:, 0], wall
            return e
        zw, rw = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1]), 0.5 * (g.R[1:, -1] + g.R[:-1, -1])
        z, r = pad(g.z_centers, 1.0, zw), pad(g.r_centers, -1.0, rw)
        def grad(f):
            fi, fj = np.gradient(f, axis=0)[:, 1:-1], np.gradient(f, axis=1)[:, 1:-1]
            return (fi * rj - fj * ri) / J, (fj * zi - fi * zj) / J
        zi, zj = np.gradient(z, axis=0)[:, 1:-1], np.gradient(z, axis=1)[:, 1:-1]
        ri, rj = np.gradient(r, axis=0)[:, 1:-1], np.gradient(r, axis=1)[:, 1:-1]
        J = zi * rj - zj * ri
        blow = -self.wall_mdot / w['rho'][:, -1]
        return grad(pad(w['uz'], 1.0, 0.0)) + grad(pad(w['ur'], -1.0, blow))

    def mass_flux(self, w):
        g = self.g
        fi, fj = np.empty((g.ni + 1, g.nj)), np.zeros((g.ni, g.nj + 1))
        mz, mr = w['rho'] * w['uz'], w['rho'] * w['ur']
        f = lambda s, a, b: 0.5 * ((a[0] + b[0]) * s[..., 0] + (a[1] + b[1]) * s[..., 1])
        fi[1:-1] = f(g.face_i[1:-1], (mz[:-1], mr[:-1]), (mz[1:], mr[1:]))
        fi[0] = self.G * np.hypot(g.face_i[0, :, 0], g.face_i[0, :, 1])
        fi[-1] = mz[-1] * g.face_i[-1, :, 0] + mr[-1] * g.face_i[-1, :, 1]
        fj[:, 1:-1] = f(g.face_j[:, 1:-1], (mz[:, :-1], mr[:, :-1]), (mz[:, 1:], mr[:, 1:]))
        fj[:, -1] = -self.wall_mdot * np.hypot(g.face_j[:, -1, 0], g.face_j[:, -1, 1])
        return fi, fj

    def update(self, w, steps=1):
        a, g = np.ascontiguousarray, self.g
        zz, zr, rz, rr = self.gradients(w)
        hoop = w['ur'] / g.r_centers
        # Genleşme (∇·u) yanmada büyüktür: üretim saptırıcı gerinimle, −⅔ρk∇·u ayrı
        # terimle alınır (P_k = μ_t(2S_ijS_ij − ⅔(∇·u)²) − ⅔ρk∇·u, sıkışabilir biçim).
        div = zz + rr + hoop
        S = np.sqrt(np.maximum(2 * (zz ** 2 + rr ** 2 + hoop ** 2) + (zr + rz) ** 2
                               - 2.0 / 3.0 * div ** 2, 0.0))
        fi, fj = self.mass_flux(w)
        net = (fi[1:] - fi[:-1] + fj[:, 1:] - fj[:, :-1]) / g.volume
        rho = w['rho']
        E = w['p'] / (self.gas.gamma - 1) + 0.5 * rho * (w['uz'] ** 2 + w['ur'] ** 2)
        U = a(np.stack([rho, rho * w['uz'], rho * w['ur'], E]))
        through = 0.5 * (np.abs(fi[1:]) + np.abs(fi[:-1]) + np.abs(fj[:, 1:]) + np.abs(fj[:, :-1]))
        dt = a(SST_CFL / (through / (rho * g.volume) + S + 1e-3 * S.max()))
        args = dict(mass_flux_i=a(fi), mass_flux_j=a(fj))
        for _ in range(steps):
            closed = ~(self.G > 0.0)
            ki, wi = np.where(closed, self.k[0], self.k_in), np.where(closed, self.w[0], self.w_in)
            q = self.op.residual(U, self.tr, R=self.gas.R, k=a(self.k), omega=a(self.w), strain=a(S),
                                 wall_distance=self.y, inlet_k=a(ki), inlet_omega=a(wi),
                                 corrected=True, **args)
            o = dict(rho=a(rho), dt=dt, sweeps=1, **args)
            dk = self.op.line_implicit_delta(
                'k', diag=a(q['diag_k'] + 2.0 / 3.0 * np.maximum(div, 0.0)),
                residual=a(q['residual_k'] + self.k * net - 2.0 / 3.0 * rho * self.k * div), **o)
            dw = self.op.line_implicit_delta('omega', diag=q['diag_omega'],
                                             residual=a(q['residual_omega'] + self.w * net), **o)
            new = self.nat.sst.positive_update(self.k, dk)
            self.change = float(np.abs(new - self.k)[self.room].max() / new[self.room].max())
            omega = self.nat.sst.positive_update(self.w, dw, self.nat.sst.OMEGA_STEP_FLOOR)
            low = self.floor(new)
            self.length_limited = float(g.volume[omega < low].sum() / g.volume.sum())
            # Kaynak terimlerinin anahtarları (F1, üretim sınırı) tek hücrede iki değer
            # arasında zıplıyordu (hibrit nozul duvarı, ölçüldü): eksik adım bunu söndürür.
            self.k = self.k + self.relax * (new - self.k)
            self.w = self.w + self.relax * (a(np.maximum(omega, low)) - self.w)
        return a(q['mu_t'])


# ---------------------------------------------------------------------------
# Akış
# ---------------------------------------------------------------------------
class ChamberFlow:
    """Ağ + bantlar + duvar → kararlı akış. ``run`` süre ya da ölçütle durur."""

    def __init__(self, grid, gas, bands, *, wall_mdot=None, wall_Z=1.0, wall_T=None,
                 heat_release='zone', heat_time=None, turbulence='sst', schmidt=SCHMIDT_TURBULENT,
                 isothermal_wall=None, outlet_pressure=None, wall_kind='noslip',
                 threads=2):
        if heat_release not in ('zone', 'none'):
            raise ValueError("heat_release 'zone' ya da 'none' olmalı")
        if heat_release == 'zone' and not (heat_time and np.isfinite(heat_time) and heat_time > 0.0):
            raise ValueError("heat_release='zone' pozitif heat_time [s] ister")
        self.heat_release, self.heat_time, self.heat_field = heat_release, heat_time, None
        if turbulence not in ('sst', 'none'):
            raise ValueError("turbulence 'sst' ya da 'none' olmalı")
        self.g, self.gas, self.bands = grid, gas, bands
        self.schmidt = schmidt
        self.nat = native()
        g, a = grid, np.ascontiguousarray
        rm = 0.5 * (g.R[0, 1:] + g.R[0, :-1])
        area = np.pi * (g.R[0, 1:] ** 2 - g.R[0, :-1] ** 2)
        G, Tin, Zin, uin = np.zeros(g.nj), np.full(g.nj, gas.T_c), np.zeros(g.nj), np.zeros(g.nj)
        width = np.full(g.nj, g.R[0, -1])
        #: Film bandının hücreleri: enjektör elemanının parçası değildir, eleman içi
        #: karışma ona uygulanmaz (``chamber_post.element_inlet``).
        self.film = np.zeros(g.nj, bool)
        for b in bands:
            m = (rm > b.r_in_m) & (rm < b.r_out_m)
            if not m.any() or abs(area[m].sum() / b.area_m2 - 1.0) > 1e-9:
                raise ChamberInputError('band_grid', 'halka bandı ağın hücre kenarlarına oturmuyor',
                                        'a ring band does not match the grid cell edges')
            G[m] = b.mdot_kg_s / b.area_m2
            if b.stream == 'film':
                self.film |= m
            Zin[m] = {'fuel': 1.0, 'film': 1.0, 'oxidizer': 0.0}.get(b.stream, gas.Z_t)
            uin[m], width[m] = b.v_axial_m_s, b.r_out_m - b.r_in_m
            Tin[m] = gas.p_c * b.v_axial_m_s / (G[m] * gas.R)
        self.G, self.area, self.Zin, self.uin, self.width = G, area, Zin, uin, width
        self.m_face = float((G * area).sum())
        self.wall_mdot = None if wall_mdot is None else a(np.asarray(wall_mdot, float))
        wall_area = np.hypot(g.face_j[:, -1, 0], g.face_j[:, -1, 1])
        self.m_wall = 0.0 if wall_mdot is None else float((self.wall_mdot * wall_area).sum())
        self.mdot = self.m_face + self.m_wall
        self.mZ = float((G * area * Zin).sum()) + self.m_wall * wall_Z
        self.Z_mean = self.mZ / self.mdot
        T_wall = gas.T_c if wall_T is None else float(wall_T)
        #: Karışım sınırlı yanmada P'nin kg'ı başına ısı: tasarım karışımı tam yanınca T = T_c.
        fuel = list(zip(G * area * Zin, Tin)) + [(self.m_wall * wall_Z, T_wall)]
        rest = list(zip(G * area * (1.0 - Zin), Tin)) + [(self.m_wall * (1.0 - wall_Z), T_wall)]
        mean = lambda q: sum(m * t for m, t in q) / max(sum(m for m, _ in q), 1e-300)
        self.h_burn = gas.cp * (gas.T_c - gas.Z_t * mean(fuel) - (1.0 - gas.Z_t) * mean(rest)
                                ) / float(burnt_share(gas.Z_t, gas.Z_t))
        if heat_release == 'none':
            Tin = np.full(g.nj, gas.T_c)
        self.Tin = Tin
        self.wall_Y, self.inlet_Y = tagged(wall_Z), tagged(Zin)
        wall = dict(kind=wall_kind)
        if self.wall_mdot is not None:
            wall.update(mdot=self.wall_mdot, Y=a(np.tile(self.wall_Y, (g.ni, 1))),
                        T=np.full(g.ni, T_wall))
        elif isothermal_wall is not None:
            wall['T'] = a(np.broadcast_to(np.asarray(isothermal_wall, float), (g.ni,)).copy())
        self.u_ref = max(self.mdot / (gas.p_c / (gas.R * gas.T_c) * np.pi * g.R[0, -1] ** 2), 1.0)
        make = lambda second, inlet_Y=self.inlet_Y, limiter=LIMITER: self.nat.RxTestSolver(
            a(g.face_i), a(g.face_j), a(g.volume), a(g.area_planar), a(g.Z), a(g.R),
            gas=gas.table(),
            inlet=(dict(kind='mass_flux', G=G, T=self.Tin, Y=inlet_Y)
                   if self.m_face > 0.0 else dict(kind='wall')),
            outlet=(dict(kind='extrapolate') if outlet_pressure is None else
                    dict(kind='characteristic', pb=float(outlet_pressure))), wall=wall, flux_form='ausm_up', viscous=True,
            shock_sensor=False, limiter=limiter, u_ref=self.u_ref, Pr_t=schmidt, Sc_t=schmidt,
            second_order=second)
        self.make = make
        # kalıntı, Jacobian'ı ve yaklaşma aşamasının düzgün sınırlayıcılı kalıntısı
        self.solver, self.first, self.smooth = (
            make(True), make(False), make(True, limiter=SMOOTH_LIMITER))
        for q in (self.solver, self.first, self.smooth):
            q.set_threads(int(threads))
        self.sst = SstField(grid, gas, G, self.wall_mdot) if turbulence == 'sst' else None
        self.U = self.RY = None
        self.inlet_Z = Zin
        self.wall_Z, self.mu_t = wall_Z, np.zeros((g.ni, g.nj))
        self.steps, self.log, self.last, self.converged = 0, [], None, False
        #: Her Newton adımından sonra günlük satırıyla çağrılır (arka plan işinin sayacı).
        self.on_step = None

    # -- başlangıç: yanmış gazla dolu, 1B kesitli lüle akışı
    def start(self, p0=None):
        g, k = self.g, self.gas
        rw = 0.5 * (g.R[1:, -1] + g.R[:-1, -1])
        t = int(np.argmin(rw))
        ratio = (rw / rw[t]) ** 2
        M = np.array([area_mach(x, k.gamma, i > t) for i, x in enumerate(ratio)])
        s = 1 + 0.5 * (k.gamma - 1) * M ** 2
        p0 = p0 or self.mdot * k.c_star / (np.pi * rw[t] ** 2)
        T, p = k.T_c / s, p0 / s ** (k.gamma / (k.gamma - 1))
        u = M * np.sqrt(k.gamma * k.R * T)
        if self.wall_mdot is not None:       # debi porta boyunca toplanır
            wa = np.hypot(g.face_j[:, -1, 0], g.face_j[:, -1, 1])
            u = u * np.minimum(1.0, (self.m_face + np.cumsum(self.wall_mdot * wa)) / self.mdot)
        y = np.clip((rw[:, None] - g.r_centers) / (0.1 * rw[:, None]), 1e-6, 1.0) ** (1 / 7)
        full = lambda x: np.ascontiguousarray(np.repeat(x[:, None], g.nj, axis=1))
        slope = np.gradient(rw, g.z_centers[:, 0])[:, None] * g.r_centers / rw[:, None]
        uz = np.ascontiguousarray(full(u) * y)
        Y = np.broadcast_to(tagged(self.Z_mean), (g.ni, g.nj, 2)).copy()
        self.U, self.RY = self.solver.state(full(p), full(T), uz, np.ascontiguousarray(uz * slope), Y)
        if self.sst:
            w = self.primitives()
            self.sst.start(w)
            self.sst.set_inlet(self.uin, self.width)
        return self

    def use_inlet_Z(self, Zin):
        """Akışı değiştirmeden giriş karışım kesrini değiştirir."""
        self.inlet_Z = Zin = np.asarray(Zin, float)
        mu_t = self.mu_t
        threads = self.solver.threads
        self.solver, self.first = (self.make(k, tagged(Zin)) for k in (True, False))
        self.smooth = self.make(True, tagged(Zin), SMOOTH_LIMITER)
        for q in (self.solver, self.first, self.smooth):
            q.set_threads(threads)
        self.set_mu_t(mu_t)
        self.mZ = float((self.G * self.area * Zin).sum()) + self.m_wall * self.wall_Z
        self.Z_mean = self.mZ / self.mdot

    def entering(self):
        """(ṁ, ṁ_yakıt): her kolonun ortasına kadar yüzden ve duvardan giren debi [kg/s]."""
        g = self.g
        wall = np.zeros(g.ni)
        if self.wall_mdot is not None:
            wall = self.wall_mdot * np.hypot(g.face_j[:, -1, 0], g.face_j[:, -1, 1])
            wall = np.cumsum(wall) - 0.5 * wall
        face = self.mZ - self.m_wall * self.wall_Z
        return self.m_face + wall, face + wall * self.wall_Z

    def heat_scale(self):
        """Odadan bir geçişin süresi [s] (yalnız ölçek)."""
        return float(self.g.Z[-1, 0]) / self.u_ref

    # -- korunan değişkenler: q = [ρ, ρu_z, ρu_r, ρE, ρZ]
    def pack(self):
        Z = self.Z_of(self.RY / self.U[..., :1])
        return np.concatenate([self.U, (Z * self.U[..., 0])[..., None]], axis=-1)

    @staticmethod
    def Z_of(Y):
        return 2.0 * Y[..., 0] - 0.5

    def unpack(self, q):
        rho = q[..., 0]
        if not (np.isfinite(q).all() and (rho > 0.0).all()):
            raise FloatingPointError('oda akışı: yoğunluk pozitif ve sonlu değil')
        Y = tagged(q[..., 4] / rho)
        a = np.ascontiguousarray
        return a(q[..., :4]), a(Y * rho[..., None])

    def rate(self, q, solver=None):
        """dq/dt; türlerin ayrı ayrı dengesi değil, Z'nin dengesi istenir."""
        d = (solver or self.solver).residual(*self.unpack(q))
        self.last = d
        r = 2.0 * d['drhoY'][..., 0] - 0.5 * d['dU'][..., 0]
        out = np.concatenate([d['dU'], r[..., None]], axis=-1)
        if self.heat_field is not None:
            out[..., 3] += self.heat_field
        elif self.heat_release == 'zone':
            out[..., 3] += self.heat(q)
        return out

    def burn_rate(self, Z):
        """Yanmış gazın üretimi ω [kg/m³s]: p(Z) alanını aynı işleçle taşıyınca kalan açık.

        ∇·(ρup) − ∇·(Γ∇p) = ω. Ayrıkça korunumludur: Σω V = çıkan yanmış gaz.
        """
        self.use_inlet_Z(np.zeros(self.g.nj))
        q = self.pack()
        q[..., 4] = burnt_share(Z, self.gas.Z_t) * q[..., 0]
        return -self.rate(q)[..., 4]

    def heat(self, q):
        """Isı bölgesi [W/m³]: ρ(c_pT_c − c_pT₀)/τ, T₀ yerel durgun sıcaklık. Z'den bağımsız."""
        k = self.gas                                    # e = h − RT, h = c_p(T − 298,15)
        kin = 0.5 * (q[..., 1] ** 2 + q[..., 2] ** 2) / q[..., 0]
        rho_cp_T0 = k.gamma * (q[..., 3] + q[..., 0] * k.cp * 298.15 - kin) + kin
        return (q[..., 0] * k.cp * k.T_c - rho_cp_T0) / self.heat_time

    def primitives(self):
        return self.solver.primitives(self.U, self.RY)

    def balance(self):
        d = self.last
        q = lambda f: 2.0 * f[4] - 0.5 * f[0]
        return dict(mass=float((d['flux_out'][0] - self.mdot) / self.mdot),
                    Z=float((q(d['flux_out']) - self.mZ) / self.mdot))

    def set_mu_t(self, mu_t):
        self.mu_t = mu_t
        for q in (self.solver, self.first, self.smooth):
            q.set_mu_t(mu_t)

    def run(self, seconds=50.0, tol=RESIDUAL_TOL, cfl_start=10.0, cfl_max=1e6, max_iterations=400,
            turbulence_steps=8):
        """Sözde zamanlı Newton: (1/Δτ − ∂R/∂q) δ = R; μ_t her adımda SST'den yenilenir."""
        if self.U is None:
            self.start()
        return newton_march(self, seconds, tol, cfl_start, cfl_max, max_iterations, turbulence_steps)

    def momentum_error(self):
        """Giriş yüzünün eksenel momentum akısı ile Σ ṁ v cosθ arasındaki bağıl fark."""
        m, on = self.G * self.area, self.G > 0.0
        rho = self.primitives()['p'][0][on] / (self.gas.R * self.Tin[on])
        want = float((m * self.uin)[on].sum())
        return abs(float((m[on] * self.G[on] / rho).sum()) / want - 1.0)

    def match_inlet_density(self):
        """Giriş sıcaklığını çözülen yüz basıncına göre yeniler: ρ = G/v tam sağlanır.

        Newton'un her adımından önce çağrılır; basınç oturunca momentum eşdeğeri de oturur.
        """
        if self.heat_release == 'none' or self.m_face == 0.0:
            return
        on = self.G > 0.0
        self.Tin = np.where(on, self.primitives()['p'][0] * self.uin / (np.where(on, self.G, 1.0) * self.gas.R),
                            self.Tin)
        self.use_inlet_Z(self.inlet_Z)


# ---------------------------------------------------------------------------
# Sözde zamanlı Newton (Jacobian: birinci mertebe kalıntının renkli farkı)
# ---------------------------------------------------------------------------
class Linear:
    """(D − ∂R/∂q)δ = b: 9 noktalı birinci mertebe Jacobian'ın LU'su + GMRES.

    Matris-vektör çarpımı GERÇEK (ikinci mertebe) kalıntının farkıdır; LU yalnız ön
    koşullayıcıdır, bu yüzden kararlı kök çözücünün kendi R = 0'ıdır.
    """
    COLORS = 5

    def __init__(self, ni, nj, scale):
        self.scale = np.asarray(scale, float)
        self.nv = nv = self.scale.size
        self.shape = (ni, nj, nv)
        i, j = np.meshgrid(np.arange(ni), np.arange(nj), indexing='ij')
        rows, cols, color = [], [], []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                a, b = i + di, j + dj
                ok = (a >= 0) & (a < ni) & (b >= 0) & (b < nj)
                rows.append((i * nj + j)[ok])
                cols.append((a * nj + b)[ok])
                color.append(((a % self.COLORS) * self.COLORS + b % self.COLORS)[ok])
        rows, cols, color = map(np.concatenate, (rows, cols, color))
        order = np.argsort(color, kind='stable')
        rows, cols, color = rows[order], cols[order], color[order]
        self.cut = np.searchsorted(color, np.arange(self.COLORS ** 2 + 1))
        self.rows, self.i, self.j = rows, i, j
        eq = np.arange(nv)
        self.I = np.broadcast_to((rows[:, None] * nv + eq)[:, None, :], (rows.size, nv, nv)).ravel()
        self.J = np.broadcast_to((cols[:, None] * nv + eq)[:, :, None], (rows.size, nv, nv)).ravel()
        self.lu = None

    def factor(self, flow, q, diagonal):
        """LU(D − ∂R₁/∂q), ölçekli değişkenlerde (q = ölçek·x)."""
        from scipy.sparse import csc_matrix, diags
        from scipy.sparse.linalg import splu
        nv = self.nv
        base = flow.rate(q, flow.first)[..., :nv].reshape(-1, nv)
        data = np.empty((self.rows.size, nv, nv))
        eps = 1.0e-7
        for c in range(self.COLORS ** 2):
            mask = (self.i % self.COLORS == c // self.COLORS) & (self.j % self.COLORS == c % self.COLORS)
            part = slice(self.cut[c], self.cut[c + 1])
            for v in range(nv):
                x = q.copy()
                x[mask, v] += eps * self.scale[v]
                d = (flow.rate(x, flow.first)[..., :nv].reshape(-1, nv) - base) / eps
                data[part, v] = d[self.rows[part]] / self.scale
        n = self.shape[0] * self.shape[1] * nv
        A = diags(np.repeat(diagonal.ravel(), nv), format='csc') - csc_matrix(
            (data.ravel(), (self.I, self.J)), shape=(n, n))
        self.lu = splu(A.tocsc(), permc_spec='MMD_AT_PLUS_A', diag_pivot_thresh=0.0,
                       options=dict(SymmetricMode=True))
        self.d = np.repeat(diagonal.ravel(), nv)

    def solve(self, flow, q, r, second=None, rtol=0.05, restart=25):
        from scipy.sparse.linalg import LinearOperator, gmres
        s = np.broadcast_to(self.scale, self.shape).ravel()
        nv = self.nv
        b = r[..., :nv].ravel() / s
        n = b.size

        def matvec(x):
            size = np.linalg.norm(x)
            if size == 0.0:
                return np.zeros(n)
            e = 1.0e-6 * np.sqrt(n) / size
            y = q.copy()
            y[..., :nv] += e * (x * s).reshape(self.shape)
            moved = flow.rate(y, second)[..., :nv].ravel() / s
            return self.d * x - (moved - b) / e

        x, _ = gmres(LinearOperator((n, n), matvec=matvec), b, rtol=rtol, restart=restart, maxiter=1,
                     M=LinearOperator((n, n), matvec=self.lu.solve))
        out = np.zeros_like(q)
        out[..., :nv] = (x * s).reshape(self.shape)
        return out


def newton_march(flow, seconds, tol, cfl_start, cfl_max, max_iterations, turbulence_steps):
    """SER adımlı sözde zaman ilerletmesi; ölçüt kalıntı ve kütle dengesi birlikte."""
    k, g = flow.gas, flow.g
    rho = k.p_c / (k.R * k.T_c)
    a = np.sqrt(k.gamma * k.R * k.T_c)
    scale = np.array([rho, rho * a, rho * a, rho * a * a, rho])
    flux = np.array([1.0, a, a, a * a, 1.0]) * flow.mdot
    nv = 4                                      # Z akışı etkilemez, sonra ayrıca çözülür
    norm = lambda r: float(np.sqrt(np.mean((r[..., :nv] * g.volume[..., None] / flux[:nv]) ** 2)))
    linear = Linear(g.ni, g.nj, scale[:nv])
    q, cfl, t0, streak = flow.pack(), cfl_start, time.perf_counter(), 0
    first_step, flow.converged = flow.steps, False
    smooth = not first_step                    # 1. aşama: düzgün sınırlayıcı
    pick = lambda: flow.smooth if smooth else flow.solver
    r = flow.rate(q, pick())
    size = norm(r)
    for it in range(first_step + 1, first_step + max_iterations + 1):
        flow.match_inlet_density()
        second = pick()
        if flow.sst:
            flow.sst.relax = min(0.5, 8.0 / (it - first_step))      # giderek küçülür: salınım söner
            flow.set_mu_t(flow.sst.update(flow.primitives(), turbulence_steps))
        r = flow.rate(q, second)
        drift = norm(r)
        dt = flow.solver.local_dt(flow.U, flow.RY, 1.0)
        linear.factor(flow, q, 1.0 / (cfl * dt))
        delta = linear.solve(flow, q, r, second)
        # hücre başına adım sınırı: ρ ve ρE bir adımda en çok yarıya iner ya da iki katına çıkar
        e = np.abs(q[..., 3]) + rho * a * a
        room = np.maximum.reduce([-2.0 * delta[..., 0] / q[..., 0], delta[..., 0] / q[..., 0],
                                  2.0 * np.abs(delta[..., 3]) / e, np.full(q.shape[:2], 1e-30)])
        cell = np.minimum(1.0, 1.0 / room)
        limited = float((cell < 1.0).mean())
        delta = delta * cell[..., None]
        lam = 1.0
        ok = False
        for _ in range(8):
            trial = q + lam * delta
            trial[..., 4] = trial[..., 0] * (q[..., 4] / q[..., 0])   # Z sabit, ρZ değil
            try:
                new = flow.rate(trial, second)
                ok = np.isfinite(new).all() and norm(new) < 3.0 * size + 1e-12
            except FloatingPointError:
                ok = False
            if ok:
                break
            lam *= 0.5
        if not ok:
            flow.rate(q, second)
            if max(size, drift) < tol and abs(flow.balance()['mass']) < BALANCE_TOL:
                streak = 2                       # daha iyi adım yok, ölçüt zaten sağlanıyor
            cfl = max(0.1 * cfl, 0.5)
            if cfl <= 0.5 and flow.log and flow.log[-1].get('cfl', 9.9) <= 0.5:
                raise FloatingPointError('oda akışı: Newton adımı kabul edilmedi (CFL tabanı)')
            flow.log.append(dict(step=it, residual=size, cfl=cfl, rejected=True))
            if streak < 2:
                continue
            trial, new, lam, limited = q, r, 0.0, 0.0
        q, r = trial, new
        flow.U, flow.RY = flow.unpack(q)
        fresh = norm(r)
        ratio = size / max(fresh, 1e-300)
        grow = min(3.0, max(1.5 if ratio > 0.7 else 0.5, 1.5 * ratio)) if lam > 0.9 else (
            1.0 if lam > 0.3 else 0.5)
        cfl = min(cfl_max, cfl * grow)
        size = fresh
        flow.steps = it
        entry = dict(step=it, residual=size, drift=drift, cfl=cfl, share=lam, limited=limited, seconds=time.perf_counter() - t0,
                     **flow.balance())
        if flow.sst:
            entry.update(k_change=flow.sst.change, length_limited=flow.sst.length_limited)
        flow.log.append(entry)
        if flow.on_step is not None:
            flow.on_step(entry)
        good = max(size, drift) < tol and abs(entry['mass']) < BALANCE_TOL
        streak = streak + 1 if good else 0
        if streak == 3 and smooth:
            smooth, streak, cfl = False, 0, min(cfl, 1.0e4)
            r = flow.rate(q)
            size = norm(r)
        elif streak == 3:                        # art arda üç adım: rastlantı değil
            flow.converged = True
            break
        if entry['seconds'] > seconds:
            break
    if flow.converged:                           # μ_t ve giriş donuk: hücre başına açığı kapat
        for _ in range(POLISH_STEPS):
            linear.factor(flow, q, 1.0 / (cfl_max * flow.solver.local_dt(flow.U, flow.RY, 1.0)))
            trial = q + linear.solve(flow, q, r, rtol=0.01)
            trial[..., 4] = trial[..., 0] * (q[..., 4] / q[..., 0])
            try:
                new = flow.rate(trial)
            except FloatingPointError:
                break
            if not norm(new) < size:
                break
            q, r, size = trial, new, norm(new)
            flow.log[-1].update(residual=size, **flow.balance())
        flow.U, flow.RY = flow.unpack(q)
        flow.rate(q)
    return flow


def couple_mixing(flow, seconds=300.0, relax=COUPLING_RELAX, tol=COUPLING_TOL, max_cycles=150):
    """Karışım sınırlı yanma: ısı = h_yanma·ω(Z), akış ↔ Z dönüşümlü (gevşetmeli) çözülür.

    ``flow`` ısı bölgesiyle yakınsamış olmalıdır (başlangıç alanı). Isı alanı her çevrimde
    ``relax`` payıyla yenilenir; fark küçülüyorsa pay yavaşça büyür (en çok
    ``COUPLING_RELAX_MAX``), büyüyorsa başa döner. ``change``: yeni ile kullanılan ısı alanının farkı / toplam
    ısı. Dönüş: {converged, cycles, change, burnt_share, log}; akış ``flow``'da kalır.
    """
    from hrma.cfd.mixture_fraction import solve_mixture_fraction
    if flow.h_burn <= 0.0:
        raise ChamberInputError('no_heat', 'giriş jetleri odadan sıcak: halka bandı çok geniş',
                                'the inlet jets are hotter than the chamber: ring band too wide')
    V, t0, log = flow.g.volume, time.perf_counter(), []
    flow.heat_field = flow.heat(flow.pack())
    change, k, share = np.inf, 0, relax
    for k in range(1, max_cycles + 1):
        Z, _ = solve_mixture_fraction(flow)
        omega = flow.burn_rate(Z)
        new = flow.h_burn * omega
        before, change = change, float((np.abs(new - flow.heat_field) * V).sum() / (np.abs(new) * V).sum())
        share = min(COUPLING_RELAX_MAX, 1.06 * share) if change < before else relax
        log.append(dict(cycle=k, change=change, burnt=float((omega * V).sum() / flow.mdot),
                        face_pressure_bar=float(np.average(flow.primitives()['p'][0], weights=flow.area) / 1e5),
                        seconds=time.perf_counter() - t0))
        if change < tol or log[-1]['seconds'] > seconds:
            break
        flow.heat_field = (1.0 - share) * flow.heat_field + share * new
        newton_march(flow, 60.0, RESIDUAL_TOL, 300.0, 1.0e6, 5, 8)
    newton_march(flow, 60.0, RESIDUAL_TOL, 1.0e3, 1.0e6, 60, 8)      # son ısı alanında tam oturt
    solve_mixture_fraction(flow)
    return dict(converged=bool(change < tol and flow.converged), cycles=k, change=change, burnt_share=log[-1]['burnt'], log=log)


def area_mach(ratio, g, supersonic):
    """A/A* → Mach (ikiye bölme)."""
    ratio = max(ratio, 1.0)
    f = lambda M: (2 / (g + 1) * (1 + 0.5 * (g - 1) * M * M)) ** ((g + 1) / (2 * (g - 1))) / M - ratio
    lo, hi = (1.0, 20.0) if supersonic else (1e-6, 1.0)
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if (f(mid) > 0) != supersonic else (lo, mid)
    return 0.5 * (lo + hi)
