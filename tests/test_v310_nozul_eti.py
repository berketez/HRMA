"""Hibrit ve katıda nozul gövdesinin eti TEK sayıdır (3.1.0, T27).

Et, tam motor montajının çizdiği ve tarttığı gövdenindir (H10 / S09). Gerilme
kuralının istediği et ayrı adla durur. Beklentiler elle kurulur: boğaz kuralı
t = SCF·p·r·SF/σ_y (ince cidar çevresel gerilme x yığılma) ve kalın cidar
(Lamé) + eksenel yük; hiçbiri programın çıktısından kopyalanmadı.

Kanıt: ``docs/scofield/raw/OH/V310/bit-nozul-eti/``.
"""

import json
import math
from pathlib import Path

import pytest

from hrma.export.nozzle_body import (
    DRAWN_BASIS, drawn_nozzle_body, housing_safety_factor, is_drawn)

KOK = Path(__file__).resolve().parents[1]
HIBRIT = dict(motor_name='E', fuel_type='htpb', oxidizer_type='n2o',
              thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
              include_plots=False)
#: Yığılma katsayısı: konik nozulda 2,0, çanda 1,5 (beyan edilen kabul,
#: ``structural_analysis.nozzle_throat_wall_sizing``).
SCF = {'conical': 2.0, 'bell': 1.5, 'parabolic': 1.5}


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def yanitlar(istemci):
    from hrma.analysis import flight_vehicle as fv
    doc = json.loads((KOK / 'examples' / 'Example Solid KNDX BATES 75mm.hrma')
                     .read_text(encoding='utf-8'))
    out = {}
    for tur, uc, g in (
            ('hybrid', '/calculate', HIBRIT),
            ('solid', '/calculate_solid',
             fv.page_payload('solid', doc['inputs']['fields']))):
        r = istemci.post(uc, json=g)
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        out[tur] = r.get_json()
    return out


def _motor(yanitlar, tur):
    j = yanitlar[tur]
    m = j.get('motor') if isinstance(j.get('motor'), dict) else j
    return dict(m, design_summary=j.get('design_summary')
                or m.get('design_summary'))


@pytest.fixture(scope='module')
def planlar(yanitlar):
    from hrma.export.assembly_full import size_full_motor
    return {t: size_full_motor(_motor(yanitlar, t), t)
            for t in ('hybrid', 'solid')}


def _govde(plan, tur):
    pid = {'hybrid': 'H10', 'solid': 'S09'}[tur]
    return next(p for p in plan['parts'] if p['id'] == pid)


def _elle_katsayi(m, plan, tur):
    """Çizilen etin emniyeti: iki kural, elle."""
    from hrma.data.materials_db import get_material_safe
    g, h = _govde(plan, tur), plan['checks'][_govde(plan, tur)['id']]
    t = g['dims']['wall_thickness_mm']['value']
    r = g['dims']['largest_pocket_diameter_mm']['value'] / 2.0
    r_t = g['dims']['throat_diameter_mm']['value'] / 2.0
    p = h['design_pressure_bar'] / 10.0                      # MPa
    sy = get_material_safe(g['material']['key'])[0]['yield_strength'] / 1e6
    tip = m.get('nozzle_type') or 'conical'
    kural = sy / (SCF[tip] * p * r / t)
    ro = r + t
    f = ro ** 2 - r ** 2
    s1, s2, s3 = (p * (ro ** 2 + r ** 2) / f, p * (r ** 2 - r_t ** 2) / f, -p)
    vm = math.sqrt(((s1 - s2) ** 2 + (s2 - s3) ** 2 + (s3 - s1) ** 2) / 2.0)
    return kural, h['yield_MPa'] / vm, SCF[tip] * p * r * h['target'] / sy


# --- kayıt (yama istemez) ---------------------------------------------------
def test_emniyet_iki_kuralin_kucugudur():
    c = {'target': 2.5, 'wall_mm': 7.5, 'rule_wall_mm': 3.75,
         'safety_factor': 9.0}
    assert housing_safety_factor(c) == pytest.approx(5.0, rel=1e-12)
    assert housing_safety_factor(dict(c, safety_factor=4.0)) == 4.0
    # Sayılardan biri yoksa emniyet yazılmaz.
    assert housing_safety_factor(dict(c, rule_wall_mm=None)) is None


def test_plandan_okunan_govde_elle_hesapla_ayni(yanitlar, planlar):
    for tur, plan in planlar.items():
        m = _motor(yanitlar, tur)
        b = drawn_nozzle_body(plan, tur)
        kural, lame, gerek = _elle_katsayi(m, plan, tur)
        assert b['thickness_mm'] == \
            _govde(plan, tur)['dims']['wall_thickness_mm']['value']
        assert b['safety_factor'] == pytest.approx(min(kural, lame), rel=1e-9)
        assert b['required_thickness_mm'] == pytest.approx(gerek, rel=1e-9)
        assert b['required_thickness_mm'] < b['thickness_mm']


def test_govde_cizilemezse_kayit_yok():
    assert drawn_nozzle_body({'parts': [], 'checks': {}}, 'hybrid') is None
    assert drawn_nozzle_body({'parts': [], 'checks': {}}, 'liquid') is None
    assert is_drawn({'wall_thickness': 2.0}) is None and is_drawn(None) is None


def test_nozulun_imalat_tabani_hazneninkidir(monkeypatch):
    """Tek sabit: hazne tabanı değişince nozulunki de değişir."""
    from hrma.engines import hybrid_rocket_engine as hre
    from hrma.engines.nozzle_design import NozzleDesigner
    taban = hre.WALL_THICKNESS_SIZED_MIN_M
    assert taban == 0.002
    # 1 bar, 1 cm² boğaz: gerilme kuralı mikronlar ister, taban yönetir.
    et = NozzleDesigner().design_nozzle(
        1e-4, 4.0, 1.0, 1.01325, 'conical')['geometry']['wall_thickness']
    assert et == pytest.approx(2.0, rel=1e-12)
    monkeypatch.setattr(hre, 'WALL_THICKNESS_SIZED_MIN_M', 0.003)
    et = NozzleDesigner().design_nozzle(
        1e-4, 4.0, 1.0, 1.01325, 'conical')['geometry']['wall_thickness']
    assert et == pytest.approx(3.0, rel=1e-12)


# --- yanıt (yama 01 ve 03) --------------------------------------------------
@pytest.mark.parametrize('tur', ['hybrid', 'solid'])
def test_yanittaki_et_cizilen_govdenindir(yanitlar, planlar, tur):
    m, plan = _motor(yanitlar, tur), planlar[tur]
    ng = m['nozzle_geometry']
    y = ng['nozzle_construction']
    t = _govde(plan, tur)['dims']['wall_thickness_mm']['value']
    assert y['housing']['thickness_mm'] == t == ng['wall_thickness']
    assert y['drawn']['thickness_mm'] == t
    assert ng['wall_thickness_basis'] == DRAWN_BASIS
    kural, lame, gerek = _elle_katsayi(m, plan, tur)
    assert y['housing']['required_thickness_mm'] == \
        pytest.approx(gerek, rel=1e-9)
    assert y['housing']['safety_factor'] == \
        pytest.approx(min(kural, lame), rel=1e-9)
    # Boğaz eki kendi etiyle, ayrı satırda.
    ek = next(p for p in plan['parts'] if p['id'].split('-')[0]
              == {'hybrid': 'H11', 'solid': 'S10'}[tur])
    assert y['drawn']['insert']['thickness_mm'] == \
        ek['dims']['thickness_mm']['value']


def test_parca_karti_yanitla_ayni_emniyeti_yazar(yanitlar, planlar):
    for tur, plan in planlar.items():
        g = _govde(plan, tur)
        assert g['safety']['safety_factor'] == pytest.approx(
            _motor(yanitlar, tur)['nozzle_geometry']['nozzle_construction'][
                'housing']['safety_factor'], rel=1e-12)


def test_yapisal_blok_ve_ozet_cizilen_govdeyi_yazar(yanitlar, planlar):
    m, plan = _motor(yanitlar, 'hybrid'), planlar['hybrid']
    s = m['structural_analysis']
    kural, lame, gerek = _elle_katsayi(m, plan, 'hybrid')
    a = s['nozzle_analysis']
    assert a['throat_thickness_used_mm'] == pytest.approx(
        _govde(plan, 'hybrid')['dims']['wall_thickness_mm']['value'],
        rel=1e-12)
    assert a['safety_factor'] == pytest.approx(min(kural, lame), rel=1e-9)
    assert a['design_safety_factor_target'] == 2.5
    assert a['required_throat_thickness'] == pytest.approx(gerek, rel=1e-9)
    assert a['yield_strength_used_MPa'] / a['throat_stress'] == \
        pytest.approx(a['safety_factor'], rel=1e-9)
    o = s['safety_analysis']
    assert o['safety_factors']['nozzle'] == a['safety_factor']
    assert o['minimum_safety_factor'] == min(o['safety_factors'].values())


@pytest.mark.parametrize('tur', ['hybrid', 'solid'])
def test_cad_parcasi_ve_isil_analiz_ayni_eti_kullanir(yanitlar, planlar, tur):
    import numpy as np
    from hrma.export.cad_visualization import (
        manufacturing_safety_refusals, nozzle_wall_profile)
    from hrma.export.motor_geometry import normalise_export_geometry
    from hrma.fea.nozzle_wall import drawn_nozzle_wall
    m = _motor(yanitlar, tur)
    t = _govde(planlar[tur], tur)['dims']['wall_thickness_mm']['value']
    govde = (m['motor_geometry'] if tur == 'solid'
             else normalise_export_geometry(m)[0])
    p = nozzle_wall_profile(govde, unit='mm')
    assert p['wall'] == pytest.approx(t, rel=1e-12)
    assert 'sized to' not in p['wall_design']['source']
    w, neden = drawn_nozzle_wall(m, tur, np.asarray(p['inner']) / 1000.0)
    assert neden is None
    assert w['wall_m'] * 1e3 == pytest.approx(t, rel=1e-12)
    assert w['thermal_wall_m'] * 1e3 == pytest.approx(t, rel=1e-12)
    # İmalat kapısı nozul yüzünden dışa aktarımı reddetmez.
    assert not [v for v in manufacturing_safety_refusals(govde)
                if 'nozzle' in str(v)]


def test_isil_hesap_cizilen_ekten_kalin_cidara_guvenmez(yanitlar):
    """Küçük motorda grafit ek, metal gövdeden incedir (ölçüldü: 300 N katıda
    4,93 ⟷ 7,50 mm). Isıl hesap 7,50 mm grafit saysaydı gerçekten serin
    çıkardı; ekin etini alır. Yapısal ağ gövdenin etinde kalır."""
    import copy
    import numpy as np
    from hrma.export.cad_visualization import nozzle_wall_profile
    from hrma.fea.nozzle_wall import drawn_nozzle_wall
    m = copy.deepcopy(_motor(yanitlar, 'solid'))
    m['nozzle_geometry']['nozzle_construction']['drawn']['insert'][
        'thickness_mm'] = 4.0
    ic = nozzle_wall_profile(m['motor_geometry'], unit='m')['inner']
    w, neden = drawn_nozzle_wall(m, 'solid', np.asarray(ic))
    assert neden is None
    assert w['thermal_wall_m'] == pytest.approx(0.004, rel=1e-12)
    assert w['one_piece_wall_m'] == w['wall_m'] == pytest.approx(
        m['nozzle_geometry']['wall_thickness'] / 1000.0, rel=1e-12)


@pytest.mark.parametrize('tur', ['hybrid', 'solid'])
def test_tek_parca_kati_govdenin_malzemesiyle_tartilir(yanitlar, planlar, tur):
    """Tek parça katı = gövdenin eti, gaz konturu boyunca, gövdenin
    malzemesi. Hacim elle: eğik kenarda halka alanının tam integrali."""
    from hrma.data.materials_db import get_material_safe
    from hrma.export.cad_visualization import (
        MotorCADDesigner, nozzle_insert_housing_declaration,
        nozzle_wall_profile)
    from hrma.export.motor_geometry import normalise_export_geometry
    m, g = _motor(yanitlar, tur), _govde(planlar[tur], tur)
    md = (m['motor_geometry'] if tur == 'solid'
          else normalise_export_geometry(m)[0])
    t = g['dims']['wall_thickness_mm']['value']
    rho = get_material_safe(g['material']['key'])[0]['density']
    ic = nozzle_wall_profile(md, unit='mm')['inner']
    hacim = sum(math.pi * (t * (r0 + r1) + t * t) * abs(z1 - z0)
                for (z0, r0), (z1, r1) in zip(ic, ic[1:])) * 1e-9
    b = nozzle_insert_housing_declaration(md)
    assert b['density_kg_m3'] == rho
    assert b['components']['drawn_volume_m3'] == pytest.approx(hacim, rel=1e-9)
    kutle = MotorCADDesigner()._estimate_component_mass('nozzle', md)
    assert kutle == pytest.approx(hacim * rho, rel=1e-9)
    if tur == 'hybrid':
        assert m['nozzle_geometry']['single_shell_mass_kg'] == \
            pytest.approx(kutle, rel=1e-9)


def test_katinin_kutle_kunyesi_govdenin_etini_yazar(yanitlar, planlar):
    k = yanitlar['solid']['design_summary']['masses']['inert_breakdown'][
        'nozzle_basis']
    assert k['wall_thickness_mm'] == _govde(planlar['solid'], 'solid')[
        'dims']['wall_thickness_mm']['value']


def test_ekran_sozleri_iki_dilde():
    """Sonuç ekranı ve analiz kartları gövde, ek ve gereken eti adıyla
    yazar; sözlük iki dilde de doludur."""
    js = KOK / 'hrma' / 'static' / 'ui'
    ui = (js / 'i18n' / 'i18n_ui.js').read_text(encoding='utf-8')
    for k in ('govde', 'contaVar', 'gerek', 'emniyet', 'emniyetVar', 'ek'):
        assert ui.count(f"'ui.ng.{k}':") == 2
    an = (js / 'i18n' / 'i18n_ui_analiz.js').read_text(encoding='utf-8')
    for k in ('ui.az.isi.ngParca', 'ui.az.yap.ngGerek'):
        assert an.count(f'"{k}":') == 2
    for d in ('hibrit/bolumler.js', 'kati/sonuc.js'):
        assert 'nozulSatirlari(' in (js / 'js' / d).read_text(encoding='utf-8')
    assert 'nozulParcaNotu(' in (js / 'js' / 'analiz' / 'isil.js').read_text(
        encoding='utf-8')


@pytest.mark.parametrize('tur', ['hybrid', 'solid'])
def test_indirilen_dosyalar_govdeyi_kendi_metaliyle_yazar(yanitlar, tur):
    """Basınç taşıyan gövde boğaz ekinin malzemesiyle (grafit) yazılmaz.

    26 Ara 2026: STEP/STL paketinin parça listesi ve teknik resim 7,5 mm'lik
    çelik gövdeyi grafit gösteriyordu (katı 0,179 kg, doğrusu 0,779 kg)."""
    from hrma.data.materials_db import get_material_safe
    from hrma.export.cad_visualization import _drawn_nozzle_material
    from hrma.export.drawing_generator import _nozzle_material_rows
    from hrma.export.motor_assembly import build_plan
    m = _motor(yanitlar, tur)
    geo = m.get('nozzle_geometry') or m['motor_geometry']['nozzle_geometry']
    secim = (m.get('nozzle_material')
             or m['motor_geometry'].get('nozzle_material'))
    govde = geo['nozzle_construction']['housing']
    assert is_drawn(geo) and govde['material_key'] != secim == 'graphite'
    parca = _govde(build_plan(m, tur), tur)
    assert parca['material']['key'] == govde['material_key']
    assert _drawn_nozzle_material(m) == govde['material_key']
    satir = dict(_nozzle_material_rows(m))
    assert satir == {'Nozzle body material': get_material_safe(
                         govde['material_key'])[0]['name'],
                     'Throat insert material': 'graphite'}
    # eti gövdenin olmayan nozulda kullanıcının seçimi yazar
    assert _nozzle_material_rows({'nozzle_material': 'graphite'}) == [
        ('Nozzle material', 'graphite')]
