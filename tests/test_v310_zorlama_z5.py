"""Akış çözücülerinin zorlama sınamasında bulunan kusurlar (kulvar Z5, 26 Ara 2026).

Beklentiler bu dosyadaki kapalı form gaz dinamiğinden (NACA Report 1135'in
bağıntıları, HRMA işlevi çağrılmadan) ya da benzerlik çözümünden kurulur.
Yerel çekirdek isteyen sınama yoktur; hiçbiri atlanmaz.
"""
import math

import numpy as np
import pytest

from hrma.cfd3d import run3d


# --- bağımsız kapalı form ------------------------------------------------------
def alan_orani(M, g):
    return (1 / M) * ((2 / (g + 1)) * (1 + (g - 1) / 2 * M * M)) ** (
        (g + 1) / (2 * (g - 1)))


def mach(eps, g, ses_ustu=True):
    a, b = (1.0, 200.0) if ses_ustu else (1e-8, 1.0)
    for _ in range(200):
        m = 0.5 * (a + b)
        if (alan_orani(m, g) < eps) == ses_ustu:
            a = m
        else:
            b = m
    return 0.5 * (a + b)


def basinc_orani(M, g):
    return (1 + (g - 1) / 2 * M * M) ** (-g / (g - 1))


def sok_basinci(M, g):
    return 1 + 2 * g / (g + 1) * (M * M - 1)


def koni(eps, rt=0.025, yarim=15.0, daralma=6.0, duz=0.0):
    """Yay + koni + yay + koni nozul konturu [m]; ``duz``: silindir giriş boyu."""
    a, b = math.radians(30.0), math.radians(yarim)
    rc, re = rt * math.sqrt(daralma), rt * math.sqrt(eps)
    x1, r1 = -1.5 * rt * math.sin(a), rt + 1.5 * rt * (1 - math.cos(a))
    rk = min(0.5 * rc, 0.8 * (rc - r1) / (1 - math.cos(a)))
    r2 = rc - rk * (1 - math.cos(a))
    x3 = x1 - (r2 - r1) / math.tan(a) - rk * math.sin(a)
    p = [(x3 - duz, rc)] if duz else []
    p += [(x3 + rk * math.sin(t), rc - rk * (1 - math.cos(t)))
          for t in np.linspace(0, a, 30)]
    p += [(-1.5 * rt * math.sin(t), rt + 1.5 * rt * (1 - math.cos(t)))
          for t in np.linspace(a, 0, 40)]
    p += [(0.382 * rt * math.sin(t), rt + 0.382 * rt * (1 - math.cos(t)))
          for t in np.linspace(0, b, 20)[1:]]
    x4, r4 = p[-1]
    boy = (re - r4) / math.tan(b)
    p += [(x4 + s * boy, r4 + s * (re - r4)) for s in np.linspace(0, 1, 60)[1:]]
    x0 = p[0][0]
    return [[x - x0, r] for x, r in p]


# --- K0: 3B nozul işi geri basıncı ----------------------------------------------
GAZ = {'P0_Pa': 4.0e6, 'T0_K': 3200.0, 'gamma': 1.2, 'R_J_per_kgK': 350.0}


def test_3b_geri_basinc_sok_sinirinin_ustunde_adiyla_reddedilir():
    """P₀ 40 bar, ε = 8: 20 bar geri basınçta şok nozulun içindedir; iş "ok"
    ve geri basınçsız koşunun sayılarını döndürüyordu."""
    M = mach(8.0, 1.2)
    sinir = 4.0e6 * basinc_orani(M, 1.2) * sok_basinci(M, 1.2)
    y = run3d.run(dict(GAZ, nozzle_contour={'points': koni(8.0)},
                       Pb_Pa=2.0e6))
    assert y['status'] == 'rejected'
    ret = y['refused']
    assert (ret['code'], ret['field']) == ('back_pressure_shock', 'Pb_Pa')
    assert ret['values']['back_pressure_bar'] == 20.0
    assert ret['values']['limit_bar'] == pytest.approx(sinir / 1e5, rel=1e-6)
    # Sınırın iki yanı.
    run3d.check_back_pressure(0.999 * sinir, sinir)
    run3d.check_back_pressure(None, sinir)
    with pytest.raises(run3d.RunRefused):
        run3d.check_back_pressure(1.001 * sinir, sinir)


def test_3b_cikis_alanindan_sok_siniri_kapali_formla_ayni():
    """Eğik yüzlü, ses altı hücreli çıkış: ölçü yüze dik Mach'la, yalnız ses
    üstü yüzlerin alanıyla."""
    g, R = 1.2, 350.0
    M = np.array([[2.8, 3.1], [2.8, 0.4]])
    p = 1.0e5 * basinc_orani(M, g) * 40.0
    T = 3200.0 / (1 + 0.5 * (g - 1) * M ** 2)
    rho, u = p / (R * T), M * np.sqrt(g * R * T)
    egim = 0.2
    V = np.stack([rho, rho * u * math.cos(egim), rho * u * math.sin(egim),
                  0 * u, p / (g - 1) + 0.5 * rho * u * u])
    S = np.zeros((2, 2, 3))
    S[..., 0] = [[1.0, 2.0], [3.0, 4.0]]
    toplam, alan = run3d._behind_exit_shock(V, S, {'gamma': g, 'R': R})
    dik = M * math.cos(egim)
    bek = p * sok_basinci(dik, g) * S[..., 0]
    assert alan == 6.0                               # dördüncü yüz ses altı
    assert toplam == pytest.approx(bek[0, 0] + bek[0, 1] + bek[1, 0], rel=1e-12)


def test_3b_geri_basinc_kaydi_ayrilmayi_soyler():
    c = np.array(koni(8.0))
    x = np.linspace(c[0, 0], c[-1, 0], 50)
    rt = c[:, 1].min()
    r = np.interp(x, c[:, 0], c[:, 1])
    bogaz = c[int(np.argmin(c[:, 1])), 0]
    p = np.array([4.0e6 * basinc_orani(mach((q / rt) ** 2, 1.2, s > bogaz), 1.2)
                  for s, q in zip(x, r)])
    bulgu = {'wall_x_m': x, 'wall_pressure_pa': p}
    durum = {'contour': c, 'p_back': None}
    assert run3d.back_pressure_record(durum, 7.0e5, bulgu) is None
    # Çıkış basıncı 0,40 bar dolayında: 0,5 barda ayrılma yok, 6 barda var.
    az = run3d.back_pressure_record(dict(durum, p_back=0.5e5), 7.0e5, bulgu)
    assert (az['separation_predicted'], az['separation_x_m']) == (False, None)
    cok = run3d.back_pressure_record(dict(durum, p_back=6.0e5), 7.0e5, bulgu)
    ilk = next(s for s, q in zip(x, p) if s > bogaz and q < 0.4 * 6.0e5)
    assert cok['separation_predicted'] and cok['separation_x_m'] == ilk
    assert cok['applied'] is False and cok['given_pa'] == 6.0e5


# --- K1: geri basınç oda basıncına yakınken toplam basınç hatası -------------------
def alan(eps, g, pb, kayip=0.0, ni=60, nj=8):
    """1B akış, kesite düzgün: P_b/P₀ = ``pb``. Boğulmamışsa ses altı, değilse
    ıraksak bölümde dik şok. ``kayip``: toplam basınçtan yakınsaktan çıkışa
    doğrusal silinen pay, (P₀ − P_b)'nin katı. Dönen: (ızgara, koşu)."""
    from hrma.cfd.grid_axisym import build_grid_from_wall
    c = np.array(koni(eps))
    z = np.linspace(0.0, c[-1, 0], ni + 1)
    ag = build_grid_from_wall(z, np.interp(z, c[:, 0], c[:, 1]), nj)
    P0, T0, R = 4.0e6, 3200.0, 350.0
    A = 0.5 * (ag.face_i[1:, :, 0] + ag.face_i[:-1, :, 0]).sum(1)
    bogaz, son = int(np.argmin(A)), A[-1] / A.min()

    def cikis(sok):
        """Alan oranı ``sok``taki dik şokun ardındaki p₀₂/P₀ ve çıkış basıncı."""
        m = mach(sok, g)
        p02 = ((g + 1) * m * m / ((g - 1) * m * m + 2)) ** (g / (g - 1)) * (
            (g + 1) / (2 * g * m * m - (g - 1))) ** (1 / (g - 1))
        return p02, p02 * basinc_orani(mach(son * p02, g, False), g)
    if pb > basinc_orani(mach(son, g, False), g):
        m = math.sqrt(2 / (g - 1) * (pb ** (-(g - 1) / g) - 1))
        yildiz = A[-1] / alan_orani(m, g)
        M = np.array([mach(a / yildiz, g, False) for a in A])
        p0 = np.ones(ni)
    else:
        a, b = 1.0 + 1e-9, son
        for _ in range(80):
            orta = 0.5 * (a + b)
            a, b = (orta, b) if cikis(orta)[1] > pb else (a, orta)
        p02 = cikis(a)[0]
        oran = A / A.min()
        ardi = (np.arange(ni) > bogaz) & (oran > a)
        M = np.array([mach(q * p02, g, False) if s else
                      mach(q, g, i > bogaz) if q > 1.0 else 1.0
                      for i, (q, s) in enumerate(zip(oran, ardi))])
        p0 = np.where(ardi, p02, 1.0)
    p0 = P0 * (p0 - kayip * (1 - pb) * np.linspace(0.0, 1.0, ni))
    p = p0 * basinc_orani(M, g)
    T = T0 / (1 + 0.5 * (g - 1) * M ** 2)
    hepsi = {ad: np.repeat(q[:, None], nj, 1) for ad, q in (
        ('rho_kg_m3', p / (R * T)), ('u_z_m_s', M * np.sqrt(g * R * T)),
        ('u_r_m_s', 0 * M), ('pressure_Pa', p))}
    return ag, {
        'converged': True, 'convergence_status': 'converged',
        'final_residual_of_returned_field': 5e-9, 'mass_balance_rel': 1e-9,
        'inputs': {'P0_Pa': P0, 'T0_K': T0, 'gamma': g, 'R_J_kgK': R,
                   'tol_res': 1e-8, 'boundary_order': 2},
        'outlet_bc': {'subsonic_cells': nj, 'cells_total': nj},
        'viscous': None, 'fields': hepsi}


def karar(ag, y, pb, **ek):
    from hrma import cfd_validity as cv
    return cv.assess_run(y, grid=ag, ambient_pressure_pa=0.0,
                         back_pressure_pa=pb * 4.0e6, **ek)


@pytest.mark.parametrize('eps,g,pb', [(3.0, 1.4, 0.70), (2.0, 1.2, 0.75)])
def test_sokun_kendi_kaybi_hata_sayilmaz(eps, g, pb):
    """Iraksakta dik şok: debiyi boğaz belirler, ölçü üç ağın sınırıdır."""
    ag, y = alan(eps, g, pb)
    k = karar(ag, y, pb)
    assert (k['verdict'], k['total_pressure_error']) == ('usable', None)
    assert k['shock_in_nozzle'] is True
    beyan = {'quantities': {'discharge_coefficient_2d': {'value': 0.994}}}
    for cd, kod in ((0.99, []), (0.93, ['cfd.grid_too_coarse'])):
        k = karar(ag, y, pb, resolution=beyan,
                  performance={'discharge_coefficient_2d': cd})
        assert [r['code'] for r in k['reasons']] == kod


@pytest.mark.parametrize('eps,g,pb', [(2.0, 1.2, 0.995), (3.0, 1.4, 0.985)])
def test_sessiz_toplam_basinc_kaybi_kosuyu_kullanilamaz_yapar(eps, g, pb):
    ag, y = alan(eps, g, pb)
    k = karar(ag, y, pb)
    assert k['verdict'] == 'usable', k['basis']
    assert abs(k['total_pressure_error']) < 0.005
    ag, y = alan(eps, g, pb, kayip=0.05)
    k = karar(ag, y, pb)
    assert [r['code'] for r in k['reasons']] == ['cfd.total_pressure_error']
    assert (k['verdict'], k['status']) == ('diagnostic_only', 'rejected')
    assert all(f['verdict'] == 'diagnostic_only' for f in k['fields'].values())
    # Artış da hatadır.
    ag, y = alan(eps, g, pb, kayip=-0.05)
    assert karar(ag, y, pb)['verdict'] == 'diagnostic_only'
    # Sürtünmeli koşuda payların ayrılamadığı yazar; çıkışın yalnız duvar
    # tabakası ses altıysa (dolu akış) ölçü sorulmaz.
    y['viscous'] = {'enabled': True, 'wall_y_plus_max': 0.5}
    kod = 'cfd.total_pressure_unresolved'
    assert kod in [r['code'] for r in karar(ag, y, pb)['reasons']]
    y['outlet_bc']['subsonic_cells'] = 1
    assert kod not in [r['code'] for r in karar(ag, y, pb)['reasons']]


def test_esik_debide_yuzde_bire_karsilik_gelir():
    """dṁ/ṁ = ½·Δp₀/(P₀ − P_b), P_b → P₀: eşik kapalı form ses altı debiyle."""
    from hrma.cfd_validity import PRESSURE_ERROR_LIMIT
    g, pb = 1.2, 0.999

    def debi(p0):
        m = math.sqrt(2 / (g - 1) * ((p0 / pb) ** ((g - 1) / g) - 1))
        return p0 * m * (1 + (g - 1) / 2 * m * m) ** (-(g + 1) / (2 * (g - 1)))
    kayip = debi(1.0 - PRESSURE_ERROR_LIMIT * (1 - pb)) / debi(1.0) - 1
    assert kayip == pytest.approx(-0.01, rel=0.02)


def test_uc_ses_alti_kosuyu_kullanilabilir_saymaz():
    """ε = 3, P_b/P₀ = 0,985: 1B debi 0,753; kaba ağ %15 düşük buluyor ve
    "kullanılabilir" yazıyordu."""
    from hrma.app import app
    c = app.test_client().post('/api/cfd/nozzle', json=dict(
        GAZ, gamma=1.4, nozzle_contour={'points': koni(3.0)},
        P_ambient_Pa=3.94e6, Pb_Pa=3.94e6, resolution='coarse'))
    k = c.get_json()['cfd']
    v = k['result_validity']
    assert v['verdict'] == 'diagnostic_only'
    if k['converged']:
        assert 'cfd.total_pressure_error' in [r['code'] for r in v['reasons']]
    for ad in ('discharge_coefficient_2d', 'isp_ratio_2d_to_1d'):
        assert v['fields'][ad]['reasons'] == ['cfd.coefficient_full_flow']
        metin = v['fields'][ad]['notes'][0]['text']
        assert 'bu koşuya' in metin['tr'] and 'this run' in metin['en']


# --- K2: debi katsayısı -------------------------------------------------------------
@pytest.mark.parametrize('cd,ag_siniri,kod', [
    (1.0013, 0.9967, None), (0.977, 0.9945, None),
    (1.214, 0.994, 'cfd.field_unphysical'), (1.214, None, 'cfd.field_unphysical'),
    (0.93, 0.994, 'cfd.grid_too_coarse')])
def test_debi_katsayisi_birin_ustunde_ya_da_agdan_uzaksa_kullanilamaz(
        cd, ag_siniri, kod):
    ag, y = alan(3.0, 1.4, 0.985)
    y['outlet_bc']['subsonic_cells'] = 0             # dolu akış
    beyan = {'quantities': {'discharge_coefficient_2d': {
        'value': ag_siniri, 'finest_grid_value': ag_siniri, 'status': 'ok'}}}
    k = karar(ag, y, 0.0, resolution=beyan,
              performance={'discharge_coefficient_2d': cd})
    assert [r['code'] for r in k['reasons']] == ([kod] if kod else [])
    assert k['verdict'] == ('diagnostic_only' if kod else 'usable')


# --- K4: γ → 1 ----------------------------------------------------------------------
@pytest.mark.parametrize('g', [1.0001, 1.001, 1.002, 1.0055, 1.2, 1.4])
def test_alan_orani_ve_sok_gama_bire_giderken_tasmaz(g):
    """Beklenti logaritmada: ln(A/A*) ve ln(p₀₂/p₀₁) doğrudan toplanır."""
    from hrma.flow import quasi1d
    for eps in (1.5, 8.0, 60.0):
        M = quasi1d.mach_from_area_ratio(eps, g)
        ln = (g + 1) / (2 * (g - 1)) * math.log1p(
            (g - 1) / (g + 1) * (M * M - 1)) - math.log(M)
        assert ln == pytest.approx(math.log(eps), rel=1e-9)
        p02 = quasi1d.normal_shock_relations(M, g)[3]
        bek = (g * math.log((g + 1) * M * M / (2 + (g - 1) * M * M))
               - math.log1p(2 * g / (g + 1) * (M * M - 1))) / (g - 1)
        assert math.log(p02) == pytest.approx(bek, rel=1e-8)


# --- K5: silindir girişli kontur --------------------------------------------------------
def test_silindir_girisli_konturda_1b_hesap_kurulur():
    """Ağın C2 duvar eğrisi düz bölümden sonra 6e-5 taşıyor; 1B hesap konturu
    "iki boğazlı" sayıp reddediyor, şok çözücüsü sessizce devreden çıkıyordu."""
    from hrma import cfd_shock as cs
    from hrma.app import _cfd_build_grid
    gaz = dict(P0=4.0e6, T0=3200.0, gamma=1.2, R=350.0)
    yer = []
    for duz in (0.0125, 0.0):
        ag, z, r = _cfd_build_grid(koni(8.0, duz=duz), 60, 12)
        bir, icte = cs.shock_in_nozzle(ag, Pb=0.7 * 4.0e6, **gaz)
        assert icte
        yer.append(bir['shock']['x_m'] - z[int(np.argmin(r))])
    boy = koni(8.0)[-1][0] - min(koni(8.0), key=lambda q: q[1])[0]
    assert abs(yer[0] - yer[1]) < 0.005 * boy
    # Gerçek ikinci boğaz reddedilir ve nedeni taşınır.
    iki = [(0, .06), (.05, .025), (.08, .04), (.1, .027), (.2, .06)]
    ag = _cfd_build_grid([list(q) for q in iki], 60, 12)[0]
    with pytest.raises(cs.OneDimensionalRefused, match='boğaz'):
        cs.solve_shocked(ag, Pb=0.7 * 4.0e6, **gaz)
