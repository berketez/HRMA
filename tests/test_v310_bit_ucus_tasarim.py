"""3.1.0 (H9) — tasarım uzayı ⟷ uçuş ekranı aynı aracı uçurur; katı zarf sınırı
çözülen bir istektir; proje dosyasının köken kaydı sunucu hesabına da girer.

Kanıt: docs/scofield/raw/OH/V310/bit-ucus-tasarim/. Beklenti, ürünün
karşılaştırılan yolundan değil: dış çap montaj planının parça kutularından,
kütle ve alan elle.
"""
import contextlib
import io
import math

import numpy as np
import pytest

from hrma import api_tasarim as API
from hrma.analysis import flight_vehicle as fv
from hrma.design_space import candidates as CD
from hrma.design_space.requirements import parse_requirements

ORTAK = dict(thrust_n=3000.0, burn_time_s=3.0, ambient_pressure_bar=1.01325,
             safety_factor=2.0, propellants='any')
SIVI = dict(ORTAK, thrust_n=5000.0, burn_time_s=10.0,
            motor_classes=['liquid'], propellants=['lox/rp1'],
            liquid_combustion_efficiency_pct=97.0)


def _aday(req, anahtar, **ek):
    q = parse_requirements(req)
    a = next(x for x in CD.enumerate_architectures(q) if anahtar in x.key)
    e = CD.Evaluator(q)
    return e, a, e.evaluate(a, a.decode([0.5] * len(a.variables)), **ek)


def _eksene_uzaklik_mm(parca):
    """Parçanın motor ekseninden en uzak noktası. Yerleştirilen parçanın
    kutusu kendi eksenindedir (yandan giren boru): her kesit çemberi
    yerleşiminden motor eksenine taşınıp örneklenir."""
    g = parca['geometry']
    if g.get('kind') != 'revolve_placed':
        return parca['bbox_mm']['r_mm'][1]
    fi = np.linspace(0.0, 2.0 * math.pi, 721)
    en_uzak = 0.0
    for y in g['placement']:
        a = np.array(y['axis'], float)
        a /= np.linalg.norm(a)
        u = np.cross(a, np.eye(3)[np.argmin(np.abs(a))])
        u /= np.linalg.norm(u)
        halka = np.outer(np.cos(fi), u) + np.outer(np.sin(fi), np.cross(a, u))
        for x, r in g['profile_rz_mm']:
            n = np.array(y['origin_mm'], float) + x * a + r * halka
            en_uzak = max(en_uzak, float(np.hypot(n[:, 1], n[:, 2]).max()))
    return en_uzak


def _en_genis_parca_m(sinif, r):
    """Tam montaj planındaki en geniş parçanın çapı, parçaların kendi
    ölçülerinden (``assembly_envelope`` ve ``flight_vehicle`` okunmaz)."""
    from hrma.export.assembly_full import size_full_motor
    plan = size_full_motor(r, sinif)
    return 2e-3 * max(_eksene_uzaklik_mm(p) for p in plan['parts']
                      if p.get('class') != 'propellant')


@pytest.mark.parametrize('req,anahtar,ek', [
    (dict(ORTAK, motor_classes=['hybrid']), 'n2o/htpb', {}),
    (dict(ORTAK, motor_classes=['solid']), 'kndx|bates', {}),
    (SIVI, 'pressure_fed|ablative', {'drawn': True}),
])
def test_adayin_dis_capi_en_genis_parcadan_kucuk_degil(req, anahtar, ek):
    _e, a, s = _aday(req, anahtar, **ek)
    cap = s['metrics']['outer_diameter_m']
    # Adayın son listedeki koşusu (``Evaluator`` ve ``recheck`` ile aynı kip):
    # ablatif motorda astar ve kabuk ancak ortak geometriyle çizilir.
    r = CD.run_engine(a.motor_class, s['request'],
                      drawn=ek.get('drawn', False))
    parca = _en_genis_parca_m(a.motor_class, r)
    tank = max((t['diameter_m'] + 2.0 * (t['wall_thickness_m'] or 0.0)
                for t in fv.normalize(a.motor_class, r).get(
                    'propellant_tanks') or []), default=0.0)
    # türetilen gövde çapı tam milimetreye YUKARI yuvarlanır
    assert -1e-6 <= cap - max(parca, tank) <= 1e-3


def test_kati_eleme_sirasi_cizilen_kutleyle_ayni():
    """Kestirimin işi SIRALAMAKTIR: sıra bağıntısı en az 0,95 (KABUL T4)."""
    from scipy.stats import spearmanr
    q = parse_requirements(dict(ORTAK, motor_classes=['solid']))
    ar = [a for a in CD.enumerate_architectures(q)
          if a.key in ('solid|knsu|bates', 'solid|apcp|bates')]
    e = CD.Evaluator(q)
    assert e.calibrate_solid(ar[0]) is None
    k, c = [], []
    for a in ar:
        for x in (0.1, 0.35, 0.6, 0.9):
            d = a.decode([x] + [0.5] * (len(a.variables) - 1))
            s, t = (e.evaluate(a, d, screening=v) for v in (True, False))
            if s['metrics'] and t['metrics']:
                assert t['metrics']['mass_source'] == CD.MASS_DRAWN
                k.append(s['metrics']['dry_mass_kg'])
                c.append(t['metrics']['dry_mass_kg'])
    assert len(k) >= 6
    assert spearmanr(k, c)[0] >= 0.95, list(zip(k, c))


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.mark.parametrize('itici', ['apcp', 'kndx'])
def test_zarfin_en_kucuk_itkisi_cozulen_en_kucuk_itkidir(istemci, itici):
    def kos(itki):
        with contextlib.redirect_stdout(io.StringIO()):
            r = istemci.post('/calculate_solid', json=dict(
                propellant_type=itici, grain_type='bates', thrust=itki,
                chamber_diameter=100, grain_length=500, core_diameter=30,
                chamber_pressure=40, burn_time=3.0))
        return r.status_code, r.get_json()
    kod, y = kos(60.0)
    assert kod == 422
    sinir = y['design_point']['envelope']['min_average_thrust_N']
    assert kos(sinir)[0] == 200
    # sınırın altında çözülen istek yok (eskiden sınır 329,9 N yazıyor,
    # 290 N çözülüyordu)
    for oran in (0.985, 0.95, 0.88):
        kod, y = kos(sinir * oran)
        assert kod == 422, (oran, sinir)
        assert y['design_point']['envelope']['min_average_thrust_N'] == \
            pytest.approx(sinir, rel=0.01)


GOREV = dict(payload_kg=2.0, airframe_dry_mass_kg=5.0, body_diameter_m=0.12,
             drag_coefficient=0.45, launch_elevation_deg=87.0,
             launch_altitude_m=300.0, rail_length_m=6.0)


def test_gorevin_araci_projeye_gecer():
    form = {'drag_coefficient', 'launch_angle', 'launch_altitude',
            'traj_alt_start', 'reference_area'}
    alan, ucus = API.mission_vehicle('hybrid', GOREV,
                                     {'outer_diameter_m': 0.172}, form)
    assert (alan['airframe_mass'], alan['payload_mass']) == (5.0, 2.0)
    assert alan['launch_angle'] == 87.0 and alan['drag_coefficient'] == 0.45
    assert alan['launch_altitude'] == alan['traj_alt_start'] == 300.0
    assert 'reference_area' not in alan        # gövde motorun kendisi
    sd = ucus['sixdof']
    assert sd['fields'] == {'sd_cd0': '0.45', 'sd_elev': '87', 'sd_rail': '6'}
    assert sorted(sd['fields']) == sd['user_typed']


def test_motordan_genis_govde_cap_ve_kesit_olarak_gecer():
    g = dict(GOREV, body_diameter_m=0.2)
    alan, ucus = API.mission_vehicle('hybrid', g, {'outer_diameter_m': 0.172},
                                     {'reference_area'})
    assert ucus['sixdof']['fields']['sd_body_d'] == '0.2'
    assert alan['reference_area'] == pytest.approx(math.pi * 100.0 ** 2)
    # ayrı yük bu gövdede 6-DOF'ta yer bulmaz: gövde kütlesine katılır
    assert alan['airframe_mass'] == 7.0 and alan['payload_mass'] == ''
    assert API.mission_vehicle('solid', None, {}) == ({}, None)


def test_kokeni_kayitli_alanlar_sunucu_hesabina_gecer():
    f = {'plate_thickness': 9, 'pressure_drop_percent': 35,
         'chamber_pressure': 20, 'n_holes_override': 14, 'thrust': 1000,
         'burn_time': 5}
    belge = {'inputs': {'fields': f, 'dynamic': {'field_sources': {
        'plate_thickness': 'user', 'pressure_drop_percent': 'user',
        'n_holes_override': 'user', 'thrust': 'baska'}}}}
    k = fv.project_field_sources(belge)
    assert k == {'plate_thickness': 'user', 'pressure_drop_percent': 'user',
                 'n_holes_override': 'user'}
    y = fv.page_payload('hybrid', f, k)
    assert y['plate_thickness_source'] == y['pressure_drop_source'] == 'user'
    assert y['pressure_drop'] == pytest.approx(7.0) and y['n_holes'] == 14
    # köken kaydı olmayan eski proje: gövde 3.0.x'inkiyle aynı
    e = fv.page_payload('hybrid', f, fv.project_field_sources(
        {'inputs': {'fields': f}}))
    assert e == fv.page_payload('hybrid', f)
    assert not {'plate_thickness_source', 'pressure_drop', 'n_holes'} & set(e)


def test_istegin_kutlesi_varsayilmaz():
    m = fv.request_flight_masses({})
    assert m['missing'] == ['dry_mass', 'propellant_mass']
    assert m['dry_mass'] is None and m['applied'] == []
    yer = {'inert': [{'mass_kg': 10.0}, {'mass_kg': 2.5}],
           'propellant': [{'loaded_kg': 6.0, 'consumed_kg': 5.5}]}
    m = fv.request_flight_masses({'mass_layout': yer, 'payload_mass': 3.0})
    # 10 + 2,5 + yanmayan 0,5 + yük 3; yanan 5,5
    assert (m['dry_mass'], m['propellant_mass']) == (16.0, 5.5)
    assert m['engine_kg'] == 13.0 and m['missing'] == []
    m = fv.request_flight_masses({'dry_mass': 8, 'propellant_mass': 0})
    assert (m['dry_mass'], m['propellant_mass'], m['applied']) == (8.0, 0.0, [])
