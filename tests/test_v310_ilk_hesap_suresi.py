"""İlk ve tekrarlanan hesabın gereksiz yükü (3.1.0, T9).

1. ``/calculate`` CAD çekirdeğini (build123d, OCP) yüklemez: katı çizmiyor.
2. Sunucuda aynı motorun ikinci hesabı denge çözümünü yinelemez ve sayılar
   bit düzeyinde aynı kalır (kıyas önbelleksiz çözümle, ``==``).
"""
import copy
import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest

from hrma.engines import combustion_analysis as ca

KOK = Path(__file__).resolve().parents[1]
KOS = """
import contextlib, io, json, sys
sys.path.insert(0, %r)
with contextlib.redirect_stdout(io.StringIO()):
    %s
print(json.dumps(sonuc))
"""


def _ayri_surec(govde):
    """Öteki testler OCC'yi yüklemiş olabilir: temiz süreçte sorulur."""
    k = subprocess.run([sys.executable, '-W', 'ignore', '-c',
                        KOS % (str(KOK), '\n    '.join(govde.splitlines()))],
                       capture_output=True, text=True, timeout=400, cwd=KOK)
    assert k.returncode == 0, k.stderr[-2000:]
    return json.loads(k.stdout.strip().splitlines()[-1])


def test_engine_calculation_does_not_load_the_cad_kernel():
    s = _ayri_surec('''\
from hrma.app import app
c = app.test_client()
r = c.post('/calculate', json=dict(fuel_type='htpb', oxidizer_type='n2o',
    thrust=1000, burn_time=5, chamber_pressure=20, of_ratio=6,
    include_plots=False))
sonuc = [r.status_code, 'OCP' in sys.modules, 'build123d' in sys.modules,
         'hrma.export.step_export' in sys.modules]''')
    assert s == [200, False, False, True]


def test_solid_helpers_load_the_kernel_when_first_used():
    once, var, hacim, sonra = _ayri_surec('''\
from hrma.export import step_export as se
once = 'OCP' in sys.modules
var = se.BUILD123D_AVAILABLE
kati = (se._revolve_profile([(0, 0), (10, 0), (10, 5), (0, 5)]).volume
        if var else None)
sonuc = [once, var, kati, 'OCP' in sys.modules]''')
    assert once is False
    if var:                 # build123d kurulu değilse bayrak dürüstçe False
        assert sonra and hacim == pytest.approx(
            3.141592653589793 * 25 * 10, rel=1e-9)


def test_unknown_module_name_is_still_an_attribute_error():
    from hrma.export import step_export
    with pytest.raises(AttributeError, match='boyle_bir_ad_yok'):
        step_export.boyle_bir_ad_yok


@pytest.fixture
def ortak():
    ca.share_analyses()
    yield ca._SHARED_ANALYSES
    ca.share_analyses(0)


VAKA = ({'htpb': 100.0}, 'n2o', 6.0, 30.0)


def _coz(analizor=None, **k):
    return (analizor or ca.CombustionAnalyzer()).analyze_combustion(*VAKA, **k)


def test_sharing_is_off_until_the_server_turns_it_on():
    assert ca._shared_analyses_max == 0
    _coz(c_star_only=True)
    assert ca._SHARED_ANALYSES == {}
    # iki giriş noktası da açar
    from hrma import run
    assert 'share_analyses()' in inspect.getsource(run.run_server)
    assert 'share_analyses()' in (KOK / 'packaging' / 'launcher.py').read_text(
        encoding='utf-8')


def test_shared_result_equals_the_fresh_solution(ortak, monkeypatch):
    tekrar = dict(eta_c_star=0.95, expansion_ratio=5.0)
    ca.share_analyses(0)
    taze = _coz(**tekrar)
    ca.share_analyses()
    ilk = _coz(eta_c_star=0.90, expansion_ratio=5.0)
    assert len(ortak) == 1
    ilk['performance']['c_star'] = -1.0        # çağıranın değişikliği sızmaz
    monkeypatch.setattr(ca.CombustionAnalyzer, '_solve_equilibrium_throat',
                        lambda *a, **k: pytest.fail('denge yeniden çözüldü'))
    assert _coz(**tekrar) == taze


@pytest.mark.parametrize('degis', ['of', 'pc', 'eps', 'giris', 'entalpi'])
def test_a_different_problem_never_shares(ortak, degis):
    _coz(expansion_ratio=5.0)
    a, v, k = ca.CombustionAnalyzer(), list(VAKA), {'expansion_ratio': 5.0}
    if degis == 'of':
        v[2] = 6.0 + 1e-12
    elif degis == 'pc':
        v[3] = 30.0 + 1e-12
    elif degis == 'eps':
        k['expansion_ratio'] = 5.0 + 1e-12
    elif degis == 'giris':
        a.set_oxidizer_inlet_state(temperature_k=280.0)
    else:
        a.propellant_specs = copy.deepcopy(a.propellant_specs)
        a.propellant_specs['htpb']['enthalpy_formation'] += 5.0
    a.analyze_combustion(*v, **k)
    assert len(ortak) == 2


def test_store_is_bounded(ortak):
    ca.share_analyses(2)
    for of in (5.0, 6.0, 7.0):
        ca.CombustionAnalyzer().analyze_combustion(
            {'htpb': 100.0}, 'n2o', of, 30.0, c_star_only=True)
    assert len(ortak) == 2
