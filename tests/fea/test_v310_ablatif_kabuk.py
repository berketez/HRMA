"""V310 T6 — ablatif sıvıda yapısal FEA basıncı taşıyan kabuğu çözer.

Kök (24 Ara 2026): motor çember gerilmesini astarın dışındaki kabuğun çapıyla
hesaplıyor (``shell_bore_diameter_mm``, 28873e097), köprü ise aynı eti gaz
konturuna koyuyordu; örnekte zar gerilmesi 30,0 MPa çıkıyordu, elle 48,9.
"""
import numpy as np
import pytest

from tests.test_v306_fea_sivi import SIVI_L2, _fea, _motor, client  # noqa: F401


@pytest.fixture(scope='module')
def motor(client):                                               # noqa: F811
    return _motor(client, '/calculate_liquid', SIVI_L2)


@pytest.fixture(scope='module')
def fea(client, motor):                                          # noqa: F811
    return _fea(client, motor)


def test_kabuk_astarin_disinda_aglanir(motor, fea):
    cs = motor['structural_analysis']['chamber_structure']
    assert cs['shell_bore_diameter_mm'] > 1.5 * cs['chamber_diameter']
    g = np.asarray(fea['mesh']['node_index_grid'])
    X = np.asarray(fea['mesh']['nodes'])
    assert 2e3 * X[g[0, 0], 1] == pytest.approx(
        cs['shell_bore_diameter_mm'], rel=1e-9)
    # nozulda da gaz konturundan aynı uzaklıkta
    k = np.asarray(motor['nozzle_contour']['points'], float)
    d = (cs['shell_bore_diameter_mm'] - cs['chamber_diameter']) / 2e3
    ic = X[g[:, 0]]
    son = ic[ic[:, 0] > 0.6 * k[-1, 0]]
    assert son[:, 1] - np.interp(son[:, 0], k[:, 0], k[:, 1]) == \
        pytest.approx(d, abs=2e-5)


def test_zar_gerilmesi_elle_ve_motorla(motor, fea):
    """Hazne silindiri elle: σθ = p·r/t, σz = N/A (kapalı uç + nozul)."""
    cs = motor['structural_analysis']['chamber_structure']
    p, t = cs['internal_pressure'] * 1e5, cs['wall_thickness'] / 1e3
    r = cs['shell_bore_diameter_mm'] / 2e3
    y = fea['load_model']['analytic_axial']
    N = -(y['net_n'] - y['end_force_n'])         # ön mesnet: nozulun çekişi
    sth, sz, sr = p * r / t, -N / (np.pi * ((r + t) ** 2 - r ** 2)), -p / 2
    vm = np.sqrt(0.5 * ((sth - sz) ** 2 + (sz - sr) ** 2 + (sr - sth) ** 2))
    scl = fea['meta']['hukum']['scl_lineerlestirme']
    assert scl['P_m_maks_pa'] == pytest.approx(vm, rel=0.05)
    # motorun yayımladığı çember gerilmesi aynı çaptan
    assert cs['hoop_stress'] * 1e6 == pytest.approx(sth, rel=1e-6)
    # zar katsayısı motorunkine yakın ve üstünde (von Mises ⟷ çember)
    zar = fea['scalars']['yield_strength_pa'] / scl['P_m_maks_pa']
    assert 1.0 < zar / cs['hoop_safety_factor'] < 1.25


def test_denge_ve_hukum(fea):
    h = fea['meta']['hukum']
    assert h['kuvvet_dengesi']['holds'] is True
    assert h['verildi'] is True, h['geri_cekme_gerekceleri']


def test_yayimlanan_kunyeden_ayni_yuk(fea):
    """Dışa aktarımın yeniden kurduğu p(z): haznede P_c, boğazda kritik oran."""
    from hrma.fea.bridge import load_function
    k = fea['load_model']
    f = load_function(k)
    g = k['gamma']
    assert f(np.array([-0.01]), np.array([0.039]))[0] == pytest.approx(
        k['p_c_pa'])
    assert f(np.array([k['throat_z_m']]), np.array([0.028]))[0] == \
        pytest.approx(k['p_c_pa'] * (2 / (g + 1)) ** (g / (g - 1)), rel=1e-3)


def test_astarsiz_sivida_kontur_degismez():
    from hrma.fea.bridge import _ablatif_astar_m
    pts = [[0.0, 0.05], [0.1, 0.02]]
    ver = lambda c: {'structural_analysis': {'chamber_structure': c}}  # noqa: E731
    assert _ablatif_astar_m(ver({'shell_bore_diameter_mm': 100.0}), 'liquid',
                            pts) == 0.0
    assert _ablatif_astar_m(ver({}), 'liquid', pts) == 0.0
    assert _ablatif_astar_m(ver({'shell_bore_diameter_mm': 130.0}), 'liquid',
                            pts) == pytest.approx(0.015)
    assert _ablatif_astar_m(ver({'shell_bore_diameter_mm': 130.0}), 'solid',
                            pts) == 0.0
