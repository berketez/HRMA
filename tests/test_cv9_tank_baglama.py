"""CV-9 / A1 TANK BAŞLIĞI — bağlama bekçileri (tank kartının tüketicileri).

``tests/test_cv9_tank.py`` tek geometriyi ve motor kartını bekler; bu dosya o
kartı OKUYAN yerleri bekler: imalat paketi (ZIP), uçuş gövdesi, çalkantı
bağlantısı, OpenRocket hacim denetimi, hibrit N₂O tankı ve arayüz metinleri.
"""
import contextlib
import io
import json
import math
import os
import re
import zipfile

import pytest

from tests.bagimlilik_kapisi import kurulu_mu
from tests.test_example_projects import (
    ENDPOINTS, HEADERS, calculate_payload, load_example_doc)

TANKLAR = ('oxidizer_tank', 'fuel_tank')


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
def kos(client):
    onbellek = {}

    def al(tur, **degisim):
        k = (tur, repr(sorted(degisim.items())))
        if k not in onbellek:
            f = dict(load_example_doc(tur)['inputs']['fields'])
            f.update(degisim)
            r = _sessiz(client.post, ENDPOINTS[tur],
                        json=calculate_payload(tur, f), headers=HEADERS)
            assert r.status_code == 200, r.get_data(as_text=True)[:300]
            onbellek[k] = r.get_json()
        return onbellek[k]
    return al


@pytest.fixture(scope='module')
def sivi(kos):
    return kos('liquid', max_burn_duration=30)


@pytest.fixture(scope='module')
def hibrit(kos):
    return kos('hybrid')


# ---------------------------------------------------------------------------
# 1) Varsayılan başlık ve imalat paketi
# ---------------------------------------------------------------------------
def test_varsayilan_baslik_elips(sivi, hibrit):
    for ad in TANKLAR:
        d = sivi['propellant_tanks'][ad]['dimensions']
        assert d['head_type'] == 'ellipsoidal_2_1'
        assert 'default' in d['head_type_source']
    assert hibrit['motor']['oxidizer_tank_slosh']['head_type'] == (
        'ellipsoidal_2_1')


def _paket(client, pt):
    r = _sessiz(client.post, '/export_tank_cad', json={'tank_data': pt},
                headers=HEADERS)
    assert r.status_code == 200, r.get_data(as_text=True)[:400]
    return zipfile.ZipFile(io.BytesIO(r.data))


def test_paketteki_stl_ve_cizim_karttaki_tank(client, sivi):
    pt = sivi['propellant_tanks']
    z = _paket(client, pt)
    cizim = json.loads(z.read('engineering_drawings.json'))
    for ad in TANKLAR:
        d = pt[ad]['dimensions']
        x = [float(m.group(1)) for m in re.finditer(
            r'vertex (\S+) \S+ \S+', z.read(f'{ad}.stl').decode())]
        # 3.1.0 (Y9): STL de STEP gibi ağız borularını taşır; zarf tankın boyu +
        # çizilen boruların boyudur.
        boru = sum(p['length_mm'] for p in pt[ad]['ports'] if p['drawn'])
        assert boru > 0 and max(x) - min(x) == pytest.approx(
            d['overall_length_mm'] + boru, abs=1e-3)
        o = cizim['dimensions'][ad]
        assert o['overall_length'] == pytest.approx(d['overall_length_mm'])
        assert o['head_type'] == 'ellipsoidal_2_1'
        assert 'flat heads' not in o['heads']
        g = json.loads(z.read(f'{ad}_geometry.json'))['cad_instructions']
        assert g['step1_half_section']['barrel_length_mm'] == pytest.approx(
            d['cylinder_length_mm'])
        assert 'step2_inner_cylinder' not in g


@pytest.mark.skipif(not kurulu_mu('build123d'),
                    reason='build123d kurulu değil (gerçek katı üretilemez)')
def test_paketteki_step_agizli_ve_kutle_tutar(client, sivi, tmp_path):
    from build123d import import_step
    pt = sivi['propellant_tanks']
    z = _paket(client, pt)
    assert 'STEP_NOT_AVAILABLE.txt' not in z.namelist()
    for ad in TANKLAR:
        z.extract(f'{ad}.step', tmp_path)
        katilar = sorted(import_step(str(tmp_path / f'{ad}.step')).solids(),
                         key=lambda s: -s.volume)
        cizilen = [p for p in pt[ad]['ports'] if p['drawn']]
        assert len(katilar) == 1 + len(cizilen)
        s = pt[ad]['structural']
        delik = sum(math.pi / 4 * p['inner_diameter_mm'] ** 2
                    * pt[ad]['dimensions']['head_thickness_mm']
                    for p in cizilen)
        m = (katilar[0].volume + delik) * 1e-9 * s['density_kg_m3']
        assert abs(m / s['shell_mass_kg'] - 1.0) < 1e-3


# ---------------------------------------------------------------------------
# 2) Uçuş gövdesi, ağırlık merkezi, çalkantı, OpenRocket
# ---------------------------------------------------------------------------
def test_govde_tankin_dis_boyunu_tasir(sivi):
    from hrma.analysis import flight_vehicle as fv
    v = fv.normalize('liquid', sivi)
    pt = sivi['propellant_tanks']
    yigin = fv.tank_stack(v['propellant_tanks'], v['engine_length_m'])
    dis = sum(pt[a]['dimensions']['overall_length_mm'] for a in TANKLAR) / 1e3
    assert yigin['length_m'] - v['engine_length_m'] == pytest.approx(dis,
                                                                     rel=1e-9)
    for t in v['propellant_tanks']:
        assert t['head_type'] == 'ellipsoidal_2_1'
        assert t['inner_profile_rz_m'][-1][1] == pytest.approx(t['length_m'])


def test_calkanti_tablosu_kartin_profili(sivi):
    from hrma.analysis import slosh_motor_baglanti as smb, slosh_tablo
    r = smb.slosh_tanklari('liquid', sivi, arac_duzeni={
        'ardisik': {}, 'govde_boyu_m': 6.0, 'burun_boyu_m': 0.5})
    pt = sivi['propellant_tanks']
    assert len(r['tanklar']) == 2, r
    for t, ad in zip(r['slosh_tanks'], TANKLAR):
        v = t['tablo'].sozluk()
        assert v['geometri']['tur'] == slosh_tablo.GEOMETRI_PROFIL
        assert v['geometri']['V_ic_m3'] * 1e3 == pytest.approx(
            pt[ad]['dimensions']['volume'], rel=1e-4)
        satir = next(s for s in v['satirlar'] if s['doluluk'] == 0.95)
        f1 = math.sqrt(satir['kappa1_1m'] * 9.80665) / (2 * math.pi)
        assert pt[ad]['slosh']['f1_hz'] == pytest.approx(f1, rel=1e-12)
        assert satir['h_m'] == pytest.approx(
            pt[ad]['slosh']['tank_profile']['fill_height_m'], rel=1e-9)


def test_olcekli_tablo_tam_cozucuyle_ayni(sivi):
    """Biçimden ölçeklenen satır = aynı tankın doğrudan sonlu eleman satırı."""
    from hrma.analysis import flight_vehicle as fv
    from hrma.analysis import slosh_fem_axisym as se
    from hrma.analysis import tank_mass_properties as tmp
    t = fv.normalize('liquid', sivi)['propellant_tanks'][0]
    p = tmp.profil_dogrula(t['inner_profile_rz_m'])
    for dolu in (0.05, 0.5, 0.95):
        k = tmp.kutle_ozellikleri(p, 1141.0, [dolu])
        a = se.se_satiri(p, k['satirlar'][0], k['geometri'], 1141.0)
        b = tmp.scaled_slosh_row(p, k['satirlar'][0])
        for ad in ('kappa1_1m', 'm1_oran', 'z1_m', 'z_aski_m', 'z0_m',
                   'Gamma1', 'kappa2_1m', 'm2_oran', 'z2_m'):
            assert b[ad] == pytest.approx(a[ad], rel=1e-8, abs=1e-10), ad


def test_sonum_yuk_ve_perde_baslikli_tankta_calisir(sivi):
    """Başlık gelince perde önerisi, çeper sönümü ve yükler KAYBOLMAZ: hepsi
    silindirik gövdenin bağıntısıyla; yüzeyi başlıkta olan satır yük vermez."""
    from hrma.analysis import calkanti_arayuz as ca
    from hrma.analysis import slosh_motor_baglanti as smb
    from hrma.analysis.tank_mass_properties import (barrel_of_motor_tank,
                                                    equivalent_depth_m)
    r = smb.slosh_tanklari('liquid', sivi, arac_duzeni={
        'ardisik': {}, 'govde_boyu_m': 6.0, 'burun_boyu_m': 0.5})
    for t, rap in zip(r['slosh_tanks'], r['tanklar']):
        tab = t['tablo']
        z_a, z_b = barrel_of_motor_tank(tab.geometri)
        R = tab.geometri['R_ref_m']
        assert z_a == pytest.approx(R / 2)
        assert tab.geometri['H_ic_m'] - z_b == pytest.approx(R / 2)
        y = ca.yukler(tab, 9.80665)
        assert y['durum'] == 'HESAPLANDI'
        for d in y['doluluk']:
            assert z_a <= tab.ara(d)['h_m'] <= z_b
        assert 0.95 not in y['doluluk'] and 0.5 in y['doluluk']
        i = y['doluluk'].index(0.5)
        s = tab.ara(0.5)
        # Durgun taban basıncı gerçek derinlikten: ρ·g·h + dinamik pay.
        p = y['duzeyler']['dogrusal_sinir']['p_taban_Pa'][i]
        statik = tab.sivi['rho_kg_m3'] * 9.80665 * s['h_m']
        assert statik <= p < 1.2 * statik
        assert equivalent_depth_m(tab.geometri, 0.5) == pytest.approx(
            s['h_m'] - R / 6, rel=1e-3)
        b = ca.bafl_onerisi(tab, rap['yuklu_doluluk'])
        assert b['durum'] == 'HESAPLANDI'
    # Yüklenen geometri bu kapıdan geçmez (davranışı değişmedi).
    assert barrel_of_motor_tank(dict(tab.geometri,
                                     kaynak='kullanıcı girdisi')) is None


def test_openrocket_hacim_denetimi_basligi_sayar(sivi):
    from hrma.export.openrocket_integration import OpenRocketExporter as O
    v, kunye = O._declared_propellant_volume_m3(sivi)
    assert v == pytest.approx(
        sivi['propellant_tanks']['system_summary']['total_volume'] / 1e3)
    fark = float(re.search(r'relative difference (\S+?)\)', kunye).group(1))
    assert fark < 1e-9


# ---------------------------------------------------------------------------
# 3) Hibrit N₂O tankı: aynı kural + tam dolma uyarısı
# ---------------------------------------------------------------------------
class TestHibritTank:
    def test_ayni_kural(self, hibrit):
        from hrma.data.materials_db import get_material
        from hrma.engines import hybrid_rocket_engine as h
        from hrma.engines import liquid_rocket_engine as l
        assert h.OX_TANK_WALL_MIN_THICKNESS_M == l.TANK_WALL_MIN_THICKNESS_M
        s = hibrit['motor']['oxidizer_tank_slosh']
        p = hibrit['motor']['oxidizer_tank_pressure_vessel']
        d, pv = p['dimensions'], p['pressure_vessel']
        R = s['tank_diameter_m'] / 2
        Ls = s['tank_cylinder_length_m']
        assert s['tank_volume_m3'] == pytest.approx(
            math.pi * R ** 2 * (Ls + 2 * (2 / 3) * (R / 2)), rel=1e-12)
        assert s['tank_length_m'] == pytest.approx(Ls + R, rel=1e-12)
        assert d['overall_length_mm'] == pytest.approx(
            (Ls + R) * 1e3 + 2 * d['head_thickness_mm'], rel=1e-12)
        assert min(d['wall_thickness'], d['head_thickness_mm']) >= 3.0
        assert pv['status'] == 'PASS' and pv['head_type'] == s['head_type']
        t = d['wall_thickness'] / 1e3
        tb = d['head_thickness_mm'] / 1e3
        # Kabuk kütlesi: ince kabukta A·t + M·t² (M bağımsız: ∫H dA).
        from scipy.integrate import quad
        b = R / 2

        def ds(f):
            return math.hypot(R * math.sin(f), b * math.cos(f))

        def H2(f):                       # κ1 + κ2 = 2H
            w = ds(f)
            return R * b / w ** 3 + b / (R * w)
        A = 2 * quad(lambda f: 2 * math.pi * R * math.cos(f) * ds(f), 0,
                     math.pi / 2)[0]
        M = quad(lambda f: 2 * math.pi * R * math.cos(f) * ds(f) * H2(f), 0,
                 math.pi / 2)[0]
        V = (math.pi * ((R + t) ** 2 - R ** 2) * Ls + A * tb + M * tb ** 2
             + 4 / 3 * math.pi * tb ** 3)
        rho = get_material(p['material'])['density']
        assert p['shell_mass_kg'] == pytest.approx(V * rho, rel=1e-6)

    def test_silindirik_bolgede_f1_silindirle_ayni(self, hibrit):
        """%85 dolulukta yüzey gövdededir: sayısal çözüm silindir formülünü
        geri verir (iki bağımsız yol)."""
        s = hibrit['motor']['oxidizer_tank_slosh']['slosh']
        assert s['tank_profile']['free_surface_region'] == 'barrel'
        assert s['f1_hz'] == pytest.approx(
            s['equivalent_cylinder']['f1_hz'], rel=1e-4)

    def test_tam_dolma_uyarisi(self, kos, hibrit):
        b = hibrit['motor']['oxidizer_tank_fill_check']
        assert b['liquid_full_temperature_k'] - 273.15 == pytest.approx(
            29.8, abs=0.4)
        kod = [w['code'] for w in hibrit['motor']['warnings']
               if isinstance(w, dict)]
        assert 'warn.hybrid.n2o_tank_max_temperature_not_given' in kod
        r = kos('hybrid', max_tank_temperature_k=313.15)['motor']
        b = r['oxidizer_tank_fill_check']
        assert b['status'] == 'rejected'
        w = next(x for x in r['warnings'] if isinstance(x, dict)
                 and x['code'] == 'warn.hybrid.n2o_tank_liquid_full')
        assert w['severity'] == 'critical'
        # Kap ısınmış hâlin basıncında boyutlanır.
        assert r['oxidizer_tank_pressure_vessel']['meop_bar'] == (
            pytest.approx(b['pressure_at_max_temperature_bar']))
        assert (r['oxidizer_tank_pressure_vessel']['pressure_vessel'][
            'wall_thickness_used_mm'] > hibrit['motor'][
            'oxidizer_tank_pressure_vessel']['pressure_vessel'][
            'wall_thickness_used_mm'])

    def test_serin_tankta_uyari_yok(self, kos):
        r = kos('hybrid', max_tank_temperature_k=298.15)['motor']
        assert r['oxidizer_tank_fill_check']['warnings'] == []
        assert not [w for w in r['warnings'] if isinstance(w, dict)
                    and 'n2o_tank' in w['code']]

    @pytest.mark.parametrize('tip', ['hemispherical', 'flat'])
    def test_kullanici_basligi(self, kos, tip):
        r = kos('hybrid', tank_head_type=tip)['motor']
        assert r['oxidizer_tank_slosh']['head_type'] == tip
        pv = r['oxidizer_tank_pressure_vessel']['pressure_vessel']
        assert pv['head_type'] == tip and pv['status'] == 'PASS'


# ---------------------------------------------------------------------------
# 4) Arayüz: metinler ve form alanları
# ---------------------------------------------------------------------------
def test_metinler_iki_dilde_ayni_yer_tutucularla():
    from tests.test_i18n_common import dict_block
    en, tr = dict_block('en'), dict_block('tr')
    for k in ('warn.hybrid.n2o_tank_liquid_full',
              'warn.hybrid.n2o_tank_max_temperature_not_given',
              'out.export.sfGate.reason.formed_head_sf_below_one'):
        assert en[k] != tr[k]
        assert (set(re.findall(r'\{(\w+)\}', en[k]))
                == set(re.findall(r'\{(\w+)\}', tr[k]))), k


def test_form_alanlari_iki_sayfada(client):
    s = client.get('/liquid').get_data(as_text=True)
    assert 'id="tank_head_type"' in s
    h = client.get('/hybrid').get_data(as_text=True)
    assert 'id="tank_head_type"' in h and 'id="max_tank_temperature_k"' in h
