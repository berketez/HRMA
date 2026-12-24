"""Arama, motor formunun reddedeceği gereksinimi aramaz (3.1.0).

24 Ara 2026 incelemesi: 1 N ve 1000 s için hibrit arama 13 dakika koşup "uygun"
tasarım buluyordu; aynı değerleri hibrit formu reddediyor, bulunan motor açılamaz.
"""
import pytest

from hrma.app import app
from hrma.design_space import requirements as R
from hrma.validation.motor_validation import CANONICAL_LIMITS

TABAN = {'thrust_n': 3000.0, 'burn_time_s': 10.0, 'ambient_pressure_bar': 1.01325,
         'safety_factor': 2.0, 'motor_classes': ['hybrid', 'solid'], 'propellants': 'any'}


def _sorun(**ek):
    try:
        R.parse_requirements(dict(TABAN, **ek))
    except R.RequirementRejected as e:
        return e.problems
    return []


@pytest.mark.parametrize('alan,form', [('thrust_n', 'thrust'), ('burn_time_s', 'burn_time')])
def test_formun_disindaki_deger_adiyla_reddedilir(alan, form):
    lo, hi = CANONICAL_LIMITS[form]['min'], CANONICAL_LIMITS[form]['max']
    for v in (lo * 0.5, hi * 1.5):
        p, = _sorun(**{alan: v})
        assert (p['field'], p['band'], p['motor_class']) == (alan, [lo, hi], 'hybrid')
    for v in (lo, hi):                                   # sınırın kendisi kabul edilir
        assert _sorun(**{alan: v}) == []


def test_hibrit_secilmemisse_hibritin_bandi_uygulanmaz():
    assert _sorun(thrust_n=1.0, motor_classes=['solid']) == []


def test_uc_aramayi_baslatmadan_reddeder():
    c = app.test_client()
    uc = next(str(r) for r in app.url_map.iter_rules()
              if str(r).endswith('/secenekler')).replace('/secenekler', '')
    r = c.post(uc, json={'stage': 'wide', 'requirement': dict(
        TABAN, thrust_n=1.0, burn_time_s=1000.0)})
    assert r.status_code == 422
    assert {p['field'] for p in r.get_json()['invalid_fields']} == {'thrust_n', 'burn_time_s'}
