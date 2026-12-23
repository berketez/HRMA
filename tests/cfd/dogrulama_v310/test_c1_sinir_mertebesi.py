# -*- coding: utf-8 -*-
"""C1 · 2B sınırlar: ``boundary_order=2`` ile mertebe (KABUL_C1_SINIR.md M1–M7, D2, K1).

Uzun ağların sayıları ``cikti/c1_*.json``'dadır; ilk iki ağ burada yeniden koşulup kanıtla
karşılaştırılır (bayat kanıt kırmızı olur). Tutmayan ölçüt ``xfail(strict)``.
"""
import json

import pytest

from tests.cfd.dogrulama_v310 import ARAC

ALT, UST = 1.9, 2.3                      # KABUL_2B.md §1, gevşetilmedi


def _kanit(ad):
    with open(ARAC / 'cikti' / f'c1_{ad}.json', encoding='utf-8') as f:
        return json.load(f)


def _son(s, alan):
    x = s['mertebe'][alan]
    return [q[-1] for q in x] if isinstance(x[0], list) else x[-1]


def _bantta(p):
    p = p if isinstance(p, list) else [p]
    return all(ALT <= q <= UST for q in p)


@pytest.mark.parametrize('uc', ['duz', 'genel'])
def test_m1_m2_euler_l2(uc):
    s = _kanit(f'mms_euler_{uc}')
    assert s['boundary_order'] == 2 and s['limiter'] == 'minmod'
    assert [(k['ni'], k['nj']) for k in s['aglar']] == [(12, 6), (24, 12), (48, 24), (96, 48)]
    assert _bantta(_son(s, 'hata/hepsi/L2'))


@pytest.mark.parametrize('uc', ['duz', 'genel'])
@pytest.mark.xfail(strict=True, reason='minmod bükülme noktasında geri/ileri fark arasında zıplar: '
                                       'L∞ mertebesi 1,74–1,98 (iç şema; MC ile kapanıyor)')
def test_m1_m2_euler_linf_minmod(uc):
    assert _bantta(_son(_kanit(f'mms_euler_{uc}'), 'hata/hepsi/Linf'))


def test_m2_linf_mc_sinirlayicisiyla_kapanir():
    assert _bantta(_son(_kanit('mms_euler_genel_mc'), 'hata/hepsi/Linf'))


@pytest.mark.parametrize('viskoz,uc,mu', [(False, 'genel', 0.0), (True, 'genel_pb', 1.0)])
def test_kanit_bugunku_cekirdegin(cekirdek, viskoz, uc, mu):
    """M7: Newton 12×6 ve 24×12'de köke iner; hatalar kanıt dosyasıyla aynı."""
    import mms2b
    s = mms2b.kos(viskoz, uc, [(12, 6), (24, 12)], mu_ref=mu, sessiz=True, sinir=2)
    e = _kanit(f"mms_{'viskoz' if viskoz else 'euler'}_{uc}")
    for a, b in zip(s['aglar'], e['aglar']):
        assert a['newton'][-1] < 1e-3 * a['kesme_normu']
        assert a['hata']['hepsi']['L2'] == pytest.approx(b['hata']['hepsi']['L2'], rel=1e-5)


def test_viskoz_genel_alan_cikis_basinciyla_ikinci_mertebe():
    """Dün 0,45–1,61 olan mertebe (KABUL_2B M4'ün Pb'li hâli)."""
    s = _kanit('mms_viskoz_genel_pb')
    assert _bantta(_son(s, 'hata/hepsi/L2'))
    assert _bantta(_son(s, 'duvar_q_L2')) and _bantta(_son(s, 'duvar_tau_L2'))      # M5


@pytest.mark.xfail(strict=True, reason='M4 L∞: u_z 1,81 (minmod; ölçüt 1,9)')
def test_viskoz_genel_alan_linf():
    assert _bantta(_son(_kanit('mms_viskoz_genel_pb'), 'hata/hepsi/Linf'))


def test_m6_ince_ses_alti_tabakada_uc_kapanis_ayni_cozume_gider():
    """Çıkış kesiti ses üstü baskınken basınç verilmese de çözüm Pb'liyle aynıdır."""
    pb, capa, dis = (_kanit(f'mms_viskoz_duz_ince_{a}') for a in ('pb', 'core_pressure', 'extrapolate'))
    for k in (0, 1, 2):
        t = pb['aglar'][k]['hata']['hepsi']['L2']
        for s in (capa, dis):
            assert s['aglar'][k]['hata']['hepsi']['L2'] == pytest.approx(t, rel=0.02)


def test_bogaz_serisi_denklemden_turetilir():
    """D2'nin kökü: Sauer yalnız ilk terimdir; terimler sırayla 0,448 / 0,469 / 0,456 verir."""
    import sympy as sp

    import kiyas
    g = sp.Symbol('gamma', positive=True)
    u1, u2 = kiyas.bogaz_serisi_turet(2)
    assert sp.simplify(u1 - sp.Rational(1, 4)) == 0
    assert sp.simplify(u2 + (14 * g + 15) / 288) == 0
    p = [kiyas.bogaz_serisi(1.9971, 1.345, n) for n in (1, 2, 3)]
    assert p[0] == pytest.approx(kiyas.sauer_bogaz_basinci(1.9971, 1.345), rel=1e-12)
    assert p[0] < p[2] < p[1]
    assert abs(p[1] / p[2] - 1) > 0.02        # referansın kendi kesme payı %3 ölçütüyle aynı boyda


def test_mutasyon_giris_kopyasi_yakalanir(cekirdek):
    """boundary_order=1 (girişte kopya) aynı ağda 'genel' alanda mertebeyi 1'e düşürür."""
    import mms2b
    p = {b: _son(mms2b.kos(False, 'genel', [(24, 12), (48, 24)], sessiz=True, sinir=b),
                 'hata/hepsi/L2') for b in (1, 2)}
    assert min(p[2]) > 1.7 and min(p[1]) < 1.4
