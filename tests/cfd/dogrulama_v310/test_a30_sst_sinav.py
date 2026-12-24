# -*- coding: utf-8 -*-
"""A30 · SST sınavı (native/cfd/tools/sst_sinav/KABUL.md): kanıt dosyaları ve küçük yeniden koşular.

Uzun koşuların sayıları ``cikti/*.json``'dadır; burada kaba ağ yeniden koşulup kanıtla
karşılaştırılır (bayat kanıt kırmızı olur). Tutmayan ölçüt ``xfail(strict)``: eşik gevşetilmez.
"""
import json
import sys

import numpy as np
import pytest

from tests.cfd.dogrulama_v310 import ARAC

SINAV = ARAC.parent / 'sst_sinav'
KOK = SINAV.parents[3]
sys.path.insert(0, str(SINAV))


def kanit(ad):
    with open(SINAV / 'cikti' / ad, encoding='utf-8') as f:
        return json.load(f)


@pytest.fixture(scope='module')
def tmr():
    with open(KOK / 'data' / 'cfd_dogrulama' / 'tmr_tumsek.json', encoding='utf-8') as f:
        return json.load(f)


def test_tmr_verisi_iki_kod_birbirini_dogrular(tmr):
    """Aktarım hatası (basamak kayması) iki kodun sütununu ayırırdı."""
    for m in ('sa_neg', 'sst'):
        for q in tmr['cf'][m]:
            assert q['fun3d'] == pytest.approx(q['cfl3d'], rel=0.014)
        for q in tmr['cp'][m]:
            assert q['fun3d'] == pytest.approx(q['cfl3d'], abs=2e-4)


def test_b1_b2_b3_sst_ince_ag():
    k = kanit('tumsek_sst.json')
    assert all(o['yakinsadi'] for o in k['aglar'])
    o = k['aglar'][-1]
    c = dict(zip(np.round(o['kiyas']['cf']['x'], 4), o['kiyas']['cf']['fark']))
    for x in (0.6322, 0.75, 0.8678):
        assert abs(c[x]) <= 0.05
    assert o['kiyas']['cf']['rms'] <= 0.05 and o['kiyas']['cf']['enbuyuk'] <= 0.10
    assert o['kiyas']['cp']['enbuyuk'] <= 0.02


def test_b4_sst_ag_yakinsamasi():
    g = kanit('tumsek_sst.json')['gci']['cf_075']
    assert g['status'] == 'monotonic' and g['GCI_fine21'] <= 0.05


def test_kaba_ag_kanitla_ayni(cekirdek):
    import tumsek_sinav as T
    _, _, o = T.kos('sst', 0, None, 60.0, {})
    e = kanit('tumsek_sst.json')['aglar'][0]
    assert o['yakinsadi']
    assert np.asarray(o['cf']) == pytest.approx(np.asarray(e['cf']), rel=1e-6)


def _karisim(model, mc, h=0.005):
    return next(q for q in kanit('karisim.json') if (q['model'], q['mc'], q['h']) == (model, mc, h))


@pytest.mark.parametrize('model', ['sst', 'sst_comp'])
def test_k1_k2_dusuk_mach_bandi(model):
    assert 0.065 <= _karisim(model, 0.3)['C_omega_effective'] <= 0.100


@pytest.mark.xfail(strict=True, reason='SST M_c 1\'de yavaşlamaz (Φ 0,88); Suzen–Hoffmann düzeltmesi 0,54\'e indirir, '
                                       'bandın üst sınırı 0,35')
@pytest.mark.parametrize('model', ['sst', 'sst_comp'])
def test_k3_k4_sikistirilabilir_bant(model):
    assert 0.10 <= _karisim(model, 1.0)['phi_mid'] <= 0.35


def test_i1_i2_sst_kosu_268_yakinsadi():
    o = kanit('isi_268_sst.json')['aglar']
    assert len(o) == 3 and all(q['yakinsadi'] for q in o) and o[-1]['yplus_bogaz'] <= 2.0


@pytest.mark.xfail(strict=True, reason='SST yakınsak bölümde sönüyor (μ_t 133 → 26): q ölçümün %57 altına iniyor')
def test_i3_sst_duvar_isisi():
    o = kanit('isi_268_sst.json')['aglar'][-1]
    assert o['q_enbuyuk'] <= 0.21 and abs(o['q_ortalama']) <= 0.08


def test_x_sep_tanimi_deney_tablosunu_geri_verir():
    """Teğet kesişimi, yayımlanan 6,6'yı deney tablosundan port aralığı (0,25) içinde verir."""
    import ayrilma as A
    e = np.array([[q['x_bolu_rt'], q['pw_bolu_p0']] for q in
                  A.deney()['olcumler']['duvar_basinci']['noktalar']])
    m = (e[:, 0] > 2.0) & (e[:, 0] < 6.3)
    c = np.polyfit(np.log(e[m, 0]), np.log(e[m, 1]), 2)
    xv = np.linspace(2.0, 9.0, 400)
    assert A.x_sep(e[:, 0], e[:, 1], xv, np.exp(np.polyval(c, np.log(xv)))) == pytest.approx(6.6, abs=0.25)


def test_yakinsamayan_kosu_etiketsiz_kalmaz():
    """K15: kalıntısı eşiğin üstündeki her koşu `yakinsadi: false` taşır."""
    n = 0
    for f in sorted((SINAV / 'cikti').glob('*.json')):
        d = json.loads(f.read_text(encoding='utf-8'))
        for o in (d.get('aglar', []) if isinstance(d, dict) else []):
            n += 1
            assert o['yakinsadi'] == (o['kalinti'] <= 1e-6 and max(o['turb_kalinti']) <= 1e-6), f.name
    assert n > 0
