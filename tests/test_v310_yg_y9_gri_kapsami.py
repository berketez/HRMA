"""Yanma kartındaki kimya kapsamı cümlesinin iki sayısı hesaptan gelir (Y9-3).

Ölçülen gecikmeler: Petersen vd., Symp. (Int.) Combust. 26 (1996) 799-806; FFCM-1
hedef sayfalarından (``tests/chemistry/test_ignition.py``; asıl makale okunmadı).
Hesap Cantera'nın kendi çözücüsüyledir, HRMA'nın kimya çekirdeğiyle değil.
"""
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
SOZLUK = (KOK / 'hrma/static/ui/i18n/i18n_ui_yanma.js').read_text(encoding='utf-8')


def _cumle(anahtar):
    m = re.findall(r'"%s": "((?:[^"\\]|\\.)*)"' % re.escape(anahtar), SOZLUK)
    assert len(m) == 2, anahtar                         # EN, TR
    return m


@pytest.fixture(scope='module')
def sapma():
    """p5 [atm] → hesaplanan / ölçülen gecikme − 1."""
    pytest.importorskip('cantera')
    from tests.chemistry.test_ignition import SHOCK_TUBE, cantera_delay
    out = {}
    for etiket, mol, T, p, olculen, _, _ in SHOCK_TUBE:
        if etiket.startswith('P1996'):
            t, _ = cantera_delay('ch4o2_gri30', mol, T, p * 101325.0, 5 * olculen * 1e-6)
            out[p] = t * 1e6 / olculen - 1.0
    return out


@pytest.mark.parametrize('vaka', ['port', 'eleman'])
def test_yazilan_tutusma_sapmasi_hesaplananin_aynisi(sapma, vaka):
    en, tr = _cumle('ui.az.y.kimya.' + vaka)
    for p, d in sapma.items():
        n = round(100 * abs(d))
        assert f'{n}% too {"early" if d < 0 else "late"} ({p} atm)' in en
        assert f'%{n} {"erken" if d < 0 else "geç"} ({str(p).replace(".", ",")} atm)' in tr


def test_ekran_oda_basinci_icin_ayarlandi_demez():
    """Kapsam cümlesi iki vakada ve iki dilde durur."""
    for vaka in ('port', 'eleman'):
        en, tr = _cumle('ui.az.y.kimya.' + vaka)
        assert 'tuned for natural gas' in en and 'doğal gaz için ayarlandı' in tr
