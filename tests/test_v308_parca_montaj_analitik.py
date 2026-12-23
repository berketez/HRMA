"""ÖH V308 PARÇA-MONTAJ — OCC'siz montaj denetimleri.

Kabul ölçütleri: ``docs/scofield/raw/OH/V308/parca-montaj/kabul_olcutleri.md``
(koddan önce yazıldı). Beklenen değerler elle ya da kapalı formülle bulunur.

SENTETİK KAYIT: flanş, cıvata, pul, somun ve conta kayıtları bu dosyada elle
yazılmıştır; adları ``synthetic_`` ile başlar. Ürün verisi DEĞİLDİR, yalnız
montaj motorunu sınar (M8 ölçüleri: ISO 4014 k = 5,3 / s = 13; ISO 4032
m = 6,8; ISO 7089 8,4 x 16 x 1,6).
"""

import json
import math
import os
import pathlib
import subprocess
import sys
from dataclasses import replace

import pytest
from shapely.affinity import translate
from shapely.geometry import box

from hrma.export import assembly_mates as mates
from hrma.export import assembly_model as am
from hrma.export import assembly_sequence as seq
from hrma.export.assembly_bom import bom_csv
from hrma.export.assembly_mass import mass_properties

KOK = pathlib.Path(__file__).resolve().parents[1]
TOL = 0.001        # planın montaj toleransı [mm] (_MONTAJ_GIRISIM_TOLERANS_MM)


# ---------------------------------------------------------------------------
# Kayıt kurucuları
# ---------------------------------------------------------------------------
def kayit(pid, ad, geo, rol='case', sinif='pressure_boundary',
          grup='10_case', malzeme='steel', **ek):
    return dict({'id': pid, 'name': ad, 'group': grup, 'role': rol,
                 'class': sinif, 'geometry': geo, 'dims': {},
                 'material': {'key': malzeme} if malzeme else None}, **ek)


def donel(noktalar, etiketler=None):
    n = [list(map(float, p)) for p in noktalar]
    return {'kind': 'revolve', 'profile_axes': ['x', 'r'],
            'profile_rz_mm': n,
            'edge_tags': etiketler or [[] for _ in n]}


def halka(x0, x1, r0, r1, alt=(), sag=(), ust=(), sol=()):
    """Dikdörtgen kesit; etiketler alt (r0), sağ (x1), üst (r1), sol (x0)."""
    return donel([[x0, r0], [x1, r0], [x1, r1], [x0, r1]],
                 [['MATING_' + e for e in k] for k in (alt, sag, ust, sol)])


def civata(pid, ad, x, n=8, R=70.0, boy=40.0, yon='+x', faz=0.0, **ek):
    return kayit(pid, ad, {
        'kind': 'standard_part', 'standard': 'ISO 4014',
        'designation': 'M8 x %g - 8.8' % boy,
        'dimensions_mm': {'d_mm': 8.0, 'length_mm': boy, 'k_mm': 5.3,
                          's_mm': 13.0},
        'placement': [{'x_mm': x, 'ring_r_mm': R, 'count': n,
                       'phase_deg': faz, 'direction': yon}]},
        rol='fastener', sinif='fastener', grup='60_fasteners', **ek)


def delikler(pid, ana, R=70.0, n=8, d=9.0, faz=0.0, **ek):
    return kayit(pid, 'synthetic_holes_' + pid.lower(), {
        'kind': 'hole_set', 'parent': ana,
        'holes': [dict({'circuit': 'bolt', 'ring_r_mm': R, 'count': n,
                        'phase_deg': faz, 'd_mm': d}, **ek)]})


def flansli(kapak_delik=None, govde_delik=None, civata_ek=None,
            oluk=(112.0, 121.6)):
    """Sentetik flanşlı bağlantı: boru + kapak + O-ring + 8 x M8 takım."""
    ek = civata_ek or {}
    p = [
        kayit('T01', 'synthetic_flanged_tube', donel(
            [[0, 50], [200, 50], [200, 55], [12, 55], [12, 80], [0, 80]],
            [[], [], [], [], [], ['MATING_C01']])),
        kayit('C01', 'synthetic_flanged_closure', donel(
            [[-15, 0], [0, 0], [0, 80], [-15, 80]],
            [[], ['MATING_T01'], [], []]), rol='closure'),
        kayit('G01', 'synthetic_groove', {
            'kind': 'groove', 'parent': 'C01', 'type': 'face',
            'd_inner_mm': oluk[0], 'd_outer_mm': oluk[1], 'depth_mm': 2.7,
            'x_mm': 0.0}, rol='seal', sinif='seal'),
        kapak_delik or delikler('K01', 'C01'),
        govde_delik or delikler('K02', 'T01'),
        kayit('O01', 'synthetic_oring', {
            'kind': 'standard_part', 'standard': 'AS568',
            'designation': 'synthetic', 'placement': [{'x_mm': -1.35}],
            'dimensions_mm': {'inner_diameter_mm': 113.27,
                              'section_diameter_mm': 3.53}},
            rol='seal', sinif='seal', grup='60_fasteners',
            malzeme='synthetic_nbr'),
        civata('B01', 'synthetic_bolts', -16.6, **ek),
        kayit('W01', 'synthetic_washers', {
            'kind': 'standard_part', 'standard': 'ISO 7089',
            'designation': '8 - 200 HV',
            'dimensions_mm': {'d1_mm': 8.4, 'd2_mm': 16.0, 'h_mm': 1.6},
            'placement': [
                {'x_mm': -15.0, 'ring_r_mm': 70.0, 'count': 8,
                 'direction': '-x'},
                {'x_mm': 12.0, 'ring_r_mm': 70.0, 'count': 8,
                 'direction': '+x'}]},
            rol='fastener', sinif='fastener', grup='60_fasteners'),
        kayit('N01', 'synthetic_nuts', {
            'kind': 'standard_part', 'standard': 'ISO 4032',
            'designation': 'M8 - 8',
            'dimensions_mm': {'d_mm': 8.0, 'm_mm': 6.8, 's_mm': 13.0},
            'placement': [{'x_mm': 13.6, 'ring_r_mm': 70.0, 'count': 8,
                           'direction': '+x'}]},
            rol='fastener', sinif='fastener', grup='60_fasteners')]
    return p


# Bugünkü planın gerçek örneklerinin ölçüleri (22 Ara 2026, veri/*.json);
# lüle konturu burada düz kenarlı sadeleştirilmiştir (montaj davranışı aynı).
def kati():
    s5 = [kayit('S05-%d' % (i + 1), 'grain_segment_%d_of_3' % (i + 1),
                halka(35.0 + 122.0 * i, 155.0 + 122.0 * i, 16.0, 37.5,
                      ust=['S06']), rol='propellant', sinif='propellant',
                grup='40_propellant', malzeme='kndx') for i in range(3)]
    return [
        kayit('S01', 'case_tube', halka(0, 464, 42.5, 44.5, alt=['S07'],
                                        sag=['S09'], sol=['S02'])),
        kayit('S02', 'forward_closure', halka(-9.44, 0, 0, 44.5,
                                              sag=['S01']), rol='closure'),
        kayit('S06', 'liner_tube', halka(
            35, 399, 37.5, 39.5, alt=['S05-1', 'S05-2', 'S05-3'],
            ust=['S07']), rol='thermal', sinif='thermal',
            grup='30_thermal', malzeme='ablative'),
        kayit('S07', 'insulation_tube', halka(
            35, 399, 39.5, 42.5, alt=['S06'], ust=['S01']), rol='thermal',
            sinif='thermal', grup='30_thermal', malzeme='ablative'),
        *s5,
        kayit('S09', 'nozzle_housing', donel(
            [[464, 42.5], [497, 9.2], [552.6, 23.9], [552.6, 26.9],
             [497, 12.2], [464, 45.5]],
            [[], [], [], [], [], ['MATING_S01']]), rol='nozzle_housing',
            grup='50_nozzle', malzeme='graphite')]


HL, HR = 745.3404326692007, 51.61511675946919


def hibrit():
    g0, g1 = 51.61511675946919, 714.3713626135192
    return [
        kayit('H01', 'case_tube', halka(
            0, HL, HR, 57.09, alt=['H03', 'H07', 'H09a', 'H09b'],
            sag=['H10'], sol=['H02'])),
        kayit('H02', 'forward_closure', halka(
            -16.59, 0, 0, 57.09, sag=['H01', 'H03']), rol='closure'),
        kayit('H03', 'injector_plate', dict(halka(
            0, 3, 0, HR, sag=['H09a'], ust=['H01'], sol=['H02']),
            holes=[{'circuit': 'oxidizer', 'n': 8, 'd_mm': 2.4372,
                    'ring_r_mm': 36.13}]), rol='injector_plate',
            grup='20_injector', malzeme=None),
        kayit('H09a', 'chamber_liner_pre', halka(
            3, g0, 44.033, HR, sag=['H07'], ust=['H01'], sol=['H03']),
            rol='thermal', sinif='thermal', grup='30_thermal',
            malzeme='Silica-phenolic (MX-2600 class)'),
        kayit('H09b', 'chamber_liner_post', halka(
            g1, HL, 44.033, HR, ust=['H01'], sol=['H07']), rol='thermal',
            sinif='thermal', grup='30_thermal',
            malzeme='Silica-phenolic (MX-2600 class)'),
        kayit('H07', 'fuel_grain', halka(
            g0, g1, 39.898, HR, sag=['H09b'], ust=['H01'], sol=['H09a']),
            rol='propellant', sinif='propellant', grup='40_propellant',
            malzeme='htpb'),
        kayit('H10', 'nozzle_housing', donel(
            [[HL, HR], [808.8, 15.0], [879.1, 33.6], [879.1, 38.0],
             [808.8, 19.4], [HL, 55.96]],
            [[], [], [], [], [], ['MATING_H01']]), rol='nozzle_housing',
            grup='50_nozzle', malzeme='graphite')]


def sivi():
    return [
        kayit('L05', 'chamber_liner_wall', halka(
            0, 266.39, 66.52, 72.02, sag=['L10'], sol=['L16']),
            malzeme='inconel_718'),
        kayit('L16', 'forward_closure', halka(-29.55, 0, 0, 72.02,
                                              sag=['L05']), rol='closure',
              malzeme='cucrzr'),
        kayit('L10', 'nozzle_housing', donel(
            [[266.39, 66.52], [324, 33.26], [568.7, 115.2], [568.7, 120.7],
             [324, 38.76], [266.39, 72.02]],
            [[], [], [], [], [], ['MATING_L05']]), rol='nozzle_housing',
            grup='50_nozzle', malzeme=None)]


ORNEK = {'solid': kati, 'hybrid': hibrit, 'liquid': sivi}


def montaj(parcalar, tip='solid', **ek):
    return am.build_assembly(parcalar, motor_type=tip, **ek)


def kod(exc):
    return exc.value.code


# ---------------------------------------------------------------------------
# K1 — eşleşme
# ---------------------------------------------------------------------------
BEKLENEN_ES = {
    'solid': {('S01', 'S02', 'axial_face'), ('S01', 'S07', 'radial_fit'),
              ('S06', 'S07', 'radial_fit'), ('S06', 'S05-1', 'radial_fit'),
              ('S06', 'S05-2', 'radial_fit'), ('S06', 'S05-3', 'radial_fit'),
              ('S01', 'S09', 'axial_face')},
    'hybrid': {('H01', 'H02', 'axial_face'), ('H01', 'H10', 'axial_face'),
               ('H02', 'H03', 'axial_face'), ('H03', 'H09a', 'axial_face'),
               ('H09a', 'H07', 'axial_face'), ('H09b', 'H07', 'axial_face'),
               ('H01', 'H03', 'radial_fit'), ('H01', 'H07', 'radial_fit'),
               ('H01', 'H09a', 'radial_fit'), ('H01', 'H09b', 'radial_fit')},
    'liquid': {('L05', 'L16', 'axial_face'), ('L05', 'L10', 'axial_face')},
}


class TestEslesme:
    @pytest.mark.parametrize('tip', sorted(ORNEK))
    def test_elle_yazilan_es_kumesi(self, tip):
        e = mates.find_mates(am.build_models(ORNEK[tip]()))
        assert {(m['a'], m['b'], m['kind']) for m in e['mates']} == \
            BEKLENEN_ES[tip]
        assert len(e['mates']) == len(BEKLENEN_ES[tip])
        assert all(abs(m['gap_nominal_mm']) <= TOL and m['in_contact']
                   for m in e['mates'])
        assert e['tag_issues'] == []

    def test_etiket_sorunlari_adiyla(self):
        p = sivi()
        p[0]['geometry']['edge_tags'][3] = []            # L05 -> L16 silindi
        p[1]['geometry']['edge_tags'][0] = ['MATING_L10']  # karşılığı yok
        s = {(x['a'], x['b']): x['code'] for x in mates.find_mates(
            am.build_models(p))['tag_issues']}
        assert s[('L05', 'L16')] == 'tag_one_sided'
        assert s[('L16', 'L10')] == 'tag_without_face'
        p[1]['geometry']['edge_tags'] = [[], [], [], []]
        s = {(x['a'], x['b']): x['code'] for x in mates.find_mates(
            am.build_models(p))['tag_issues']}
        assert s[('L05', 'L16')] == 'contact_without_tag'

    def test_tasarlanmis_bosluk_olculur(self):
        """Etiketli ama 5 mm aralıklı radyal çift: boşluk aynen yazılır."""
        p = [kayit('A', 'tube', halka(0, 100, 50, 55, alt=['B'])),
             kayit('B', 'inner', halka(10, 90, 30, 45, ust=['A']))]
        m, = mates.find_mates(am.build_models(p))['mates']
        assert m['kind'] == 'radial_fit' and not m['in_contact']
        assert m['gap_nominal_mm'] == pytest.approx(5.0, abs=1e-12)
        assert m['outer_part'] == 'A'

    def test_baglanti_elemani_esleri(self):
        e = mates.find_mates(am.build_models(flansli()))
        k = sorted((m['a'], m['b'], m['kind']) for m in e['mates'])
        assert k == sorted([
            ('T01', 'C01', 'axial_face'), ('T01', 'O01', 'gland'),
            ('C01', 'O01', 'gland'), ('C01', 'W01', 'seat'),
            ('T01', 'W01', 'seat'), ('B01', 'W01', 'seat'),
            ('W01', 'N01', 'seat'), ('B01', 'N01', 'thread')])

    def test_eksenel_dayanak_gizlenmez(self):
        k = mates.find_mates(am.build_models(kati()))['location']
        assert {p: v['axial'] for p, v in k.items()} == {
            'S01': 'fixed', 'S02': 'one_sided', 'S09': 'one_sided',
            'S06': 'free', 'S07': 'free', 'S05-1': 'free', 'S05-2': 'free',
            'S05-3': 'free'}
        k = mates.find_mates(am.build_models(hibrit()))['location']
        assert k['H09b']['axial'] == 'one_sided'     # lüle yanında dayanak yok
        assert k['H07']['axial'] == 'fixed'
        assert k['H09b']['axial_stop_minus_x'] == ['H07']


# ---------------------------------------------------------------------------
# K2 — tolerans ve zincir
# ---------------------------------------------------------------------------
class TestTolerans:
    @pytest.mark.parametrize('L, t', [
        (0.4, None), (0.5, 0.1), (3.0, 0.1), (6.0, 0.1), (6.001, 0.2),
        (30.0, 0.2), (30.5, 0.3), (120.0, 0.3), (120.1, 0.5), (400.0, 0.5),
        (400.1, 0.8), (1000.0, 0.8), (2000.0, 1.2), (4000.0, 2.0),
        (4000.1, None)])
    def test_iso_2768_m(self, L, t):
        assert mates.general_tolerance_mm(L) == t

    @pytest.mark.parametrize('d, en_az, en_cok', [
        (100.0, 0.036, 0.125),      # 36 + 35 + 54
        (120.0, 0.036, 0.125), (45.0, 0.025, 0.089),   # 25 + 25 + 39
        (3.0, 0.006, 0.030), (500.0, 0.068, 0.228),
        (3150.0, 0.145, 0.685)])
    def test_h8_f7(self, d, en_az, en_cok):
        c = mates.slip_fit(d)
        assert c == pytest.approx((en_az, en_cok), abs=1e-12)

    def test_h8_f7_tablo_disi(self):
        assert mates.slip_fit(3150.1) is None and mates.slip_fit(0) is None

    def test_gecme_yalniz_talasli_ciftte(self):
        m = {(x['a'], x['b']): x for x in mates.find_mates(
            am.build_models(hibrit()))['mates']}
        f = m[('H01', 'H03')]['fit']                 # Ø103,23
        assert f['class'] == 'H8/f7'
        assert f['min_diametral_clearance_mm'] == pytest.approx(0.036)
        assert f['max_diametral_clearance_mm'] == pytest.approx(0.125)
        assert m[('H01', 'H07')]['fit']['class'] is None
        assert m[('H01', 'H07')]['fit']['input_required'] == \
            'bond_line_thickness_mm'

    def test_hibrit_yigin_zinciri_elle(self):
        """Plaka 3 (0,1) + ön astar 48,6 (0,3) + tane 662,8 (0,8) + arka astar
        31,0 (0,3) + kasa 745,3 (0,8) = 2,3 mm; RSS = √1,47."""
        md = am.build_models(hibrit())
        z = mates.tolerance_chains(md, mates.find_mates(md)['mates'])
        assert z['closed_loops'] == []
        u, = [f for f in z['flush_ends'] if {f['a'], f['b']} ==
              {'H09b', 'H10'}]
        assert sorted(x['part'] for x in u['members']) == [
            'H01', 'H03', 'H07', 'H09a', 'H09b']
        assert u['worst_case_mm'] == pytest.approx(2.3, abs=1e-12)
        assert u['rss_mm'] == pytest.approx(math.sqrt(1.47), abs=1e-12)

    def _dongu(self, ara=100.0, **ek):
        p = [kayit('T', 'tube', halka(0, 100, 50, 55, sag=['B'], sol=['A'])),
             kayit('A', 'cap_a', halka(-5, 0, 0, 55, sag=['T', 'S'])),
             kayit('B', 'cap_b', halka(100, 105, 0, 55, sol=['T', 'S'])),
             kayit('S', 'spacer', halka(0, ara, 30, 45, sag=['B'],
                                        sol=['A']), **ek)]
        md = am.build_models(p)
        return mates.tolerance_chains(md, mates.find_mates(md)['mates'])

    def test_kapali_cevrim(self):
        c, = self._dongu()['closed_loops']
        assert c['worst_case_mm'] == pytest.approx(0.6)        # 0,3 + 0,3
        assert c['rss_mm'] == pytest.approx(0.3 * math.sqrt(2))
        assert c['ok'] is False
        assert c['required_design_gap_mm'] == pytest.approx(0.6)

    def test_kapali_cevrim_bosluk_birakilinca(self):
        c, = self._dongu(ara=99.0)['closed_loops']
        assert abs(c['nominal_gap_mm']) == pytest.approx(1.0)
        assert c['ok'] is True

    def test_kaydin_kendi_toleransi_esastir(self):
        c, = self._dongu(tolerances={'axial_mm': 0.05})['closed_loops']
        assert c['worst_case_mm'] == pytest.approx(0.35)


# ---------------------------------------------------------------------------
# K1/K3 — delik hizası
# ---------------------------------------------------------------------------
class TestDelikHizasi:
    def _h(self, **ek):
        return mates.hole_alignment(am.build_models(flansli(**ek)))

    def test_hizali(self):
        h = self._h()
        assert h['ok'] is True
        for s in h['fasteners']:
            assert s['radial_clearance_mm'] == pytest.approx(0.5)
            assert s['position_tolerance_zone_mm'] == pytest.approx(1.0)
        t, = h['threads']
        # Uç: −16,6 + 40 = 23,4; somun dış yüzü 13,6 + 6,8 = 20,4.
        assert t['protrusion_mm'] == pytest.approx(3.0)
        assert t['grip_length_mm'] == pytest.approx(30.2)

    @pytest.mark.parametrize('ek, durum, kayma', [
        (dict(R=71.0), 'ring_mismatch', 1.0),
        (dict(n=6), 'count_mismatch', None),
        (dict(faz=1.0), 'phase_mismatch',
         2.0 * 70.0 * math.sin(math.radians(0.5)))])
    def test_duzen_farki_ayri_ayri(self, ek, durum, kayma):
        h = self._h(kapak_delik=delikler('K01', 'C01', **ek))
        d, = h['patterns']
        assert d['status'] == durum and h['ok'] is False
        if kayma is not None:
            assert d['max_offset_mm'] == pytest.approx(kayma, rel=1e-9)

    def test_deliksiz_flans(self):
        p = [x for x in flansli() if x['id'] != 'K02']
        h = mates.hole_alignment(am.build_models(p))
        d = {s['part']: s['status'] for s in h['fasteners']}
        assert d == {'T01': 'no_hole', 'C01': 'ok'}

    def test_kisa_civata(self):
        h = self._h(civata_ek={'boy': 36.0})
        assert h['threads'][0]['status'] == 'bolt_too_short'
        assert h['threads'][0]['protrusion_mm'] == pytest.approx(-1.0)

    @pytest.mark.parametrize('e, durum', [(0.49, 'ok'), (0.52,
                                                         'misaligned')])
    def test_kaciklik_esigi(self, e, durum):
        """Boşluk (9 − 8)/2 = 0,5 mm: çakışma ancak e > 0,5'te."""
        p = [kayit('F', 'flange', halka(0, 12, 50, 90)), delikler('K', 'F'),
             civata('B', 'bolts', 0.0, R=70.0 + e, boy=20.0)]
        a = montaj(p)
        assert a['hole_alignment']['fasteners'][0]['status'] == durum
        assert a['interference']['ok'] is (durum == 'ok')


# ---------------------------------------------------------------------------
# K3 — çakışma
# ---------------------------------------------------------------------------
class TestCakisma:
    @pytest.mark.parametrize('tip', sorted(ORNEK))
    def test_gercek_duzende_cakisma_yok(self, tip):
        c = montaj(ORNEK[tip](), tip)['interference']
        assert c['ok'] and c['interferences'] == 0
        assert {(q['a'], q['b']) for q in c['pairs']
                if q['verdict'] == 'contact'} >= {
                    (a, b) for a, b, _k in BEKLENEN_ES[tip]}

    def test_bindirme_hacmi_kapali_formul(self):
        p = [kayit('T', 'tube', halka(0, 100, 50, 55)),
             kayit('C', 'cap', halka(-9, 1, 0, 55))]
        q, = montaj(p)['interference']['pairs']
        assert q['verdict'] == 'interference'
        v = math.pi * (55.0 ** 2 - 50.0 ** 2) * 1.0
        assert q['analytic']['volume_mm3'] == pytest.approx(v, rel=1e-9)

    def test_deliksiz_flansta_civata(self):
        p = [kayit('F', 'flange', halka(0, 12, 50, 90)),
             civata('B', 'bolts', 0.0, boy=20.0)]
        q, = montaj(p)['interference']['pairs']
        v = 8 * math.pi * 4.0 ** 2 * 12.0
        assert q['verdict'] == 'interference'
        assert q['analytic']['volume_mm3'] == pytest.approx(v, rel=1e-4)

    def test_tolerans_alti_cizgi_temasi_gecer(self):
        for d, hukum in ((0.0005, 'contact'), (0.01, 'interference')):
            p = [kayit('T', 'tube', halka(0, 100, 50, 55)),
                 kayit('C', 'cap', halka(-9, d, 0, 55))]
            assert montaj(p)['interference']['pairs'][0]['verdict'] == hukum

    def test_conta_sikistirmasi(self):
        c = montaj(flansli())['interference']
        s = c['seals']['O01']
        assert s['squeeze_ratio'] == pytest.approx((3.53 - 2.7) / 3.53)
        assert s['gland_fill_ratio'] == pytest.approx(
            math.pi * 3.53 ** 2 / 4.0 / (4.8 * 2.7))
        assert {q['verdict'] for q in c['pairs']
                if 'O01' in (q['a'], q['b'])} == {'seal_squeeze'}
        assert c['ok']

    def test_conta_oluga_sigmazsa_cakisma(self):
        """Oluk 3,0 x 2,7 = 8,1 mm² < kesit 9,79 mm²: kauçuk sıkışmaz."""
        c = montaj(flansli(oluk=(113.8, 119.8)))['interference']
        assert c['seals']['O01']['gland_fill_ratio'] > 1.0
        assert not c['ok']


# ---------------------------------------------------------------------------
# K4 — takma sırası ve patlatma
# ---------------------------------------------------------------------------
BEKLENEN_SIRA = {
    'solid': ['S01', 'S09', 'S07', 'S06', 'S05-3', 'S05-2', 'S05-1', 'S02'],
    'hybrid': ['H01', 'H02', 'H03', 'H09a', 'H07', 'H09b', 'H10'],
    'liquid': ['L05', 'L10', 'L16'],
}


def _parcalar(md, hareket):
    """Hareketin gövdeleri: ``(model, yerleşim kümesi)``."""
    m = md[hareket['part']]
    i = hareket['instances']
    return m, (None if i is None else [m.instances[k - 1] for k in i])


def _bindirme(p, dp, q, dq):
    """BAĞIMSIZ denetim: iki gövdenin ötelenmiş kesitleri ne kadar derin iç
    içe? Modülün süpürme/engel fonksiyonları kullanılmaz."""
    def derin(g):
        return max((2.0 * k.area / k.length for k in getattr(
            g, 'geoms', [g]) if k.geom_type == 'Polygon' and k.area > 0),
            default=0.0)
    (m, mi), (n, ni) = p, q
    if mi is None and ni is None:
        return derin(translate(m.section, dp).intersection(
            translate(n.section, dq)))
    if mi is None:
        return _bindirme(q, dq, p, dp)
    en = 0.0
    if ni is None:
        for i in mi:
            for s in i.stack:
                c = box(s.x0 + dp, i.ring_r - s.r_out, s.x1 + dp,
                        i.ring_r + s.r_out)
                k = translate(n.section, dq)
                for h in n.holes:
                    e = math.hypot(h.yz[0] - i.yz[0], h.yz[1] - i.yz[1])
                    if e + s.r_out <= h.d / 2.0 + 1e-6:
                        k = k.difference(box(h.x0 + dq - 1e-6, 0.0,
                                             h.x1 + dq + 1e-6, 1e4))
                en = max(en, derin(c.intersection(k)))
        return en
    for i in mi:
        for j in ni:
            D = math.hypot(i.yz[0] - j.yz[0], i.yz[1] - j.yz[1])
            for s in i.stack:
                for t in j.stack:
                    x = min(s.x1 + dp, t.x1 + dq) - max(s.x0 + dp,
                                                        t.x0 + dq)
                    r = (min(s.r_out, t.r_out) - max(s.r_in, t.r_in)
                         if D < 1e-6 else s.r_out + t.r_out - D)
                    en = max(en, min(x, r))
    return en


def _conta_payi(md, a, b):
    """Contanın serbest kesiti yerindeyken metale girer (sıkıştırma payı)."""
    return 0.42 if 'oring' in (md[a].family, md[b].family) else TOL


def adimlari_oynat(parcalar, tip, n=200):
    """Her adımı ``n`` ara konumda oynatır; tezgâhtaki alt montaj patlatılmış
    yerinde durur. En derin bindirmeyi pay ile karşılaştırır."""
    md = am.build_models(parcalar)
    s = montaj(parcalar, tip)['sequence']
    assert s['ok']
    yer = {}
    for adim in s['steps']:
        for k in range(n + 1):
            t = k / n
            for h in adim['moves']:
                assert h['from_mm'][1:] == h['to_mm'][1:] == [0.0, 0.0]
                p = _parcalar(md, h)
                if h['radial_from_mm']:
                    # Yandan giriş: ilk yarı dıştan halkaya, ikinci yarı X.
                    kay = h['radial_from_mm'] * max(0.0, 1.0 - 2.0 * t)
                    p = (p[0], [replace(i, ring_r=i.ring_r + kay)
                                for i in p[1]])
                    d = h['from_mm'][0] * min(1.0, 2.0 - 2.0 * t)
                else:
                    d = h['from_mm'][0] + t * (h['to_mm'][0]
                                               - h['from_mm'][0])
                for (pid, _i), (q, dq) in yer.items():
                    if any(pid == g['part'] for g in adim['moves']):
                        continue
                    assert _bindirme(p, d, q, dq) <= _conta_payi(
                        md, h['part'], pid), (adim['step'], h['part'], pid, t)
        for h in adim['moves']:
            yer[(h['part'], str(h['instances']))] = (_parcalar(md, h),
                                                     h['to_mm'][0])
    assert all(d == 0.0 for _p, d in yer.values())
    return s


class TestSira:
    @pytest.mark.parametrize('tip', sorted(ORNEK))
    def test_elle_beklenen_sira(self, tip):
        s = montaj(ORNEK[tip](), tip)['sequence']
        assert [a['moves'][0]['part'] for a in s['steps']] == \
            BEKLENEN_SIRA[tip]

    @pytest.mark.parametrize('tip', sorted(ORNEK))
    def test_adimlar_ara_konumlarda_carpismasiz(self, tip):
        adimlari_oynat(ORNEK[tip](), tip)

    def test_flansli_takim_sirasi(self):
        s = adimlari_oynat(flansli(), 'solid', n=60)
        assert [(a['action'], a['at_bench']) for a in s['steps']] == [
            ('place_base', False), ('start_subassembly', True),
            ('place_seal', True), ('mount_subassembly', False),
            ('place_washers', False), ('insert_bolts', False),
            ('place_washers', False), ('fit_nuts', False)]
        son = s['steps'][-1]['fastening']
        assert son['count'] == 8 and son['torque_nm'] is None
        assert son['input_required'] == 'tightening_torque_nm'

    @pytest.mark.parametrize('parca, tip', [
        (kati, 'solid'), (hibrit, 'hybrid'), (sivi, 'liquid'),
        (flansli, 'solid')])
    def test_patlatma_her_oranda_carpismasiz(self, parca, tip):
        md = am.build_models(parca())
        s = montaj(parca(), tip)['sequence']
        g = [(o['part'], _parcalar(md, o), o['offset_mm'][0])
             for o in s['explode']['offsets']]
        for k in range(0, 41):
            t = k / 40.0
            for i, (a, p, dp) in enumerate(g):
                for b, q, dq in g[i + 1:]:
                    assert _bindirme(p, t * dp, q, t * dq) <= \
                        _conta_payi(md, a, b), (a, b, t)
        # t = 1: eksenel sınır kutuları ayrık.
        kutu = []
        for a, (m, ins), d in g:
            xs = ([v for i in ins for z in i.stack for v in (z.x0, z.x1)]
                  if ins else [m.section.bounds[0], m.section.bounds[2]])
            kutu.append((min(xs) + d, max(xs) + d))
        kutu.sort()
        assert all(u[1] < v[0] for u, v in zip(kutu, kutu[1:]))

    def test_hapsolmus_parca_adli_ret(self):
        """İki ucu içe dönük tek parça kabuğun içindeki halka çıkamaz."""
        p = [kayit('V', 'vessel', donel(
                [[0, 10], [5, 10], [5, 40], [95, 40], [95, 10], [100, 10],
                 [100, 45], [0, 45]])),
             kayit('R', 'ring', halka(40, 60, 20, 35), rol='closure')]
        s = montaj(p)['sequence']
        assert s['ok'] is False and s['code'] == 'not_assemblable'
        assert s['blocked_parts'] == ['R'] and s['steps'] == []

    def iki_flansli(self):
        """İki ucu flanşlı tek parça gövde: somunlar flanşların arasında."""
        def somun(pid, ad, x, yon):
            return kayit(pid, ad, {
                'kind': 'standard_part', 'standard': 'ISO 4032',
                'designation': 'M8 - 8',
                'dimensions_mm': {'d_mm': 8.0, 'm_mm': 6.8, 's_mm': 13.0},
                'placement': [{'x_mm': x, 'ring_r_mm': 70.0, 'count': 8,
                               'direction': yon}]},
                rol='fastener', sinif='fastener')
        return [
            kayit('T', 'body', donel([
                [0, 50], [200, 50], [200, 80], [188, 80], [188, 55],
                [12, 55], [12, 80], [0, 80]])),
            kayit('C', 'fore_cap', halka(-15, 0, 0, 80), rol='closure'),
            kayit('D', 'aft_cap', halka(200, 215, 0, 80), rol='closure'),
            delikler('K1', 'C'), delikler('K2', 'D'),
            delikler('K3', 'T', x_mm=0.0), delikler('K4', 'T', x_mm=200.0),
            civata('B1', 'fore_bolts', -15.0),
            civata('B2', 'aft_bolts', 215.0, yon='-x'),
            somun('N1', 'fore_nuts', 12.0, '+x'),
            somun('N2', 'aft_nuts', 188.0, '-x')]

    def test_iki_flans_arasina_somun_yandan_girer(self):
        s = adimlari_oynat(self.iki_flansli(), 'solid', n=80)
        y = {x['moves'][0]['part']: x for x in s['steps']}
        for pid, isaret in (('N1', 1.0), ('N2', -1.0)):
            assert y[pid]['insert_direction'] == 'lateral_in'
            h = y[pid]['moves'][0]
            # Cıvata ucu 25 mm'de (ön), somun yüzü 12: kayma 13 + 1 mm pay.
            assert h['from_mm'][0] == pytest.approx(isaret * 14.0)
            assert 70.0 - 7.6 + h['radial_from_mm'] > 80.0
            assert y[pid]['step'] > y['B' + pid[1]]['step']
        assert s['explode']['simultaneous_safe'] is False

    def test_yandan_giris_kapaliysa_ret(self):
        """Arka flanştan öne uzanan kovan 3 mm aralık bırakır; 6,8 mm'lik
        somun yandan da giremez: yarım sıra değil, adlı ret."""
        p = self.iki_flansli()
        p[0]['geometry'] = donel([
            [0, 50], [200, 50], [200, 90], [15, 90], [15, 85], [188, 85],
            [188, 55], [12, 55], [12, 80], [0, 80]])
        s = montaj(p)['sequence']
        assert s['ok'] is False and s['steps'] == []
        assert {'N1', 'N2'} <= set(s['blocked_parts'])

    def segmanli(self):
        """Omuza dayanan kapak + iç oluktaki segman (DIN 472 yerleşimi)."""
        return [
            kayit('T', 'tube', donel([[0, 30], [20, 30], [20, 28], [100, 28],
                                      [100, 35], [0, 35]])),
            kayit('G', 'ring_groove', {
                'kind': 'groove', 'parent': 'T', 'type': 'radial',
                'd_inner_mm': 60.0, 'd_outer_mm': 63.0, 'x0_mm': 8.0,
                'x1_mm': 10.0}),
            kayit('C', 'closure', halka(10, 20, 0, 30), rol='closure'),
            kayit('S', 'retaining_ring', {
                'kind': 'standard_part', 'standard': 'DIN 472',
                'designation': '60 x 2', 'placement': [{'x_mm': 9.0}],
                'dimensions_mm': {'inner_diameter_mm': 54.0,
                                  'outer_diameter_mm': 63.0,
                                  'thickness_mm': 2.0}},
                rol='fastener', sinif='fastener')]

    def test_segman_esneyerek_takilir(self):
        s = montaj(self.segmanli())['sequence']
        assert [(a['action'], a['moves'][0]['part'], a['insert_direction'])
                for a in s['steps']] == [
            ('place_base', 'T', None), ('insert', 'C', '+x'),
            ('snap_ring', 'S', '+x')]

    def test_segman_onu_kapaliysa_sonra_takilamaz(self):
        """Ön uca, segmanın geçemeyeceği tek parça dudak: ret."""
        p = self.segmanli()
        p[0]['geometry'] = donel([[-5, 20], [0, 20], [0, 30], [20, 30],
                                  [20, 28], [100, 28], [100, 35], [-5, 35]])
        s = montaj(p)['sequence']
        assert s['ok'] is False and set(s['blocked_parts']) == {'C', 'S'}

    def test_piston_contasi_kapakla_girer(self):
        p = [kayit('T', 'tube', halka(0, 100, 30, 35)),
             kayit('C', 'closure', donel([[-5, 0], [15, 0], [15, 30], [0, 30],
                                          [0, 35], [-5, 35]]), rol='closure'),
             kayit('G', 'gland', {'kind': 'groove', 'parent': 'C',
                                  'type': 'radial', 'd_outer_mm': 60.0,
                                  'depth_mm': 2.7, 'width_mm': 4.8,
                                  'x_mm': 8.0}),
             kayit('O', 'oring', {
                 'kind': 'standard_part', 'standard': 'AS568',
                 'placement': [{'x_mm': 8.0}],
                 'dimensions_mm': {'inner_diameter_mm': 53.77,
                                   'section_diameter_mm': 3.53}},
                 rol='seal', sinif='seal')]
        a = montaj(p)
        assert a['interference']['ok']
        assert a['interference']['seals']['O']['squeeze_ratio'] == \
            pytest.approx((3.53 - 2.7) / 3.53)
        assert [(x['action'], x['moves'][0]['part'])
                for x in a['sequence']['steps']] == [
            ('place_base', 'T'), ('start_subassembly', 'C'),
            ('place_seal', 'O'), ('mount_subassembly', 'C')]

    def test_alt_montaj_kumesi(self):
        """Engel çizgesi: a ve b birbirini iki yönde tutar, ikisi birlikte
        +x'e çekilebilir; taban c hiçbirini +x'te tutmaz."""
        class O:
            def __init__(self, ad, x):
                self.ad, self.x_range, self.r_max, self.rank = ad, x, 1.0, 9
                self.bodies = [type('B', (), {
                    'idx': [0], 'model': type('M', (), {
                        'id': ad, 'family': None})})()]
                self.sub, self.in_place = None, False

            def needed_by(self, o):
                return False
        a, b, c = O('a', (0, 1)), O('b', (1, 2)), O('c', (-5, 0))
        engel = {('a', 'b', 1), ('b', 'a', 1), ('a', 'b', -1),
                 ('b', 'a', -1), ('a', 'c', -1), ('b', 'c', -1)}

        class Blok:
            def item(self, p, q, y):
                return (p.ad, q.ad, y) in engel
        # İç sıra da kurulamaz (a ile b ayrılamaz): küme sökülemez sayılır.
        sokum, kalan = seq._disassemble([a, b, c], c, Blok())
        assert sokum == [] and {k.ad for k in kalan} == {'a', 'b'}
        engel.discard(('b', 'a', 1))
        sokum, kalan = seq._disassemble([a, b, c], c, Blok())
        assert not kalan and [(o.ad, y) for o, y in sokum] == [('b', 1),
                                                               ('a', 1)]

    @pytest.mark.parametrize('n, sira', [
        (4, [1, 3, 2, 4]), (8, [1, 5, 3, 7, 2, 6, 4, 8]),
        (12, [1, 7, 4, 10, 2, 8, 5, 11, 3, 9, 6, 12]),
        (6, [1, 4, 2, 5, 3, 6])])
    def test_capraz_sikma(self, n, sira):
        assert seq.tightening_order(n) == sira

    @pytest.mark.parametrize('n', range(1, 41))
    def test_sikma_sirasi_her_civatayi_bir_kez(self, n):
        assert sorted(seq.tightening_order(n)) == list(range(1, n + 1))


# ---------------------------------------------------------------------------
# K5 — parça listesi
# ---------------------------------------------------------------------------
class TestParcaListesi:
    @pytest.mark.parametrize('tip, satir, kati_sayisi', [
        ('solid', 6, 8), ('hybrid', 7, 7), ('liquid', 3, 3)])
    def test_satir_ve_adet(self, tip, satir, kati_sayisi):
        b = montaj(ORNEK[tip](), tip)['bom']
        assert len(b['rows']) == satir and b['solid_count'] == kati_sayisi

    def test_segmentler_tek_satir(self):
        r = {x['name']: x for x in montaj(kati())['bom']['rows']}
        g = r['grain_segment']
        assert g['quantity'] == 3
        assert g['part_ids'] == ['S05-1', 'S05-2', 'S05-3']

    def test_farkli_boydaki_segment_ayri_satir(self):
        p = kati()
        p[4]['geometry'] = halka(35, 150, 16, 37.5, ust=['S06'])
        r = [x for x in montaj(p)['bom']['rows']
             if x['name'] == 'grain_segment']
        assert sorted(x['quantity'] for x in r) == [1, 2]

    def test_standart_gosterim_ve_ozellikler(self):
        b = montaj(flansli())['bom']
        r = {x['name']: x for x in b['rows']}
        assert r['synthetic_bolts']['designation'] == \
            'ISO 4014 - M8 x 40 - 8.8'
        assert (r['synthetic_bolts']['quantity'],
                r['synthetic_washers']['quantity']) == (8, 16)
        assert b['solid_count'] == 3 + 8 + 16 + 8
        assert {f['type'] for f in r['synthetic_flanged_closure'][
            'features']} == {'hole', 'groove'}
        assert not any('holes' in x['name'] for x in b['rows'])

    def test_cizilmeyen_parca_eksik_listesinde(self):
        plan = {'motor_type': 'liquid', 'parts': sivi(), 'not_modelled': [
            {'id': 'L07', 'name': 'cooling_jacket', 'class':
             'pressure_boundary', 'reason_code': 'calc_not_available',
             'reason': 'x', 'replaced_by': 'F-CAD-8'}]}
        b = am.build_assembly(plan)['bom']
        assert b['complete'] is False
        assert [(e['id'], e['reason_code'], e['replaced_by'])
                for e in b['missing']] == [('L07', 'calc_not_available',
                                            'F-CAD-8')]

    def test_csv_formul_kacisi(self):
        b = montaj(sivi(), 'liquid')['bom']
        b['rows'][0]['material'] = '=HYPERLINK("x")'
        s = bom_csv(b).splitlines()
        assert s[0].startswith('item,name,class')
        assert len(s) == 4 and "'=HYPERLINK" in s[1]


# ---------------------------------------------------------------------------
# K6 — kütle
# ---------------------------------------------------------------------------
class TestKutle:
    def _tek(self, geo, **ek):
        p = [kayit('P', 'part', geo, **ek)]
        return mass_properties(am.build_models(p), 'solid')

    def test_boru_kapali_formul(self):
        k = self._tek(halka(10, 110, 40, 50))
        h, ro, ri = 0.1, 0.05, 0.04
        m = 7850.0 * math.pi * (ro ** 2 - ri ** 2) * h
        e = k['empty']
        assert e['mass_kg'] == pytest.approx(m, rel=1e-12)
        assert e['cg_mm'] == pytest.approx([60.0, 0.0, 0.0], abs=1e-9)
        I = e['inertia_cg_kg_m2']
        assert I['Ixx'] == pytest.approx(m * (ro ** 2 + ri ** 2) / 2,
                                         rel=1e-12)
        assert I['Iyy'] == pytest.approx(
            m * (3 * (ro ** 2 + ri ** 2) + h ** 2) / 12, rel=1e-9)
        O = e['inertia_origin_kg_m2']
        assert O['Iyy'] == pytest.approx(I['Iyy'] + m * 0.06 ** 2, rel=1e-12)

    def test_torus(self):
        k = self._tek({'kind': 'torus_ring', 'R_center_mm': 80.0,
                       'r_flow_mm': 10.0, 'wall_mm': 2.0, 'x_mm': 5.0})
        v = 2 * math.pi ** 2 * 80.0 * (12.0 ** 2 - 10.0 ** 2)
        p = k['parts']['P']
        assert p['volume_mm3'] == pytest.approx(v, rel=1e-12)
        r = 7850.0 * 1e-9 * 1e-6 * 2 * math.pi ** 2 * 80.0
        Ixx = r * sum(s * a * a * (80.0 ** 2 + 0.75 * a * a)
                      for s, a in ((1, 12.0), (-1, 10.0)))
        assert k['empty']['inertia_cg_kg_m2']['Ixx'] == \
            pytest.approx(Ixx, rel=1e-12)

    def test_civata_hacmi_ve_steiner(self):
        p = [civata('B', 'bolts', 0.0, n=4)]
        k = mass_properties(am.build_models(p), 'solid')
        v = 5.3 * math.sqrt(3) / 2 * 13.0 ** 2 + math.pi * 16.0 * 40.0
        assert k['parts']['B']['volume_mm3'] == pytest.approx(4 * v,
                                                              rel=1e-12)
        # Ixx = m·R² + kendi ekseni (altıgen 5√3/8·r⁴·k, silindir π/2·r⁴·l).
        rc = 6.5 / math.cos(math.pi / 6)
        oz = 5 * math.sqrt(3) / 8 * rc ** 4 * 5.3 + math.pi / 2 * 4 ** 4 * 40
        assert k['empty']['inertia_cg_kg_m2']['Ixx'] == pytest.approx(
            7850e-15 * 4 * (v * 70.0 ** 2 + oz), rel=1e-12)

    def test_delik_ve_havsa_hacmi(self):
        p = [kayit('F', 'flange', halka(0, 12, 0, 80)),
             delikler('K', 'F', n=6, d=9.0, counterbore={
                 'd_mm': 15.0, 'depth_mm': 5.0, 'side': 'fore'})]
        k = mass_properties(am.build_models(p), 'solid')
        v = math.pi * (80 ** 2 * 12 - 6 * (4.5 ** 2 * 12 + (
            7.5 ** 2 - 4.5 ** 2) * 5))
        assert k['parts']['F']['volume_mm3'] == pytest.approx(v, rel=1e-12)

    def test_bos_dolu_farki_itici(self):
        md = am.build_models(kati())
        k = mass_properties(md, 'solid', {'density': 1850.0})
        g = 3 * 1850e-9 * math.pi * (37.5 ** 2 - 16.0 ** 2) * 120.0
        assert k['loaded']['mass_kg'] - k['empty']['mass_kg'] == \
            pytest.approx(g, rel=1e-12)
        assert k['complete'] is True

    def test_bilinmeyen_yogunluk_uydurulmaz(self):
        k = montaj(hibrit(), 'hybrid')['mass']
        assert k['parts']['H03']['mass_kg'] is None
        assert k['complete'] is False
        assert k['missing_inputs'] == [
            {'part': 'H03', 'input': 'material of injector_plate'}]
        k = montaj(kati())['mass']       # motor sonucu yok: itici yoğunluğu
        assert {e['input'] for e in k['missing_inputs']} == {
            'density (propellant)'}
        assert k['parts']['S05-1']['mass_kg'] is None

    def test_sivi_motorda_itici_tankta(self):
        k = montaj(sivi(), 'liquid')['mass']
        assert k['loaded'] == k['empty']
        assert 'tanks' in k['propellant_note']


# ---------------------------------------------------------------------------
# K9 — sınır durumları
# ---------------------------------------------------------------------------
def olcekle(o, k, anahtar=None):
    """Uzunluk alanlarını ``k`` ile çarpar (açı, adet ve metin kalır)."""
    if isinstance(o, dict):
        return {a: olcekle(v, k, a) for a, v in o.items()}
    if isinstance(o, list):
        return [olcekle(v, k, anahtar) for v in o]
    if isinstance(o, float) and anahtar not in ('phase_deg',):
        return o * k
    return o


class TestSinir:
    @pytest.mark.parametrize('k', [0.1, 50.0])
    @pytest.mark.parametrize('parca, tip', [
        (kati, 'solid'), (hibrit, 'hybrid'), (flansli, 'solid')])
    def test_olcek(self, parca, tip, k):
        a, b = montaj(parca(), tip), montaj(olcekle(parca(), k), tip)
        assert b['interference']['ok'] and a['interference']['ok']
        assert [(m['a'], m['b'], m['kind']) for m in a['mates']['mates']] \
            == [(m['a'], m['b'], m['kind']) for m in b['mates']['mates']]
        assert [(s['action'], s['moves'][0]['part'])
                for s in a['sequence']['steps']] == \
            [(s['action'], s['moves'][0]['part'])
             for s in b['sequence']['steps']]
        u, v = a['mass']['empty'], b['mass']['empty']
        assert v['mass_kg'] == pytest.approx(u['mass_kg'] * k ** 3,
                                             rel=1e-9)
        for e in ('Ixx', 'Iyy', 'Izz'):
            assert v['inertia_cg_kg_m2'][e] == pytest.approx(
                u['inertia_cg_kg_m2'][e] * k ** 5, rel=1e-9)


# ---------------------------------------------------------------------------
# Adlı retler (fail-closed)
# ---------------------------------------------------------------------------
class TestAdliRet:
    def _ret(self, p, beklenen):
        with pytest.raises(am.AssemblyError) as e:
            am.build_models(p)
        assert kod(e) == beklenen, e.value

    def test_eksik_standart_olcusu_turetilmez(self):
        p = flansli()
        b = next(x for x in p if x['id'] == 'B01')
        del b['geometry']['dimensions_mm']['k_mm']
        with pytest.raises(am.AssemblyError) as e:
            am.build_models(p)
        assert kod(e) == 'standard_dimensions_missing'
        assert 'head_height_mm' in str(e.value)

    @pytest.mark.parametrize('boz, beklenen', [
        (lambda p: p[1].update(id='T01'), 'part_duplicate'),
        (lambda p: p[1].update(name='Case <b>'), 'part_name_invalid'),
        (lambda p: p[0].update(role='x'), 'part_role_unknown'),
        (lambda p: p[0]['geometry'].update(kind='sweep'),
         'geometry_kind_unknown'),
        (lambda p: p[3]['geometry'].update(parent='YOK'),
         'feature_parent_missing'),
        (lambda p: p[3]['geometry']['holes'][0].update(count=100000),
         'cad_limit_exceeded'),
        (lambda p: p[3]['geometry']['holes'][0].update(d_mm=float('nan')),
         'field_missing'),
        (lambda p: p[2]['geometry'].update(x_mm=50.0),
         'groove_outside_parent'),
        (lambda p: p[6]['geometry']['placement'][0].pop('direction'),
         'placement_direction_missing'),
        (lambda p: p[6]['geometry'].update(standard='ISO 9999'),
         'standard_unknown'),
        (lambda p: p[0]['geometry']['profile_rz_mm'][0].__setitem__(
            1, -3.0), 'field_out_of_range')])
    def test_bozuk_kayit(self, boz, beklenen):
        p = flansli()
        boz(p)
        self._ret(p, beklenen)

    def test_iki_duvarda_belirsiz_delik(self):
        """İki flanşlı boruda delik hangi flanşta? ``x_mm`` söyler."""
        govde = donel([[0, 50], [100, 50], [100, 80], [90, 80], [90, 55],
                       [10, 55], [10, 80], [0, 80]])
        self._ret([kayit('T', 'tube', govde), delikler('K', 'T')],
                  'hole_depth_ambiguous')
        md = am.build_models([kayit('T', 'tube', govde),
                              delikler('K', 'T', x_mm=100.0)])
        assert {(h.x0, h.x1) for h in md['T'].holes} == {(90.0, 100.0)}

    def test_sigmayan_kanal(self):
        p = [kayit('L', 'liner', halka(0, 100, 30, 40)),
             kayit('K', 'channels', {
                 'kind': 'channel_array', 'base_ref': 'L', 'offset_mm': 1.0,
                 'depth_mm': 2.0, 'width_mm': 3.0, 'count': 65,
                 'x_start_mm': 5.0, 'x_end_mm': 95.0})]
        self._ret(p, 'fit_failed')              # 65·3 = 195 > 2π·31 = 194,8
        p[1]['geometry']['count'] = 64
        assert am.build_models(p)['L'].channels[0]['count'] == 64


# ---------------------------------------------------------------------------
# Plan ⟷ hesap modülü birleştirmesi
# ---------------------------------------------------------------------------
class TestBirlestirme:
    def test_hesap_kaydi_planin_yerini_alir(self):
        plan = {'motor_type': 'liquid', 'parts': sivi(), 'not_modelled': [
            {'id': 'L07', 'name': 'cooling_jacket'},
            {'id': 'L12', 'name': 'flanges'}]}
        yeni = sivi()[0]
        yeni['dims'] = {'x': 1}
        b = am.merge_part_results(plan, {
            'parts': [yeni, kayit('L07', 'cooling_jacket',
                                  halka(0, 266, 72.02, 75), rol='jacket')],
            'not_modelled': [], 'sources': {'s': {}}, 'checks': {}})
        assert b['replaced'] == ['L05']
        assert [n['id'] for n in b['not_modelled']] == ['L12']
        assert next(p for p in b['parts'] if p['id'] == 'L05')['dims'] == \
            {'x': 1}

    def test_iki_sahipli_parca_ret(self):
        plan = {'parts': sivi()}
        s = {'parts': [sivi()[0]]}
        with pytest.raises(am.AssemblyError) as e:
            am.merge_part_results(plan, s, s)
        assert kod(e) == 'part_sized_twice'

    def test_duz_kapak_yalniz_uc_parca_birlikteyken_duser(self):
        plan = {'parts': sivi()}
        kafa = [kayit(i, i.lower(), halka(-40, -30, 0, 50)) for i in
                ('L01', 'L02', 'L17')]
        eksik = am.merge_part_results(plan, {'parts': kafa[:2]})
        assert 'L16' in {p['id'] for p in eksik['parts']}
        tam = am.merge_part_results(plan, {'parts': kafa})
        assert 'L16' not in {p['id'] for p in tam['parts']}
        assert tam['superseded'][0]['id'] == 'L16'


    def test_iki_tasarim_yarisirsa_secim_cagiranin(self):
        plan = {'motor_type': 'liquid', 'parts': sivi()}
        kapak = {'parts': [kayit('L16', 'forward_closure',
                                 halka(-30, 0, 0, 90), rol='closure')]}
        kubbe = {'parts': [kayit('L02', 'dome', halka(-40, 0, 60, 66),
                                 supersedes=['L16'])]}
        b = am.merge_part_results(plan, kapak, kubbe)
        assert b['conflicts'] == [{'code': 'two_designs', 'part': 'L16',
                                   'superseded_by': 'L02'}]
        assert am.build_assembly(b)['ok'] is False
        b = am.merge_part_results(plan, kapak, kubbe, drop=('L16',))
        assert b['conflicts'] == []
        assert 'L16' not in {p['id'] for p in b['parts']}
        # Yalnız planın kapağı varken kubbe doğrudan yerini alır.
        b = am.merge_part_results(plan, kubbe)
        assert b['superseded'] == [{'id': 'L16', 'superseded_by': ['L02']}]

    def test_segment_kimligi_katalog_satirini_kapatir(self):
        plan = {'parts': sivi(), 'not_modelled': [{'id': 'S10'},
                                                  {'id': 'S12'}]}
        b = am.merge_part_results(plan, {'parts': [
            kayit('S10-1', 'ring_1', halka(0, 1, 1, 2))]})
        assert [n['id'] for n in b['not_modelled']] == ['S12']


# ---------------------------------------------------------------------------
# Radyal yerleşim ve başka parçaya istenen işlemler
# ---------------------------------------------------------------------------
def yerlesik(pid, ad, profil, origin, axis, **ek):
    return kayit(pid, ad, dict(donel(profil), kind='revolve_placed',
                               placement=[{'origin_mm': origin,
                                           'axis': axis}]), **ek)


def atesleyicili(boss_ucu=50.0):
    """Boru + kaynaklı boss + vidalı radyal ateşleyici + iç astar."""
    return [
        kayit('T', 'tube', halka(0, 200, 50, 55)),
        kayit('L', 'liner', halka(0, 200, 45, 50), rol='thermal',
              sinif='thermal', malzeme='ablative'),
        yerlesik('B', 'boss', [[boss_ucu, 15], [70, 15], [70, 20],
                               [boss_ucu, 20]],
                 [60.0, 0.0, 0.0], [0.0, 0.0, 1.0], rol='igniter',
                 interfaces=[
                     {'kind': 'full_penetration_weld', 'with': 'T'},
                     {'kind': 'radial_bore', 'in_parts': ['T', 'L'],
                      'd_mm': 40.0, 'x_mm': 60.0, 'angle_deg': 90.0}]),
        yerlesik('I', 'igniter', [[30, 0], [80, 0], [80, 25], [70, 25],
                                  [70, 15], [30, 15]],
                 [60.0, 0.0, 0.0], [0.0, 0.0, 1.0], rol='igniter',
                 interfaces=[{'kind': 'threaded_bore', 'in_parts': ['B'],
                              'd_mm': 30.0}])]


class TestRadyal:
    def test_boss_ve_atesleyici_sirasi(self):
        a = montaj(atesleyicili())
        assert a['ok'] and a['feature_issues'] == []
        s = a['sequence']
        # Boss boruya kaynaklı: tezgâhta girer. Ateşleyici EN SON ve radyal:
        # astarın deliğinden geçer, astar ateşleyici takılıyken giremez.
        assert [(x['action'], x['moves'][0]['part'], x['insert_direction'])
                for x in s['steps']] == [
            ('place_base', 'T', None), ('insert', 'B', 'radial_in'),
            ('insert', 'L', s['steps'][2]['insert_direction']),
            ('insert', 'I', 'radial_in')]
        assert s['explode']['simultaneous_safe'] is False
        h = s['steps'][-1]['moves'][0]
        assert h['to_mm'] == [0.0, 0.0, 0.0]
        assert h['from_mm'][0] == 0.0 and h['from_mm'][2] > 55.0
        # Patlatılmış ateşleyici bütün montajın dışında başlar.
        assert 30.0 + h['from_mm'][2] > 80.0

    def test_icine_tasan_boss_astari_engeller(self):
        """Kaynaklı boss borunun içine 3 mm taşarsa astar hiç giremez;
        çakışma yoktur (astarın deliği var), takma sırası yoktur."""
        a = montaj(atesleyicili(boss_ucu=47.0))
        assert a['interference']['ok'] is True
        assert a['sequence']['ok'] is False
        assert a['sequence']['blocked_parts'] == ['L']
        assert a['ok'] is False

    def test_deliksiz_boruda_cakisma(self):
        p = atesleyicili()
        p[2]['interfaces'] = p[2]['interfaces'][:1]     # delik istenmedi
        a = montaj(p)
        kotu = {(q['a'], q['b']) for q in a['interference']['pairs']
                if q['verdict'] == 'interference'}
        assert kotu == {('T', 'B'), ('T', 'I'), ('L', 'I')}
        assert a['ok'] is False

    def test_uygulanamayan_islem_sessiz_gecmez(self):
        p = atesleyicili()
        p[2]['interfaces'].append({'kind': 'laser_slot',
                                   'in_parts': ['T'], 'count': 4})
        p[2]['cuts'] = [{'op': 'groove', 'type': 'radial', 'parent': 'YOK',
                         'profile_rz_mm': [[0, 1], [1, 1], [1, 2], [0, 2]]}]
        a = montaj(p)
        assert [(i['code'], i['part'], i['target'])
                for i in a['feature_issues']] == [
            ('feature_parent_missing', 'B', 'YOK'),
            ('interface_not_applied', 'B', 'T')]
        assert a['ok'] is False

    def test_eksendeki_vida_yuvasi(self):
        """Kapağın ortasındaki dişli delik döneldir: kesitten düşülür,
        içindeki ateşleyici çakışmaz; deliksizken çakışır."""
        def dizi(arayuz):
            return [kayit('T', 'tube', halka(0, 100, 50, 55)),
                    kayit('C', 'cap', halka(-10, 0, 0, 55), rol='closure'),
                    kayit('I', 'igniter', donel(
                        [[-17, 0], [30, 0], [30, 9], [-10, 9], [-10, 14],
                         [-17, 14]]), rol='igniter', interfaces=arayuz)]
        a = montaj(dizi([{'kind': 'threaded_bore', 'in_parts': ['C'],
                          'd_mm': 18.0}]))
        assert a['ok']
        assert a['mass']['parts']['C']['volume_mm3'] == pytest.approx(
            math.pi * (55 ** 2 - 81) * 10, rel=1e-12)
        assert {'type': 'hole', 'circuit': 'axis_bore', 'diameter_mm': 18.0,
                'count': 1} in a['bom']['rows'][1]['features']
        assert montaj(dizi([]))['interference']['interferences'] == 1

    def rejen(self, **ek):
        """Boğazlı gövde + boğazı saran tek parça ceket + ceket manifoldu."""
        govde = [[0, 40], [60, 40], [100, 20], [160, 45], [160, 48],
                 [100, 23], [60, 43], [0, 43]]
        return [
            kayit('G', 'liner', donel(govde)),
            kayit('J', 'jacket', donel([
                [0, 43], [60, 43], [100, 23], [160, 48], [160, 51],
                [100, 26], [60, 46], [0, 46]]), rol='jacket', **ek),
            kayit('R', 'ring', halka(10, 30, 46, 60), rol='manifold',
                  interfaces=[
                      {'kind': 'full_penetration_weld', 'with': 'J'},
                      {'kind': 'channel_windows', 'in_parts': ['J'],
                       'count': 12, 'width_mm': 3.0, 'length_mm': 4.0,
                       'x_mm': 20.0}])]

    def test_bogazi_saran_ceket_takilamaz_kaplanir(self):
        a = montaj(self.rejen())
        assert a['interference']['ok'] is True
        assert a['sequence']['ok'] is False         # boğazdan geçemez
        a = montaj(self.rejen(assembly_method='formed_in_place',
                              formed_on=['G']))
        assert a['ok']
        assert [(x['action'], x['moves'][0]['part'])
                for x in a['sequence']['steps']] == [
            ('place_base', 'J') if a['sequence']['base'] == 'J' else
            ('place_base', 'G'), ('form_in_place', 'J'), ('insert', 'R')]

    def test_kaplanan_kabuk_patlatmada_parcasini_kilitler(self):
        """Ceket iki parçalı gövdenin üstüne kaplanınca lüle, patlatılmış
        görünümde ceketin içinden çıkarılmaz; takma adımında yine kayar."""
        p = self.rejen(assembly_method='formed_in_place',
                       formed_on=['G', 'N'])
        p[0]['geometry'] = halka(0, 60, 40, 43)
        p.append(kayit('N', 'nozzle', donel([
            [60, 40], [100, 20], [160, 45], [160, 48], [100, 23],
            [60, 43]]), rol='nozzle_housing'))
        s = montaj(p)['sequence']
        assert s['ok']
        o = {x['part']: x for x in s['explode']['offsets']}
        assert o['N']['locked_by'] == 'J' and o['N']['offset_mm'] == [
            0.0, 0.0, 0.0]
        y = {x['moves'][0]['part']: x for x in s['steps']}
        assert y['N']['step'] < y['J']['step'] < y['R']['step']
        assert y['N']['moves'][0]['from_mm'][0] > 0.0
        assert [k for k, v in y.items() if v['appears']] == ['J']

    def test_kanal_pencereleri_kesilir(self):
        m = am.build_models(self.rejen())['J']
        k, = m.channels
        assert (k['count'], k['width_mm']) == (12, 3.0)
        # Silindirik ette 12 pencere: 12·4·∫(√(46²−t²) − √(43²−t²))dt.
        from scipy.integrate import quad
        w = quad(lambda t: math.sqrt(46 ** 2 - t * t) - math.sqrt(
            43 ** 2 - t * t), -1.5, 1.5, epsabs=0, epsrel=1e-12)[0]
        dolu = am.build_models(self.rejen()[:2])
        v = [mass_properties(x, 'liquid')['parts']['J']['volume_mm3']
             for x in (dolu, am.build_models(self.rejen()))]
        assert v[0] - v[1] == pytest.approx(12 * 4.0 * w, rel=1e-6)

    def test_kacik_agiz_ve_kendi_deligi(self):
        """Eksene paralel, 35 mm kaçık giriş borusu kapağın deliğinde."""
        p = [kayit('T', 'tube', halka(0, 100, 50, 55)),
             kayit('C', 'cap', dict(halka(-10, 0, 0, 55), features=[
                 {'op': 'bore', 'd_mm': 20.0, 'axis': [1.0, 0.0, 0.0],
                  'ring_r_mm': 35.0, 'angle_deg': 90.0}]), rol='closure'),
             yerlesik('P', 'inlet', [[-60, 7], [0, 7], [0, 10], [-60, 10]],
                      [0.0, 0.0, 35.0], [1.0, 0.0, 0.0], rol='feed',
                      interfaces=[{'kind': 'full_penetration_weld',
                                   'with': 'C'}])]
        a = montaj(p)
        assert a['ok']
        m, = [x for x in a['mates']['mates'] if x['kind'] == 'bore_fit']
        assert m['gap_nominal_mm'] == pytest.approx(0.0, abs=1e-12)
        assert [x['action'] for x in a['sequence']['steps']] == [
            'place_base', 'start_subassembly', 'insert',
            'mount_subassembly']
        k = a['mass']['parts']
        assert k['C']['volume_mm3'] == pytest.approx(
            math.pi * (55 ** 2 - 100) * 10, rel=1e-12)
        assert k['P']['volume_mm3'] == pytest.approx(
            math.pi * (100 - 49) * 60, rel=1e-12)
        assert k['P']['centroid_mm'] == pytest.approx([-30.0, 0.0, 35.0])

    def test_egik_eksen_adli_ret(self):
        p = [yerlesik('P', 'pipe', [[0, 5], [9, 5], [9, 6], [0, 6]],
                      [0.0, 0.0, 0.0], [1.0, 1.0, 0.0])]
        with pytest.raises(am.AssemblyError) as e:
            am.build_models(p)
        assert kod(e) == 'placement_axis_unsupported'

    def test_civata_yakinligi_analitik_degilse_acik_yazilir(self):
        p = atesleyicili() + [civata('V', 'bolts', 40.0, n=8, R=65.0)]
        c = montaj(p)['interference']
        assert c['ok'] is None and c['not_evaluated'] >= 1

    def test_gecersiz_parca_dusurulunce_yazilir(self):
        p = kati()
        p[7]['geometry']['profile_rz_mm'][1] = [600.0, 60.0]   # kesişen
        with pytest.raises(am.AssemblyError):
            montaj(p)
        a = montaj(p, drop_invalid=True)
        assert [(r['id'], r['code']) for r in a['rejected_parts']] == [
            ('S09', 'profile_invalid')]
        assert a['ok'] is False and a['bom']['solid_count'] == 7


# ---------------------------------------------------------------------------
# K10 — modül sözleşmesi
# ---------------------------------------------------------------------------
class TestSozlesme:
    def test_ithal_occ_yuklemez(self):
        kod_ = ('import sys\n'
                'from hrma.export import assembly_model, assembly_mates, '
                'assembly_interference, assembly_sequence, assembly_bom, '
                'assembly_mass, assembly_solids\n'
                'print(any(m.split(".")[0] in ("OCP", "build123d") '
                'for m in sys.modules))')
        r = subprocess.run([sys.executable, '-c', kod_], cwd=KOK,
                           capture_output=True, text=True, timeout=120)
        assert r.stdout.strip() == 'False', r.stderr[-500:]

    def test_belirlenimcilik(self):
        kod_ = ('import hashlib\n'
                'from tests.test_v308_parca_montaj_analitik import *\n'
                'from hrma.export.motor_assembly import canonical_json\n'
                'a = [montaj(flansli()), montaj(hibrit(), "hybrid")]\n'
                'print(hashlib.sha256(canonical_json(a).encode())'
                '.hexdigest())')
        cikti = set()
        for t in ('0', '1'):
            r = subprocess.run(
                [sys.executable, '-c', kod_], cwd=KOK, capture_output=True,
                text=True, timeout=120,
                env=dict(os.environ, PYTHONHASHSEED=t))
            assert r.returncode == 0, r.stderr[-800:]
            cikti.add(r.stdout.strip())
        assert len(cikti) == 1

    def test_cikti_json_ve_girdi_degismez(self):
        p = flansli()
        once = json.dumps(p, sort_keys=True)
        json.dumps(montaj(p), allow_nan=False)
        assert json.dumps(p, sort_keys=True) == once

    def test_yuk_tasiyan_kalinlik_uretilmez(self):
        """Montaj kuralları yalnız yerleşimdir; hiçbiri kalınlık değildir."""
        for ad, r in mates.ASSEMBLY_RULES.items():
            assert r['class'] == 'layout', ad
            assert r['citation'] and r['confidence']
