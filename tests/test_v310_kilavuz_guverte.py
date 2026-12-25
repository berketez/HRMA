"""Kılavuzun eski sayfa bölümü (``sec:guverte``) bugünkü programı anlatır (V310/H11).

Ölçülmüş sayılar ``tests/support/kilavuz_guverte.py`` kalıplarıyla örnek motorun
hesabına bağlıdır; geri kalan her sayının kaynağı orada adıyla yazılıdır. Sayı
kayarsa: ``python docs/user_guide/guverte_sayilari.py --yaz``.
"""
from pathlib import Path

import pytest

from tests.support import kilavuz_guverte as G
from tests.support import kilavuz_sayilari as K

KOK = Path(__file__).resolve().parents[1]
METIN = {dil: (KOK / 'docs/user_guide' / ad).read_text(encoding='utf-8') for dil, ad in (
    ('tr', 'HRMA-Kullanma-Kilavuzu-TR.tex'), ('en', 'HRMA-User-Guide-EN.tex'))}


@pytest.fixture(scope='module')
def degerler():
    hesap = K.hesap_kur()
    return dict(K.degerler(hesap), **G.degerler(hesap))


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_guverte_sahipsiz_sayi_yok(dil):
    assert G.sahipsiz(METIN[dil], dil) == []


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_guverte_sayilari_hesaptandir(dil, degerler):
    assert G.yanlislar(METIN[dil], dil, degerler) == []


@pytest.mark.parametrize('dil,eski,yeni', (
    ('tr', 'doluluk 0,9500,', 'doluluk 0,9400,'), ('en', 'fill 0.9500,', 'fill 0.9400,'),
    ('tr', 'hat ataleti yokken ', 'hat ataleti yokken 9'),
    ('en', 'in both cases: ', 'in both cases: 9'),
    ('tr', "'lik oksitleyici hattıyla ", "'lik oksitleyici hattıyla 9"),
    ('en', '1/s without line inertance, ', '1/s without line inertance, 9')))
def test_guverte_bozulan_sayi_geri_gelir(dil, eski, yeni, degerler):
    assert METIN[dil].count(eski) == 1
    bozuk = METIN[dil].replace(eski, yeni)
    assert G.yanlislar(bozuk, dil, degerler) != []
    assert G.yenile(bozuk, dil, degerler)[0] == METIN[dil]


def test_guverte_sabitleri_kodla_ayni():
    """Bölümde yazan bant, tavan ve ızgara sayıları koddaki sabitlerdir."""
    yazili = ' '.join(G.SABIT.values()).split()
    for yazim, deger in G.KOD().items():
        assert yazim in yazili
        assert float(yazim) == pytest.approx(deger, rel=1e-12), yazim


def test_guverte_ornegi_hukmunu_da_denetler():
    """Hüküm değişirse sayı yazılmaz: cümle yeniden yazılmalıdır."""
    y = {'combustion_analysis': {'stability_analysis': {'chug_loop': {
        'dp_ratio_j': 0.4, 'tau_s': 2e-3, 'tau_c_s': 1.5e-3, 'growth_rate_1_s': 5.0, 'frequency_hz': 90.0}}},
        'feed_system': {'feed_lines': {'oxidizer_main': {
            'length': 2.5, 'diameter': 0.05, 'per_line_mass_flow_kg_s': 6.0}}},
        'chamber_pressure': 50.0}
    with pytest.raises(ValueError, match='hükmü değişti'):
        G.degerler(lambda uc: y)
