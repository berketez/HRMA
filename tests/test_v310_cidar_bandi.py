"""Sıcak cidarın üç yayımlanmış soğutucu bağıntısındaki bandı (3.1.0, T24).

Beklentiler elle yazılmış bağıntı formüllerinden ve istasyon ısı dengesinden
kurulur; ürünün bağıntı işlevleri beklentide çağrılmaz.
"""
import copy
import math
import re
from pathlib import Path

import pytest

from hrma.analysis import regen_cooling as rc

KOK = Path(__file__).resolve().parents[1]
MOTOR_BAGLI = '_publish_hot_wall_band' in (
    KOK / 'hrma/engines/liquid_rocket_engine.py').read_text(encoding='utf-8')
YON_BAGLI = "flow_direction='coflow')" in (
    KOK / 'hrma/engines/liquid_rocket_engine.py').read_text(encoding='utf-8')
motor_gerek = pytest.mark.skipif(
    not MOTOR_BAGLI, reason='motor yaması 01 henüz uygulanmadı')

#: Metan 60 bar / 86 kanal: LUMEN ölçüsü (bit-denetim-2/betik/r1e_lumen.py girdileri).
METAN = dict(
    chamber_pressure=6.0e6, chamber_temperature=3321.668, gamma=1.13012,
    molecular_weight=21.6291, throat_diameter=0.0527493,
    exit_diameter=0.1292089, coolant='methane', coolant_mdot=2.35,
    coolant_inlet_temp=120.0, coolant_inlet_pressure=9.6965e6,
    n_channels=86, channel_width=1e-3, channel_height=4e-3,
    wall_thickness=1e-3, wall_roughness=5e-6, wall_material='cucrzr',
    motor_data={'chamber_diameter': 0.083404, 'chamber_length': 0.2472,
                'gas_cp': 2330.69, 'gas_viscosity': 1.127172e-4,
                'prandtl': 0.675886, 'c_star': 1800.07})
RP1 = dict(METAN, coolant='rp1', coolant_mdot=3.0, coolant_inlet_temp=300.0)


@pytest.fixture(scope='module')
def metan():
    return rc.station_march_from_inputs(METAN)


@pytest.fixture(scope='module')
def rp1():
    return rc.station_march_from_inputs(RP1)


def _mars(girdi, ad):
    r = rc.RegenCooling(**girdi)
    r._band_correlation = ad
    return r.solve()


# --- ürünün kendi yolu değişmez -------------------------------------------
@pytest.mark.parametrize('girdi, ad', ((METAN, 'jackson'), (RP1, 'sieder_tate')))
def test_urunun_bagintisi_bit_bit_ayni_kalir(girdi, ad):
    a, b = rc.station_march_from_inputs(girdi), _mars(girdi, ad)
    for k in ('T_wall_hot_K', 'T_wall_cold_K', 'q_MW_m2', 'P_coolant_bar',
              'T_coolant_K', 'h_coolant_W_m2K'):
        assert a[k] == b[k], k


# --- bağıntılar, elle ------------------------------------------------------
def _elle_h(ad, m, i, girdi):
    """İstasyonun yayımlanan durumundan elle Nu·k/D_h."""
    Tb, Tw = m['T_coolant_K'][i], m['T_wall_cold_K'][i]
    w, h = girdi['channel_width'], girdi['channel_height']
    Dh, G = 2 * w * h / (w + h), girdi['coolant_mdot'] / (
        girdi['n_channels'] * w * h)
    if girdi['coolant'] == 'methane':
        from CoolProp.CoolProp import PropsSI
        p = m['P_coolant_bar'][i] * 1e5

        def oz(T):
            T = min(T, 625.0)                       # hâl denkleminin üst ucu
            return [PropsSI(q, 'T', T, 'P', p, 'Methane') for q in 'DCLV']
    else:
        tablo = rc._RP1_TABLE

        def oz(T):
            T = min(max(T, tablo[0][0]), tablo[-1][0])
            for a, b in zip(tablo, tablo[1:]):
                if a[0] <= T <= b[0]:
                    f = (T - a[0]) / (b[0] - a[0])
                    return [a[j] + f * (b[j] - a[j]) for j in (1, 2, 3, 4)]
    rb, cb, kb, mb = oz(Tb)
    rw, cw, kw, mw = oz(Tw)
    Re, Pr, Prw = G * Dh / mb, cb * mb / kb, cw * mw / kw
    if ad == 'sieder_tate':
        Nu = 0.023 * Re ** 0.8 * Pr ** 0.4 * (mb / mw) ** 0.14
    elif ad == 'gnielinski':
        f = (-1.8 * math.log10(6.9 / Re)) ** -2                 # Haaland, pürüzsüz
        Nu = (f / 8 * (Re - 1000) * Pr
              / (1 + 12.7 * math.sqrt(f / 8) * (Pr ** (2 / 3) - 1))
              * (Pr / Prw) ** 0.11)
    else:                                                       # Jackson, RP-1
        T1, N = min(Tw, 500.0), 2000
        cp = sum(oz(Tb + (T1 - Tb) * (j + .5) / N)[1] for j in range(N)) / N
        Nu = 0.0183 * Re ** 0.82 * Pr ** 0.5 * (rw / rb) ** 0.3 * (
            cp / cb) ** 0.4
    return Nu * kb / Dh


@pytest.mark.parametrize('girdi, ad', (
    (METAN, 'sieder_tate'), (METAN, 'gnielinski'),
    (RP1, 'jackson'), (RP1, 'gnielinski')))
def test_bagintilar_elle_formulle_ve_isi_dengesiyle_tutar(girdi, ad):
    m = _mars(girdi, ad)
    n, i_b = len(m['x_mm']), m['throat_index']
    for i in (2, i_b, i_b - 3, n - 3):
        h = m['h_coolant_W_m2K'][i]
        assert h == pytest.approx(_elle_h(ad, m, i, girdi), rel=2e-3), i
        # aynı akı cidarı ve soğutucuyu geçer (kanat oranı yayımlanan)
        q = m['q_MW_m2'][i] * 1e6
        assert q == pytest.approx(h * m['fin_area_ratio'][i] * (
            m['T_wall_cold_K'][i] - m['T_coolant_K'][i]), rel=1e-4)
        assert q == pytest.approx(m['h_gas_W_m2K'][i] * (
            m['T_recovery_K'][i] - m['T_wall_hot_K'][i]), rel=1e-4)


# --- bandın kendisi --------------------------------------------------------
def test_metanda_hukum_en_sicak_uctur_ve_yayimlanan_cidar_bandin_icinde(metan):
    b = rc.hot_wall_correlation_band(METAN, metan, 773.0)
    assert b['status'] == 'ok' and b['used_correlation'] == 'jackson'
    assert b['used_K'] == metan['summary']['max_wall_hot_K'] == b['high_K']
    assert b['used_is_hottest'] and not b['within_5_percent']
    T = {r['correlation']: r['peak_wall_hot_K'] for r in b['correlations']}
    assert set(T) == {'jackson', 'sieder_tate', 'gnielinski'}
    assert b['low_K'] == min(T.values()) and b['high_K'] == max(T.values())
    # LUMEN: yayımlanan 879 K (H1 raporunun aktardığı değer; kaynak burada
    # yeniden okunmadı) tek sayının çok altında, bandın içinde.
    assert b['low_K'] < 879.0 < b['high_K']
    assert [r['used_for_verdict'] for r in b['correlations']].count(True) == 1
    assert all(r['source'] and r['reynolds_in_range'] for r in b['correlations'])


def test_rp1_bandi_dar_ve_uyarisiz(rp1):
    T = rp1['summary']['max_wall_hot_K']
    b = rc.hot_wall_correlation_band(RP1, rp1, T - 1.0)
    assert b['used_correlation'] == 'sieder_tate' and b['used_K'] == T
    assert b['low_K'] <= T <= b['high_K'] and b['others_solved'] == 2
    if b['within_5_percent']:
        assert b['warnings'] == []
    assert b['within_5_percent'] == all(
        abs(r['peak_wall_hot_K'] / T - 1) <= 0.05 for r in b['correlations'])


def test_uyari_yalniz_hukum_bagintiya_bagliysa(metan):
    """Sınır bandın içinde gezdirilir; kod ve uyarı elle sayılan duruma uyar."""
    b = rc.hot_wall_correlation_band(METAN, metan, None)
    assert b['limit_code'] is None and b['warnings'] == []
    a1, a2 = sorted(r['peak_wall_hot_K'] for r in b['correlations']
                    if not r['used_for_verdict'])
    durum = {a1 - 20: ('above_limit_in_all', None),
             (a1 + a2) / 2: ('above_limit_in_some',
                             'warn.liquid.wall_band_some_below'),
             (a2 + b['used_K']) / 2: (
                 'above_limit_only_in_used',
                 'warn.liquid.wall_band_only_used_above'),
             b['used_K'] + 20: ('within_limit', None)}
    for sinir, (kod, uyari) in durum.items():
        q = rc.hot_wall_correlation_band(METAN, metan, sinir)
        assert q['limit_code'] == kod, sinir
        assert [w['code'] for w in q['warnings']] == ([uyari] if uyari else [])
        if kod == 'above_limit_only_in_used':
            p = q['warnings'][0]['params']
            assert (p['low_K'], p['high_K'], p['used_K']) == (
                round(a1), round(a2), round(b['used_K']))
            assert 'the other two' in q['warnings'][0]['fallback']


def test_daha_sicak_baginti_siniri_asarsa_soylenir(rp1, monkeypatch):
    """Hükümdeki bağıntı en sıcak değilse ekran 'en sıcak' demez."""
    T = rp1['summary']['max_wall_hot_K']
    asil = rc.RegenCooling.solve

    def sicak(self):
        m = asil(self)
        if self._band_correlation == 'jackson':
            m = copy.deepcopy(m)
            m['summary']['max_wall_hot_K'] = 1.2 * T
        return m
    monkeypatch.setattr(rc.RegenCooling, 'solve', sicak)
    b = rc.hot_wall_correlation_band(RP1, rp1, 1.1 * T)
    assert not b['used_is_hottest'] and b['high_correlation'] == 'jackson'
    assert b['limit_code'] == 'hotter_correlation_above_limit'
    assert [w['code'] for w in b['warnings']] == [
        'warn.liquid.wall_band_hotter_above']


def test_kapanmayan_devrede_sayi_bos_neden_yazili(metan, monkeypatch):
    asil = rc.RegenCooling.solve

    def tukenir(self):
        if self._band_correlation == 'gnielinski':
            raise rc.CoolantCircuitNotSolved(
                'x', rc.CIRCUIT_FAIL_PRESSURE_EXHAUSTED)
        return asil(self)
    monkeypatch.setattr(rc.RegenCooling, 'solve', tukenir)
    b = rc.hot_wall_correlation_band(METAN, metan, 1000.0)
    g = next(r for r in b['correlations'] if r['correlation'] == 'gnielinski')
    assert b['status'] == 'partial' and b['others_solved'] == 1
    assert g['peak_wall_hot_K'] is None
    assert g['not_solved_reason'] == rc.CIRCUIT_FAIL_PRESSURE_EXHAUSTED
    # tek bağıntı kaldı: "öteki iki bağıntı" denmez
    assert b['limit_code'] == 'above_limit_in_some'


def test_oteki_bagintilar_kapanmazsa_kiyas_hukmu_yok(metan, monkeypatch):
    def tukenir(self):
        raise rc.CoolantCircuitNotSolved(
            'x', rc.CIRCUIT_FAIL_PRESSURE_EXHAUSTED)
    monkeypatch.setattr(rc.RegenCooling, 'solve', tukenir)
    b = rc.hot_wall_correlation_band(METAN, metan, 300.0)
    assert b['others_solved'] == 0 and b['low_K'] == b['high_K'] == b['used_K']
    assert b['limit_code'] is None and not b['within_5_percent']
    assert b['warnings'] == []


def test_kritik_basincin_altinda_bant_yok():
    g = dict(METAN, coolant_inlet_pressure=4.4e6, chamber_pressure=1.0e6,
             coolant_mdot=4.0, channel_height=8e-3)     # sıvı kalır, kaynamaz
    m = rc.station_march_from_inputs(g)
    assert m['summary']['coolant_correlation'] == 'dittus_boelter(subcritical)'
    b = rc.hot_wall_correlation_band(g, m, 773.0)
    assert b['status'] == 'not_evaluated' and 'low_K' not in b
    assert b['reason_code'] == 'jacket_below_critical_pressure'


def test_bant_kullanilan_marsin_akis_yonunde(rp1):
    """Dump ceketi akış yönünde koşar; öteki bağıntılar da öyle."""
    m = rc.station_march_from_inputs(RP1, flow_direction='coflow')
    assert m['summary']['max_wall_hot_K'] != rp1['summary']['max_wall_hot_K']
    b = rc.hot_wall_correlation_band(RP1, m, None)
    for r in b['correlations']:
        assert r['peak_wall_hot_K'] == _mars(
            dict(RP1, flow_direction='coflow'),
            r['correlation'])['summary']['max_wall_hot_K']


# --- sözlük ----------------------------------------------------------------
def test_metinler_iki_dilde_ve_urun_terimleriyle():
    ortak = (KOK / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    ui = (KOK / 'hrma/static/ui/i18n/i18n_ui.js').read_text(encoding='utf-8')
    kod = (KOK / 'hrma/analysis/regen_cooling.py').read_text(encoding='utf-8')
    kodlar = set(re.findall(r"'(warn\.liquid\.wall_band_\w+)'", kod))
    assert len(kodlar) == 3
    for metin, adlar in ((ortak, kodlar), (ui, {
            'ui.sn.bantEnSicak', 'ui.sn.bantKullanilan', 'ui.sn.bantIkisiAltta',
            'ui.sn.bantBiriAltta', 'ui.sn.bantUstte', 'ui.s.dahilIsp'})):
        for ad in adlar:
            v = re.findall(r"'%s': '((?:[^'\\]|\\.)*)'" % re.escape(ad), metin)
            assert len(v) == 2 and v[0] != v[1], ad
            assert set(re.findall(r'\{\w+\}', v[0])) == set(
                re.findall(r'\{\w+\}', v[1])), ad
            assert not re.search('kamara|lüle', v[1], re.I), ad


# --- motor yanıtı (yama 01) ------------------------------------------------
def _motor(**ek):
    from hrma.app import app
    g = dict(motor_name='E', fuel_type='rp1', oxidizer_type='lox', thrust=10000,
             chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
             burn_time=10, max_burn_duration=60, feed_pressure=75,
             combustion_efficiency=97, contraction_ratio=4,
             characteristic_length=1.1, safety_factor=2.5,
             injector_type='impinging', engine_cycle='pressure_fed',
             cooling_type='regenerative', chamber_material='cucrzr')
    y = app.test_client().post('/calculate_liquid', json=dict(g, **ek))
    assert y.status_code == 200
    return y.get_json()


@motor_gerek
def test_motor_rp1_bandi_hukmun_cidariyla_ayni():
    y = _motor()
    cs = y['cooling_system']
    b = cs['wall_temperature_correlation_band']
    assert b['used_K'] == cs['wall_temperature_solved_K']
    assert b['within_5_percent'] and b['warnings'] == []
    o = y['performance_maps']['mixture_ratio_optimization']
    assert o['isp_basis_code'] == 'vacuum_core_flow'
    assert 'not counted' in o['isp_basis']


@motor_gerek
def test_motor_film_sogutmali_metanda_hukum_yalniz_en_sicak_ucta_asiyor():
    """Film varken hüküm düşük film verimiyle verilir; bant da o uçtadır."""
    y = _motor(fuel_type='methane', mixture_ratio=3.2, thrust=50000,
               engine_cycle='gas_generator', film_cooling_percent=6)
    cs = y['cooling_system']
    b = cs['wall_temperature_correlation_band']
    assert b['used_K'] == cs['wall_temperature_solved_K'] == b['high_K']
    assert b['used_K'] > cs['wall_temperature_display_K']
    assert b['limit_K'] == cs['regen_supercritical']['summary'][
        'material_allowable_temp_K']
    # Gnielinski marşı bu motorda giriş basıncının binde bir barlık farkıyla
    # çözülüyor ya da çözülmüyor: çözülen marşın en düşük basıncı 50 bar,
    # ama bir ara deneme kritik basıncın (46 bar) altına düşüyor (3.1.0
    # tabanında da ölçüldü). Çözülmeyen bağıntı sayılmaz, nedeni yazılıdır.
    oteki = []
    for r in b['correlations']:
        if r['used_for_verdict']:
            continue
        assert (r['peak_wall_hot_K'] is None) == bool(r['not_solved_reason'])
        if r['peak_wall_hot_K'] is not None:
            oteki.append(r['peak_wall_hot_K'])
    assert len(oteki) == b['others_solved'] >= 1
    altinda = sum(t <= b['limit_K'] for t in oteki)
    beklenen = ('above_limit_in_all' if altinda == 0 else
                'above_limit_only_in_used' if altinda == 2 else
                'above_limit_in_some')
    assert b['used_K'] > b['limit_K'] and b['limit_code'] == beklenen


@pytest.mark.skipif(not YON_BAGLI, reason='motor yaması 05 henüz uygulanmadı')
def test_dump_ve_filmde_hukum_ceketin_kendi_akis_yonuyle():
    """Hükmün film ucu ters akışla çözülüyordu (iki yön 10 K'den çok ayrı).
    20 bar: kurumsuz cidarda 50 bar'ın %15 dökümü RP-1'i özellik tablosunun
    (710 K) dışına taşır, marş adıyla değerlendirilmez."""
    y = _motor(cooling_type='dump_cooling', dump_coolant_percent=30,
               film_cooling_percent=6, chamber_pressure=20,
               nozzle_expansion_ratio=3, mixture_ratio=1.8)
    cs = y['cooling_system']
    mi = copy.deepcopy(cs['dump_cooling']['march_inputs'])
    mi.pop('flow_direction')
    mi['motor_data']['film_coolant']['efficiency'] = 0.25
    T = {yon: rc.station_march_from_inputs(mi, flow_direction=yon)[
        'summary']['max_wall_hot_K'] for yon in ('coflow', 'counterflow')}
    assert abs(T['coflow'] - T['counterflow']) > 10.0
    assert cs['wall_temperature_solved_K'] == pytest.approx(T['coflow'], rel=1e-9)
