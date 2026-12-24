"""Kalan bir kasa denetimi susturulmaz, geçen denetim diye yazılmaz (v3.1.0).

Örnek katı motor (KNDX BATES 75 mm, 40 bar, Ø85 mm karbon çeliği kasa)
ince cidarla koşulur. El hesabı: çember gerilmesi σ = p·r/t; akmaya karşı
emniyet σ_y/σ (akma 250 MPa):
0,5 mm → 340 MPa → 0,74 (akar);  0,9 mm → 188,9 MPa → 1,32 (hedef 2,5).
"""
import contextlib
import io
import json
import os
import re

import pytest

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P, R, AKMA = 4.0, 42.5, 250.0          # MPa, mm, MPa


def _emniyet(t):
    return AKMA / (P * R / t)


@pytest.fixture(scope='module')
def kos():
    from hrma.app import app
    c = app.test_client()
    with open(os.path.join(KOK, 'hrma', 'olcum', 'govdeler.json'),
              encoding='utf-8') as f:
        taban = json.load(f)['solid']
    bellek = {}

    def al(**ek):
        k = json.dumps(ek, sort_keys=True)
        if k not in bellek:
            with contextlib.redirect_stdout(io.StringIO()):
                r = c.post('/calculate_solid', json=dict(taban, **ek))
            assert r.status_code == 200, r.get_json()
            bellek[k] = r.get_json()
        return bellek[k]
    return al


def _uyari(y):
    return {u['code']: u for u in y['design_warnings']}


def _kap(y):
    return y['safety_analysis']['pressure_safety']


# --- akan kasa "geçiyor" demez ---------------------------------------------

@pytest.mark.parametrize('cidar', [0.5, 0.9])
def test_kalan_govdeye_geciyor_denmez(kos, cidar):
    k = _kap(kos(case_thickness=cidar))
    assert k['vessel_status'] == 'FAIL'
    assert not [u for u in k['vessel_warnings'] if 'passes on its own' in u]


def test_kapak_kendi_etiyle_sinanir(kos):
    """Çizilen kapak 2,00 mm, UG-32 gereği 1,02 mm: kapak uyarısı çıkmaz.
    Eskiden kapağın eti yerine kasanın 0,5 mm cidarı yazılıyordu."""
    y = kos(case_thickness=0.5)
    e = y['structural_analysis']['end_cap_analysis']
    assert e['closure_thickness_mm'] == pytest.approx(2.0)
    assert not [u for u in _kap(y)['vessel_warnings']
                if 'UNDER-THICKNESS' in u]


@pytest.mark.parametrize('cidar,gecer', [(0.5, False), (6.0, True)])
def test_kap_modulu_kapak_cumlesi_govdenin_hukmunu_soyler(cidar, gecer):
    """Kapağı ince iki kap: gövdesi akan ve gövdesi geçen."""
    from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
    r = PressureVesselAnalyzer().analyze(
        meop_bar=40.0, inner_diameter_mm=85.0, material='steel',
        wall_thickness_mm=cidar, head_thickness_mm=0.4)
    (u,) = [w for w in r['warnings'] if 'UNDER-THICKNESS' in w]
    assert ('The shell check passes on its own' in u) is gecer
    assert ('The shell check fails as well' in u) is (not gecer)
    assert r['status'] == 'FAIL'


# --- uyarı listesi -----------------------------------------------------------

def test_akan_kasa_uyari_listesinde(kos):
    u = _uyari(kos(case_thickness=0.5))['warn.solid.case_yields']
    assert u['severity'] == 'critical'
    p = u['params']
    assert p['safety_factor'] == pytest.approx(_emniyet(0.5), abs=0.005)
    assert p['yield_pressure_bar'] == pytest.approx(
        10 * AKMA * 0.5 / R, abs=0.05)
    # hedefin cidarı yukarı yuvarlanır: yazılan sayı girilince hedef tutar
    gereken = P * R / (AKMA / 2.5)
    assert gereken - 1e-6 <= p['required_mm'] <= gereken + 0.0101


def test_hedefi_tutmayan_kasa_uyari_listesinde(kos):
    u = _uyari(kos(case_thickness=0.9))
    assert 'warn.solid.case_yields' not in u
    k = u['warn.solid.case_below_design_factor']
    assert k['severity'] == 'warning'
    assert k['params']['safety_factor'] == pytest.approx(_emniyet(0.9),
                                                         abs=0.005)
    assert k['params']['target'] == 2.5


@pytest.mark.parametrize('ek', [{}, {'case_thickness': 2.0}])
def test_saglam_kasaya_yanlis_alarm_yok(kos, ek):
    kodlar = set(_uyari(kos(**ek)))
    assert not kodlar & {'warn.solid.case_yields',
                         'warn.solid.case_below_design_factor',
                         'warn.solid.closure_junction_membrane',
                         'warn.solid.closure_junction_overstressed',
                         'warn.solid.burn_rate_above_measured_range'}


# --- kavşak gerilmesi: yazılan sayı yazılan sınırı aşar ----------------------

@pytest.mark.parametrize('cidar', [0.5, 0.6, 0.7, 0.8])
def test_kavsak_uyarisi_asilan_siniri_yazar(kos, cidar):
    y = kos(case_thickness=cidar)
    j = y['structural_analysis']['end_cap_analysis']['closure_junction']
    u = [w for k, w in _uyari(y).items() if 'closure_junction' in k]
    assert bool(u) is (j['ok'] is False)
    for w in u:
        assert w['params']['stress_mpa'] > w['params']['limit_mpa'], w


# --- yanma hızı yasasının ölçüldüğü aralık -----------------------------------

def test_olculen_araligin_ustunde_uyari():
    """KNDX tablosu 0,103–11,2 MPa'dır (Nakka); sınır koddan okunur, elle
    yazılmaz. Tepe basıncı aralıkta olan motora uyarı çıkmaz."""
    from hrma.data.burn_rate_db import BURN_RATE_LAWS
    from hrma.engines.solid_rocket_engine import SolidRocketEngine
    ust = 10 * BURN_RATE_LAWS['kndx']['regimes'][-1]['p_max_mpa']
    m = SolidRocketEngine('bates', 'kndx', 75.0, 360.0, 32.0, 40.0)
    assert m._burn_rate_range_warnings({'pressure': [1.0, ust, 5.0]}) == []
    (u,) = m._burn_rate_range_warnings({'pressure': [1.0, 1.36 * ust, 5.0]})
    assert u['code'] == 'warn.solid.burn_rate_above_measured_range'
    assert u['params']['valid_high_bar'] == pytest.approx(ust, abs=0.05)
    assert u['params']['peak_pressure_bar'] == pytest.approx(1.36 * ust,
                                                             abs=0.05)
    # tek a-n çiftinin yayımlanmış aralığı yok: hüküm verilmez
    a = SolidRocketEngine('bates', 'apcp', 75.0, 360.0, 32.0, 40.0)
    assert a._burn_rate_range_warnings({'pressure': [1.0, 900.0]}) == []


def test_aralik_uyarisi_hesap_yanitinda(kos):
    """Aynı motor 12 mm boğazla ölçülen aralığın üstüne çıkar."""
    y = kos(fixed_throat_diameter_mm=12.0, chamber_pressure=None,
            case_thickness=2.0)
    k = _kap(y)
    assert k['max_operating_pressure_bar'] > 112.0
    u = _uyari(y)
    assert u['warn.solid.burn_rate_above_measured_range']['params'][
        'peak_pressure_bar'] == pytest.approx(
            k['max_operating_pressure_bar'], abs=0.05)
    # aynı motorun kasası da akar; ikisi ayrı ayrı söylenir
    assert k['safety_factor'] < 1.0 and 'warn.solid.case_yields' in u


# --- iki dil -------------------------------------------------------------

def _oku(*yol):
    with open(os.path.join(KOK, 'hrma', 'static', *yol),
              encoding='utf-8') as f:
        return f.read()


def test_yeni_yazilar_iki_dilde():
    ortak = _oku('js', 'i18n_common.js')
    for k in ('warn.solid.case_yields', 'warn.solid.case_below_design_factor',
              'warn.solid.closure_junction_membrane',
              'warn.solid.burn_rate_above_measured_range'):
        satir = re.findall(rf"'{re.escape(k)}': '(.*)',", ortak)
        assert len(satir) == 2, k
        en, tr = ({*re.findall(r'\{\w+\}', s)} for s in satir)
        assert en == tr, k
    # cidarın kaynağı: sunucunun yazdığı ad sözlükte
    assert _oku('ui', 'i18n', 'i18n_ui_kati.js').count(
        "'ui.kt.ck.user_supplied'") == 2


def test_kap_uyarilari_turkceye_cevrilir(kos):
    """Kasa panelinin bastığı sunucu cümleleri çeviri kalıplarına oturur."""
    from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
    kaliplar = [re.compile(k.replace(r'\/', '/')) for k in re.findall(
        r'^\s+\[/(.+)/,$', _oku('js', 'i18n_charts.js'), re.M)]
    cumleler = list(_kap(kos(case_thickness=0.5))['vessel_warnings'])
    for tip in ('ellipsoidal_2_1', 'torispherical', 'hemispherical'):
        cumleler += [w for w in PressureVesselAnalyzer().analyze(
            meop_bar=40.0, inner_diameter_mm=85.0, material='steel',
            wall_thickness_mm=0.5, head_thickness_mm=0.1,
            head_type=tip)['warnings'] if 'UNDER-THICKNESS' in w]
    assert len(cumleler) >= 4
    for c in cumleler:
        assert [k for k in kaliplar if k.search(c)], c
