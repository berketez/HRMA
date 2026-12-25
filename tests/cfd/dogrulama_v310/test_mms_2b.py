# -*- coding: utf-8 -*-
"""Üretilmiş çözümle mertebe (KABUL_2B.md M1–M5, X1, X2). Uzun ağlar ``cikti/*.json``'dadır.

Tutmayan ölçütler ``xfail(strict)``: çekirdek düzeltilirse test kırmızı olur ve bant yeniden okunur.
"""
import json

import pytest

from tests.cfd.dogrulama_v310 import ARAC

ALT, UST = 1.9, 2.3                      # KABUL_2B.md §1
KISA = [(12, 6), (24, 12), (48, 24)]


def _son(s, alan):
    x = s['mertebe'][alan]
    return [q[-1] for q in x] if isinstance(x[0], list) else x[-1]


def _kanit(ad):
    with open(ARAC / 'cikti' / f'mms_{ad}.json', encoding='utf-8') as f:
        return json.load(f)


@pytest.fixture(scope='module')
def kontrol(cekirdek):
    import mms2b
    return mms2b.kos(False, 'kontrol', KISA, sessiz=True)


def test_euler_kontrol_ikinci_mertebe(kontrol):
    """Kapanışların zorlanmadığı alan: bütün hücreler (sınırlar dahil) ikinci mertebe."""
    for no in ('L2', 'Linf'):
        assert all(ALT <= p <= UST for p in _son(kontrol, f'hata/hepsi/{no}')), no
    assert ALT <= _son(kontrol, 'duvar_p_L2') <= UST
    assert ALT <= _son(kontrol, 'mdot_giris_hata') <= UST


def test_viskoz_verilen_cikis_basinciyla_ikinci_mertebe(cekirdek):
    import mms2b
    s = mms2b.kos(True, 'kontrol_pb', KISA, mu_ref=1.0, sessiz=True)
    assert all(ALT <= p <= UST for p in _son(s, 'hata/hepsi/L2'))
    assert ALT <= _son(s, 'duvar_q_L2_ic') <= UST


@pytest.mark.parametrize('vaka', ['euler_duz', 'euler_genel', 'viskoz_duz', 'viskoz_genel'])
@pytest.mark.parametrize('norm', ['L2', 'Linf'])
@pytest.mark.xfail(strict=True, reason='BULGU: sınır kapanışları birinci mertebe (KABUL_2B.md M1–M4 kaldı)')
def test_m1_m4_genel_alanda_ikinci_mertebe(vaka, norm):
    assert all(ALT <= p <= UST for p in _son(_kanit(vaka), f'hata/hepsi/{norm}'))


def test_ilk_mertebe_duvardan_ve_cikistan_geliyor():
    """M1'in kaldığı yer: iç bölge ve eksen ikinci, duvar ve çıkış birinci mertebe."""
    s = _kanit('euler_duz')
    assert min(_son(s, 'hata/eksen/L2')) > 1.7 and min(_son(s, 'hata/ic/L2')) > 1.7
    assert max(_son(s, 'hata/duvar/Linf')) < 1.3 and max(_son(s, 'hata/cikis/Linf')) < 1.3


# --- ters mutasyon ----------------------------------------------------------

def test_mutasyon_x1_cevresel_basinc_terimi_silinirse_yakalanir(cekirdek):
    """Kaynakta p/r yokken r-momentumunun kesme hatası ağla azalmaz; doğru kaynakta ~4 kat azalır."""
    import mms2b
    oran = {}
    for var in (True, False):
        kaba, ince = (mms2b.kesme_ic('kontrol', *n, cevresel=var) for n in ((24, 12), (48, 24)))
        oran[var] = kaba[2] / ince[2]
    assert oran[True] > 3.0
    assert oran[False] < 1.5


def test_mutasyon_x2_birinci_mertebe_cekirdek_yakalanir(cekirdek):
    import mms2b
    s = mms2b.kos(False, 'kontrol', KISA, ikinci=False, sessiz=True)
    p = _son(s, 'hata/hepsi/L2')
    assert not all(ALT <= q <= UST for q in p)
    assert max(p) < 1.4
