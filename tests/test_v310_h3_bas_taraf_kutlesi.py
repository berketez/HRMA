"""H3 + Y7: CAD'in çizip tarttığı baş taraf motorun kuru kütlesindedir; tartılamazsa toplam alt sınırdır.

Bulgu: örnek sıvıda motor 53,4 kg yazıyordu; aynı motorun montajı plaka, kubbe, flanş ve cıvatalarda
14,9 kg daha tartıyordu. Beklenti parçaların kendi hacminden kurulur, bugünkü toplamdan değil.
"""
import json
import math
from pathlib import Path

import pytest

GOVDE = json.loads((Path(__file__).resolve().parents[1] / 'hrma' / 'olcum' / 'govdeler.json').read_text('utf-8'))['liquid']


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def ornek(istemci):
    return istemci.post('/calculate_liquid', json=GOVDE).get_json()


def _donel_hacim(p):
    """Köşe listesinden dönel gövde hacmi (kesik koni toplamı) [mm³]."""
    return abs(sum((b[0] - a[0]) * (a[1] ** 2 + a[1] * b[1] + b[1] ** 2) * math.pi / 3 for a, b in zip(p, p[1:] + p[:1])))


def test_bas_taraf_elle_hacimden(ornek):
    """Baş flanşı ve kubbe flanşı elle (IN718, 8220 kg/m³, 12 adet Ø17,5 delik); toplam parçaların toplamı."""
    from hrma.export.assembly_full import size_full_motor
    kalem = {p['id']: p['mass_kg'] for p in ornek['component_sizing']['head_end_drawn']['parts']}
    plan = {p['id']: p['geometry'] for p in size_full_motor(ornek, 'liquid')['parts']}
    for ad in ('L12', 'L12-dome'):
        g = plan[ad]
        x = [q[0] for q in g['profile_rz_mm']]
        v = _donel_hacim([tuple(q[:2]) for q in g['profile_rz_mm']])
        v -= sum(h['n'] * math.pi / 4 * h['d_mm'] ** 2 * (max(x) - min(x)) for h in g['holes'])
        assert kalem[ad] == pytest.approx(v * 8220e-9, rel=0.02)
    assert ornek['component_sizing']['head_end_drawn']['mass_kg'] == pytest.approx(sum(kalem.values()), rel=1e-12)
    assert not {'L05', 'L07', 'L13'} & set(kalem)          # cidar, ceket ve gimbal kendi kaleminde


def test_bas_taraf_toplamda_ve_her_okuyan_ayni_sayi(ornek):
    c = ornek['component_sizing']
    m, h = c['component_masses'], c['head_end_drawn']
    toplam = sum(v for k, v in m.items() if k != 'total_dry_mass' and v is not None)
    assert m['total_dry_mass'] == pytest.approx(toplam, rel=1e-12)
    # plaka kendi kaleminde, ötekiler baş tarafta; ikisi birlikte montajın tarttığı
    assert m['injector_assembly'] == next(p['mass_kg'] for p in h['parts'] if p['id'] == 'L01')
    assert m['injector_assembly'] + m['head_end_assembly'] == pytest.approx(h['mass_kg'], rel=1e-12)
    assert h['in_total_dry_mass'] is True and h['share_in_total'] == 1.0 and h['missing'] == []
    assert c['dry_mass_lower_bound'] is None and c['not_weighed'] == []
    assert ornek['design_summary']['masses']['engine_mass_kg'] == m['total_dry_mass'] == ornek['engine_mass_estimate']
    assert ornek['thrust_to_weight'] == pytest.approx(ornek['thrust'] / (toplam * 9.80665), rel=1e-9)
    assert c['engine_total']['low_kg'] < toplam < c['engine_total']['high_kg']
    metin = json.dumps(c)
    assert 'not drawn and not weighed' not in metin and 'neither drawn' not in metin


def test_iki_ekran_da_yazar():
    kok = Path(__file__).resolve().parents[1] / 'hrma'
    assert 'cs.head_end_drawn' in (kok / 'templates/liquid.html').read_text('utf-8')
    assert (kok / 'static/js/i18n_pages.js').read_text('utf-8').count("'liq.msg.head_end_drawn':") == 2
    yeni = (kok / 'static/ui/js/kati/sivi_bolumler.js').read_text('utf-8')
    sozluk = (kok / 'static/ui/js/kati/sivi_sozluk.js').read_text('utf-8')
    assert "['head_end_assembly', 'm.basTaraf']" in yeni
    for ad in ('basTaraf', 'm.basTaraf', 'basPay', 'altBas', 'altParca'):
        assert sozluk.count(f'"ui.sb.{ad}":') == 2, ad


def test_yayimlanan_motor_araliginda_iki_kez_sayilmaz(istemci):
    """62,7 kN ve üstünde katsayı yayımlanan motorun bütününe oturur; baş taraf onun içindedir."""
    y = istemci.post('/calculate_liquid', json=dict(GOVDE, thrust=200000, closeout_thickness=None)).get_json()
    c = y['component_sizing']
    assert c['engine_total']['method'] == 'published_engines' and c['engine_total']['calibration_weight'] == 1.0
    assert 'head_end_drawn' not in c and c['component_masses'].get('head_end_assembly') is None
    assert c['dry_mass_lower_bound'] is None
