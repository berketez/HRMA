"""Jet kartında "Koşu süresi": istek, oturmayan alanın notu, yerleşim (G8, U1–U5).

Akış alanı ``test_ui_jet3b``nin bilinen sınama alanıdır, motorun sonucu değildir.
"""
import copy
import json

import pytest

from hrma import api_jet3b as aj
from tests.ui.test_ui_analiz_ekran import YERLESIM  # noqa: F401
from tests.ui.test_ui_jet3b import _ac, _kos, _yonlendir, sonuclar  # noqa: F401
from tests.ui.test_ui_yanma import motorlar  # noqa: F401

pytestmark = pytest.mark.usefixtures('tarayici')


def _oturmamis(sonuc, sure):
    y = copy.deepcopy(sonuc[0])
    y['case']['duration'] = sure
    for q in y['quantities'].values():
        q.update(value=None, reason='not_settled', window_change_rel=.31)
    return (y, *sonuc[1:])


def test_uzun_kosu_istegi(tarayici, motorlar):  # noqa: F811
    s = _ac(tarayici, motorlar['liquid'])
    _yonlendir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', motorlar['liquid'])
    s.wait_for_selector('.j-tahmin[data-hal=tamam]')
    son = lambda: [q for a, q in s.giden if a == 'tahmin'][-1]['request']  # noqa: E731
    assert son()['duration'] == 'standard'
    s.select_option('.an-al[data-f=duration] select', 'long')
    s.wait_for_timeout(1300)
    assert son()['duration'] == 'long' and son()['duration'] in aj.TIMES
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('sure', ['standard', 'long'])
def test_oturmayan_alan_ara_durumdur(tarayici, motorlar, sonuclar, sure, dil):  # noqa: F811
    kusur = []
    for w in (720, 1280, 1440):
        s = _ac(tarayici, motorlar['liquid'], w=w, dil=dil)
        _kos(s, motorlar['liquid'], _oturmamis(sonuclar[5], sure), 5)
        nt = s.inner_text('.an-not')
        assert ('ara durumdur' if dil == 'tr' else 'intermediate state') in nt
        ek = {('tr', 'standard'): 'Uzun koşu akışı', ('tr', 'long'): 'Uzun koşuda da',
              ('en', 'standard'): 'A long run follows',
              ('en', 'long'): 'The long run did not'}
        assert ek[dil, sure] in nt
        assert not any(v for k, v in ek.items() if k[1] != sure and v in nt)
        # hiçbir büyüklüğün sayısı yazılmaz
        k = s.inner_text('.dortlu')
        assert k.count('oturmadı' if dil == 'tr' else 'not settled') >= 3
        o = s.evaluate(YERLESIM)
        if o['tasma'] > 0 or o['kucuk'] or o['ust']:
            kusur.append((w, o))
        assert 'ui.az' not in s.inner_text('body') and s.hatalar == []
        s.context.close()
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:2000]
