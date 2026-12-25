"""3.1.0 bağımsız denetiminin (D10) kapattığı kusurlar; beklentiler elle."""
import contextlib
import functools
import io
import json
import math
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
S = dict(motor_name='D10', fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
         nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60, feed_pressure=75, combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
         cooling_type='regenerative', chamber_material='cucrzr')
MOTOR = {'h2': dict(S, fuel_type='lh2', mixture_ratio=5.5, engine_cycle='expander', thrust=60000),
         'kademeli': dict(S, engine_cycle='staged_combustion', thrust=200000, chamber_pressure=100)}
UC = {'hybrid': '/calculate', 'solid': '/calculate_solid'}


@functools.lru_cache(maxsize=None)
def _yanit(ad):
    from hrma.app import app
    govde = MOTOR.get(ad) or json.loads((KOK / 'hrma/olcum/govdeler.json').read_text('utf-8'))[ad]
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post(UC.get(ad, '/calculate_liquid'), json=govde)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_data(as_text=True)


def _plan(ad):
    from hrma.export.assembly_full import size_full_motor
    y = json.loads(_yanit(ad))
    if ad == 'hybrid':
        return y, size_full_motor(y['motor'], 'hybrid', injector=y['injector'])
    return y, size_full_motor(y, 'liquid')


def test_hibrit_plaka_ince_cidarda_flans_halkasinin_yuvasinda():
    """Örnek hibrit: yuva 2,5 mm ister, boru cidarı 2,16 mm. Plakayı öne tutan parça yoktu."""
    _y, p = _plan('hybrid')
    q = {x['id']: x for x in p['parts']}
    d, boru, halka = p['checks']['H03_retention'], q['H01']['bbox_mm'], q['H01-fwd']['bbox_mm']
    r_ic, r_dis = boru['r_mm']
    assert r_dis - r_ic < 2.5 and d['ok'] is True and d['seat'] == 'flange_ring'
    w = q['H03']['bbox_mm']['r_mm'][1] - r_ic
    assert w == pytest.approx(d['rim_width_mm']) and w - (r_dis - r_ic) >= 1.0 - 1e-9          # halkada gerçek omuz
    t = q['H03']['bbox_mm']['x_mm'][1]
    kesim = {c['parent']: c['profile_rz_mm'] for c in q['H03']['cuts'] if c['parent'] in ('H01', 'H01-fwd')}
    assert kesim['H01'] == [[0.0, r_ic], [t, r_ic], [t, r_dis], [0.0, r_dis]]                  # boru plakanın arkasına kısalır
    assert kesim['H01-fwd'] == [[0.0, r_dis], [t, r_dis], [t, pytest.approx(r_ic + w)], [0.0, pytest.approx(r_ic + w)]]
    assert halka['x_mm'][1] >= t + w and halka['r_mm'][1] > r_ic + w
    # Ezilme: F = p pi R², alan 2 pi R w (plakanın gördüğü en ağır yük, kendi hedefiyle).
    yuk = p['checks']['H03_strength']['load_cases'][d['load_case']]
    gerilme = yuk['load_bar'] / 10 * math.pi * r_ic ** 2 / (2 * math.pi * r_ic * w)
    assert d['bearing_stress_MPa'] == pytest.approx(gerilme, rel=1e-9)
    assert d['bearing_safety_factor'] >= yuk['target']


def test_hibrit_montajinda_tutulmayan_parca_yok():
    pytest.importorskip('build123d')
    from hrma.export.assembly_full import build_full_assembly
    y = json.loads(_yanit('hybrid'))
    a = build_full_assembly(y['motor'], 'hybrid', y['injector'])

    def ara(o):
        if isinstance(o, dict):
            if 'unheld' in o:
                yield o
            for v in o.values():
                yield from ara(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                yield from ara(v)
    tut = next(ara(a if isinstance(a, (dict, list, tuple)) else vars(a)))
    assert tut['ok'] is True and tut['unheld'] == []


def test_katinin_eng_dosyasi_bos_kutleyi_tasir():
    y = json.loads(_yanit('solid'))
    m = y['design_summary']['masses']
    satir = next(s for s in y['openrocket']['eng_file'].splitlines() if s and not s.startswith(';')).split()
    yakit, dolu = float(satir[4]), float(satir[5])
    assert dolu - yakit == pytest.approx(m['dry_mass_kg'], abs=2e-3) and m['dry_mass_kg'] > 1.0
    assert 'could NOT be' not in y['openrocket']['eng_file']


@pytest.mark.parametrize('ad, cozuldu', [('h2', True), ('kademeli', False)])
def test_yapi_blogu_cizilen_kapagi_anlatir(ad, cozuldu):
    """Genleşmelide baş tarafa ceketten dönen yakıt girer; kademelide sıcak gaz (sıcaklığı çözülmez)."""
    y, p = _plan(ad)
    blok, T = y['structural_analysis']['end_cap_analysis'], p['checks']['closure_temperature']
    kapak = next(x for x in p['parts'] if x['id'] in ('L02', 'L16'))
    assert blok['material_key'] == kapak['material']['key'] == 'inconel_718'
    assert (T['status'] == 'solved') is cozuldu
    if cozuldu:
        assert T['temperature_k'] == pytest.approx(max(y['cooling_system']['coolant_exit_temperature'], 300.0))
        assert p['checks']['joints']['head_end']['bolt_temperature_k'] == T['temperature_k']
        assert 'hot gas' not in json.dumps(T) + str(blok['closure_temperature_basis'])
    else:
        assert 'hot gas' in T['reason']
