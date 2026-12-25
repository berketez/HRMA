"""Uçtan yanan (deliksiz) tanede delik hükmü ve silindir kipleri yok (v3.1.0).

Ø90 x 200 mm KNDX uçtan yanan taneyle ekran "Tane port gerinimi %4,335,
kapasiteyi aşıyor" diyordu: hesap, deliksiz taneye çapın binde biri kadar
yapay bir delik açıyordu. Kararlılık tablosu da gerçek boşluğun 1L kipini
(2481 Hz) silindirin 2L kipinin (2041 Hz) üstünde yazıyordu.
"""
import contextlib
import io
import json
import os

import pytest

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DELIK_ALANLARI = (
    'bore_strain_percent', 'strain_safety_factor', 'strain_margin_of_safety',
    'max_grain_stress_mpa', 'bore_hoop_stress_mpa',
    'circular_port_bore_strain_percent', 'circular_port_max_grain_stress_mpa',
    'allowable_concentration_factor', 'pressure_only_bore_strain_percent',
    'thermal_only_bore_strain_percent', 'thermal_bore_strain_ratio',
    'structural_efficiency')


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


@pytest.fixture(scope='module')
def uctan(kos):
    return kos(grain_type='end_burner', outer_diameter=90.0,
               grain_length=200.0, core_diameter=36.0, grain_count=None,
               grain_gap=None, grain_support='case_bonded')


def _tane(y):
    return y['structural_analysis']['grain_structural']


def _kodlar(y):
    return {u['code'] for u in y['design_warnings']}


def test_olmayan_delige_hukum_verilmez(uctan):
    g = _tane(uctan)
    assert g['crack_propagation_risk'] == 'not_applicable_no_port'
    assert g['thermal_expansion_compatibility'] == 'not_applicable_no_port'
    assert g['stress_concentration_status'] == 'no_port'
    assert {a: g[a] for a in DELIK_ALANLARI if g[a] is not None} == {}
    assert 'no port' in g['bore_strain_percent_basis']
    assert not [k for k in _kodlar(uctan) if 'strain_exceeds' in k]


def test_delikli_tane_hukmunu_korur(kos):
    """BATES örneğinin delik gerinimi ve hükmü yayımlanmaya devam eder."""
    g = _tane(kos())
    assert g['stress_concentration_status'] == 'circular_port'
    assert g['crack_propagation_risk'] == 'capability_not_exceeded'
    assert {a: g[a] for a in DELIK_ALANLARI if g[a] is None} == {}


def test_tasarim_aramasi_hukmu_yok_diye_okur(uctan):
    """Yapay delik yüzünden uçtan yanan her aday "aşıldı" ile eleniyordu."""
    from hrma.design_space import constraints as K
    kayitlar = [r for r in K._solid(uctan, _Istek(), True)
                if r['name'] == 'grain.strain']
    assert [r['status'] for r in kayitlar] == [K.NOT_EVALUATED]


class _Istek:
    safety_factor = 2.0

    def __getattr__(self, ad):
        return None


def _boyuna(y):
    return [m for m in y['acoustic_modes']['modes']
            if m['type'] == 'longitudinal']


def test_boyuna_kipler_sirali(kos, uctan):
    """Kip numarası arttıkça frekans artar: 1L < 2L < 3L."""
    for y in (kos(), uctan):
        f = [(m['indices']['longitudinal_q'], m['frequency_hz'])
             for m in _boyuna(y)]
        assert f and [q for q, _ in f] == sorted(q for q, _ in f), f
        assert [v for _, v in f] == sorted(v for _, v in f), f


def test_temsil_etmeyen_silindir_yayimlanmaz(kos, uctan):
    a = uctan['acoustic_modes']
    assert a['equivalent_cylinder_status'] == 'withheld_mode_order'
    assert {m['frequency_basis'] for m in a['modes']} == {'cavity_contour'}
    assert {m['label'] for m in a['modes']} <= {'1L', '1T'}
    for k in ('first_longitudinal_mode', 'first_tangential_mode'):
        assert a[k]['frequency_hz'] > 0
        assert a[k]['equivalent_cylinder_frequency_hz'] is None
    # örnek BATES'te silindir geçerlidir ve tablo eskisi gibi doludur
    b = kos()['acoustic_modes']
    assert b['equivalent_cylinder_status'] == 'published'
    assert len(b['modes']) > 2


def test_yeni_yazilar_iki_dilde():
    def oku(*yol):
        with open(os.path.join(KOK, 'hrma', 'static', *yol),
                  encoding='utf-8') as f:
            return f.read()
    assert oku('js', 'i18n_pages.js').count(
        "'solid.js.class.not_applicable_no_port': '") == 2
    assert oku('ui', 'i18n', 'i18n_ui_kati.js').count(
        "'ui.kt.deliksiz': '") == 2
    assert oku('ui', 'js', 'kati', 'kararlilik.js').count(
        "'ui.kr.silindirDisi': '") == 2
