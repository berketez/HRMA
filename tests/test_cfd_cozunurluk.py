"""Çözünürlük beyanı, akı ağırlıklı kesit Mach'ı ve 2B katsayılar (kart SK-4).

Ölçütler: docs/scofield/raw/OH/V310/cfd-kapilari/OLCUT.md R1-R3, M1-M2, K1.
C++ çekirdek isteyen sınamalar tek sınıftadır; çekirdek yoksa beyanın kendisi
``not_evaluated`` olmak zorundadır ve o ayrıca sınanır.
"""
import pathlib

import numpy as np
import pytest

from hrma import cfd_native, cfd_section_mach as sm
from hrma.cfd.euler_core import cons_to_prim_axisym
from tests.cfd import conftest as ct
from tests.cfd_native.test_ortuk_ortak import SIVI_GAZ, SIVI_KONTUR

KOK = pathlib.Path(__file__).resolve().parents[1]
CEKIRDEK = cfd_native.available('cfd')


# --- M1, M2: CMME ----------------------------------------------------------
@pytest.mark.parametrize('mach', [0.3, 0.9, 1.0, 1.1, 3.0])
def test_m1_duzgun_akista_girilen_mach(mach):
    g, rho = 1.2, 2.0
    p = np.full((3, 5), 3.0e5)
    a = np.sqrt(g * p / rho)
    yuz = np.zeros((4, 5, 2))
    yuz[..., 0] = np.arange(1.0, 6.0)
    s = sm.section_mach(np.full_like(p, rho), mach * a, 0.0 * p, p, yuz, g)
    # M = 1'de iki kök çakışır (kök altı 0): hata yuvarlamanın kareköküdür.
    tol = 1e-12 if mach != 1.0 else 1e-7
    assert np.allclose(s['mach'], mach, rtol=tol, atol=0)
    assert np.all(s['mach_subsonic_root'] <= 1.0 + 1e-7)
    assert np.all(s['mach_supersonic_root'] >= 1.0 - 1e-7)
    assert np.all(s['sonic_ambiguous'] == (abs(mach - 1.0) < sm.SONIC_BAND))


@pytest.mark.parametrize('vaka,sutun,beklenen', [
    # 5 Ekim 2026 ölçümü (docs/arastirma/2026-10-05/notlar/CFD-2b/
    # vulcan_7_2_teori.md §2), bağımsız betikle.
    ('izantropik_60x12', -1, 2.2638), ('izantropik_120x24', -1, 2.2651),
    ('sok_120x24', -1, 0.3339), ('izantropik_60x12', 'bogaz', (0.9729, 1.0280)),
    ('izantropik_120x24', 'bogaz', (0.9803, 1.0202))])
def test_m2_donmus_alanlarda_bagimsiz_olcumle_ayni(vaka, sutun, beklenen):
    v = ct.EULER_REFERANS_VAKALARI[vaka]
    U = np.load(KOK / 'data' / 'cfd_referans' / f'euler_{vaka}.npz')['U']
    grid, g = ct.lule_gridi(v['ni'], v['nj']), v['cozucu']['gamma']
    w = cons_to_prim_axisym(U, g)
    s = sm.section_mach(w[..., 0], w[..., 1], w[..., 2], w[..., 3],
                        grid.face_i, g)
    if sutun == 'bogaz':
        i = int(np.argmin(s['area_m2']))
        assert s['mach_subsonic_root'][i] == pytest.approx(beklenen[0], abs=2e-4)
        assert s['mach_supersonic_root'][i] == pytest.approx(beklenen[1],
                                                             abs=2e-4)
        assert s['sonic_ambiguous'][i]
    else:
        assert s['mach'][sutun] == pytest.approx(beklenen, abs=2e-4)


# --- ağ ailesi -------------------------------------------------------------
def test_aile_ic_ice_ve_bogaz_dugumde():
    k = np.array(SIVI_KONTUR)
    aglar = [sm.family_grid(SIVI_KONTUR, ni, nj)
             for ni, nj in sm.FAMILY_GRIDS]
    for (kaba, i0, e0), (ince, i1, e1) in zip(aglar, aglar[1:]):
        assert ince.ni == 2 * kaba.ni and ince.nj == 2 * kaba.nj
        assert np.array_equal(ince.R[::2, -1], kaba.R[:, -1]) and i1 == 2 * i0
        assert e0 == e1 == 'c2'
    for g, i, _ in aglar:
        assert g.R[i, -1] == pytest.approx(k[:, 1].min(), rel=1e-12)
        assert np.argmin(g.R[:, -1]) == i


def test_aile_bogazi_uctaki_konturu_reddeder():
    with pytest.raises(ValueError, match='interior throat'):
        sm.family_grid([[0, 1.0], [1, 2.0], [2, 3.0]], 48, 9)


# --- R1: sayı yalnız tekdüze yakınsak dizide -------------------------------
def _seviyeler(degerler):
    return [{'ni': ni, 'nj': nj, 'cells': ni * nj, 'converged': True,
             'values': {k: d for k in sm.STUDY_QUANTITIES}}
            for (ni, nj), d in zip(sm.FAMILY_GRIDS, degerler)]


def test_r1_gci_tek_kaynaktan_ve_elle_ayni():
    # f = 1 + 0,04 h²: mertebe 2, dışdeğer 1; GCI = 1,25·|ε/f|/(2² − 1).
    q = sm._quantity(_seviyeler([1.64, 1.16, 1.04]), 'thrust_vacuum_n')
    assert q['order_observed'] == pytest.approx(2.0, abs=1e-9)
    assert q['value'] == pytest.approx(1.0, abs=1e-9)
    elle = 100 * 1.25 * (0.12 / 1.04) / 3.0
    assert q['uncertainty_percent'] == pytest.approx(elle, rel=1e-9)
    assert q['uncertainty_percent_fs3'] == pytest.approx(elle * 3 / 1.25,
                                                         rel=1e-9)


def test_r1_kopya_gci_yok(monkeypatch):
    import hrma.utils.gci as gci
    asil, cagri = gci.gci, []
    monkeypatch.setattr(gci, 'gci', lambda *a, **k: cagri.append(a)
                        or asil(*a, **k))
    sm._quantity(_seviyeler([1.64, 1.16, 1.04]), 'thrust_vacuum_n')
    assert len(cagri) == 1 and cagri[0][0][0] == 192 * 36


@pytest.mark.parametrize('dizi', [[1.0, 1.2, 1.1], [1.0, 1.1, 1.4],
                                  [1.0, 1.0, 1.0], [1.0, 1.1, 1.2]])
def test_r1_tekduze_yakinsamayan_dizide_sayi_yok(dizi):
    q = sm._quantity(_seviyeler(dizi), 'mass_flow_kg_s')
    assert q['status'] == 'not_evaluated'
    assert q['value'] is q['uncertainty_percent'] is q['order_observed'] is None


def _uydurma_calisma(monkeypatch, seviyeler):
    monkeypatch.setattr(cfd_native, 'load', lambda core='cfd': None)
    monkeypatch.setattr(cfd_native, 'build_info', lambda core='cfd': {})
    monkeypatch.setattr(sm, '_study', lambda *a: (seviyeler, 'c2', 1.0))
    return sm.resolution_statement(SIVI_KONTUR, **SIVI_GAZ)


def test_r1_yakinsamayan_seviye_beyani_dusurur(monkeypatch):
    s = _seviyeler([1.64, 1.16])
    s[1].update(converged=False, reason='residual_plateau', residual=1e-3)
    b = _uydurma_calisma(monkeypatch, s)
    assert b['status'] == 'not_evaluated'
    assert b['reason_code'] == 'grid_level_not_converged'
    assert '96×18' in b['reason']['tr'] and '96×18' in b['reason']['en']
    assert all(q['value'] is None for q in b['quantities'].values())


def test_r1_cekirdek_yoksa_neden_yazilir(monkeypatch):
    def yok(core='cfd'):
        raise cfd_native.NotAvailable(core, 'not_built', 'derlenmedi',
                                      'not built')
    monkeypatch.setattr(cfd_native, 'load', yok)
    b = sm.resolution_statement(SIVI_KONTUR, **SIVI_GAZ)
    assert (b['status'], b['reason_code']) == ('not_evaluated', 'not_built')
    assert b['reason'] == {'tr': 'derlenmedi', 'en': 'not built'}
    fark = sm.compare_published(b, {'mass_flow_kg_s': 9.6})
    assert fark['mass_flow_kg_s']['difference_percent'] is None


def test_etiket_toplam_belirsizlik_demez(monkeypatch):
    b = _uydurma_calisma(monkeypatch, [
        dict(s, reference_1d={}) for s in _seviyeler([1.64, 1.16, 1.04])])
    assert b['status'] == 'ok' and b['label'] == 'grid_sensitivity_indicator'
    assert 'toplam belirsizlik değildir' in b['label_text']['tr']
    assert 'not the total uncertainty' in b['label_text']['en']


def test_sabitler_degismez_ve_tek_deger():
    from hrma import constants
    from hrma.analysis.transient_ballistics import NOZZLE_DISCHARGE_COEFFICIENT
    from hrma.cfd_validity import _hrma_constants
    from hrma.engines.hybrid_rocket_engine import THROAT_DISCHARGE_COEFFICIENT
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    assert (NOZZLE_DISCHARGE_COEFFICIENT == THROAT_DISCHARGE_COEFFICIENT
            == LiquidRocketEngine.THROAT_DISCHARGE_COEFFICIENT_DEFAULT[0]
            == 0.98)
    k = _hrma_constants({'discharge_coefficient_2d': 0.9898})
    assert k['divergence_efficiency_bell_used'] == constants.LAMBDA_BELL == 0.985
    assert k['discharge_coefficient_difference_percent'] == pytest.approx(1.0)


# --- R2, R3: gerçek aile ---------------------------------------------------
@pytest.mark.skipif(not CEKIRDEK, reason='C++ akış çekirdeği derlenmemiş')
class TestGercekAile:
    @pytest.fixture(scope='class')
    def beyan(self):
        return sm.resolution_statement(SIVI_KONTUR, **SIVI_GAZ)

    def test_r2_sivi_ornegi(self, beyan):
        assert beyan['status'] == 'ok' and beyan['wall_curve'] == 'c2'
        for ad in ('discharge_coefficient_2d', 'isp_ratio_2d_to_1d'):
            q = beyan['quantities'][ad]
            assert 1.2 <= q['order_observed'] <= 2.6
            assert 0.0 < q['uncertainty_percent'] <= 0.1

    def test_r3_bagimsiz_aracla_ayni(self, beyan):
        """native/cfd/tools/dogrulama/lule.py, 256×48'den dışdeğer."""
        q = beyan['quantities']
        assert q['discharge_coefficient_2d']['value'] == pytest.approx(
            0.98384, abs=5e-4)
        assert q['isp_ratio_2d_to_1d']['value'] == pytest.approx(
            0.99021, abs=5e-4)

    def test_yayimlanan_agin_farki(self, beyan):
        ref = beyan['quantities']['mass_flow_kg_s']['value']
        f = sm.compare_published(beyan, {'mass_flow_kg_s': 1.01 * ref})
        assert f['mass_flow_kg_s']['difference_percent'] == pytest.approx(1.0)

    def test_sure_butcesi_dolunca_sayi_yok(self):
        b = sm.resolution_statement(SIVI_KONTUR, **SIVI_GAZ,
                                    time_budget_s=1.0e-3)
        assert b['reason_code'] == 'grid_level_not_converged'
        assert b['quantities']['mass_flow_kg_s']['value'] is None

    def test_cpp_kokunden_baslayan_python_kosusu_hukum_alir(self):
        """Aynı ayrık denklem: C++ kökü Python hükmünü ilk pencerede geçer."""
        from hrma.cfd.steady import solve_steady_axisym
        z = np.linspace(SIVI_KONTUR[0][0], SIVI_KONTUR[-1][0], 61)
        k = np.array(SIVI_KONTUR)
        from hrma.cfd.grid_axisym import build_grid_from_wall
        grid = build_grid_from_wall(z, np.interp(z, k[:, 0], k[:, 1]), 12)
        U = sm.converged_start(grid, **SIVI_GAZ)
        r = solve_steady_axisym(grid, SIVI_GAZ['P0'], SIVI_GAZ['T0'],
                                SIVI_GAZ['gamma'], SIVI_GAZ['R'],
                                initial_state=U)
        assert r['converged'] is True and r['iterations'] <= 400
        assert sm.converged_start(grid, time_budget_s=1e-3, **SIVI_GAZ) is None
