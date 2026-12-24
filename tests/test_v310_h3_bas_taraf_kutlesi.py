"""H3 bağımsız denetim: CAD'in çizip tarttığı baş taraf motor kütlesinde yoksa bu adıyla ve kütlesiyle söylenir.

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


def test_toplam_degismez_ve_eksigi_soyler(ornek):
    c = ornek['component_sizing']
    m = c['component_masses']
    toplam = sum(v for k, v in m.items() if k != 'total_dry_mass' and v is not None)
    assert m['total_dry_mass'] == pytest.approx(toplam, rel=1e-12)
    assert ornek['design_summary']['masses']['engine_mass_kg'] == m['total_dry_mass']
    assert c['head_end_drawn']['in_total_dry_mass'] is False
    metin = json.dumps(c)
    assert 'not drawn and not weighed' not in metin and 'neither drawn' not in metin


def test_iki_ekran_da_yazar():
    kok = Path(__file__).resolve().parents[1] / 'hrma'
    assert 'cs.head_end_drawn' in (kok / 'templates/liquid.html').read_text('utf-8')
    assert (kok / 'static/js/i18n_pages.js').read_text('utf-8').count("'liq.msg.head_end_drawn':") == 2
    assert "TF('ui.sb.basTaraf'" in (kok / 'static/ui/js/kati/sivi_bolumler.js').read_text('utf-8')
    assert (kok / 'static/ui/js/kati/sivi_sozluk.js').read_text('utf-8').count('"ui.sb.basTaraf":') == 2


def test_yayimlanan_motor_araliginda_iki_kez_sayilmaz(istemci):
    """62,7 kN üstünde toplam yayımlanmış motorlardan gelir; baş taraf o toplamın içindedir."""
    y = istemci.post('/calculate_liquid', json=dict(GOVDE, thrust=200000, closeout_thickness=None)).get_json()
    c = y['component_sizing']
    assert c['engine_total']['method'] == 'published_engines'
    assert 'head_end_drawn' not in c
