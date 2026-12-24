"""Görsel kabul denetimleri (CV-10): sentetik maske, etiket ve küçük montajla.

Her denetimin yeşili ve kırmızısı ayrı sınanır; GL isteyen tek test, ekran
kartı yoksa gerekçeli atlanır.
"""
import json
import os
import pathlib
import sys

import numpy as np
import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
ARAC = pathlib.Path(os.environ.get('CAD_KABUL_DIZIN')
                    or KOK / 'tools' / 'cad_kabul')
sys.path[:0] = [str(ARAC), str(KOK)]

import denetim as dn  # noqa: E402
import etiket_bindir as eb  # noqa: E402
import gorunum as gr  # noqa: E402
import onizleme as on  # noqa: E402

PARCA = [{'id': 'A', 'name': 'case_tube', 'leaf': 'case_tube',
          'role': 'case', 'material': 'steel', 'cut_expected': True,
          'cap_tris': 4, 'open_yarim': 0},
         {'id': 'B', 'name': 'oring_nozzle', 'leaf': 'oring_nozzle',
          'role': 'seal', 'material': None, 'cut_expected': True,
          'cap_tris': 4, 'open_yarim': 0}]


def _bos():
    return np.full((gr.H, gr.W), -1)


def _dolu():
    k = _bos()
    k[100:800, 80:1520] = 0
    k[400:420, 700:720] = 1
    return k


# --- G1, G2 -----------------------------------------------------------------
def test_g1_green_and_lost_part_red():
    assert dn.g1_no_lost_parts({'yan': _dolu()}, PARCA)['ok']
    k = _dolu()
    k[k == 1] = 0
    s = dn.g1_no_lost_parts({'yan': k}, PARCA)
    assert s['ok'] is False and s['value'] == ['B']
    k[400:405, 700:710] = 1            # 50 piksel: eşiğin altında
    assert dn.g1_no_lost_parts({'yan': k}, PARCA)['ok'] is False
    # Başka görünümde yeterince görünüyorsa kayıp değildir.
    assert dn.g1_no_lost_parts({'yan': k, 'kafa': _dolu()}, PARCA)['ok']


def test_g2_framing():
    assert dn.g2_framing({'yan': _dolu()})['ok']
    k = _bos()
    k[100:800, 10:1500] = 0            # kenar payı %0,6
    assert dn.g2_framing({'yan': k})['bad'] == ['yan']
    k = _bos()
    k[400:500, 700:900] = 0            # çok küçük
    assert dn.g2_framing({'yan': k})['ok'] is False
    assert dn.g2_framing({'yan': _bos()})['ok'] is False


# --- G3, G4 -----------------------------------------------------------------
def _kesit(n=12, kapali=()):
    y, x = np.mgrid[0:gr.H, 0:gr.W]
    r = np.hypot(x - 800, y - 450)
    a = np.degrees(np.arctan2(y - 450, x - 800)) % 360
    m = (r > 300) & (r < 400)
    for i in range(n):
        if i in kapali:
            continue
        d = np.abs((a - 360 * i / n + 180) % 360 - 180)
        m &= ~((d < 2.0) & (r > 335) & (r < 365))
    return m


def test_g3_counts_channels():
    assert dn.g3_channels(_kesit(), 12)['ok']
    s = dn.g3_channels(_kesit(kapali=(5,)), 12)
    assert s['ok'] is False and s['value'] == 11
    assert dn.g3_channels(_kesit(), None)['ok'] is None
    assert dn.g3_channels(np.zeros((gr.H, gr.W), bool), 12)['ok'] is False


def test_g4_uncapped_section_is_red():
    assert dn.g4_capped(PARCA)['ok']
    acik = [dict(PARCA[0], open_yarim=8), PARCA[1]]
    s = dn.g4_capped(acik)
    assert s['ok'] is False and s['value'] == ['case_tube']
    kapaksiz = [PARCA[0], dict(PARCA[1], cap_tris=0)]
    s = dn.g4_capped(kapaksiz)
    assert s['ok'] is False and s['value'] == ['oring_nozzle']


def test_real_cut_is_capped_and_missing_cap_is_found():
    b3 = pytest.importorskip('build123d')
    import agla
    agla.sk._load_ocp()
    s = (b3.Cylinder(20, 50) - b3.Cylinder(15, 50)).solid().wrapped
    y = agla.cut(s, 2, 0.0, 200.0)
    v, t, _f = agla.sk.tessellate(y, 0.05, 0.1)
    k = agla.cap_mask(v, t, 2, 0.0)
    assert k.any() and agla.open_edges(v, t) == 0
    a, b, c = (v[t[k]][:, i] for i in range(3))
    alan = np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2
    from math import pi
    assert alan == pytest.approx(pi * (20 ** 2 - 15 ** 2), rel=5e-3)
    assert agla.open_edges(v, t[~k]) > 0      # kapağı silinmiş ağ


# --- G5 ---------------------------------------------------------------------
def _etiket(**ek):
    e = {'boxes': [
        {'x': 10, 'y': 6, 'w': 120, 'h': 26, 'id': 'A', 'anchor': (200, 300)},
        {'x': 400, 'y': 6, 'w': 120, 'h': 26, 'id': 'B',
         'anchor': (710, 410)}], 'not_placed': [], 'font_px': 19,
        'ink': [22, 27, 33], 'paper': [255, 255, 255]}
    e.update(ek)
    return {'yan': e}


def test_g5_labels():
    kim = {'yan': _dolu()}
    assert dn.g5_labels(_etiket(), kim, PARCA)['ok']
    ust = _etiket()
    ust['yan']['boxes'][1]['x'] = 100
    s = dn.g5_labels(ust, kim, PARCA)
    assert s['ok'] is False and 'örtüşüyor' in s['value'][0]
    yanlis = _etiket()
    yanlis['yan']['boxes'][1]['anchor'] = (900, 600)
    assert 'çapası' in dn.g5_labels(yanlis, kim, PARCA)['value'][0]
    assert dn.g5_labels(_etiket(font_px=12), kim, PARCA)['ok'] is False
    assert dn.g5_labels(_etiket(ink=[170, 170, 170]), kim,
                        PARCA)['ok'] is False
    assert dn.g5_labels(_etiket(not_placed=['B']), kim,
                        PARCA)['ok'] is False
    assert dn.g5_labels({}, kim, PARCA)['ok'] is False


def test_contrast_matches_wcag_reference():
    assert dn.contrast((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    # WCAG'de bilinen sınır örneği: #767676 beyaz üstünde 4,54:1.
    assert dn.contrast((0x76,) * 3, (255,) * 3) == pytest.approx(4.54, abs=.01)


@pytest.mark.parametrize('n,kalmali', [(30, False), (80, True)])
def test_place_never_overlaps_and_reports_what_does_not_fit(n, kalmali):
    # Hepsi sağ kenara yığılı: eski yerleşim burada kareden taşıyordu.
    oge = [(1500 + i % 90, 450 + i, f'Parça adı {i} · et 2,5 mm [H]',
            f'P{i}') for i in range(n)]
    kutu, kalan = eb.place(oge, lambda m: 9.0 * len(m))
    assert len(kutu) + len(kalan) == n and bool(kalan) == kalmali
    for i, a in enumerate(kutu):
        assert 0 <= a['x'] and a['x'] + a['w'] <= gr.W
        for b in kutu[i + 1:]:
            assert a['band'] != b['band'] or a['y'] != b['y'] or \
                a['x'] + a['w'] <= b['x'] or b['x'] + b['w'] <= a['x']


def test_anchor_lands_on_its_own_part():
    k = _dolu()
    c = eb.anchors(k, PARCA)
    for i, p in enumerate(PARCA):
        x, y, n = c[p['id']]
        assert k[y, x] == i and n >= eb.MIN_ANCHOR_PX


# --- G8, kimlik kodu, adlar -------------------------------------------------
def test_g8_bit_identical():
    a = {'yan': _dolu()}
    b = {'yan': _dolu()}
    assert dn.g8_deterministic(a, b)['ok']
    b['yan'][5, 5] = 0
    assert dn.g8_deterministic(a, b)['value'] == {'yan': 1}
    assert dn.g8_deterministic(a, {})['ok'] is False


def test_id_code_roundtrip(tmp_path):
    from PIL import Image
    im = np.zeros((2, 3, 3), np.uint8)
    im[0, 0] = on.encode(0)
    im[0, 1] = on.encode(300, True)
    im[1, 2] = on.encode(255)
    Image.fromarray(im).save(tmp_path / 'k.png')
    s, k = on.decode(tmp_path / 'k.png')
    assert s.tolist() == [[0, 300, -1], [-1, -1, 255]]
    assert k.tolist() == [[False, True, False], [False, False, False]]


def test_part_names_are_turkish_and_numbered():
    assert gr.title('throat_insert_ring_1_of_2') == 'Grafit boğaz halkası 1/2'
    assert gr.title('propellant_inlet_fuel_2', 1) == 'Fuel inlet 2'
    assert gr.missing_names({'parts': [{'name': 'case_tube'},
                                       {'name': 'yeni_parca_3'}]}) == [
        'yeni_parca']


def test_every_catalogued_part_has_a_label_name():
    from hrma.export.motor_assembly import PART_CATALOG
    adlar = {q[1] for liste in PART_CATALOG.values() for q in liste}
    # Katalogda olup montajda ayrı parçalara bölünen toplu adlar.
    toplu = {'propellant_inlets', 'regen_channels', 'coolant_manifolds',
             'ablative_liner', 'head_and_nozzle_flanges', 'oring_seals',
             'oring_seals_and_bolts', 'closure_bolts', 'throat_insert',
             'pre_combustion_chamber', 'post_combustion_chamber'}
    assert gr.missing_names(
        {'parts': [{'name': a} for a in adlar - toplu]}) == []


def test_label_text_reads_the_plan():
    p = {'name': 'case_tube', 'dims': {'wall_thickness_mm': {
        'value': 2.5, 'source': {'kind': 'user'}}}}
    assert eb.label_text(p) == 'Gövde borusu · et 2,5 mm [K]'
    assert eb.label_text(p, 1) == 'Case tube · wall 2.5 mm [K]'
    assert eb.label_text({'name': 'case_tube'}) == 'Gövde borusu'


# --- uçtan uca (küçük montaj) -----------------------------------------------
def test_small_assembly_end_to_end(tmp_path):
    b3 = pytest.importorskip('build123d')
    pytest.importorskip('pyvista')
    if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
        pytest.skip('ekran kartı yok: pyvista yazılımsal GL ile koşturulmaz')
    import agla
    govde = b3.Rot(0, 90, 0) * (b3.Cylinder(20, 100) - b3.Cylinder(16, 100))
    govde.label = 'case_tube'
    tane = b3.Rot(0, 90, 0) * (b3.Cylinder(16, 80) - b3.Cylinder(6, 80))
    tane.label = 'fuel_grain'
    yol = tmp_path / 'm.step'
    b3.export_step(b3.Compound(label='kok', children=[govde, tane]), str(yol))

    def kayit(pid, ad, rol, yari):
        return {'id': pid, 'name': ad, 'role': rol, 'material': {
            'key': 'steel'}, 'geometry': {'kind': 'revolve'}, 'dims': {},
            'bbox_mm': {'x_mm': [-yari, yari], 'r_mm': [0, 20]}}
    plan = {'parts': [kayit('H01', 'case_tube', 'case', 50),
                      kayit('H07', 'fuel_grain', 'propellant', 40)]}
    montaj = {'motor_type': 'hybrid', 'bom': {'missing': []}, 'sequence': {
        'explode': {'offsets': [{'part': 'H07', 'instances': None,
                                 'offset_mm': [120.0, 0, 0],
                                 'radial_mm': 0.0}]}}}
    mj = tmp_path / 'montaj.json'
    mj.write_text(json.dumps({'plan': plan, 'montaj': montaj}))
    np.savez_compressed(tmp_path / 'ag.npz', **agla.build(str(yol), str(mj)))
    kare = tmp_path / 'kare'
    on.render(tmp_path / 'ag.npz', kare, ['yarim_kesit', 'patlatilmis'])
    for g in ('yarim_kesit', 'patlatilmis'):
        eb.annotate(kare, tmp_path / 'ag.npz', mj, g)
    s = dn.run(kare, tmp_path / 'ag.npz', mj)
    assert {k: v['ok'] for k, v in s.items()} == {
        'G1': True, 'G2': True, 'G3': None, 'G4': True, 'G5': True,
        'G6': True}
