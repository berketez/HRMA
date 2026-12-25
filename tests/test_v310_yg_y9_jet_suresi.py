"""Nozul demetinde süre verilmezse uzun koşu seçilir; verilen değer korunur (Y9-2).

Kural 24 Ara 2026 kararıdır: "birden çok nozulda varsayılan süre Uzun".
"""
import pytest

from hrma import api_jet3b as aj
from tests.test_v310_api_jet3b import (UC, dudak, govde, istek,  # noqa: F401
                                       istemci, motorlar)


@pytest.mark.parametrize('n,beklenen', [(1, 'standard'), (2, 'long'), (3, 'long'), (8, 'long')])
def test_verilmeyen_sure_nozul_sayisindan(n, beklenen):
    ek = {'spacing_over_de': 1.5} if n > 1 else {}
    assert aj.read_request(govde(n_nozzle=n, **ek), dudak())['duration'] == beklenen
    for sure in aj.TIMES:                           # açık seçim her sayıda korunur
        assert aj.read_request(govde(n_nozzle=n, duration=sure, **ek),
                               dudak())['duration'] == sure


def test_uc_sure_sinirini_ayni_kuraldan_okur(istemci, motorlar, monkeypatch):  # noqa: F811
    """Demetin isteğinde süre yoksa iş uzun koşunun süre sınırıyla ve gövdesiyle açılır."""
    acilan = {}

    class Sahte:
        pid, state = 0, 'done'

        def __init__(self, ad, veri, **k):
            acilan.update(sure=veri['request_body']['duration'], sinir=k['timeout_s'])

        def cancel(self):
            return False
    monkeypatch.setattr(aj, 'ProcessJob', Sahte)
    for n, sure in ((1, 'standard'), (3, 'long')):
        ek = {'spacing_over_de': 1.5} if n > 1 else {}
        b = istek(motorlar['liquid'], 'liquid', n_nozzle=n, **ek)
        assert 'duration' not in b['request']
        y = istemci.post(UC, json=b)
        assert y.status_code == 202, y.get_json()
        assert acilan == {'sure': sure, 'sinir': aj.TIME_LIMIT_S[sure]}
        assert y.get_json()['time_limit_s'] == aj.TIME_LIMIT_S[sure]
