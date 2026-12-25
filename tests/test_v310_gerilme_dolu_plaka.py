"""3B gerilme: ateşleyici deliği olmayan plaka adlı nedenle geri çevrilir.

N2O4/MMH temasla tutuşur, plakanın ortasında delik yoktur. Dilim ağının
eleman boyu eksende sıfıra iniyor, iş "OverflowError" ile düşüyor, ekran
yalnız "Hesap süreci hata bildirdi" yazıyordu.
"""
import json
import re
from pathlib import Path

import pytest

from hrma import api_gerilme
from tests.test_v310_rapor_cidar_hukmu import _sivi

SOZLUK = Path(__file__).resolve().parents[1] / 'hrma/static/ui/i18n/i18n_ui_gerilme.js'


def _plaka(yanit, dizin):
    return api_gerilme._plate(api_gerilme._Context(
        {'part': 'plate', 'motor_type': 'liquid', 'level': 'coarse',
         'results': json.loads(json.dumps(yanit)), 'inputs': {}},
        str(dizin), lambda *a, **k: None))


def test_ortasi_dolu_plakanin_nedeni_adiyla(tmp_path):
    with pytest.raises(api_gerilme.CaseRefused) as hata:
        _plaka(_sivi(), tmp_path)
    assert 'plate_solid_centre' in str(vars(hata.value)) + str(hata.value)


def test_galerisiz_plaka_adli_ret(tmp_path):
    """Vaka kurulamıyorsa iş çökmez; ret kodu ekranda cümleye çevrilir."""
    with pytest.raises(api_gerilme.CaseRefused) as hata:
        _plaka(_sivi(fuel_type='rp1', oxidizer_type='lox', thrust=10000,
                     chamber_pressure=50, mixture_ratio=2.3), tmp_path)
    assert 'case_not_built' in str(vars(hata.value)) + str(hata.value)


def test_neden_iki_dilde():
    m = re.findall(r'"ui\.az\.g3\.ret\.plate_solid_centre": "([^"]+)"',
                   SOZLUK.read_text(encoding='utf-8'))
    assert len(m) == 2 and m[0] != m[1]
