"""Elektrikli pompanın zorunlu iki verim alanı zorunlu olduğunu kutusunda söyler (Y9-6)."""
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
SAYFA = (KOK / 'hrma/templates/liquid.html').read_text(encoding='utf-8')


def _kutu(kimlik):
    m = re.search(r'<input[^>]*\bid="%s"[^>]*>' % kimlik, SAYFA)
    assert m, kimlik
    return dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(0)))


@pytest.mark.parametrize('kimlik', ['electric_motor_efficiency', 'electric_inverter_efficiency'])
def test_verim_kutusu_oteki_zorunlu_alanlarla_ayni(kimlik):
    k, ornek = _kutu(kimlik), _kutu('chamber_pressure')
    for ad in ('placeholder', 'data-i18n-placeholder'):
        assert k[ad] == ornek[ad]
    assert k['value'] == ''                             # varsayılan sayı uydurulmaz
