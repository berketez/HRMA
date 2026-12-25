"""B29 adım 1a: flanşta en hafif birleşim seçimi (hibrit ve katı).

Ölçütler: ``docs/scofield/raw/OH/V310/sayi-kutle-hk/OLCUT.md`` F1–F6.
"""
import math

import pytest

from hrma.analysis import part_flange_joint as pf
from hrma.data import fastener_tables as ft
from hrma.data.materials_db import get_material
from hrma.export import assembly_full as af
from hrma.export import assembly_mass as ma
from hrma.export import assembly_model as am


@pytest.fixture(scope='module')
def motorlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    y, out, gercek = _Yanitlar(), {}, pf.design_joint
    for tip in ('hybrid', 'solid'):
        r = y[tip]
        g, inj = (r['motor'], r.get('injector')) if tip == 'hybrid' \
            else (r, None)
        if tip == 'solid':
            # Cıvatalı birleşim sınanıyor (3.1.0'da segmanlı hafif kalır).
            g = dict(g, structural_analysis=dict(
                g['structural_analysis'],
                aft_closure_joint={'requested_type': 'bolted'}))
        cagri = {}

        def yakala(basis, end, mate, options=None):
            d = gercek(basis, end, mate, options)
            cagri[end] = (basis, mate, options, d)
            return d
        pf.design_joint = yakala
        try:
            plan = af.size_full_motor(g, tip, injector=inj)
        finally:
            pf.design_joint = gercek
        kutle = ma.mass_properties(am.build_models(plan), tip, g)['parts']
        out[tip] = {'govde': g, 'plan': plan, 'kutle': kutle, 'cagri': cagri}
    return out


UCLAR = [('hybrid', 'fwd'), ('hybrid', 'aft'), ('solid', 'aft')]
#: Birleşimin parçaları (``pf.JOINTS`` kimlikleri).
PARCA = {('hybrid', 'fwd'): ('H01-fwd', 'H01-fwd-weld', 'H04-flange', 'H14'),
         ('hybrid', 'aft'): ('H01-aft', 'H01-aft-weld', 'H12', 'H14-aft'),
         ('solid', 'aft'): ('S01-aft', 'S01-aft-weld', 'S03', 'S14')}


@pytest.mark.parametrize('tip,uc', UCLAR)
def test_secilen_birlesim_en_hafifi(motorlar, tip, uc):
    """F2: her boy tek tek kurulur; ölçütleri sağlayanların en hafifi."""
    basis, mate, opt, d = motorlar[tip]['cagri'][uc]
    kg = {}
    for boy in ft.BOLT_SIZES:
        e = pf.design_joint(basis, uc, mate, dict(
            opt, size=boy, property_class=d['property_class']))
        if e['feasible'] and e['bolts']['ok'] and e['pitch_ok']:
            kg[boy] = pf.joint_mass_kg(basis, e)['total']
    assert len(kg) >= 4
    assert d['size'] == min(kg, key=kg.get)
    # Seçim emniyeti değiştirmez: bütün ölçütler sağlanıyor.
    k = motorlar[tip]['plan']['checks']['joints'][
        pf.JOINTS[(tip, uc)]['joint']]
    assert k['ok'] is True
    for a, v in k['bolt_safety_factors'].items():
        assert v >= k['bolt_limits'][a] * (1 - 1e-9), a


@pytest.mark.parametrize('tip,uc', UCLAR)
def test_secim_kutlesi_montajinkiyle_ayni(motorlar, tip, uc):
    """F3: seçimin tarttığı ⟷ montajın tarttığı aynı parçalar ≤ %0,5."""
    basis, _m, _o, d = motorlar[tip]['cagri'][uc]
    m = pf.joint_mass_kg(basis, d)
    k = motorlar[tip]['kutle']
    halka, dikis, karsi, civ = PARCA[(tip, uc)]
    cad = {'flange': k[halka]['mass_kg'], 'weld': k[dikis]['mass_kg'],
           # Kubbe flanşının kaynak ağzı dikişle dolar: ikisi birlikte.
           'mate': k[karsi]['mass_kg'] + k.get(
               karsi + '-weld', {'mass_kg': 0.0})['mass_kg'],
           'fasteners': sum(
               k[civ + e]['mass_kg'] for e in ('', '-nuts', '-washers'))}
    assert m['total'] == pytest.approx(sum(cad.values()), rel=5e-3)
    for ad, v in cad.items():
        # Conta oluğu seçimden sonra tutucuya açılır: tek başına o parça
        # %1,2'ye kadar ağır tartılır, birleşimin toplamı %0,5 içindedir.
        assert m[ad] == pytest.approx(v, rel=1.5e-2 if ad == 'mate'
                                      else 5e-3), ad


def test_halka_kutlesi_elle(motorlar):
    """Flanş halkası: (halka alanı − delikler) × et × yoğunluk."""
    plan, k = motorlar['solid']['plan'], motorlar['solid']['kutle']
    p = next(q for q in plan['parts'] if q['id'] == 'S01-aft')
    D, t = p['dims']['outer_diameter_mm']['value'], \
        p['dims']['thickness_mm']['value']
    n, dh = p['dims']['bolt_count']['value'], \
        p['dims']['bolt_hole_diameter_mm']['value']
    rho = float(get_material('steel')['density'])
    elle = rho * 1e-9 * math.pi / 4 * (D ** 2 - 89.0 ** 2 - n * dh ** 2) * t
    assert k['S01-aft']['mass_kg'] == pytest.approx(elle, rel=1e-6)


def _ek2_et(p, A, B, C, G, S):
    """ASME VIII-1 Ek 2, gevşek flanş (S_T = Y M/(t² B)); burada yazıldı."""
    K = A / B
    Y = (0.66845 + 5.7169 * K * K * math.log10(K) / (K * K - 1)) / (K - 1)
    hd = math.pi / 4 * B * B * p
    ht = math.pi / 4 * (G * G - B * B) * p
    M = hd * (C - B) / 2 + ht * ((C - B) / 2 + (C - G) / 2) / 2
    return math.sqrt(Y * M / (S * B))


@pytest.mark.parametrize('p,A,C,delik,et', [
    # ASME B16.5 Class 300 NPS 4; EN 1092-1 PN40 DN100 (satıcı tabloları)
    (4.96, 254.0, 200.2, 22.4, 30.2), (4.0, 235.0, 190.0, 22.0, 24.0)])
def test_yontem_yayimlanmis_flansa_uyar(p, A, C, delik, et):
    """F1: standart flanşın geometrisi, basıncı ve izin gerilmesinde
    HRMA'nın istediği et, standardın etinin 0,7–1,4 katı."""
    m = get_material('ss_304')
    sy = float(m['yield_strength']) / 1e6
    G = 2 * pf.seal_land(57.15)['groove_outer_r_mm']
    r = pf._flange_thickness(p, 1.5, {
        'yield': sy, 'props': m, 'r_bore': 57.15 - 6.02, 'wall': 6.02,
        'load_wall': 6.02, 'r_outer': 57.15}, {
            'outer_r': A / 2, 'hole_d': delik, 'seal_d': G,
            'bolt_circle_d': C})
    assert 0.7 <= r['thickness_mm'] / et <= 1.4
    # Ek 2 delik düşmez ve boru geçişini saymaz: alttan sınırdır.
    assert _ek2_et(p, A, 114.3 - 12.04, C, G, sy / 1.5) < r['thickness_mm']


def test_kullanici_plani_secime_girmez(motorlar):
    """F4: kullanıcı boy ve sayı verince seçim kuralı sonucu değiştirmez."""
    basis, mate, opt, _d = motorlar['hybrid']['cagri']['fwd']
    plan = {'count': 12, 'size': 'M16', 'property_class': '8.8'}
    a = pf.design_joint(basis, 'fwd', mate, dict(opt, **plan))
    b = pf.design_joint(basis, 'fwd', mate, dict(
        opt, selection='fewest_bolts', **plan))
    assert a == b and a['count_source'] == 'user'


def test_uc_motor_turu_de_en_hafifi_secer(motorlar):
    """SAYI/H1 (karar B29-4): sıvı da ölçütleri tutan en hafif birleşimde."""
    assert pf.JOINT_SELECTION == {'hybrid': 'lightest', 'solid': 'lightest',
                                  'liquid': 'lightest'}
    basis, mate, opt, d = motorlar['solid']['cagri']['aft']
    eski = pf.design_joint(basis, 'aft', mate, dict(
        opt, selection='fewest_bolts'))
    assert eski['geometry']['outer_r'] > d['geometry']['outer_r']
    with pytest.raises(ValueError):
        pf.design_joint(basis, 'aft', mate, dict(opt, selection='x'))
