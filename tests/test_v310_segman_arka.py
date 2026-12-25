"""Katı motorun segmanlı arka birleşimi (3.1.0, G4).

Beklenen sayılar burada elle kurulur: DIN 472 satırları (Mädler K43 N79 ve
fasten.it sayfaları), malzeme akması ve bağıntılar modülden alınmaz.
"""

import copy
import json
import math

import pytest

from hrma.app import app
from hrma.analysis import part_aft_ring as ar
from hrma.export.assembly_full import build_full_assembly, size_full_motor
from hrma.export.assembly_weights import drawn_motor_mass

GOVDE = dict(motor_name='G4', propellant_type='kndx', grain_type='bates',
             chamber_pressure=40, thrust=1500, burn_time=2.5,
             chamber_diameter=75, grain_length=330, core_diameter=25,
             expansion_ratio=6)
KUCUK = dict(GOVDE, chamber_diameter=38, grain_length=150, core_diameter=12,
             thrust=300)
#: DIN 472, d1 = 120 ve 92: s, b, d2, m, n [mm], F_N (ReL = 200 MPa), F_R [N]
DIN = {120: (4.0, 9.7, 124.0, 4.15, 6.0, 127e3, 396e3),
       92: (3.0, 7.8, 95.5, 3.15, 5.3, 85.8e3, 201e3)}


@pytest.fixture(scope='module')
def coz():
    istemci, bellek = app.test_client(), {}

    def _coz(govde, **ek):
        g = dict(govde, **ek)
        k = json.dumps(g, sort_keys=True)
        if k not in bellek:
            r = istemci.post('/calculate_solid', json=g)
            assert r.status_code == 200, r.get_json()
            bellek[k] = r.get_json()
        return bellek[k]
    return _coz


def blok(y):
    return y['structural_analysis']['aft_closure_joint']


def parcalar(y):
    return {p['id']: p for p in y['design_summary']['masses'][
        'inert_breakdown']['parts']}


def kesit(profil):
    """Üçgenlere bölerek alan, ağırlık merkezi ve I_xx (bağımsız yol)."""
    x0, r0 = profil[0]
    A = Sx = Sr = Ixx = 0.0
    for (x1, r1), (x2, r2) in zip(profil[1:], profil[2:]):
        a = 0.5 * ((x1 - x0) * (r2 - r0) - (x2 - x0) * (r1 - r0))
        A += a
        Sx += a * (x0 + x1 + x2) / 3.0
        Sr += a * (r0 + r1 + r2) / 3.0
        Ixx += a / 12.0 * (x0**2 + x1**2 + x2**2 + (x0 + x1 + x2)**2)
    A, Sx, Sr, Ixx = (abs(A), Sx / (1 if A > 0 else -1),
                      Sr / (1 if A > 0 else -1), Ixx / (1 if A > 0 else -1))
    return A, Sx / A, Sr / A, Ixx - Sx * Sx / A


class TestSecim:
    def test_hafif_olan_secilir(self, coz):
        for g in (GOVDE, KUCUK):
            b = blok(coz(g))
            assert b['type'] == 'retaining_ring' and b['status'] == 'sized'
            assert b['reason_code'] == 'lighter'
            assert b['retaining_ring_mass_kg'] < b['bolted_mass_kg']

    def test_kullanici_civatali_secer(self, coz):
        b = blok(coz(GOVDE, aft_closure_joint='bolted'))
        assert b['type'] == b['requested_type'] == 'bolted'
        assert b['reason_code'] == 'requested'
        p = parcalar(coz(GOVDE, aft_closure_joint='bolted'))
        assert {'S14', 'S14-nuts', 'S14-washers', 'S01-aft', 'S03'} <= set(p)
        assert 'S04-aft' not in p

    def test_taninmayan_istek_uyarir(self, coz):
        y = coz(GOVDE, aft_closure_joint='welded')
        assert blok(y)['request_not_recognised'] == 'welded'
        u = [w for w in y['warnings']
             if w['code'] == 'warn.solid.aft_joint_not_recognised']
        assert u and u[0]['params']['submitted'] == 'welded'

    def test_254_mm_ustunde_segman_yok(self):
        """SP-8115 s. 74, SP-8025 s. 24: yaklaşık 10 inç üst sınır."""
        zincir = [(100.0, 130.0), (160.0, 60.0), (260.0, 55.0)]
        d = ar.design_retained_nozzle(_taban(zincir, r_tube=125.0))
        assert not d['feasible']
        assert d['reason_code'] == 'interface_too_large'

    def test_cikisi_buyuk_nozulda_segman_yok(self):
        """Çıkış giriş ağzından genişse tek parça tutucu arkadan geçmez."""
        zincir = [(100.0, 56.0), (140.0, 30.0), (260.0, 57.0)]
        d = ar.design_retained_nozzle(_taban(zincir))
        assert not d['feasible']
        assert d['reason_code'] == 'exit_does_not_pass'

    def test_segman_boyu_cikisi_gecirecek_kadar_buyur(self):
        """Çıkış yarıçapı 50 mm: d1/2 − 1,5 b >= 50 olan ilk DIN 472 boyu
        135'tir (67,5 − 1,5 × 10,5 = 51,75; 130'da 49,7)."""
        zincir = [(100.0, 56.0), (140.0, 30.0), (240.0, 50.0)]
        d = ar.design_retained_nozzle(_taban(zincir, p=2.0))
        assert d['feasible'], d['reason']
        assert d['ring']['d1'] == 135.0

    def test_istenen_segman_tutmazsa_adiyla(self):
        """Yüksek basınçta segman seçilmez; istek sessizce düşmez."""
        zincir = [(100.0, 56.0), (140.0, 25.0), (240.0, 28.0)]
        d = ar.choose_aft_joint(_taban(zincir, p=30.0), {'feasible': True},
                                9.0, 'retaining_ring')
        assert d['type'] == 'bolted' and d['reason_code'] == 'limit_not_met'
        assert 'groove_bearing' in d['request_rejected']


def _taban(zincir, r_tube=47.75, p=4.0):
    from hrma.data.materials_db import get_material
    m = get_material('steel')
    return {'p_mpa': p, 'sf': 3.0, 'case_yield': 250.0,
            'case_allowable': 250.0 / 3.0, 'r_bore': r_tube - 2.2,
            'r_tube': r_tube, 'wall': 2.2, 'load_wall': 2.2, 'x_aft': 100.0,
            'nozzle_chain': zincir, 'case_props': m,
            'case_material': {'key': 'steel'}}


class TestElleHesap:
    """S3: emniyet sayıları modülden sabit almadan, göreli %0,1 içinde."""

    @pytest.mark.parametrize('govde', [GOVDE, KUCUK])
    def test_emniyetler(self, coz, govde):
        y = coz(govde)
        b, sf = blok(y), blok(y)['safety_factors']
        d1 = int(b['designation'].split(' - ')[1].split(' x ')[0])
        s, _b, d2, _m, n, FN, FR = DIN[d1]
        p = b['design_pressure_bar'] / 10.0
        sy = y['structural_analysis']['case_analysis']['yield_strength_mpa']
        F = p * math.pi / 4.0 * d1 ** 2
        assert b['separating_force_n'] == pytest.approx(F, rel=1e-3)
        plan = {q['id']: q for q in size_full_motor(y, 'solid')['parts']}
        uc, tut = plan['S01-aft'], plan['S03']
        lip = uc['dims']['lip_mm']['value']
        dis = uc['bbox_mm']['r_mm'][1]
        assert lip >= n
        el = {'groove_bearing': FN * sy / 200.0 / F, 'retaining_ring': FR / F,
              'lip_shear': sy / math.sqrt(3) * math.pi * d2 * lip / F}
        a = (d2 - d1) / 4.0
        sig = 6 * F * a / (math.pi * d2 * lip ** 2)
        tau = F / (math.pi * d2 * lip)
        el['lip_bending_and_shear'] = sy / math.hypot(sig, math.sqrt(3) * tau)
        t = dis - d2 / 2.0
        f = F / (math.pi * (d2 + t))
        el['wall_behind_groove'] = sy / (
            f / t + 6 * f * (a + t / 2.0) / t ** 2)
        # Tutucu: kama kesitli burulan halka + koninin dışa itmesi.
        prof = tut['geometry']['profile_rz_mm']
        x0 = min(q[0] for q in prof)
        A, xc, rc, I = kesit([(x - x0, r) for x, r in prof])
        T = max(q[0] for q in prof) - x0
        rim = prof[0][1]
        ic = min(q[1] for q in prof)
        alan = math.pi * (rim ** 2 - ic ** 2)
        ryuk = 2 / 3 * (rim ** 3 - ic ** 3) / (rim ** 2 - ic ** 2)
        temas = min(x - x0 for x, r in prof if abs(r - ic) < 1e-9)
        q = F / alan * temas
        ort = 0.5 * (rim + ic)
        cekme = q * ort / (A + (dis - d1 / 2.0) * T)
        M = F / (2 * math.pi * rc) * (d1 / 2.0 - ryuk) + max(
            q * (temas / 2.0 - xc) * ort / rc, 0.0)
        zmax = max(xc, T - xc)
        el['retainer_bending'] = sy / (cekme + M * rc * zmax / I)
        el['retainer_shear'] = sy / math.sqrt(3) * 2 * math.pi * rim * T / F
        # Kaynak: 0,707 ayak, verim 0,75 (SP-125 s. 364).
        bacak = plan['S01-aft-weld']['dims']['leg_mm']['value']
        r_t = plan['S01']['bbox_mm']['r_mm'][1]
        el['weld_throat'] = (math.sqrt(0.5) * bacak * 2 * math.pi * r_t * 0.75
                             * sy / math.sqrt(3)) / F
        for k, v in el.items():
            assert sf[k] == pytest.approx(v, rel=1e-3), k
        hedef = b['target_safety_factor']
        for k, v in sf.items():
            assert v >= (1.0 if k.endswith('_on_limit') else hedef) - 1e-9, k

    def test_segman_kulagi_nozula_degmez(self, coz):
        """DIN 472 a_max(120) = 11,0 mm: kulakların iç yarıçapı 49 mm."""
        y = coz(GOVDE)
        plan = {q['id']: q for q in size_full_motor(y, 'solid')['parts']}
        x_ring = plan['S04-aft']['bbox_mm']['x_mm'][0]
        disari = max(r for x, r in plan['S09']['geometry']['profile_rz_mm']
                     if x >= x_ring)
        assert disari < 120 / 2.0 - 11.0


class TestMontaj:
    def test_montaj_kutle_ve_dayanak(self, coz):
        y = coz(GOVDE)
        plan, a = build_full_assembly(y, 'solid')
        assert a['ok'] and a['axial_hold']['ok']
        assert a['interference']['interferences'] == 0
        kimlik = {p['id'] for p in plan['parts']}
        assert {'S03', 'S04-aft', 'S01-aft', 'S01-aft-groove',
                'S13-3'} <= kimlik
        assert not {'S14', 'S13-2'} & kimlik
        tutan = a['axial_hold']['parts']
        assert {'method': 'contact', 'to': 'S04-aft'} in tutan['S03']['+x']
        assert {'method': 'contact', 'to': 'S01-aft'} in tutan['S04-aft']['+x']
        # Sıra: nozul, tutucu, segman.
        sira = [h['part'] for s in a['sequence']['steps'] for h in s['moves']]
        assert sira.index('S09') < sira.index('S03') < sira.index('S04-aft')

    def test_hesap_kutlesi_cizilen_katilardir(self, coz):
        """Birleşim kalemi = uç halkası − yuva + kaynak + tutucu + segman;
        hacimler Pappus'la burada kurulur."""
        y = coz(GOVDE)
        rho = {'steel': 7850.0}
        plan = {q['id']: q for q in size_full_motor(y, 'solid')['parts']}
        from hrma.data.materials_db import get_material
        rho = get_material('steel')['density'] * 1e-9
        top = 0.0
        for i in ('S01-aft', 'S03'):
            A, _x, rc, _I = kesit(plan[i]['geometry']['profile_rz_mm'])
            top += 2 * math.pi * rc * A
        s, b, d2, m, *_ = DIN[120]
        top -= math.pi / 4 * (d2 ** 2 - 120 ** 2) * m
        top += math.pi / 4 * (d2 ** 2 - (d2 - 2 * b) ** 2) * s
        h = plan['S01-aft-weld']['dims']['leg_mm']['value']
        r_t = plan['S01']['bbox_mm']['r_mm'][1]
        top += math.pi * h * h * (r_t + h / 3)
        dok = y['design_summary']['masses']['inert_breakdown']
        assert dok['joint_kg'] == pytest.approx(top * rho, rel=1e-3)
        assert blok(y)['retaining_ring_mass_kg'] == pytest.approx(
            dok['joint_kg'], rel=1e-6)
        assert y['design_summary']['masses']['dry_mass_kg'] == pytest.approx(
            sum(p['mass_kg'] for p in dok['parts']), rel=1e-9)

    def test_maliyet_ayni_parcalari_okur(self, coz):
        """Kasa malzemesi kalemi: kabuk + kapak + çizilen çelik parçalar;
        segman 'hardware' kalemindedir."""
        y = coz(GOVDE)
        p = parcalar(y)
        assert not any('bolt' in q['name'] for q in p.values())
        cel = sum(q['mass_kg'] for i, q in p.items()
                  if q['item'] in ('case', 'closure', 'joints', 'nozzle')
                  and q['material'] == 'steel' and i != 'S04-aft')
        kasa = y['cost_analysis']['material_costs_usd']['case_mass_kg']
        assert kasa == pytest.approx(cel, abs=5e-4)
        adim = y['cad_design']['assembly_sequence']['sequence'][-1]
        assert 'DIN 472 - 120 x 4' in adim['requirement']

    def test_iki_tipin_kutlesi_tek_yerden(self, coz):
        """Seçilenin kütlesi dökümdeki birleşim kalemidir; öteki tipin yan
        bilgisi, o tip seçilince çizilenle %0,5 içindedir (conta oluğu)."""
        c, s = coz(GOVDE, aft_closure_joint='bolted'), coz(GOVDE)
        for y, ad in ((c, 'bolted'), (s, 'retaining_ring')):
            assert blok(y)[ad + '_mass_kg'] == pytest.approx(
                y['design_summary']['masses']['inert_breakdown']['joint_kg'],
                rel=1e-9)
        assert blok(s)['bolted_mass_kg'] == pytest.approx(
            blok(c)['bolted_mass_kg'], rel=5e-3)

    def test_duz_kapakta_iki_segman(self, coz):
        """Düz ön kapakta da arka segman ayrı parçadır, kimlikler çakışmaz."""
        y = coz(GOVDE, closure_type='flat')
        plan, a = build_full_assembly(y, 'solid')
        kimlik = [p['id'] for p in plan['parts']]
        assert 'S04' in kimlik and 'S04-aft' in kimlik
        assert a['ok'] and a['interference']['interferences'] == 0


def test_eski_yanit_istek_alani_olmadan_acilir(coz):
    y = copy.deepcopy(coz(GOVDE))
    y['structural_analysis'].pop('aft_closure_joint')
    assert drawn_motor_mass(y, 'solid')['status'] == 'drawn'
