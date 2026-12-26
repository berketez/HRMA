"""V310 / Z1: LOX/RP-1 boğaz ısı akısı yayımlanmış ÖLÇÜMLE sınanır.

26 Ara 2026 zorlama turu: kurum direnci (SP-125 Şekil 4-25) boğaz akısını
ölçülenin 6-13 kat altında veriyor, "cidar güvenli" hükmü o sayıya dayanıyordu.
Beklenen değerler HRMA çıktısı değildir:

* NASA TP-2862 (Masters, Armstrong & Price 1988): LOX/RP-1, su soğutmalı bakır
  kalorimetre, boğaz 6,59 cm, KURUMLU cidar. Şekil 8 noktaları (±0,6 MW/m²) ve
  s. 8 "projected heat flux of 6.4 kW/cm2 (39.6 Btu/in2 sec)".
* RS-25: NASA TM X-73665 (1977): "SSME operates at a chamber pressure of 20.7
  MN/m2 (3000 psia), has a throat heat flux of 131-147 MW/m2 (80-90 Btu/in2/
  sec)".

Ölçüt Bartz bağıntısının yayımlanmış saçılımıdır (±%25). Deneydeki gibi su
soğutmalı cidar: ürünün marşı, ürünün gaz özellikleriyle, soğutucu su.
"""
import contextlib
import copy
import functools
import io
import math
import pathlib

import pytest

pytest.importorskip('rocketcea')

BOGAZ_M = 0.0659
SACILIM = 0.25
#: (ad, O/F, P_c [bar], ölçülen boğaz akısı [MW/m²])
OLCUM = [
    ('43 bar, ölçüm (Şekil 8)', 2.63, 43.2, 37.5),
    ('89 bar, raporda P_c^0,8 ile TAŞINDI', 2.55, 88.7, 64.0),
    ('89 bar, ölçüm (Şekil 8)', 3.32, 88.7, 79.0),
    ('137 bar, 64 MW/m² P_c^0,8 ile TAŞINDI', 2.55, 136.5,
     64.0 * (136.5 / 88.7) ** 0.8),
    ('137 bar, ölçüm (Şekil 8, raporun 9. kaynağı)', 2.58, 136.5, 105.0),
]


@functools.lru_cache(maxsize=None)
def _motor(yakit, mr, pc):
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        return LiquidRocketEngine(fuel_type=yakit, oxidizer_type='lox',
                                  chamber_pressure=pc, mixture_ratio=mr,
                                  thrust=1e4)


def _mars(yakit, mr, pc, d_t, hiz=40.0, baglam=True):
    """Ürünün istasyon marşı: gaz ürünün motorundan, soğutucu su."""
    from hrma.analysis.regen_cooling import RegenCooling
    e = _motor(yakit, mr, pc)
    w, h = 1.5e-3, 3.0e-3
    n = int(math.pi * (d_t + 1.4e-3) / 3.0e-3)
    md = {'gas_cp': e.cp_chamber, 'gas_viscosity': e.mu_chamber,
          'prandtl': e.pr_chamber, 'c_star': e.c_star,
          'chamber_diameter': 2.0 * d_t, 'chamber_length': 0.2}
    if baglam:
        md['carbon_deposit_context'] = {
            'oxidizer': 'lox', 'fuel': yakit, 'mixture_ratio': mr}
    return RegenCooling(
        chamber_pressure=pc * 1e5, chamber_temperature=e.T_c,
        gamma=float(e.gamma), molecular_weight=float(e.mw),
        throat_diameter=d_t, expansion_ratio=6.0, coolant='water',
        coolant_mdot=n * w * h * 1000.0 * hiz, coolant_inlet_temp=300.0,
        coolant_inlet_pressure=6.0e7, n_channels=n, channel_width=w,
        channel_height=h, wall_thickness=0.7e-3, wall_material='cucrzr',
        motor_data=md).solve()


@pytest.mark.parametrize('ad,mr,pc,olculen', OLCUM)
def test_bogaz_akisi_olcumun_bartz_sacilimi_icinde(ad, mr, pc, olculen):
    m = _mars('rp1', mr, pc, BOGAZ_M)
    q = m['summary']['peak_heat_flux_MW_m2']
    assert abs(q / olculen - 1.0) <= SACILIM, (ad, q, olculen)


def test_rs25_bogaz_akisi_yayimlanan_bandin_sacilimi_icinde():
    """Boğaz 26,16 cm, 207 bar, O/F 6,03; cidar ~900-1000 K."""
    q = _mars('lh2', 6.03, 206.8, 0.2616, hiz=60.0)['summary'][
        'peak_heat_flux_MW_m2']
    assert 131.0 * (1.0 - SACILIM) <= q <= 147.0 * (1.0 + SACILIM), q


def test_eski_kurum_direnci_ayni_olcumu_tutmaz():
    """Bozma denetimi: aynı akı, SP-125 direnci seri eklenince ±%25'in çok
    dışına düşer; sınama kaldırılan hatayı yakalar."""
    birim = 0.0254 ** 2 * (5.0 / 9.0) / 1055.05585262
    for _ad, mr, pc, olculen in OLCUM:
        m = _mars('rp1', mr, pc, BOGAZ_M)
        i = m['throat_index']
        taw, tw = m['T_recovery_K'][i], m['T_wall_hot_K'][i]
        kurumlu = (taw - tw) / (1.0 / m['h_gas_W_m2K'][i] + 1125.0 * birim)
        assert kurumlu / 1e6 < 0.25 * olculen


def test_aki_oda_basinciyla_08_ussuyle_buyur():
    """Bartz ve TP-2862 Eş. 2: q ~ P_c^0,8. Eski kenarlarda (41 ve 138 bar,
    O/F 3,32) sıçrama yok: 35 → 42 ve 137 → 139 bar, O/F 3,31 → 3,33."""
    def q(pc, mr=2.55):
        m = _mars('rp1', mr, pc, BOGAZ_M, hiz=60.0)
        i = m['throat_index']
        # Cidar sıcaklığının payı çıkarılır: iletkenlik h_g karşılaştırılır.
        return m['h_gas_W_m2K'][i], m['q_MW_m2'][i]
    for dizi in ((35, 38, 40, 41, 42), (137, 138, 139)):
        for a, b in zip(dizi, dizi[1:]):
            oran = q(b)[1] / q(a)[1]
            assert oran == pytest.approx((b / a) ** 0.8, rel=0.01), (a, b)
    assert q(70, 3.33)[1] == pytest.approx(q(70, 3.31)[1], rel=0.005)


def test_beyan_blogu_olcumu_tasir_tahmin_tasimaz():
    m = _mars('rp1', 2.55, 88.7, BOGAZ_M)
    cd = m['carbon_deposit']
    assert cd['status'] == 'not_credited' and cd['applied'] is False
    assert 'measured' in cd['reason'] and 'TP-2862' in cd['reason']
    noktalar = {(round(n['chamber_pressure_bar']), n['mixture_ratio']):
                n['throat_heat_flux_MW_m2']
                for n in cd['measurement']['points']}
    assert noktalar == {(43, 2.63): 37.5, (89, 2.55): 64.0,
                        (89, 3.32): 79.0, (136, 2.58): 105.0}
    assert m['summary']['max_wall_hot_K'] == max(m['T_wall_hot_K'])
    sade = _mars('rp1', 2.55, 88.7, BOGAZ_M, baglam=False)
    assert sade['q_MW_m2'] == m['q_MW_m2']


# --------------------------------------------------------------------------
# Örnek motor: yeni tasarım noktası (üretecin kendi girdisinden okunur)
# --------------------------------------------------------------------------
@pytest.fixture(scope='module')
def ornek():
    import pathlib
    import sys
    kok = pathlib.Path(__file__).resolve().parents[1]
    if str(kok / 'examples') not in sys.path:
        sys.path.insert(0, str(kok / 'examples'))
    with contextlib.redirect_stdout(io.StringIO()):
        import generate_examples as G
        from hrma.analysis import flight_vehicle as fv
        from hrma.app import app
        c = app.test_client()
        alan = G.build_examples(c)['liquid']['fields']
        r = c.post('/calculate_liquid', json=fv.page_payload('liquid', alan))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_ornek_motor_sinirlarin_icinde(ornek):
    cs = ornek['cooling_system']
    # CuCrZr izni 773 K, en az %5 pay; RP-1 yüzü 728 K (NASA SP-8087).
    assert cs['wall_temperature_solved_K'] <= 0.95 * 773.0
    assert cs['wall_temperature_solved_cold_K'] <= 728.0
    assert cs['wall_temperature_limit_status'] == 'MET'
    assert not [w['code'] for w in ornek['input_warnings']
                if w['severity'] == 'critical']
    assert len(ornek['input_warnings']) <= 5
    sm = ornek['thermal_protection']['station_march']
    assert sm['coolant_pressure_drop_bar'] <= 0.30 * 35.0
    assert not [w for w in ornek['input_warnings']
                if 'separation' in w['code']]


def test_ornek_motorda_tek_mars_yayimlanir(ornek):
    """Akı, yük, ceket kaybı ve çıkış aynı marştandır; enerji kapanır."""
    cs = ornek['cooling_system']
    tp = ornek['thermal_protection']
    sm = tp['station_march']
    assert cs['peak_heat_flux'] == pytest.approx(
        sm['peak_heat_flux_MW_m2'] * 1000.0, rel=1e-12)
    assert tp['heat_flux'] == pytest.approx(sm['peak_heat_flux_MW_m2'],
                                            rel=1e-12)
    assert cs['cooling_pressure_drop'] == sm['coolant_pressure_drop_bar']
    assert cs['coolant_exit_temperature'] == sm['coolant_exit_temperature_K']
    assert cs['chamber_heat_load'] + cs['nozzle_heat_load'] == pytest.approx(
        cs['total_heat_load'], rel=1e-9)
    # Bağımsız yol: istasyon akısının yüzey integrali = yayımlanan yük.
    from hrma.analysis.regen_cooling import RegenCooling
    m = RegenCooling(**copy.deepcopy(sm['march_inputs'])).solve()
    x, r, q = m['x_mm'], m['r_mm'], m['q_MW_m2']
    Q = sum(0.5 * (q[i] + q[i + 1]) * 1e6 * math.pi * (r[i] + r[i + 1]) * 1e-3
            * math.hypot(x[i + 1] - x[i], r[i + 1] - r[i]) * 1e-3
            for i in range(len(x) - 1))
    assert Q / 1000.0 == pytest.approx(cs['total_heat_load'], rel=0.01)
    # Soğutma güvertesi aynı marşı kurar ve kanalı "sığmıyor" demez.
    assert not [w for w in m['summary']['warnings']
                if w.startswith('GEOMETRY')]
    tepe = max(s['heat_flux_W_m2'] for s in cs['nozzle_station_profile']
               if s['in_heat_integral'])
    assert tepe / 1000.0 <= cs['peak_heat_flux'] * (1 + 1e-9)


def test_cp_kunyesi_donmus_der(ornek):
    """CEA'nın çözülen oda c_p'si donmuş değerdir (denge değeri 2-3 katı)."""
    k = ornek['cooling_system']['gas_property_set']
    assert 'frozen' in k['cp_chamber_source']
    assert k['cp_J_kgK'] < 2500.0


def test_ceket_siniri_iletisi_genis_kanali_soyler():
    """F-1 ölçeğinde (6,7 MN, 66,5 bar) varsayılan kanalla ceket 234 bar ister
    ve motor yayımlanmaz; 6 mm kanalla yayımlanır (ölçüldü 26 Ara 2026)."""
    metin = (pathlib.Path(__file__).resolve().parents[1]
             / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    for kod in ('jacket_model_limit', 'jacket_model_limit_exhausted'):
        satir = [s for s in metin.splitlines() if f"'warn.liquid.{kod}'" in s]
        assert len(satir) == 2
        assert 'wider cooling channel' in satir[0]
        assert 'geniş bir soğutma kanalı' in satir[1]


def test_ceket_dusumu_tavani_en_buyuk_oran_diye_sunulmaz():
    """RL10A-3-3A: 242,1 psid / 475 psia = 0,51 (NASA TM-107318)."""
    from hrma.analysis import channel_sizing as cs
    assert 242.1 / 475.0 > cs.DP_FRACTION_MAX
    assert 'largest' not in cs.SEARCH_BASIS
    assert '0.51' in cs.SEARCH_BASIS
