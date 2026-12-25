# -*- coding: utf-8 -*-
"""Ağ yakınsaması (G) ve yayımlanmış referanslar (D); X3–X5 ters mutasyonları."""
import json

import numpy as np
import pytest

from tests.cfd.dogrulama_v310 import ARAC


def _oku(ad):
    with open(ARAC / 'cikti' / ad, encoding='utf-8') as f:
        return json.load(f)


# --- Taylor–Maccoll ---------------------------------------------------------

def test_taylor_maccoll_ode_yayimlanmis_hesaplarla_ayni():
    """NPARC cone10 Tablo 4'ün beş hesabı: M = 2,1467–2,1469, p/p1 = 1,3740–1,3741."""
    import koni
    r = koni.taylor_maccoll(2.35, 10.0)
    assert abs(r['kutle_ic_denetim']) < 1e-6
    assert r['M_yuzey'] == pytest.approx(koni.NPARC['M_yuzey'], abs=2e-4)
    assert r['p_yuzey'] == pytest.approx(1.3741, abs=3e-4)


@pytest.fixture(scope='module')
def koni_kosu(cekirdek):
    import koni
    r = koni.cfd(2.35, 10.0, 50)
    t = koni.taylor_maccoll(2.35, 10.0)
    p2 = koni.egik_sok(2.35, np.radians(t['sok_deg']))[2]
    return r, koni.sok_acisi(r['_sutun'], p2), t


def test_d6_konik_akis(koni_kosu):
    r, aci, t = koni_kosu
    assert abs(r['p_yuzey'] / t['p_yuzey'] - 1) <= 0.01
    assert abs(aci - t['sok_deg']) <= 1.0


def test_mutasyon_x3_koni_acisi_11_derece_yakalanir(koni_kosu):
    import koni
    r, _, _ = koni_kosu
    assert abs(r['p_yuzey'] / koni.taylor_maccoll(2.35, 11.0)['p_yuzey'] - 1) > 0.01


# --- lüle -------------------------------------------------------------------

@pytest.mark.parametrize('sinir', [1, 2])
def test_kaba_ag_kosusu_kanitla_ayni(cekirdek, sinir):
    """Kanıt dosyası bugünkü çekirdeğin çıktısıdır (64×12, Back), her iki boundary_order'da."""
    import lule
    v = lule.vaka('back')
    g, n1 = lule.ag(v, 8, 12)
    k = lule.olc(v, g, n1, lule.coz(v, g, n1, sinir=sinir), sinir)
    e = _oku(('' if sinir == 1 else 'c1_') + 'lule_euler_back.json')['aglar'][0]
    assert (k['ni'], k['nj'], k['neden']) == (e['ni'], e['nj'], 'converged')
    for a in ('Cd', 'itki', 'bogaz_pw'):
        assert k[a] == pytest.approx(e[a], rel=1e-7), a


def test_konturlar_basili_olculerle_uyusuyor():
    import lule
    v = lule.vaka('cuffel')
    K = lule.cuffel_kaydi()['geometry_in']
    r = v['r'](np.array([v['z0'], v['zt'], v['z1']])) / lule.IN
    assert (r[0] / r[1]) ** 2 == pytest.approx(K['contraction_area_ratio'], rel=2e-3)
    # Basılı açı ve boy 6,57 verir, basılı alan oranı 6,63'tür (kaynağın kendi yuvarlaması, %1).
    assert (r[2] / r[1]) ** 2 == pytest.approx(K['expansion_area_ratio'], rel=1e-2)


def test_mutasyon_x4_gci_ince_kaba_takasi_yakalanir():
    from hrma.utils.gci import gci
    k = _oku('lule_euler_back.json')['aglar'][-3:]
    dogru = gci([q['N'] for q in k[::-1]], [q['Cd'] for q in k[::-1]])
    ters = gci([q['N'] for q in k[::-1]], [q['Cd'] for q in k])
    assert dogru['status'] == 'monotonic' and ters['status'] == 'monotonic_divergent'


def test_mutasyon_x5_sauer_egrilik_orani_ters_yakalanir():
    import kiyas
    s = kiyas.oku('kiyas.json')['D2_sauer']
    p = s['cfd']['ince']
    assert abs(p / kiyas.sauer_bogaz_basinci(s['R'], 1.345) - 1) < abs(p / kiyas.sauer_bogaz_basinci(1 / s['R'], 1.345) - 1)
    assert abs(p / kiyas.sauer_bogaz_basinci(1 / s['R'], 1.345) - 1) > 0.03
