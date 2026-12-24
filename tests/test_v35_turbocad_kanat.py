"""V35 TURBO-CAD: kanat yüzeyleri — ölçüler ÇİZİLEN yüzeyden okunur (OCC yok).

Ölçütler ``docs/scofield/raw/OH/V310/turbo-cad/OLCUT.md`` (K1, K3-K8, K13, K14).
Girdi: "Example Liquid LOX-RP1 25kN" sıvı örneğin yanıtı (22 Ara 2026).
"""
import math
import time

import numpy as np
import pytest

from hrma.analysis import blade_geometry as bg
from hrma.analysis import rotor_design as rd
from hrma.analysis import turbine_design as tt
from hrma.analysis import turbopump_design as td
from hrma.analysis import turbopump_housing as th
from hrma.analysis.turbopump_sizing import size_pump
from hrma.data.materials_db import get_material

MOTOR = dict(blade_exit_angle_deg=25.0, blade_count=6,
             hydraulic_efficiency=0.88)
YAKIT = dict(mass_flow_kg_s=3.4599611798343233,
             pressure_rise_Pa=7362705.566408327, density_kg_m3=815.0,
             vapor_pressure_Pa=700.0, tank_pressure_Pa=359605.52000035427,
             line_pressure_drop_Pa=83813.03982509993)
N_YAKIT, D2_YAKIT = 83097.4893188903, 0.03349567109880076
OKS = dict(mass_flow_kg_s=6.545655032992375,
           pressure_rise_Pa=6916053.198261156, density_kg_m3=1141.16,
           vapor_pressure_Pa=101325.0, tank_pressure_Pa=359605.52000035427,
           line_pressure_drop_Pa=213482.61150557772)
N_OKS, D2_OKS = 14237.508302686843, 0.0955685543670529
GAZ = {'cp_J_kgK': 3064.9054068562414, 'gamma': 1.2672363374052957,
       'molecular_weight': 12.864094342998879}
TURBIN = dict(gas=GAZ, inlet_total_temperature_K=900.0,
              inlet_total_pressure_Pa=63.266597550100094e5,
              exit_static_pressure_Pa=15.816649387525024e5,
              mass_flow_kg_s=0.2080766451673769)
P_MIL, P_YAKIT, P_OKS = 94570.02255315578, 41676.36063529308, 52893.66191786269


def yakit_pompasi():
    return td.design_pump(size_pump(shaft_speed_rpm=N_YAKIT, **YAKIT),
                          impeller_diameter_m=D2_YAKIT, **MOTOR)


def oks_pompasi():
    return td.design_pump(size_pump(shaft_speed_rpm=N_OKS, **OKS),
                          impeller_diameter_m=D2_OKS, **MOTOR)


def turbin(mimari='velocity_compounded', kademe=1):
    return tt.design_turbine(architecture=mimari, stage_count=kademe,
                             shaft_speed_rpm=N_YAKIT, required_power_W=P_MIL,
                             **TURBIN)


def malzemeler():
    ad = {'impeller': 'al_7075_t6', 'shaft': 'steel_4340',
          'pump_housing': 'aluminum_6061', 'center_housing': 'inconel_718',
          'bearing': 'steel_4340', 'wear_ring': 'brass_c360',
          'bolt': 'steel_4340', 'disc': 'inconel_718',
          'turbine_housing': 'inconel_718'}
    return {k: (v, get_material(v)) for k, v in ad.items()}


def yakit_birimi():
    p, t, m = yakit_pompasi(), turbin(), malzemeler()
    r = rd.design_turbopump_rotor(
        speed_rpm=N_YAKIT, shaft_power_W=P_MIL, pump_power_W=P_YAKIT,
        pump_design=p, turbine_design=t, shaft_material=m['shaft'][1],
        impeller_material=m['impeller'][1], disc_material=m['disc'][1],
        disc_temperature_K=900.0, propellant_class='dense',
        disc_elongation_pct=12.0)
    gaz = dict(GAZ, total_temperature_K=900.0,
               total_pressure_Pa=TURBIN['inlet_total_pressure_Pa'],
               mass_flow_kg_s=TURBIN['mass_flow_kg_s'],
               exit_pressure_Pa=TURBIN['exit_static_pressure_Pa'])
    u = th.turbopump_unit(
        p, unit='fuel', prefix='TF', shaft={
            'bearing_bore_m': r['shaft']['bearing_bore_m'],
            'pump_seat_diameter_m': r['shaft']['pump_seat_diameter_m']},
        materials=m, discharge_pressure_Pa=77.22311086408682e5,
        inlet_pressure_Pa=YAKIT['tank_pressure_Pa'], turbine=t,
        turbine_gas=gaz, rotor=r)
    return u, p, t, r


def oks_birimi():
    p, m = oks_pompasi(), malzemeler()
    d = rd.shaft_diameter(power_W=P_OKS, speed_rpm=N_OKS,
                          yield_strength_Pa=m['shaft'][1]['yield_strength'],
                          turbine_overhung=False)
    d['pump_seat_diameter_m'] = rd.pump_seat_diameter(
        torsion_diameter_m=d['torsion_diameter_m'],
        bearing_bore_m=d['bearing_bore_m'],
        hub_diameter_m=p['impeller']['eye']['hub_diameter_m'])['diameter_m']
    u = th.turbopump_unit(
        p, unit='ox', prefix='TO', shaft={
            'bearing_bore_m': d['bearing_bore_m'],
            'pump_seat_diameter_m': d['pump_seat_diameter_m']},
        materials=m, discharge_pressure_Pa=72.7565871826151e5,
        inlet_pressure_Pa=OKS['tank_pressure_Pa'])
    return u, p, None, d


@pytest.fixture(scope='module', params=['yakit', 'oks'])
def pompa(request):
    return yakit_pompasi() if request.param == 'yakit' else oks_pompasi()


# --- ölçü araçları (üretim kodundan bağımsız) -------------------------------
def _parcali_uzaklik(p, cizgi):
    """Noktanın çoklu çizgiye en kısa uzaklığı."""
    a, b = cizgi[:-1], cizgi[1:]
    d = b - a
    t = np.clip(np.einsum('ij,ij->i', p - a, d)
                / np.einsum('ij,ij->i', d, d), 0, 1)
    return np.min(np.linalg.norm(a + t[:, None] * d - p, axis=1))


def _cizgi_araligi(A, B):
    return min(min(_parcali_uzaklik(p, B) for p in A),
               min(_parcali_uzaklik(p, A) for p in B))


def _aci(cizgi):
    """(x, r, θ) çizgisinde β [deg]: tan β = dm/(r·|dθ|), aralık ortasında;
    m aralık ortası ile birlikte döner."""
    dm = np.hypot(np.diff(cizgi[:, 0]), np.diff(cizgi[:, 1]))
    r = 0.5 * (cizgi[1:, 1] + cizgi[:-1, 1])
    m = np.concatenate([[0], np.cumsum(dm)])
    return (0.5 * (m[1:] + m[:-1]),
            np.degrees(np.arctan2(dm, r * np.abs(np.diff(cizgi[:, 2])))), m)


def _kamber(k, iv):
    p = k['sides']['pressure'][:, iv]
    s = k['sides']['suction'][::-1, iv]
    return 0.5 * (p + s)


# --- çark --------------------------------------------------------------------
def test_k1_cark_kanat_kalinligi(pompa):
    k = bg.impeller_blades(pompa['impeller'])[0]
    P, S = (bg.to_xyz(k['sides'][a]) for a in ('pressure', 'suction'))
    b = pompa['impeller']['blade']
    t1, t2 = b['thickness_inlet_m'] * 1e3, b['thickness_exit_m'] * 1e3
    assert t2 >= t1 > 0.0
    n, iv = P.shape[0], P.shape[1] // 2
    c = _kamber(k, iv)
    m = np.concatenate([[0], np.cumsum(np.hypot(np.diff(c[:, 0]),
                                                np.diff(c[:, 1])))])
    # burun elipsinin yarı ekseni kadar geriden başlar; D2 sonrası uzantı
    a = bg.LE_ELLIPSE_RATIO * t1 / 2.0
    r2 = pompa['impeller']['exit']['diameter_m'] * 500
    M = np.interp(r2, c[-15:, 1], m[-15:]) + a
    ol = []
    for i in (n // 3, n // 2, 2 * n // 3, 5 * n // 6):
        y = (m[i] + a) / M
        ol.append(_parcali_uzaklik(P[i, iv], S[:, iv]))
        # kama kanatta en kısa uzaklık yerel kalınlığa ikinci mertebe eşittir
        assert ol[-1] == pytest.approx(t1 + (t2 - t1) * y, rel=0.02), i
    assert ol == sorted(ol)


def test_k3_k4_cark_acilari_ve_sarimi(pompa):
    imp = pompa['impeller']
    k = bg.impeller_blades(imp, span_overlap=(0.0, 0.0), points=121)[0]
    b, r2 = imp['blade'], imp['exit']['diameter_m'] / 2 * 1e3
    e = imp['eye']
    s_rms = ((e['rms_diameter_m'] - e['hub_diameter_m'])
             / (e['tip_diameter_m'] - e['hub_diameter_m']))
    giris, cikis, sarim = [], [], []
    for iv in range(len(k['spans'])):
        c = _kamber(k, iv)
        m, beta, mm = _aci(c)
        n = 40
        # burun boyu kadar geriden başlayan kamberi giriş kenarına uzat
        a = bg.LE_ELLIPSE_RATIO * k['thickness_mm'] / 2.0
        # ilk aralıklar 0,01 mm'nin altında: oradaki eğim sayısal gürültüdür
        giris.append(np.polyval(np.polyfit(m[4:n] + a, beta[4:n], 3), 0.0))
        m2 = np.interp(r2, c[-15:, 1], mm[-15:])
        # r2'nin ötesi kesilecek düz uzantıdır; açı içeriden okunur
        ic = m < m2 - k['thickness_mm']
        cikis.append(np.polyval(np.polyfit(m[ic][-12:], beta[ic][-12:], 2),
                                m2))
        le = k['sides']['le'][5, iv]
        sarim.append(math.degrees(abs(np.interp(r2, c[-15:, 1], c[-15:, 2])
                                      - le[2])))
    assert giris[0] == pytest.approx(b['angle_inlet_hub_deg'], abs=0.5)
    assert giris[-1] == pytest.approx(b['angle_inlet_tip_deg'], abs=0.5)
    assert np.interp(s_rms, k['spans'], giris) == pytest.approx(
        b['angle_inlet_mean_deg'], abs=0.5)
    assert cikis == pytest.approx([b['angle_exit_deg']] * len(cikis), abs=0.5)
    assert sarim == pytest.approx([b['wrap_angle_deg']] * len(sarim), abs=0.5)


def test_cark_geriye_egik_ve_basinc_yuzu_onde(pompa):
    k = bg.impeller_blades(pompa['impeller'])[0]
    c = _kamber(k, 4)
    assert c[-1, 2] < c[0, 2]                       # θ akışla azalır
    assert (k['sides']['pressure'][20, 4, 2]
            > k['sides']['suction'][::-1][20, 4, 2])


def test_ara_kanat_iki_ana_kanadin_ortasinda(pompa):
    ana, ara = bg.impeller_blades(pompa['impeller'], splitter=True)
    assert ara['count'] == ana['count']
    assert ara['phase_rad'] - ana['phase_rad'] == pytest.approx(
        math.pi / ana['count'])
    # ara kanat daha geride başlar, aynı kamber yüzeyindedir
    assert ara['sides']['le'][5, 4, 1] > ana['sides']['le'][5, 4, 1]
    a, b = _kamber(ana, 4), _kamber(ara, 4)
    assert np.interp(b[10, 1], a[:, 1], a[:, 2]) == pytest.approx(
        b[10, 2], abs=2e-3)


# --- indüser -----------------------------------------------------------------
def test_k5_induser(pompa):
    ind = pompa['inducer']
    t = pompa['impeller']['blade']['thickness_m']
    k = bg.inducer_blades(ind, thickness_m=t, points=121)[0]
    i, o = ind['inlet'], ind['outlet']
    uc = _kamber(k, -1)
    m, beta, mm = _aci(uc)
    assert uc[0, 1] == pytest.approx(i['tip_diameter_m'] * 500, rel=1e-9)
    assert beta[5] == pytest.approx(i['blade_angle_tip_deg'], abs=0.5)
    assert beta[-1] == pytest.approx(o['blade_angle_tip_deg'], abs=0.5)
    # göbek ve rms: helis yasasından değil, çizilen istasyonlardan
    q = np.array(k['spans'])
    b5 = [_aci(_kamber(k, iv))[1][40] for iv in range(len(q))]
    rh, rt = i['hub_diameter_m'] * 500, i['tip_diameter_m'] * 500
    q_rms = (i['rms_diameter_m'] * 500 - rh) / (rt - rh)
    tanb = np.tan(np.radians(b5)) * (rh + q * (rt - rh))
    for qq, r, ad in ((0.0, rh, 'hub'), (q_rms, i['rms_diameter_m'] * 500,
                                         'rms')):
        assert math.degrees(math.atan(np.interp(qq, q, tanb) / r)) == \
            pytest.approx(i[f'blade_angle_{ad}_deg'], abs=0.5)
    # uç katılığı: giriş kenarından çıkış kenarına kamber boyu / hatve
    le = k['sides']['le'][5, -1]
    boy = float(np.hypot(np.diff(uc[:, 0]), rt * np.diff(uc[:, 2])).sum()
                + math.hypot(uc[0, 0] - le[0], rt * (uc[0, 2] - le[2])))
    assert boy / (ind['blade_pitch_tip_m'] * 1e3) == pytest.approx(
        ind['solidity_tip'], rel=0.02)
    assert uc[-1, 0] - k['sides']['le'][5, -1, 0] == pytest.approx(
        ind['axial_length_m'] * 1e3, rel=1e-6)


def test_induser_giris_kenari_geriye_supuruk(pompa):
    k = bg.inducer_blades(pompa['inducer'], thickness_m=5e-4)[0]
    x = k['sides']['le'][5, :, 0]
    assert np.all(np.diff(x) > -1e-9) and x[-1] - x[0] > 0.5
    # göbekte kalın, uçta ince
    d = np.linalg.norm(bg.to_xyz(k['sides']['pressure'])[20]
                       - bg.to_xyz(k['sides']['suction'])[::-1][20], axis=-1)
    assert d[1] > d[-1]


# --- türbin -------------------------------------------------------------------
def test_k6_nozul_bogazi_ve_cikisi():
    t = turbin()
    n = bg.nozzle_passages(t)
    alt, ust = (np.array(n['walls_xy_mm'][a]) for a in ('lower', 'upper'))
    ara = lambda q: np.vstack([np.linspace(a, b, 12)[:-1]            # noqa
                               for a, b in zip(q[:-1], q[1:])] + [q[-1:]])
    A, B = ara(alt), ara(ust)
    A = A[A[:, 0] <= 1e-9]                  # çıkış düzlemine kadar
    bogaz = _cizgi_araligi(A, B)
    toplam = bogaz * n['height_mm'] * n['count']
    assert toplam == pytest.approx(t['nozzle']['throat_area_m2'] * 1e6,
                                   rel=0.01)
    # çıkış: alt duvarın çıkış düzlemindeki ucundan üst duvara dik uzaklık
    cik = _parcali_uzaklik(A[-1], ust)
    assert cik * n['height_mm'] * n['count'] == pytest.approx(
        t['nozzle']['exit_area_m2'] * 1e6, rel=0.02)


@pytest.mark.parametrize('sira', [2, 3, 4])
def test_k7_kanatlar_arasi_aciklik(sira):
    t = turbin()
    k = bg.turbine_row_blades(t, sira, x_le_mm=0.0, root_overlap_mm=0.0)
    geo, st = t['rows'][sira - 1], t['stations'][sira - 1]
    iv = 2
    assert k['spans'][iv] == pytest.approx(0.5)
    rm = t['mean_diameter_m'] * 500

    def ac(a):
        g = k['sides'][a][:, iv]
        return np.column_stack([g[:, 0], g[:, 2] * rm])
    adim = np.array([0.0, 2 * math.pi * rm / geo['count']])
    # stator akışı ters çevirir: komşu emme yüzü öteki yandadır
    komsu = ac('suction') - adim if geo['kind'] == 'rotor' else \
        ac('suction') + adim
    bas = ac('pressure')
    o = _cizgi_araligi(bas, komsu)
    alan = (o * geo['height_exit_m'] * 1e3 * geo['count']
            * t['admission']['fraction'])
    tasarim = (TURBIN['mass_flow_kg_s'] / (
        st['density_kg_m3'] * st['exit_velocity_m_s'] * tt.EXIT_AREA_COEFF)
        * 1e6)
    assert alan == pytest.approx(tasarim, rel=0.02)


def test_turbin_boylari_ve_eksenel_genislik():
    t = turbin()
    for sira in (2, 4):
        geo = t['rows'][sira - 1]
        k = bg.turbine_row_blades(t, sira, x_le_mm=0.0, root_overlap_mm=0.0)
        tum = np.concatenate([g.reshape(-1, g.shape[1], 3)
                              for g in k['sides'].values()])
        assert tum[..., 0].max() - tum[..., 0].min() == pytest.approx(
            geo['chord_m'] * 1e3, rel=2e-3)
        te = k['sides']['te'][4]
        assert te[-1, 1] - te[0, 1] == pytest.approx(
            geo['height_exit_m'] * 1e3, rel=2e-3)


def test_serbest_girdap_burulmasi_ortada_tasarim_acisi():
    t = turbin()
    k = bg.turbine_row_blades(t, 2, x_le_mm=0.0, root_overlap_mm=0.0,
                              twist='free_vortex')
    a = [i['inlet_angle_deg'] for i in k['span_info']]
    assert a[2] == pytest.approx(t['rows'][1]['inlet_angle_deg'], abs=1e-9)
    assert a[-1] - a[0] > 5.0                       # gerçekten burulur
    with pytest.raises(ValueError, match='leading-edge thickness'):
        bg.turbine_row_blades(t, 4, x_le_mm=0.0, twist='free_vortex')


def test_aksiyon_kesiti_kapali_ve_dolu():
    k = bg.impulse_profile(30.0, 25.0, 7.0, 4.0)
    assert k['opening'] == pytest.approx(0.9 * 4.0 * math.sin(
        math.radians(25.0)))
    assert k['max_thickness'] == pytest.approx(4.0 - k['opening'])
    assert np.allclose(k['pressure'][-1], k['te'][0])
    assert np.allclose(k['suction'][-1], k['te'][-1])
    with pytest.raises(ValueError, match='leading-edge thickness'):
        bg.impulse_profile(20.0, 30.0, 7.0, 4.0)


# --- salyangoz ----------------------------------------------------------------
def test_k8_salyangoz_alani(pompa):
    v = pompa['volute']
    # alan kuralı tasarımın 13 istasyonunu verir
    for s in v['sections'][1:]:
        assert th._area_law(v, s['theta_deg']) == pytest.approx(
            s['area_m2'] * 1e6, rel=1e-9)
    y = th.volute_surfaces(v, x_center_mm=0.0, wall_mm=3.0,
                           duct_length_mm=40.0, included_angle_deg=8.0)
    r3 = v['tongue_radius_m'] * 1e3
    from shapely.geometry import Polygon, box
    g = y['fluid_spiral']['sides']
    for iv, s in enumerate(y['sections']):
        hal = np.vstack([g[a][:, iv, :2] for a in ('pressure', 'te',
                                                   'suction')])
        A = Polygon(hal).intersection(box(-1e3, r3, 1e3, 1e3)).area
        assert A == pytest.approx(th._area_law(v, s['theta_deg']), rel=0.01)
    dis = max(g[..., 1].max() for g in g.values())
    assert 2 * dis == pytest.approx(v['outer_diameter_m'] * 1e3, rel=0.005)
    # koninin girişi boğaz çapıdır
    k = y['fluid_duct']['sides']['te']
    cap = k[:, 6, 0].max() - k[:, 6, 0].min()
    assert 2 * y['end_radius_mm'] == pytest.approx(
        v['throat_equivalent_diameter_m'] * 1e3, rel=1e-9)
    assert cap > 2 * y['end_radius_mm'] * 0.995


# --- yerleşim -----------------------------------------------------------------
@pytest.mark.parametrize('kur', [yakit_birimi, oks_birimi])
def test_k10_supurulen_zarf_ve_k13_k14(kur):
    from hrma.export.motor_assembly import geometry_signature
    t0 = time.time()
    u = kur()[0]
    assert time.time() - t0 < 2.0
    en = th.swept_clearances(u)
    assert all(e['overlap_mm2'] <= 1e-9 for e in en), en[:3]
    assert en[0]['clearance_mm'] > 0.0, en[:3]
    assert geometry_signature(u['parts']) == geometry_signature(
        kur()[0]['parts'])
    ids = [p['id'] for p in u['parts']]
    assert len(set(ids)) == len(ids)
    for p in u['parts']:
        assert {'id', 'name', 'group', 'role', 'material', 'geometry',
                'dims', 'load_bearing', 'color'} <= set(p)


def test_supurulen_zarf_carpismayi_yakalar():
    """Ters denetim: aşınma halkası içeri kayarsa denetim kırmızıdır."""
    u = yakit_birimi()[0]
    h = next(p for p in u['parts'] if p['name'] == 'fuel_wear_ring_1')
    h['geometry']['steps'][0]['profile'][0][1] -= 0.1
    h['geometry']['steps'][0]['profile'][1][1] -= 0.1
    assert th.swept_clearances(u)[0]['overlap_mm2'] > 0.0 or \
        max(e['overlap_mm2'] for e in th.swept_clearances(u)) > 0.0


def test_adli_retler():
    u, p, t, r = yakit_birimi()
    kw = dict(unit='fuel', prefix='TF', materials=malzemeler(),
              discharge_pressure_Pa=77e5, inlet_pressure_Pa=3.6e5)
    with pytest.raises(th.TurbopumpLayoutError, match='pump_not_designed'):
        th.turbopump_unit({'status': 'x'}, shaft={}, **kw)
    with pytest.raises(th.TurbopumpLayoutError, match='shaft_does_not_fit'):
        th.turbopump_unit(p, shaft={'bearing_bore_m': 0.02,
                                    'pump_seat_diameter_m': 0.006}, **kw)
    with pytest.raises(th.TurbopumpLayoutError,
                       match='bearing_envelope_unknown'):
        th.turbopump_unit(p, shaft={'bearing_bore_m': 0.055,
                                    'pump_seat_diameter_m': 0.004}, **kw)
    with pytest.raises(th.TurbopumpLayoutError, match='material_missing'):
        th.turbopump_unit(p, shaft={'bearing_bore_m': 0.02,
                                    'pump_seat_diameter_m': 0.004},
                          **dict(kw, materials={}))
