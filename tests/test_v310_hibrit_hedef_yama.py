"""V310 T4 yamaları 01–05: hedefin kaynağı sekmede ve ekranlarda, flanşın
ikincil gerilme sınırı sürekli basınçla."""
import pathlib

import pytest

from hrma.app import app

KOK = pathlib.Path(__file__).resolve().parents[1]
SEKME = {'motor_type': 'hybrid', 'chamber_pressure': 30.0,
         'chamber_diameter': 0.12, 'chamber_length': 0.8,
         'throat_diameter': 0.03, 'material': 'steel_4130', 'thrust': 3000.0}


@pytest.mark.parametrize('ek,hedef,kaynak', [
    ({}, 2.5, 'hrma_default'), ({'safety_factor': 4.0}, 4.0, 'user_supplied')])
def test_structural_tab_names_the_source_of_the_target(ek, hedef, kaynak):
    r = app.test_client().post('/analyze_structural_safety',
                               json=dict(SEKME, **ek))
    assert r.status_code == 200, r.get_json()
    j = r.get_json()
    j = j if 'chamber_analysis' in j else next(
        v for v in j.values() if isinstance(v, dict) and 'chamber_analysis' in v)
    assert j['chamber_analysis']['design_safety_factor_target'] == hedef
    assert f'"design_safety_factor_source":"{kaynak}"' in r.get_data(
        as_text=True).replace(' ', '')


def test_design_space_screen_opens_with_the_same_target():
    y = app.test_client().get('/api/tasarim-uzayi/secenekler').get_json()
    assert y['safety_factor_default'] == 2.5


def test_texts_no_longer_promise_the_material_default():
    js = (KOK / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    for kod in ('safety_factor_invalid', 'safety_factor_out_of_range'):
        metin = [s for s in js.split('\n') if f"'warn.hybrid.{kod}'" in s]
        assert len(metin) == 2
        assert all('{default_value}' in s for s in metin)
        assert not any('material default' in s or 'malzeme varsayılanı' in s
                       for s in metin)


def test_restraint_limit_does_not_depend_on_the_target():
    """Aynı boru, aynı flanş, aynı yükler: ``3 S_m`` sınırının gerilmesi
    hedefle değişmez. Elle: sürekli basınçta (5 MPa) membran + dönme +
    engellenme; moment basınçla doğru orantılı küçülür. Açılış darbesi 20 MPa
    hedefe bölünüp ilk iki sınıra girmeye devam eder."""
    from hrma.analysis import part_flange_joint as f
    from hrma.data.materials_db import get_material
    mal = get_material('aluminum_6061')
    kabuk = {'r_bore': 44.0, 'wall': 2.0, 'load_wall': 2.0, 'r_outer': 46.0,
             'yield': mal['yield_strength'] / 1e6, 'props': mal}
    geo = {'hole_d': 9.0, 'bolt_circle_d': 116.0, 'outer_r': 70.0,
           'seal_d': 98.0}
    surekli, koc, toplam, eski = 5.0, 20.0, [], []
    for sf in (1.5, 2.0, 2.5, 4.0):
        p = max(surekli, koc / sf)
        r = f._flange_thickness(p, sf, kabuk, geo, 20.0, surekli)
        elle = f.case_wall_junction_stress(
            surekli, 44.0, 2.0, mal['elastic_modulus'] / 1e6,
            mal.get('poisson_ratio') or 0.3,
            r['moment_n_mm_per_mm'] * surekli / p, 58.0,
            (70.0 - 46.0 - 9.0) * r['thickness_mm'] ** 3 / 12.0)
        assert r['junction']['total_mpa'] == pytest.approx(
            elle['total_mpa'], rel=1e-9)
        toplam.append(r['junction']['total_mpa'])
        eski.append(f._flange_thickness(p, sf, kabuk, geo, 20.0))
    assert toplam == pytest.approx([toplam[-1]] * 4, rel=1e-9)
    # Eski kıyas (sürekli basınç verilmeden): düşük hedefte flanş yok.
    assert eski[0] is None and eski[-1] is not None
