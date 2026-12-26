"""V310 FEA3D-KANIT — soğutma kanallı cidar vakası (ölçütler:
``docs/scofield/raw/OH/V310/fea3d-kanit/OLCUT.md`` K1, K2a, K2b, K4, K6).

C1 girdileri uzay denemesi motorunun boğaz istasyonudur (yanıttan okunan
sayılar; kayıt ``olcum/kanal_C1.json``). 3B sonuç bekçileri o kaydın ±%2
bandıdır — kapalı form değil, ağdan bağımsızlığı ölçülmüş çözümdür.
"""

import math

import numpy as np
import pytest

from hrma.fea3d import binaries, ccx_run
from hrma.fea3d import cases_channel_wall as cw
from hrma.fea3d.elements_tet10 import elasticity_matrix, von_mises
from hrma.fea3d.model import Material3D, TemperatureField
from hrma.fea3d.recovery3d import recover_stresses
from hrma.fea3d.solve3d import solve_static
from hrma.fea3d.thermal_stress3d import (recover_thermo_stresses,
                                         solve_thermo_static)

CU = Material3D(E=128e9, nu=0.33, alpha=1.75e-5, source='test:cucrzr',
                conductivity=((293.0, 320.0), (573.0, 339.0), (773.0, 345.0)))
NI = Material3D(E=200e9, nu=0.29, alpha=1.3e-5, source='test:in718',
                conductivity=11.4)


def c1(**ek):
    d = dict(name='C1', r_gas_m=0.029578002655221276, t_liner_m=1e-3,
             h_channel_m=2e-3, t_closeout_m=2e-3, w_channel_m=3e-3,
             n_channels=42, corner_radius_m=2.5e-4,
             p_gas_pa=2840380.3659991757, p_coolant_pa=7638005.917172904,
             liner=CU, closeout=NI, T_ref_K=293.15,
             h_gas_w_m2k=2097.619594534705, T_aw_K=3460.792332668972,
             h_coolant_w_m2k=16159.283658049102,
             T_coolant_K=362.75103404527374)
    d.update(ek)
    return cw.ChannelWallCase(**d)


def dolu():
    """Kanalsız, tek malzemeli kalın silindir: a = 20, b = 32 mm."""
    return cw.ChannelWallCase('K2', 0.02, 0.004, 0.004, 0.004, 0.003, 42,
                              2.5e-4, 5e6, 0.0, CU, CU, 293.15)


def _hoop(S, X):
    r = np.hypot(X[:, 0], X[:, 1])
    c, s = X[:, 0] / r, X[:, 1] / r
    return r, S[:, 0] * s * s + S[:, 1] * c * c - 2 * S[:, 3] * s * c


@pytest.fixture(scope='module')
def c1_sonuc():
    c = c1()
    m = cw.channel_wall_mesh(c, 2.2e-4, 5e-5)
    return c, m, cw.solve_channel_wall(c, m)


def test_K1_kesit_agi_uyumlu():
    m = cw.channel_wall_mesh(c1(), 3.4e-4, nz=2)
    assert m.info['area_rel_error'] <= 1e-9
    assert m.info['min_angle_deg'] >= cw.MIN_ANGLE_DEG
    # hacim: köşe tetleri toplamı = kesit alanı × boy
    X, E = m.nodes, m.elems
    v = np.einsum('ij,ij->i', np.cross(X[E[:, 1]] - X[E[:, 0]],
                                       X[E[:, 2]] - X[E[:, 0]]),
                  X[E[:, 3]] - X[E[:, 0]]) / 6
    assert v.min() > 0
    assert v.sum() == pytest.approx(m.info['area_m2'] * m.info['length'],
                                    rel=1e-9)
    # yay kenarının orta düğümü yaydadır
    g = m.groups['N_GAS'].ids
    assert np.ptp(np.hypot(X[g, 0], X[g, 1])) <= 1e-12
    # arayüz: astar ve kabuk elemanları r_t'nin doğru yanında
    rt = c1().radii[2]
    r = np.hypot(*X[E[m.groups['E_CLOSEOUT'].ids][:, :4], :2].T)
    assert r.min() >= rt * (1 - 1e-3)


def test_K2a_lame_ve_K2b_isil_silindir():
    c = dolu()
    m = cw.channel_wall_mesh(c, 6e-4, with_channel=False)
    a, b = 0.02, 0.032
    mo = cw.mechanical_model(c, m)
    (r,), _ = cw._eksenel_denge(c, m, [solve_static(mo)])
    f = recover_stresses(mo.nodes, mo.elements, r.displacement,
                         elasticity_matrix(CU.E, CU.nu)[None],
                         np.zeros(mo.n_elems, int), method='average')
    R, st = _hoop(f.nodal, m.nodes)
    lame = 5e6 * a**2 / (b**2 - a**2) * (1 + b**2 / R**2)
    assert np.max(np.abs(st / lame - 1)) <= 0.01
    Ti, To, k = 700.0, 400.0, math.log(b / a)
    T = To + (Ti - To) * np.log(b / R) / k
    mq = cw.mechanical_model(c, m, TemperatureField(T, 293.15), False)
    (rq,), _ = cw._eksenel_denge(c, m, [solve_thermo_static(mq)])
    fq = recover_thermo_stresses(mq, rq)
    _, st = _hoop(fq.nodal, m.nodes)
    ana = CU.E * CU.alpha * (Ti - To) / (2 * (1 - CU.nu) * k) * (
        1 - np.log(b / R) - a**2 / (b**2 - a**2) * (1 + b**2 / R**2) * k)
    assert np.max(np.abs(st - ana)) <= 0.01 * np.max(np.abs(ana))


def test_eksenel_denge_ve_K6(c1_sonuc):
    c, m, s = c1_sonuc
    for ad in ('P', 'PQ'):
        r = s['results'][ad].reaction
        Fz = r[m.groups['N_Z1'].ids, 2].sum()
        olcek = np.abs(r[m.groups['N_Z1'].ids, 2]).sum()
        assert abs(Fz) <= 1e-6 * olcek
    T = (c.p_gas_pa * c.r_gas_m + c.p_coolant_pa * c.h_channel_m) \
        * m.info['length']
    R = -s['results']['P'].reaction[m.groups['N_SYM0'].ids, 1].sum()
    assert R == pytest.approx(T, rel=1e-6)


def test_C1_bogaz_kesiti_kaydi(c1_sonuc):
    _, _, s = c1_sonuc
    o = s['summary']
    assert o['P']['mid']['vm_membrane_bending_max'] == pytest.approx(
        41.58e6, rel=0.02)
    assert o['PQ']['mid']['vm_membrane_bending_max'] == pytest.approx(
        434.5e6, rel=0.02)
    assert o['PQ']['fillet_peak_vm_pa'] == pytest.approx(638.8e6, rel=0.02)
    # HÜKÜM: programın astar formülü (55,81 MPa) basınç + ısıl hâlin
    # elastik gerilmesini en az 7 kat düşük gösterir
    pr = cw.program_liner_stress(4797625.551173728, 3e-3, 1e-3, CU.E,
                                 CU.alpha, CU.nu, 632.3555824917644
                                 - 613.8150064009088)
    assert pr['equivalent_pa'] / 1e6 == pytest.approx(55.807660445591445,
                                                      rel=1e-9)
    assert o['PQ']['liner_scl_max_pa'] > 7 * pr['equivalent_pa']


def test_isil_dogrusallastirma_sabit_sicaklikta_sifir():
    """Tek malzemeli serbest cisim + düzgün ΔT → gerilme yok; ısıl gerinim
    çıkarılmasaydı EαΔT/(1−2ν) kalırdı."""
    c = dolu()
    m = cw.channel_wall_mesh(c, 1.2e-3, with_channel=False)
    T = np.full(m.nodes.shape[0], 493.15)
    mq = cw.mechanical_model(c, m, TemperatureField(T, 293.15), False)
    (rq,), _ = cw._eksenel_denge(c, m, [solve_thermo_static(mq)])
    z = 0.5 * m.info['length']
    a = 0.4 * c.beta
    e = np.array([math.cos(a), math.sin(a), 0])
    s = cw.linearize_thermo(mq, rq.displacement, T - 293.15,
                            0.0205 * e + [0, 0, z], 0.0275 * e + [0, 0, z])
    olcek = CU.E * CU.alpha * 200
    assert s['vm_membrane_bending_max'] <= 1e-6 * olcek
    assert np.max(np.abs(s['membrane_local'])) <= 1e-6 * olcek
    assert np.max(np.abs(rq.stress_gauss)) <= 1e-6 * olcek


def test_kontur_sektoru_duz_silindirde_cekmeyle_ayni():
    """Düz konturda süpürülmüş ağ = düz çekme (koordinat eşlemesi)."""
    c = c1()
    x = np.linspace(-0.05, 0.05, 9)
    bir = np.ones(2)
    w = cw.WallProfile(x, np.full(9, c.r_gas_m), np.array([-1.0, 1.0]),
                       c.p_gas_pa * bir, c.h_gas_w_m2k * bir,
                       c.T_aw_K * bir, c.h_coolant_w_m2k * bir,
                       c.T_coolant_K * bir)
    m, yer = cw.contour_sector(c, w, [0.0, 1e-3, 2e-3], 5e-4)
    d = cw.channel_wall_mesh(c, 5e-4, nz=2, length=2e-3)
    assert np.max(np.abs(m.nodes - d.nodes)) <= 1e-12
    assert {'F_GAS__0', 'F_GAS__1', 'F_CHANNEL__0'} <= set(m.groups)
    s = cw.solve_contour_sector(c, w, m, yer, [1e-3])
    assert s['summary']['P'][0]['mid']['vm_membrane'] > 0


def test_reddedilen_girdiler():
    with pytest.raises(cw.CaseError, match='köşe yarıçapı'):
        cw.channel_wall_mesh(c1(corner_radius_m=2e-3), 3e-4)
    with pytest.raises(cw.CaseError, match='sığmıyor'):
        cw.channel_wall_mesh(c1(n_channels=70), 3e-4)
    c = c1(T_aw_K=None)
    with pytest.raises(cw.CaseError, match='T_aw_K'):
        cw.thermal_model(c, cw.channel_wall_mesh(c, 4e-4))


_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)


@pytest.mark.skipif(_CCX['status'] != 'available',
                    reason=f'CalculiX 2.23 yok ({_CCX["reason"]})')
def test_K4_ccx_ikinci_yol(c1_sonuc, tmp_path):
    from hrma.fea3d.inp3d import write_inp
    c, m, s = c1_sonuc
    mp = cw.mechanical_model(c, m, uz_end_m=s['summary']['P']['uz_end_m'])
    write_inp(mp, str(tmp_path), 'P')
    b = ccx_run.run_ccx(str(tmp_path), 'P')
    U, _ = ccx_run.read_dat(b['dat'], mp.n_nodes, mp.n_elems)
    _, S = ccx_run.read_frd(b['frd'], mp.n_nodes)
    u = s['results']['P'].displacement
    assert np.max(np.abs(U - u)) <= 0.02 * np.max(np.abs(u))
    ic = np.unique(m.elems[m.groups['E_LINER'].ids])
    ic = ic[np.hypot(*m.nodes[ic, :2].T) < c.radii[2] - 1e-4]
    vh = von_mises(s['fields']['P'].nodal)[ic].max()
    assert von_mises(S)[ic].max() == pytest.approx(vh, rel=0.02)


#: Uzay denemesi motorunun ``/calculate_liquid`` yanıtından YALNIZ okunan
#: alanlar (22 Ara 2026, HRMA 3.0.7; değerler aynen). 3.0.7'nin marşı nozul
#: tipine bakmadan 15 derecelik konide koşuyordu; SAYI/B27'den beri tip
#: okunduğu için kayıtta o koni ADIYLA yazılır (``conical``).
#: 26 Ara 2026 (Z1): kurum direnci kalkınca 50 bar'lık kaydın cidarı eriyordu;
#: vaka aynı geometriyle 15 bar ve 6 kg/s soğutucuya çekildi, iki istasyonun
#: sayıları kurumsuz marşın kaydıdır. Sınanan: yeniden koşum kaydı verir.
YANIT = {
    'structural_analysis': {
        'chamber_structure': {
            'wall_layers': [{
                'role': 'liner', 'material_key': 'cucrzr', 'thickness_mm': 1,
                'coolant_pressure_bar': 80.0,
                'throat_station': {
                    'T_hot_K': 718.537517919217,
                    'T_cold_K': 672.3578663353306,
                    'gas_static_pressure_bar': 8.521141097997527,
                    'r_mm': 29.578002655221276, 'x_mm': 51.23060338525042,
                    'yield_at_mean_temperature_MPa': 211.7631463216354,
                    'stress_MPa': 112.85327925626686,
                    'safety_factor': 1.876446548272331,
                },
                'governing_station': {
                    'T_hot_K': 633.2670421163039,
                    'T_cold_K': 602.679319328455,
                    'gas_static_pressure_bar': 2.787904231381451,
                    'r_mm': 36.893296097241034, 'x_mm': 80.01916502980845,
                    'yield_at_mean_temperature_MPa': 249.60481397606236,
                    'stress_MPa': 90.99626786670105,
                    'safety_factor': 2.743022541778355,
                },
            }, {
                'role': 'closeout', 'material_key': 'inconel_718',
                'thickness_mm': 2,
            }],
        },
    },
    'cooling_channels': {
        'channel_height_m': 0.002, 'channel_width_m': 0.003, 'n_channels': 42,
    },
    'thermal_protection': {
        'station_march': {
            'march_inputs': {
                'chamber_pressure': 1500000,
                'chamber_temperature': 3490.447347582238,
                'channel_height': 0.002, 'channel_width': 0.003,
                'coolant': 'rp1', 'coolant_inlet_pressure': 8000000.0,
                'coolant_inlet_temp': 300, 'coolant_mdot': 6.0,
                'exit_diameter': 0.20492241354100163,
                'gamma': 1.1816049420151487,
                'molecular_weight': 21.797286322893203,
                'motor_data': {
                    'carbon_deposit_context': {
                        'fuel': 'rp1', 'mixture_ratio': 2.2, 'oxidizer': 'lox',
                    },
                    'chamber_diameter': 0.1183120106208851,
                    'chamber_length': 0.2701154813586039,
                    'gas_cp': 2105.3961039250175,
                    'gas_property_set': {
                        'Pr': 0.724, 'applied': True,
                        'cp_J_kgK': 2105.3961039250175, 'mu_Pa_s': 7.23e-05,
                    },
                    'gas_viscosity': 7.23e-05, 'mdot_total': 7.692253154097129,
                    'nozzle_type': 'conical', 'prandtl': 0.724,
                },
                'n_channels': 42, 'throat_diameter': 0.05915600531044255,
                'wall_material': 'cucrzr', 'wall_roughness': 3.2e-06,
                'wall_thickness': 0.001,
            },
        },
    },
}


def test_motor_yanitindan_vaka():
    """Programın marşı yeniden koşar ve yayımladığı sayıya oturur; aynı
    bağıntı yayımlanmayan istasyonda da kurulabilir."""
    c, pr = cw.case_from_engine(YANIT, 2.5e-4)
    assert c.r_gas_m == pytest.approx(0.029578002655221276)
    assert pr['safety_factor'] == pytest.approx(1.876446548272331)
    assert c.h_gas_w_m2k == pytest.approx(5388.8094, rel=1e-6)
    g, pg = cw.case_from_engine(YANIT, 2.5e-4, 'governing')
    assert pg['equivalent_pa'] == pytest.approx(90996267.86670105)
    # numarayla verilen boğaz istasyonu (20) yayımlananla aynı
    n, pn = cw.case_from_engine(YANIT, 2.5e-4, 20)
    assert pn['equivalent_pa'] == pytest.approx(pr['equivalent_pa'],
                                                rel=1e-6)
    assert n.yield_liner_pa == pytest.approx(c.yield_liner_pa, rel=1e-6)
    import copy
    bozuk = copy.deepcopy(YANIT)
    bozuk['structural_analysis']['chamber_structure']['wall_layers'][0][
        'throat_station']['T_hot_K'] += 1.0
    with pytest.raises(cw.CaseError, match='T_hot_K'):
        cw.case_from_engine(bozuk, 2.5e-4)
