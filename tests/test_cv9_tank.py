"""CV-9 / A1 TANK BAŞLIĞI bekçileri — analiz, kütle ve CAD aynı tankı anlatır.

KUSUR (B1 §4.1, 19 Eki 2026 ölçümü): aynı tank için üç başlık modeli vardı.
Boyutlandırma ve kütle düz uçlu silindir sayıyor, basınçlı kap analizi 2:1
elipsoidal başlığı değerlendirip "PASS" diyor, CAD gövde cidarı kalınlığında
düz kapak çiziyordu; o kapağın emniyet katsayısı 0,13–0,31'di.

DÜZELTME: tek meridyen eğrisi (``tank_mass_properties.TankMeridian``).

KÂHİNLER bu dosyada BAĞIMSIZ yazılır (ürün işlevi çağrılmaz):
  * hacim: V = π·R²·L_s + 2·(2/3)·π·R²·(R/2);
  * kabuk hacmi: paralel eğrinin sayısal döndürme integrali (Simpson) ve
    gerçek katının hacmi (OCC);
  * başlık eti: UG-32(d) t = P·D/(2·S·E − 0,2·P), UG-32(f)
    t = P·L/(2·S·E − 0,2·P), Roark 11.2 10a σ = 3(3+ν)·q·a²/(8t²);
  * N₂O: CoolProp ile ayrı kök arama.
Ölçütler: ``docs/scofield/raw/OH/V310/tank-baslik/OLCUT.md``.
"""
import contextlib
import copy
import io
import math
import os

import numpy as np
import pytest

from hrma.analysis import tank_mass_properties as tmp
from tests.bagimlilik_kapisi import kurulu_mu
from tests.test_example_projects import (
    ENDPOINTS, HEADERS, calculate_payload, load_example_doc)

TANKLAR = ('oxidizer_tank', 'fuel_tank')
BASLIKLAR = ('ellipsoidal_2_1', 'hemispherical', 'flat')
build123d_gerekli = pytest.mark.skipif(
    not kurulu_mu('build123d'),
    reason='build123d kurulu değil (gerçek katı üretilemez)')

#: B1 §4.1 oksitleyici tankı (iç çap, eşdeğer boy; mm) — çapa.
CAPA_D_MM, CAPA_L_MM = 340.70077901959365, 851.7519475489841


def _sessiz(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


@pytest.fixture(scope='module')
def client(tmp_path_factory):
    os.environ.setdefault('HRMA_PROJECTS_DIR',
                          str(tmp_path_factory.mktemp('projeler')))
    os.environ.setdefault('BROWSER', 'echo')
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def kartlar(client):
    """İstek değişikliğine göre sıvı örneğin tank bloğu (önbellekli)."""
    onbellek = {}

    def al(**degisim):
        anahtar = repr(sorted(degisim.items(), key=lambda t: t[0]))
        if anahtar not in onbellek:
            f = dict(load_example_doc('liquid')['inputs']['fields'])
            f.update({'max_burn_duration': 30, **degisim})
            r = _sessiz(client.post, ENDPOINTS['liquid'],
                        json=calculate_payload('liquid', f), headers=HEADERS)
            onbellek[anahtar] = (r.status_code, r.get_json())
        return onbellek[anahtar]
    return al


def _pt(kartlar, **k):
    st, j = kartlar(**k)
    assert st == 200, str(j)[:300]
    return j['propellant_tanks']


# ---------------------------------------------------------------------------
# Kâhinler
# ---------------------------------------------------------------------------
def _kabuk_kahini(tip, R, Ls, tg, tb, n=20001):
    """Kabuk hacmi: gövde halkası + iki başlığın paralel eğri integrali."""
    halka = math.pi * ((R + tg) ** 2 - R ** 2) * Ls
    if tip == 'flat':
        return halka + 2 * math.pi * (R + tg) ** 2 * tb
    h = {'ellipsoidal_2_1': R / 2, 'hemispherical': R}[tip]
    f = np.linspace(0.0, math.pi / 2, n)
    N = np.hypot(h * np.cos(f), R * np.sin(f))
    r = R * np.cos(f) + tb * h * np.cos(f) / N
    d = h * np.sin(f) + tb * R * np.sin(f) / N
    from scipy.integrate import simpson
    dis = simpson(math.pi * r ** 2 * np.gradient(d, f, edge_order=2), x=f)
    return halka + 2 * (dis - 2.0 / 3.0 * math.pi * R ** 2 * h)


def _meridyen(tip, D=CAPA_D_MM, L=CAPA_L_MM, tg=3.0, tb=3.0):
    return tmp.tank_meridian(tip, radius_m=D / 2, equivalent_length_m=L,
                             wall_m=tg, head_m=tb)


# ---------------------------------------------------------------------------
# 1) Geometri
# ---------------------------------------------------------------------------
class TestMeridyen:
    def test_elips_hacmi_kart_bagintisi(self):
        """V = π·R²·L_s + 2·(2/3)·π·R²·(R/2) = eşdeğer silindirin hacmi."""
        m = _meridyen('ellipsoidal_2_1')
        R = CAPA_D_MM / 2
        elle = (math.pi * R ** 2 * m.cylinder_length_m
                + 2 * (2.0 / 3.0) * math.pi * R ** 2 * (R / 2))
        assert m.inner_volume_m3 == pytest.approx(elle, rel=1e-12)
        assert elle == pytest.approx(math.pi * R ** 2 * CAPA_L_MM, rel=1e-12)

    def test_dis_boy_capasi(self):
        """B1 §4.1: aynı tank düz 857,8 mm, elips başlıkla 914,5 mm."""
        assert _meridyen('flat').overall_length_m == pytest.approx(857.8,
                                                                   abs=0.1)
        assert _meridyen('ellipsoidal_2_1').overall_length_m == (
            pytest.approx(914.5, abs=0.1))

    @pytest.mark.parametrize('tip', BASLIKLAR)
    @pytest.mark.parametrize('tg,tb', [(3.0, 3.0), (3.0, 9.0), (8.0, 4.0)])
    def test_kabuk_hacmi_sayisal_integralle(self, tip, tg, tb):
        m = _meridyen(tip, tg=tg, tb=tb)
        assert m.shell_volumes_m3()['total'] == pytest.approx(
            _kabuk_kahini(tip, CAPA_D_MM / 2, m.cylinder_length_m, tg, tb),
            rel=1e-6)

    def test_kuresel_sinir(self):
        """Yassı küremsi bağıntıları h → R'de küreye iner."""
        A = tmp._oblate_area_m2(1.0, 1.0 - 1e-6)
        M = tmp._oblate_mean_curvature_m(1.0, 1.0 - 1e-6)
        assert A == pytest.approx(4 * math.pi, rel=1e-5)
        assert M == pytest.approx(4 * math.pi, rel=1e-5)

    def test_profil_temsil_hatasi(self):
        m = _meridyen('ellipsoidal_2_1')
        v = tmp.ic_hacim(m.inner_profile_rz())
        assert abs(v / m.inner_volume_m3 - 1.0) < 1e-4

    def test_govde_kalmazsa_adli_ret(self):
        with pytest.raises(tmp.TankGeometryError) as e:
            tmp.tank_meridian('hemispherical', radius_m=1.0, wall_m=0.003,
                              equivalent_length_m=1.3)
        assert e.value.reason == 'no_barrel_length'

    def test_profil_ayni_tanki_geri_verir(self):
        """Elips tankın kendi iç profili dosya gibi verilince aynı tank."""
        m = _meridyen('ellipsoidal_2_1')
        p = tmp.tank_meridian('profile', radius_m=None, wall_m=3.0,
                              profile_rz_m=m.inner_profile_rz(200))
        assert p.overall_length_m == pytest.approx(m.overall_length_m,
                                                   rel=1e-5)
        assert p.shell_volumes_m3()['total'] == pytest.approx(
            m.shell_volumes_m3()['total'], rel=1e-4)


# ---------------------------------------------------------------------------
# 2) Başlık eti
# ---------------------------------------------------------------------------
class TestBaslikEti:
    ORTAK = dict(diameter_m=0.6, material_key='al_2024_t3', min_gauge_m=1e-4)

    def _gerilme(self):
        from hrma.data.materials_db import get_material
        m = get_material('al_2024_t3')
        return (min(m['yield_strength'] / 1.5, m['ultimate_strength'] / 2.0),
                m['yield_strength'], m['poisson_ratio'])

    def test_ug32_bagimsiz(self):
        S, sy, _nu = self._gerilme()
        P, Q = 20e5, 22e5
        r = tmp.head_thickness('ellipsoidal_2_1', operating_pressure_pa=P,
                               qualification_pressure_pa=Q, safety_factor=1.2,
                               **self.ORTAK)
        kod = Q * 0.6 / (2 * S - 0.2 * Q)
        kul = P * 0.6 / (2 * sy / 1.2 - 0.2 * P)
        assert r['thickness_m'] == pytest.approx(max(kod, kul), rel=1e-12)
        assert kod > kul and 'UG-32' in r['governed_by']
        h = tmp.head_thickness('hemispherical', operating_pressure_pa=P,
                               qualification_pressure_pa=Q, safety_factor=1.2,
                               **self.ORTAK)
        assert h['thickness_m'] == pytest.approx(
            Q * 0.3 / (2 * S - 0.2 * Q), rel=1e-12)

    def test_kullanici_emniyet_katsayisi_yonetir(self):
        _S, sy, _nu = self._gerilme()
        r = tmp.head_thickness('ellipsoidal_2_1', operating_pressure_pa=20e5,
                               qualification_pressure_pa=22e5,
                               safety_factor=4.0, **self.ORTAK)
        assert r['governed_by'] == 'your safety factor on yield'
        assert r['thickness_m'] == pytest.approx(
            20e5 * 0.6 / (2 * sy / 4.0 - 0.2 * 20e5), rel=1e-12)

    def test_asgari_imalat_eti_ve_ince_baslik_siniri(self):
        k = dict(self.ORTAK, min_gauge_m=0.003)
        r = tmp.head_thickness('ellipsoidal_2_1', operating_pressure_pa=2e5,
                               qualification_pressure_pa=2.2e5,
                               safety_factor=2.5, **k)
        assert r['thickness_m'] == 0.003
        assert r['governed_by'] == 'minimum manufacturing gauge'
        r = tmp.head_thickness('ellipsoidal_2_1', operating_pressure_pa=2e5,
                               qualification_pressure_pa=2.2e5,
                               safety_factor=2.5, **dict(k, diameter_m=4.0))
        assert r['thickness_m'] == pytest.approx(0.002 * 0.9 * 4.0)
        assert 'ts/L' in r['governed_by']

    def test_duz_kapak_roark(self):
        S, sy, nu = self._gerilme()
        r = tmp.head_thickness('flat', operating_pressure_pa=2e5,
                               qualification_pressure_pa=2.2e5,
                               safety_factor=2.5, **self.ORTAK)
        t = r['thickness_m']
        # σ(t) ≤ izin: iki koşuldan en az biri tam sınırdadır.
        s_q = 3 * (3 + nu) * 2.2e5 * 0.3 ** 2 / (8 * t ** 2)
        s_p = 3 * (3 + nu) * 2.0e5 * 0.3 ** 2 / (8 * t ** 2)
        assert max(s_q / S, s_p / (sy / 2.5)) == pytest.approx(1.0, rel=1e-12)

    def test_b1_capasi(self):
        """B1 §4.1: 138 MPa izinle elips başlık 0,33 mm (Ø340,7 mm) ve
        0,27 mm (Ø280,9 mm), 2,6947 bar'da."""
        from hrma.analysis.pressure_vessel import PressureVesselAnalyzer as P
        for D, t in ((340.7008e-3, 0.33), (280.9e-3, 0.27)):
            v = P._head_thicknesses(2.6947e5, D, 138e6, 1.0)[
                'ellipsoidal_2_1'] * 1e3
            assert v == pytest.approx(t, abs=0.005)
            assert v == pytest.approx(
                2.6947e5 * D / (2 * 138e6 - 0.2 * 2.6947e5) * 1e3, rel=1e-12)


# ---------------------------------------------------------------------------
# 3) Motorun tank kartı
# ---------------------------------------------------------------------------
class TestMotorKarti:
    @pytest.mark.parametrize('tip', BASLIKLAR)
    def test_hacim_boy_kutle(self, kartlar, tip):
        from hrma.data.materials_db import get_material
        for ad in TANKLAR:
            k = _pt(kartlar, tank_head_type=tip)[ad]
            d, s = k['dimensions'], k['structural']
            R = d['diameter'] / 2
            h = {'ellipsoidal_2_1': R / 2, 'hemispherical': R, 'flat': 0.0}[tip]
            Ls = d['cylinder_length_mm']
            assert d['head_type'] == tip
            assert 'user input' in d['head_type_source']
            assert (math.pi * R ** 2 * (Ls + 4.0 / 3.0 * h) / 1e6
                    == pytest.approx(d['volume'], rel=1e-12))
            assert d['length'] == pytest.approx(Ls + 2 * h, rel=1e-12)
            assert d['overall_length_mm'] == pytest.approx(
                Ls + 2 * (h + d['head_thickness_mm']), rel=1e-12)
            rho = get_material(s['material_key'])['density']
            kabuk = _kabuk_kahini(tip, R, Ls, d['wall_thickness'],
                                  d['head_thickness_mm']) * 1e-9 * rho
            assert s['shell_mass_kg'] == pytest.approx(kabuk, rel=1e-6)
            assert s['tank_mass'] == pytest.approx(
                s['shell_mass_kg'] + k['internal_structures'][
                    'mass_breakdown']['total_mass'], rel=1e-12)
            assert s['mass_fraction'] == pytest.approx(
                s['tank_mass'] / k['propellant_data']['mass'], rel=1e-12)

    def test_cap_ve_hacim_basliktan_bagimsiz(self, kartlar):
        a, b = (_pt(kartlar, tank_head_type=t) for t in
                ('ellipsoidal_2_1', 'flat'))
        for ad in TANKLAR:
            for alan in ('diameter', 'volume', 'wall_thickness'):
                assert (a[ad]['dimensions'][alan]
                        == b[ad]['dimensions'][alan]), (ad, alan)

    @pytest.mark.parametrize('tip', BASLIKLAR)
    def test_kap_analizi_ayni_basligi_degerlendirir(self, kartlar, tip):
        for ad in TANKLAR:
            k = _pt(kartlar, tank_head_type=tip)[ad]
            pv = k['pressure_vessel']
            assert pv['head_type'] == tip == k['dimensions']['head_type']
            assert pv['head_thickness_available_mm'] == pytest.approx(
                k['dimensions']['head_thickness_mm'], rel=1e-12)
            assert pv['status'] == 'PASS' and pv['head_margin'] >= 1.0

    def test_varsayilan_baslik_elips(self, kartlar):
        """Seçim yoksa 2:1 elips; sayılar açık seçimle aynıdır."""
        a, b = _pt(kartlar), _pt(kartlar, tank_head_type='ellipsoidal_2_1')
        for ad in TANKLAR:
            assert a[ad]['dimensions']['head_type'] == 'ellipsoidal_2_1'
            assert 'default' in a[ad]['dimensions']['head_type_source']
            for alan in ('length', 'overall_length_mm', 'head_thickness_mm'):
                assert (a[ad]['dimensions'][alan]
                        == b[ad]['dimensions'][alan])
            assert (a[ad]['structural']['tank_mass']
                    == b[ad]['structural']['tank_mass'])

    def test_taninmayan_baslik_uyari_verir(self, kartlar):
        st, j = kartlar(tank_head_type='kare')
        assert st == 200
        assert any((w.get('params') or {}).get('field') == 'tank_head_type'
                   for w in j['input_warnings'] if isinstance(w, dict))
        assert j['propellant_tanks']['fuel_tank']['dimensions'].get(
            'head_type') != 'kare'

    def test_halkalar_govdede_ve_yuzey_altinda(self, kartlar):
        """Halka konumu iç tabandan; halka gövdenin içinde kalır (başlıkta
        tank halkadan dar olurdu)."""
        for tip in ('ellipsoidal_2_1', 'hemispherical'):
            for ad in TANKLAR:
                k = _pt(kartlar, tank_head_type=tip)[ad]
                d = k['dimensions']
                for b in k['internal_structures']['slosh_baffles']:
                    assert (d['head_depth_mm'] < b['position']
                            < d['length'] - d['head_depth_mm'])

    def test_calkanti_ayni_profili_okur(self, kartlar):
        """Tasarım doluluğunda (%95) yüzey üst başlıktadır; f1 gerçek
        profilin sayısal çözümünden gelir, silindirin sayısı ayrı durur."""
        for ad in TANKLAR:
            k = _pt(kartlar, tank_head_type='ellipsoidal_2_1')[ad]
            s, d = k['slosh'], k['dimensions']
            p = s['tank_profile']
            assert p['status'] == 'ok' and p['mesh_converged']
            assert p['free_surface_region'] == 'upper_head'
            assert p['profile_volume_m3'] * 1e3 == pytest.approx(
                d['volume'], rel=1e-4)
            assert p['fill_height_m'] * 1e3 > (d['cylinder_length_mm']
                                               + d['head_depth_mm'])
            assert s['f1_hz'] == p['f1_hz'] == s['modes'][0]['f_hz']
            assert s['f1_hz'] > s['equivalent_cylinder']['f1_hz']
            assert s['f1_hz'] == pytest.approx(
                math.sqrt(p['kappa1_1m'] * 9.80665) / (2 * math.pi))

    def test_agizlar_planli_ve_nedenli(self, kartlar):
        ox = _pt(kartlar, tank_head_type='ellipsoidal_2_1')['oxidizer_tank']
        assert [p['drawn'] for p in ox['ports']] == [True, True]
        assert {p['end'] for p in ox['ports']} == {'top', 'bottom'}
        f = _pt(kartlar, tank_head_type='ellipsoidal_2_1')['fuel_tank']
        yan = next(p for p in f['ports'] if p['name'] == 'inlet')
        assert not yan['drawn'] and 'without coordinates' in yan['reason']
        duz = _pt(kartlar, tank_head_type='flat')['oxidizer_tank']
        assert all(not p['drawn'] and 'reinforcing' in p['reason']
                   for p in duz['ports'])
        assert ox['dimensions']['skirt_status'].startswith('not_evaluated')


def test_boyutlanamayan_baslik_motoru_dusurmez(monkeypatch):
    """Başlık bağıntısı çözümsüzse tank kartı adıyla boş kalır; motorun
    kalanı hesaplanır (500 ya da uydurma tank yok)."""
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine

    def yok(*a, **k):
        raise tmp.TankGeometryError('no thickness', reason='deneme')
    monkeypatch.setattr(tmp, 'head_thickness', yok)
    e = LiquidRocketEngine(overrides={'max_burn_duration': 20,
                                      'tank_head_type': 'ellipsoidal_2_1'})
    r = _sessiz(e.calculate_performance)
    assert r['propellant_tanks']['status'] == 'not_modelled'
    assert 'heads could not be sized' in r['propellant_tanks']['reason']


class TestTankDosyasi:
    """Kullanıcının tank geometrisi (çalkantı bloğunun biçimi)."""

    @staticmethod
    def _dosya(D, L, tip='ellipsoidal_2_1'):
        m = tmp.tank_meridian(tip, radius_m=D / 2, wall_m=1.0,
                              equivalent_length_m=L)
        return {'profil_rz_m': [list(q) for q in m.inner_profile_rz()]}, m

    def test_profil_tanki_kullanilir(self, kartlar):
        g, m = self._dosya(0.5, 1.4)
        pt = _pt(kartlar, tank_geometries={'oksitleyici': g})
        d = pt['oxidizer_tank']['dimensions']
        assert d['head_type'] == 'profile'
        assert d['head_type_source'] == 'user tank geometry file'
        assert d['diameter'] == pytest.approx(500.0, rel=1e-12)
        assert d['length'] == pytest.approx(m.inner_length_m * 1e3, rel=1e-12)
        assert d['volume'] == pytest.approx(m.inner_volume_m3 * 1e3, rel=1e-4)
        # Başlık dayanımı değerlendirilmez: ONAY yok, imalat dosyası yok.
        assert pt['oxidizer_tank']['pressure_vessel']['status'] == (
            'NOT_EVALUATED')
        from hrma.export.cad_visualization import (
            tank_manufacturing_safety_refusals)
        r = tank_manufacturing_safety_refusals(pt)
        assert [(x['tank'], x['reason'], x['head_input_problem'])
                for x in r if x['tank'] == 'oxidizer_tank'] == [
            ('oxidizer_tank', 'head_sf_not_computable', 'no_head_model')]

    def test_kucuk_tank_reddedilir(self, kartlar):
        g, _m = self._dosya(0.2, 0.6)
        st, j = kartlar(tank_geometries={'oksitleyici': g})
        assert st >= 400 and 'propellant needs' in str(j)


# ---------------------------------------------------------------------------
# 4) İmalat kapısı
# ---------------------------------------------------------------------------
class TestKapi:
    def test_basliklar_kapidan_gecer(self, kartlar):
        from hrma.export.cad_visualization import (
            tank_head_assessment, tank_manufacturing_safety_refusals)
        for tip in BASLIKLAR:
            pt = _pt(kartlar, tank_head_type=tip)
            assert tank_manufacturing_safety_refusals(pt) == [], tip
            for ad in TANKLAR:
                h = tank_head_assessment(ad, pt[ad])
                assert h['computed'] and h['safety_factor'] >= 1.0

    def test_elips_sf_bagimsiz(self, kartlar):
        from hrma.data.materials_db import get_material
        from hrma.engines.liquid_rocket_engine import (
            RELIEF_VALVE_SET_PRESSURE_FACTOR as K)
        from hrma.export.cad_visualization import tank_head_assessment
        k = _pt(kartlar, tank_head_type='ellipsoidal_2_1')['oxidizer_tank']
        q = k['structural']['pressure_rating'] * 1e5 * K
        D, t = k['dimensions']['diameter'], k['dimensions'][
            'head_thickness_mm']
        sy = get_material(k['structural']['material_key'])['yield_strength']
        h = tank_head_assessment('oxidizer_tank', k)
        assert h['safety_factor'] == pytest.approx(
            sy / (q * (D + 0.2 * t) / (2 * t)), rel=1e-12)

    def test_eski_kart_yine_reddedilir(self, kartlar):
        """3.0.7 kartı (başlık alanı yok, 3 mm düz kapak): 422'nin nedeni."""
        from hrma.export.cad_visualization import (
            tank_manufacturing_safety_refusals)
        pt = copy.deepcopy(_pt(kartlar, tank_head_type='flat'))
        for ad in TANKLAR:
            d = pt[ad]['dimensions']
            for a in ('head_type', 'head_thickness_mm', 'overall_length_mm'):
                d.pop(a)
        assert [r['reason'] for r in tank_manufacturing_safety_refusals(pt)
                ] == ['head_sf_below_one'] * 2

    def test_ince_baslik_ve_bozuk_girdi_adli_ret(self, kartlar):
        from hrma.export.cad_visualization import (
            sf_gate_body, tank_manufacturing_safety_refusals)
        for alan, deger, neden, sorun in (
                ('head_thickness_mm', 0.05, 'formed_head_sf_below_one', None),
                ('head_thickness_mm', None, 'head_sf_not_computable',
                 'missing'),
                ('head_thickness_mm', float('nan'), 'head_sf_not_computable',
                 'not_finite'),
                ('head_type', '<script>', 'head_sf_not_computable',
                 'unknown_head_type')):
            pt = copy.deepcopy(_pt(kartlar, tank_head_type='ellipsoidal_2_1'))
            pt['fuel_tank']['dimensions'][alan] = deger
            r = [x for x in tank_manufacturing_safety_refusals(pt)
                 if x['part'] == 'tank_head']
            assert [(x['reason'], x.get('head_input_problem')) for x in r] == [
                (neden, sorun)], alan
            assert 'script' not in str(sf_gate_body(r, 'Tank CAD package'))


# ---------------------------------------------------------------------------
# 5) CAD: STEP, STL, ağ — aynı eğri
# ---------------------------------------------------------------------------
def _step_girdisi(kart, agizlar=False):
    d = kart['dimensions']
    td = {k: d.get(k) for k in ('diameter', 'length', 'wall_thickness',
                                'volume', 'head_type', 'head_thickness_mm',
                                'overall_length_mm', 'profile_rz_mm')}
    if agizlar:
        td['ports'] = kart['ports']
    return td


class TestCad:
    @build123d_gerekli
    @pytest.mark.parametrize('tip', BASLIKLAR)
    def test_kutle_ve_zarf_gercek_katidan(self, kartlar, tip, tmp_path):
        """STEP geri okunur: kütle ≤ %0,1, zarf = yayımlanan toplam boy."""
        from build123d import import_step
        from hrma.export.step_export import generate_tank_step
        pt = _pt(kartlar, tank_head_type=tip)
        f = generate_tank_step({a: _step_girdisi(pt[a]) for a in TANKLAR},
                               out_dir=str(tmp_path))
        for ad in TANKLAR:
            kati = import_step(f[ad])
            s, d = pt[ad]['structural'], pt[ad]['dimensions']
            m_cad = kati.volume * 1e-9 * s['density_kg_m3']
            assert abs(m_cad / s['shell_mass_kg'] - 1.0) < 1e-5, (ad, m_cad)
            bb = kati.bounding_box()
            assert bb.size.X == pytest.approx(d['overall_length_mm'], abs=1e-3)
            assert bb.size.Y == pytest.approx(d['overall_diameter_mm'],
                                              abs=1e-3)

    @build123d_gerekli
    def test_farkli_etler(self, tmp_path):
        """Gövde ve başlık eti farklıyken basamaklı kabuk: kütle yine tutar."""
        from build123d import import_step
        from hrma.export.step_export import generate_tank_step
        for tg, tb in ((3.0, 8.0), (9.0, 4.0)):
            m = _meridyen('ellipsoidal_2_1', tg=tg, tb=tb)
            td = {'diameter': CAPA_D_MM, 'length': m.inner_length_m,
                  'wall_thickness': tg, 'head_type': 'ellipsoidal_2_1',
                  'head_thickness_mm': tb, 'volume': m.inner_volume_m3 / 1e6}
            f = generate_tank_step({'fuel_tank': td, 'oxidizer_tank': td},
                                   out_dir=str(tmp_path))
            assert import_step(f['fuel_tank']).volume == pytest.approx(
                _kabuk_kahini('ellipsoidal_2_1', CAPA_D_MM / 2,
                              m.cylinder_length_m, tg, tb), rel=1e-5)

    @build123d_gerekli
    def test_agizlar_ayri_kati_ve_delik(self, kartlar, tmp_path):
        from build123d import import_step
        from hrma.export.step_export import generate_tank_step
        pt = _pt(kartlar, tank_head_type='ellipsoidal_2_1')
        f = generate_tank_step(
            {a: _step_girdisi(pt[a], agizlar=True) for a in TANKLAR},
            out_dir=str(tmp_path))
        for ad in TANKLAR:
            cizilen = [p for p in pt[ad]['ports'] if p['drawn']]
            katilar = sorted(import_step(f[ad]).solids(),
                             key=lambda s: -s.volume)
            assert len(katilar) == 1 + len(cizilen)
            d = pt[ad]['dimensions']
            boy = (d['overall_length_mm']
                   + sum(p['length_mm'] for p in cizilen))
            bb = import_step(f[ad]).bounding_box()
            assert bb.size.X == pytest.approx(boy, abs=1e-3)
            eksik = (pt[ad]['structural']['shell_mass_kg']
                     / pt[ad]['structural']['density_kg_m3'] * 1e9
                     - katilar[0].volume)
            delik = sum(math.pi / 4 * p['inner_diameter_mm'] ** 2
                        * d['head_thickness_mm'] for p in cizilen)
            assert eksik == pytest.approx(delik, rel=0.01)

    @pytest.mark.parametrize('tip', BASLIKLAR)
    def test_stl_agi_ayni_kabuk(self, kartlar, tip):
        from hrma.export.cad_visualization import (
            tank_geometry_arguments, tank_shell_geometry_mm,
            tank_shell_mesh_mm)
        n = 30
        cokgen = n / (2 * math.pi) * math.sin(2 * math.pi / n)
        for ad in TANKLAR:
            d = _pt(kartlar, tank_head_type=tip)[ad]['dimensions']
            geo = tank_shell_geometry_mm(ad, **tank_geometry_arguments(d))
            ag = tank_shell_mesh_mm(geo, n)
            assert ag.is_watertight
            assert ag.volume / cokgen == pytest.approx(
                _kabuk_kahini(tip, d['diameter'] / 2, d['cylinder_length_mm'],
                              d['wall_thickness'], d['head_thickness_mm']),
                rel=1e-3)
            x = ag.bounds[:, 0]
            assert x[1] - x[0] == pytest.approx(d['overall_length_mm'],
                                                abs=1e-6)

    def test_celiskili_kart_reddedilir(self, kartlar):
        from hrma.export.cad_visualization import (
            tank_geometry_arguments, tank_shell_geometry_mm)
        d = _pt(kartlar, tank_head_type='ellipsoidal_2_1')['fuel_tank'][
            'dimensions']
        for alan, deger, soz in (
                ('volume', d['volume'] * 1.01, 'two different tanks'),
                ('overall_length_mm', d['overall_length_mm'] + 1.0,
                 'overall_length_mm'),
                ('head_thickness_mm', None, 'head_thickness_mm'),
                ('head_type', 'x', 'not a recognised head type')):
            with pytest.raises(ValueError, match=soz):
                tank_shell_geometry_mm('fuel_tank', **tank_geometry_arguments(
                    dict(d, **{alan: deger})))

    def test_baslik_tipi_hacimden_bulunur(self):
        """Başlık tipi yazmayan kartta çizilen başlık yayımlanan hacmi
        tutandır; elips ise başlık eti ayrıca istenir (uydurulmaz)."""
        from hrma.export.cad_visualization import tank_shell_geometry_mm
        m = _meridyen('ellipsoidal_2_1')
        with pytest.raises(ValueError, match='head_thickness_mm'):
            tank_shell_geometry_mm('fuel_tank', CAPA_D_MM, m.inner_length_m,
                                   3.0, volume_l=m.inner_volume_m3 / 1e6)
        duz = tank_shell_geometry_mm(
            'fuel_tank', CAPA_D_MM, CAPA_L_MM, 3.0,
            volume_l=math.pi / 4 * CAPA_D_MM ** 2 * CAPA_L_MM / 1e6)
        assert duz['head_type'] == 'flat'


# ---------------------------------------------------------------------------
# 6) N₂O tankının tamamen sıvıyla dolması
# ---------------------------------------------------------------------------
class TestTamDolma:
    def test_kart_sayisi(self):
        """Karar 22 Ara 20:43: 20 °C'de %85 dolu tank 29,8 °C'de dolar."""
        r = tmp.nitrous_tank_full_check(0.85, 293.15)
        assert r['liquid_full_temperature_k'] - 273.15 == pytest.approx(
            29.8, abs=0.1)
        assert [w['code'] for w in r['warnings']] == [
            'n2o_tank.max_temperature_not_given']
        t = tmp.nitrous_tank_full_check(0.85, 293.15, use_coolprop=False)
        assert t['liquid_full_temperature_k'] == pytest.approx(
            r['liquid_full_temperature_k'], abs=0.1)

    @pytest.mark.skipif(not kurulu_mu('CoolProp'),
                        reason='CoolProp kurulu değil (bağımsız kök yok)')
    @pytest.mark.parametrize('f,T0', [(0.85, 293.15), (0.7, 288.15),
                                      (0.95, 298.15)])
    def test_bagimsiz_kok(self, f, T0):
        from CoolProp.CoolProp import PropsSI
        from scipy.optimize import brentq

        def rho(T, q):
            return PropsSI('D', 'T', T, 'Q', q, 'N2O')
        ort = f * rho(T0, 0) + (1 - f) * rho(T0, 1)
        T = brentq(lambda t: rho(t, 0) - ort, T0, 309.4, xtol=1e-9)
        r = tmp.nitrous_tank_full_check(f, T0, T + 2.0)
        assert r['liquid_full_temperature_k'] == pytest.approx(T, abs=1e-4)
        assert r['status'] == 'rejected'
        w = r['warnings'][0]
        assert w['severity'] == 'critical'
        assert w['code'] == 'n2o_tank.liquid_full_below_max_temperature'
        assert r['pressure_at_max_temperature_bar'] > PropsSI(
            'P', 'T', T, 'Q', 0, 'N2O') / 1e5

    def test_guvenli_doluluk_sinirdir(self):
        """Yayımlanan en çok dolulukta tank tam o sıcaklıkta dolar."""
        r = tmp.nitrous_tank_full_check(0.85, 293.15, 303.15)
        f = r['max_fill_fraction_at_max_temperature']
        s = tmp.nitrous_tank_full_check(f, 293.15, 303.15)
        assert s['liquid_full_temperature_k'] == pytest.approx(303.15,
                                                               abs=1e-3)
        assert tmp.nitrous_tank_full_check(f - 0.02, 293.15, 303.15)[
            'warnings'] == []

    def test_az_dolu_tank_ve_girdi_kapisi(self):
        assert tmp.nitrous_tank_full_check(0.3, 293.15, 320.0)[
            'liquid_full_temperature_k'] is None
        for a in ((0.0, 293.15), (1.2, 293.15), (0.8, float('nan')),
                  (0.8, 293.15, 280.0)):
            with pytest.raises(ValueError):
                tmp.nitrous_tank_full_check(*a)
