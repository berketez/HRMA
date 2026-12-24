"""G9: radyal satır örtük adım, keskin temas sınırlayıcısı, ön koşullu alev.

Ölçütler: docs/scofield/raw/OH/V310/son-yanma/OLCUT.md (S, K, O satırları).
"""

import json
import pathlib
import sys

import numpy as np
import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
YANMA = KOK / 'native' / 'cfd' / 'tools' / 'yanma'
sys.path.insert(0, str(YANMA))

from hrma.cfd_native import reactive as rx  # noqa: E402
from tests.cfd_native.test_euler_ortak import cekirdek  # noqa: E402
from tests.cfd_native.test_rx_ortak import ACIK, IKI, cozucu, durum, eksenel_ag, gaz, tup  # noqa: E402
from tests.cfd_native.test_rx_tasinim import iki_gaz_riemann  # noqa: E402

SATIR = dict(implicit='radial_line', sweeps=2, precondition=True)
#: Örnek hibrit motorun portu ve A20'nin yakınsamayan uzak portu.
ORNEK = dict(P=30.0e5, D=0.0797964856, L=0.66275624585, G=250.0)
UZAK = dict(P=20.0e5, D=0.045, L=0.66275624585, G=346.0)


def port(v, duzey='coarse', T_ox=700.0, **ek):
    """Ürünün port vakası, A19'un karışım uzunluğuyla (kıyas değerleri onundur);
    ``ek`` çözücü seçeneklerini değiştirir."""
    ek = {'turbulence': 'mixing_length_bl', **ek}
    class Yerel:
        def __getattr__(self, ad):
            return getattr(cekirdek(), ad)

        def RxSolver(self, *a, **k):
            return cekirdek().RxSolver(*a, **{**k, **ek})
    c = rx.HybridPort(Yerel(), dict(
        chamber_pressure_pa=v['P'], oxidizer_flux_kg_m2_s=v['G'],
        oxidizer_inlet_temperature_k=T_ox, port_diameter_m=v['D'],
        grain_length_m=v['L'], fuel='htpb', case='hybrid_port'), duzey)
    c.solver.set_threads(2)
    return c


# --- S1: kök açık şemayla aynı ------------------------------------------------
def boru(kip, adim, tol, **ek):
    """Laminer, ısıtılan borunun girişi (iki tür, tepkimesiz)."""
    r = 0.01 * (1.0 - np.linspace(1.0, 0.0, 13) ** 1.6)
    ag = eksenel_ag(np.linspace(0.0, 0.1, 9), r)
    g = gaz([28.0, 32.0], [1.4, 1.4], mu0=2.0e-4, T_mu=300.0, n=0.7, Pr=0.7)
    u, T, p = 4.0, 300.0, 1.0e5
    # Bileşim girişte yarıçapla değişir: tür denklemi de sınanır.
    y = 0.2 + 0.6 * ag.rc[0] / ag.rc[0].max()
    Y = np.stack([y, 1.0 - y], axis=-1)
    R = Y @ g['R']
    c = cozucu(ag, gas=g, flux_form='ausm_up', limiter='van_albada', shock_sensor=False,
               u_ref=u, viscous=True,
               inlet=dict(kind='mass_flux', G=p / (R * T) * u, T=np.full(ag.nj, T), Y=Y),
               outlet=dict(kind='pressure', pb=p), wall=dict(kind='noslip', T=np.full(ag.ni, 500.0)))
    U, RY = durum(c, ag, p, T, u, 0.0, np.broadcast_to(Y, (ag.ni, ag.nj, 2)))
    d = c.steady(U, RY, adim, chemistry=False, tol=tol, precondition=True, rho_scale=u * p / (R[0] * T) / 0.1,
                 energy_scale=u * p / (R[0] * T) / 0.1 * 3.0e5, **ek)
    return c.primitives(d['U'], d['rhoY']), d, u


def test_s1_satir_ortuk_ve_acik_adim_ayni_koke_gider():
    a, da, u = boru('satir', 4000, 1e-9, implicit='radial_line', cfl=5.0, cfl_start=0.1, adaptive=True)
    b, db, _ = boru('acik', 200000, 1e-9, cfl=0.8)
    assert da['converged'] and db['converged'], (da['rho_residual'][-1], db['rho_residual'][-1])
    assert da['steps'] * 5 < db['steps'], (da['steps'], db['steps'])
    for ad, olcek in (('p', 1.0e5), ('T', 300.0), ('uz', u), ('ur', u), ('Y', 1.0)):
        assert np.abs(a[ad] - b[ad]).max() / olcek <= 1e-6, ad


# --- S7: matris ⟷ sayısal türev -----------------------------------------------
def test_s7_blok_kalintinin_turevidir():
    """Birinci mertebe kalıntının (p, u_z, u_r, T) türevi, altı hücrede ≤ %5.

    Seçilen hücrelerde yüz akısının yönü bozma içinde değişmez (üst akım kırığı).
    """
    c = port(ORNEK, second_order=False, turbulence='none')
    U, RY = c.seed(rx.record_path(rx.RECORDS['hybrid_port', 'coarse']))
    c.before()
    s, k, V = c.solver, c.gas.chemistry, c.mesh.metrics[2]
    D, L = s.line_blocks(U, RY, False)
    w = s.primitives(U, RY)
    ni, nj, ns = w['Y'].shape
    alan = [w[a].copy() for a in ('p', 'uz', 'ur', 'T')]

    def satir(q, i, j):
        r = s.residual(*s.state(q[0], q[3], q[1], q[2], w['Y']))
        ru, ry, y = r['dU'][i, j], r['drhoY'][i, j], np.ascontiguousarray(w['Y'][i, j])
        uz, ur, T = w['uz'][i, j], w['ur'][i, j], w['T'][i, j]
        h = np.array([k.enthalpy_species(q_, T) for q_ in range(ns)])
        a, b, ys = ru[1] - uz * ru[0], ru[2] - ur * ru[0], ry - y * ru[0]
        H = k.enthalpy(T, y) + 0.5 * (uz * uz + ur * ur)
        return V[i, j] * np.array([ru[0], a, b, ru[3] - H * ru[0] - uz * a - ur * b - h @ ys])
    adim, olcek = (0.5, 1e-4, 1e-4, 1e-3), np.array([c.G * c.u_in, c.u_in, c.u_in, 1000.0])
    for i, j in ((8, 31), (8, 30), (8, 20), (8, 3), (8, 0), (17, 15)):
        boy = np.abs(D[i * nj + j][:4, :4] * olcek).max(1, keepdims=True)
        for di, dj, M in ((0, 0, D), (-1, 0, L[0]), (1, 0, L[1]), (0, -1, L[2]), (0, 1, L[3])):
            if not (0 <= i + di < ni and 0 <= j + dj < nj):
                continue
            J = np.zeros((4, 4))
            for v in range(4):
                f = []
                for e in (1, -1):
                    q = [a.copy() for a in alan]
                    q[v][i + di, j + dj] += e * adim[v]
                    f.append(satir(q, i, j))
                J[:, v] = (f[1] - f[0]) / (2 * adim[v])
            fark = np.abs((M[i * nj + j][:4, :4] - J) * olcek) / boy
            assert fark.max() <= 0.05, (i, j, di, dj, fark)


# --- S3: iş parçacığı ----------------------------------------------------------
def test_s3_is_parcacigindan_bagimsiz():
    sonuc = []
    for n in (1, 2, 3):
        c = port(ORNEK)
        c.solver.set_threads(n)
        U, RY = c.start()
        c.before()
        d = c.solver.steady(U, RY, 12, **c.settings(0))
        sonuc.append(d['U'].tobytes() + d['rhoY'].tobytes() + d['mu_t'].tobytes())
    assert sonuc[0] == sonuc[1] == sonuc[2]


# --- S4, S5: port sıfırdan yakınsar --------------------------------------------
def yakinsat(c, en_cok=1200):
    U, RY = c.start()
    adim, d = 0, None
    while adim < en_cok:
        c.before()
        d = c.solver.steady(U, RY, c.slice_steps, **c.settings(adim))
        U, RY, adim = d['U'], d['rhoY'], adim + c.slice_steps
        c.pace(d)
        sapma = c.after(d)
        if d['rho_residual'][-1] < 1e-4 and sapma < 1e-2:
            break
    return c.solver.primitives(U, RY), d, rx.closures(c, d), adim, sapma


@pytest.mark.parametrize('vaka', (ORNEK, UZAK), ids=('ornek', 'uzak'))
def test_s4_s5_port_sifirdan_yakinsar(vaka):
    c = port(vaka)
    w, d, k, adim, sapma = yakinsat(c)
    assert d['rho_residual'][-1] < 1e-4 and sapma < 1e-2, (adim, d['rho_residual'][-1], sapma)
    assert abs(k['mass']) <= 1e-2 and abs(k['element']) <= 1e-2 and abs(k['energy']) <= 2e-2
    assert w['T'].max() < c.equilibrium_peak()
    if vaka is ORNEK:       # A19'un kayıtlı koşusu: 0,540 MW/m² (z = 0,319 m), 3489 K
        ozet = json.loads(rx.record_path('gercek_port_18x32.json').read_text(encoding='utf-8'))
        i = int(np.argmin(np.abs(c.mesh.zc[:, 0] - 0.3193342)))
        assert d['wall']['q_W_m2'][i] / 1e6 == pytest.approx(ozet['istasyonlar'][2]['q_w_MW_m2'], rel=0.05)
        assert w['T'].max() == pytest.approx(3489.0, rel=0.01)


# --- O1, K2: ön koşullu alev yanar kalır ---------------------------------------
def test_o1_on_kosullu_satir_ortuk_alev_sonmez():
    """CH₄/O₂ karşı akışlı alev, denge levhasından başlar, ön koşullama AÇIK."""
    pytest.importorskip('cantera')
    import gercek_alev as ga
    ag, c = ga.kur(60)
    c.set_threads(2)
    U, RY = ga.baslangic(ag, c)
    d = c.steady(U, RY, 3000, cfl=5.0, cfl_start=0.01, adaptive=True, tol=1e-5, **SATIR, **ga.olcek())
    w = c.primitives(d['U'], d['rhoY'])
    kayit = json.loads((YANMA / 'cikti' / 'gercek_alev_60.json').read_text(encoding='utf-8'))
    assert d['converged'], d['rho_residual'][-1]
    T = w['T'][:, 0]
    assert T.max() == pytest.approx(kayit['T_tepe_K'], rel=1e-3)          # ön koşulsuz koşunun kökü
    assert T.max() == pytest.approx(kayit['T_tepe_cantera_K'], rel=2e-2)
    z = 1e3 * ag.zc[int(np.argmax(T)), 0]
    assert abs(z - kayit['z_tepe_cantera_mm']) <= 0.27
    kutle, oge = ga.oge_dengesi(d)
    assert abs(kutle) <= 1e-3 and max(map(abs, oge.values())) <= 1e-3


# --- K1: iki gazlı şok tüpü, keskin temas --------------------------------------
def sok_l1(n, sinirlayici):
    ag = tup(n)
    c = cozucu(ag, gas=IKI, flux_form='double_flux', limiter=sinirlayici, **ACIK)
    sol = ag.zc < 0.5
    U, RY = durum(c, ag, np.where(sol, 1e6, 1e5), np.where(sol, 600.0, 300.0), 0.0, 0.0,
                  np.where(sol[..., None], [0.0, 1.0], [1.0, 0.0]))
    t = 2.0e-4
    d = c.advance(U, RY, 10 ** 6, cfl=0.6, global_dt=True, t_end=t)
    w = c.primitives(d['U'], d['rhoY'])
    RL, RR = IKI['R'][1], IKI['R'][0]
    rl = 1e6 / RL / 600.0
    kesin, ps, us = iki_gaz_riemann((rl, 0.0, 1e6, 5 / 3), (1e5 / RR / 300.0, 0.0, 1e5, 1.4),
                                    ag.zc[:, 0] - 0.5, t)
    plato = np.abs((ag.zc[:, 0] - 0.5) / t - us) < 0.15 * us
    yayilan = int(((w['Y'][:, 0, 1] > 0.05) & (w['Y'][:, 0, 1] < 0.95)).sum())
    return (np.abs(w['rho'][:, 0] - kesin[:, 0]).mean() / rl, np.median(w['p'][plato, 0]) / ps - 1,
            np.median(w['uz'][plato, 0]) / us - 1, yayilan)


def test_k1_keskin_temas_sinirlayicisi():
    """Temas 9 hücreden 3 hücreye iner; 0,01 sınırı 800 hücrede tutar (400'de tutmaz)."""
    dar, genis, ince = sok_l1(400, 'sharp_contact'), sok_l1(400, 'minmod'), sok_l1(800, 'sharp_contact')
    assert dar[3] <= 4 < genis[3] and dar[0] < 0.75 * genis[0], (dar, genis)
    assert ince[0] <= 0.01, ince
    assert max(abs(dar[1]), abs(dar[2])) <= 1e-3, dar        # p ve u platosu bozulmaz


def test_keskin_temas_basinc_dalgasi_uretmez():
    """Türler arası temas, düzgün p ve u ile taşınır: p ve u yuvarlama düzeyinde kalır (R2)."""
    ag = tup(100)
    c = cozucu(ag, gas=IKI, flux_form='double_flux', limiter='sharp_contact',
               inlet=dict(kind='periodic'), outlet=dict(kind='periodic'))
    orta = np.abs(ag.zc - 0.5) < 0.2
    U, RY = durum(c, ag, 1e5, np.where(orta, 600.0, 300.0), 50.0, 0.0,
                  np.where(orta[..., None], [0.0, 1.0], [1.0, 0.0]))
    w = c.primitives(*[c.advance(U, RY, 300, cfl=0.6, global_dt=True)[a] for a in ('U', 'rhoY')])
    assert np.abs(w['p'] / 1e5 - 1).max() <= 1e-10 and np.abs(w['uz'] / 50.0 - 1).max() <= 1e-10
    assert w['Y'].min() >= 0.0 and np.abs(w['Y'].sum(-1) - 1).max() <= 1e-12


# --- Fail-closed ----------------------------------------------------------------
def test_satir_ortuk_adli_ret():
    ag = tup(4)
    c = cozucu(ag, gas=IKI, flux_form='conservative', **ACIK)
    U, RY = durum(c, ag, 1e5, 300.0, 0.0, 0.0, [1.0, 0.0])
    with pytest.raises(ValueError, match="'ausm_up'"):
        c.steady(U, RY, 1, chemistry=False, implicit='radial_line')
    c = cozucu(ag, gas=IKI, flux_form='ausm_up', u_ref=10.0, **ACIK)
    for ek in (dict(implicit='satir'), dict(implicit='radial_line', sweeps=0),
               dict(implicit='radial_line', mu_t_relax=0.0)):
        with pytest.raises(ValueError):
            c.steady(U, RY, 1, chemistry=False, **ek)


# --- T1, T2: taşınan türbülans modeli (Spalart–Allmaras), tepkimesiz ------------
HAVA = dict(W=28.9647, gamma=1.4)
#: NASA TMR 2DZP, SA, M = 0,2: x = 0,970084'te c_f (CFL3D ve FUN3D'nin ince ağ değeri;
#: kaynak künyesi native/cfd/tools/ns3d/duz_levha.py).
TMR_X, TMR_CF = 0.970084071, 2.70562153e-3


def _yakinsat(c, U, RY, olcek, tur=60, **ek):
    cfl = 0.05
    for _ in range(tur):
        d = c.steady(U, RY, 50, cfl=5.0, cfl_start=cfl, adaptive=True, chemistry=False, rho_scale=olcek,
                     energy_scale=olcek * 3e5, **SATIR, **ek)
        U, RY, cfl = d['U'], d['rhoY'], d['cfl']
        if d['rho_residual'][-1] < 1e-6:
            return d, c.primitives(U, RY)
    raise AssertionError(('yakınsamadı', d['rho_residual'][-1]))


def _hava_cozucu(ag, u, rho, mu, turb, duvar):
    g = gaz([HAVA['W']], [HAVA['gamma']], mu0=mu, T_mu=300.0, n=0.0, Pr=0.72)
    c = cozucu(ag, gas=g, flux_form='ausm_up', limiter='van_albada', shock_sensor=False, viscous=True, u_ref=u,
               turbulence=turb, wall=dict(kind=duvar), outlet=dict(kind='pressure', pb=1e5),
               inlet=dict(kind='mass_flux', G=np.full(ag.nj, rho * u), T=np.full(ag.nj, 300.0), Y=np.ones((ag.nj, 1))))
    c.set_threads(2)
    return c


def test_t1_sa_duz_levha_tmr():
    from tests.cfd_native.test_rx_ortak import duzlemsel_ag
    R = 8.31446261815324 / (HAVA['W'] * 1e-3)
    u, rho, H = 0.2 * np.sqrt(1.4 * R * 300.0), 1e5 / (R * 300.0), 0.3
    mu = rho * u / 5e6                              # birim boyda Re = 5e6
    y = H - rx.geometric(56, H, 6e-6)[::-1]
    y[0] = 0.0
    ag = duzlemsel_ag(*np.meshgrid(rx.geometric(48, 2.0, 2e-3), y, indexing='ij'))
    c = _hava_cozucu(ag, u, rho, mu, 'sa', 'noslip')
    delta = 0.37 * ag.zc * (rho * u * ag.zc / mu) ** -0.2
    U, RY = durum(c, ag, 1e5, 300.0, u * np.clip((H - ag.rc) / delta, 1e-3, 1.0) ** (1 / 7), 0.0, [1.0])
    d, w = _yakinsat(c, U, RY, rho * u / 2)
    cf = np.interp(TMR_X, ag.zc[:, 0], d['wall']['tau_Pa']) / (0.5 * rho * u * u)
    assert abs(cf / TMR_CF - 1) <= 0.05, cf
    assert d['nu_tilde'].min() >= 0.0
    # Duvar yasası: ν̃ = κ u_τ y (alt tabaka ve log bölgesinin ortak çözümü), ilk üç hücrede.
    i = int(np.argmin(np.abs(ag.zc[:, 0] - TMR_X)))
    ut = np.sqrt(d['wall']['tau_Pa'][i] / rho)
    yasa = d['nu_tilde'][i, -3:] / (0.41 * ut * (H - ag.rc[i, -3:]))
    assert np.abs(yasa - 1).max() <= 0.05, yasa


def boru_surtunmesi(turb, Re=1e5, L_D=80.0, nz=60, nr=44):
    from scipy.optimize import brentq
    R, Rb = 8.31446261815324 / (HAVA['W'] * 1e-3), 0.05
    u, rho = 0.1 * np.sqrt(1.4 * R * 300.0), 1e5 / (R * 300.0)
    mu = rho * u * 2 * Rb / Re
    pk = brentq(lambda f: 1 / np.sqrt(f) - (2 * np.log10(Re * np.sqrt(f)) - 0.8), 1e-3, 0.1)   # Prandtl–Kármán
    r = Rb - rx.geometric(nr, Rb, 0.6 * mu / (rho * u * np.sqrt(pk / 8)))[::-1]
    r[0] = 0.0
    ag = eksenel_ag(rx.geometric(nz, L_D * 2 * Rb, 0.05 * L_D * 2 * Rb / nz), r)
    c = _hava_cozucu(ag, u, rho, mu, turb, 'noslip')
    U, RY = durum(c, ag, 1e5, 300.0, 1.2 * u * np.clip((Rb - ag.rc) / Rb, 1e-3, 1.0) ** (1 / 7), 0.0, [1.0])
    d, w = _yakinsat(c, U, RY, rho * u / (L_D * 2 * Rb))
    alan = np.diff(r ** 2) / Rb ** 2
    rb = (w['rho'] * alan).sum(1)
    ub = (w['rho'] * w['uz'] * alan).sum(1) / rb
    return ag.zc[:, 0] / (2 * Rb), 8 * d['wall']['tau_Pa'] / (rb * ub ** 2) / pk


def test_t2_sa_boru_prandtl_karman():
    z, oran = boru_surtunmesi('sa')
    gelismis = z > 40.0
    assert np.abs(oran[gelismis] - 1).max() <= 0.05, oran[gelismis]


# --- D1: δ'nın iki tanımı, hız tepesi yokken aynı --------------------------------
def test_d1_toplam_basinc_kenari_duz_akista_eskisiyle_ayni():
    z, a = boru_surtunmesi('mixing_length_bl', L_D=30.0)
    _, b = boru_surtunmesi('mixing_length_bl_p0', L_D=30.0)
    # Girişteki ilk %10: kütle akılı girişin köşesinde basınç kesit boyunca düzgün değildir.
    ic = z > 3.0
    assert np.abs(b[ic] / a[ic] - 1).max() <= 0.01, np.round(b / a - 1, 4)


# --- Yapılar: bellek ve kayan nokta denetimi (ASan + UBSan + tuzak) --------------
def test_debug_yapisi_temiz():
    """Satır örtük adım, türev blokları, ν̃ taşınımı ve keskin temas debug'da da yeşil."""
    import re
    import subprocess
    from tests.cfd_native import METIN, calistir_ortami, derle
    from tests.cfd_native.test_euler_ortak import EKLENTI_DEGISKENI, YAPI_DEGISKENI, eklenti_yolu
    bilgi = derle('debug')
    ortam = calistir_ortami(bilgi)
    ortam.update({YAPI_DEGISKENI: 'debug', EKLENTI_DEGISKENI: eklenti_yolu(bilgi),
                  'HRMA_CFD_DISABLE_NUMBA': '1', 'PYTHONPATH': str(KOK)})
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-k',
                        's3 or adli_ret or keskin_temas_basinc or kisa_sa', __file__],
                       cwd=KOK, env=ortam, capture_output=True, timeout=600, **METIN)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
    assert int(re.search(r'(\d+) passed', r.stdout).group(1)) == 4, r.stdout[-2000:]


def test_kisa_sa_portta_kosar_ve_alan_geri_verilir():
    """ν̃ dışarı verilir, geri konunca aynı koşu sürer; negatif ν̃ adlı ret."""
    c = port(ORNEK, turbulence='sa')
    U, RY = c.start()
    c.before()
    a = c.solver.steady(U, RY, 4, **c.settings(0))
    assert a['nu_tilde'].min() >= 0.0 and a['mu_t'].max() > 0.0
    b = port(ORNEK, turbulence='sa')
    b.before()
    b.solver.set_nu_tilde(a['nu_tilde'])
    c.solver.set_nu_tilde(a['nu_tilde'])
    ayar = dict(c.settings(4), cfl_start=a['cfl'])
    x, y = (s.solver.steady(a['U'], a['rhoY'], 3, **ayar) for s in (c, b))
    assert x['U'].tobytes() == y['U'].tobytes() and x['nu_tilde'].tobytes() == y['nu_tilde'].tobytes()
    with pytest.raises(ValueError, match='nu_tilde'):
        b.solver.set_nu_tilde(-a['nu_tilde'] - 1.0)
    with pytest.raises(ValueError, match="'sa'"):
        port(ORNEK).solver.set_nu_tilde(a['nu_tilde'])
