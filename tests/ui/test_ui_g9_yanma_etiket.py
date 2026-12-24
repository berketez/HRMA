"""Yanma ekranının olgunluk etiketi (G9, E1 ve E3).

Port her hâlde "Ön çalışma"; TUM elemanı, kayıtlı hüküm sınırlı sağlandıysa ve
gösterilen sonuç yakınsadıysa "TUM deneyiyle sınırlı doğrulandı".
"""
import json

import pytest

from tests.ui.test_ui_analiz_ekran import YERLESIM
from tests.ui.test_ui_yanma import (_ac, _bozuk, _koy, _sonuc, motorlar,  # noqa: F401
                                    ornekler)

ON = {'tr': 'Ön çalışma', 'en': 'Preliminary'}
TUM = {'tr': 'TUM deneyiyle sınırlı doğrulandı', 'en': 'Validated with limits against the TUM test'}


def _etiket(s):
    e = s.locator('.an-huk .ya-etk:visible')
    assert e.count() == 1
    return e.inner_text()


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_etiket_vakaya_ve_yakinsamaya_gore(tarayici, motorlar, ornekler, dil):  # noqa: F811
    s = _ac(tarayici, motorlar['hybrid'], dil=dil)
    s.wait_for_selector('.an-al[data-f=case] select')
    assert _etiket(s) == ON[dil]                         # port seçili, sonuç yok
    s.select_option('.an-al[data-f=case] select', 'reference_element')
    assert _etiket(s) == TUM[dil]
    s.select_option('.an-al[data-f=case] select', 'hybrid_port')
    assert _etiket(s) == ON[dil]
    y, a = _sonuc(ornekler['hybrid_port'])
    _koy(s, y, a)
    assert _etiket(s) == ON[dil]
    y, a = _sonuc(ornekler['reference_element'])
    _koy(s, dict(y, maturity='limited_validation'), a)
    assert _etiket(s) == TUM[dil]
    y, a = _bozuk(y, a)
    _koy(s, dict(y, maturity='preliminary'), a)          # yakınsamadı: doğrulanmış sayılmaz
    assert _etiket(s) == ON[dil]
    s.click('[data-ornek]')                              # hibrit motorda örnek = port
    s.wait_for_selector('.ya-ornek canvas')
    assert _etiket(s) == ON[dil]
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 800), (720, 1000)])
def test_uzun_etiket_yerlesimi(tarayici, motorlar, ornekler, dil, w, h):  # noqa: F811
    kusur = []
    s = _ac(tarayici, motorlar['liquid'], w=w, h=h, dil=dil)
    y, a = _sonuc(ornekler['reference_element'])
    for ad, koy in (('boş', lambda: None),
                    ('sonuç', lambda: _koy(s, dict(y, maturity='limited_validation'), a))):
        koy()
        s.wait_for_timeout(150)
        assert _etiket(s) == TUM[dil]
        o = s.evaluate(YERLESIM)
        if o['tasma'] > 0 or o['kucuk'] or o['ust']:
            kusur.append((ad, o))
    assert s.hatalar == []
    s.context.close()
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:2000]


def test_uc_olgunlugu_kayittan(tarayici, ornekler):  # noqa: F811
    """Örneklerin ``maturity`` alanı kayıtlı hükümden gelir."""
    assert ornekler['hybrid_port']['maturity'] == 'preliminary'
    beklenen = ('limited_validation' if ornekler['reference_element']['status'] == 'converged'
                and ornekler['reference_element']['validation']['status'] == 'limited' else 'preliminary')
    assert ornekler['reference_element']['maturity'] == beklenen
