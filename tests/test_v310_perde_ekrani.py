"""3.1.0: Fırlatma Sahası'nda önerilen halka perdeyi tanka koyup yeniden uçurma.

Uzay denemesinde (22 Ara 2026) program çalkantı kararsızlığını buldu ve perde
önerdi, ama kullanıcı o perdeyi hiçbir ekrandan giremiyordu.
"""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

from hrma.analysis import six_dof_slosh as S

KOK = pathlib.Path(__file__).resolve().parents[1]
SAYFA = (KOK / 'hrma/templates/launch_site.html').read_text(encoding='utf-8')
SOZLUK = (KOK / 'hrma/static/js/i18n_launch_site.js').read_text(encoding='utf-8')

HUKUM = {'genel_hukum': 'CALKANTI_KAYNAKLI_KARARSIZLIK', 'bafl_onerisi': {
    'genlik_orani': 0.05, 'pencere_kapaniyor': True, 'nominal': {'tanklar': [
        {'tank_id': 'oksitleyici', 'oneri': {
            'width_ratio': 0.3707, 'halka_yukseklikleri_m': [1.0, 0.92, 0.84],
            'halka_sayisi': 3, 'blocked_area_ratio': 0.6}},
        {'tank_id': 'yakit', 'oneri': None}]}}}


def _islev(ad):
    """Sayfadaki üst düzey işlevin gövdesi (4 boşluk girintili kapanışa dek)."""
    m = re.search(r'\n    function %s\(.*?\n    }\n' % ad, SAYFA, re.S)
    assert m, ad
    return m.group(0)


def _kos(js):
    node = shutil.which('node')
    if not node:
        pytest.skip('node yok')
    r = subprocess.run([node], input=js, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


def test_oneri_sunucunun_kuraliyla_ayni_girdiye_cevrilir():
    js = _kos(_islev('perdeOneriden') + 'console.log(JSON.stringify('
              'perdeOneriden(%s)))' % json.dumps(HUKUM))
    assert js == S.bafl_girdisi_oneriden(HUKUM['bafl_onerisi'], 'nominal')
    assert set(js) == {'oksitleyici'}       # önerisi olmayan tank girmez


@pytest.mark.parametrize('h', [{}, {'bafl_onerisi': None},
                               {'bafl_onerisi': {'nominal': {'tanklar': []}}}])
def test_oneri_yoksa_perde_yok(h):
    assert _kos(_islev('perdeOneriden') + 'console.log(JSON.stringify('
                'perdeOneriden(%s)))' % json.dumps(h)) is None


def test_perde_yalniz_kendi_motoruyla_gider():
    """Motor değişince eski motorun perdesi yeni uçuşa sızmaz."""
    ortak = """
    var calkantiPerde = null, calkantiPerdeMotoru = null, currentMotorResult = {m: 1};
    function calkantiMotoru() { return 'liquid'; }
    function calkantiDuzeni() { return {ardisik: {sira: ['yakit']}}; }
    """ + _islev('calkantiBloguKur')
    r = _kos(ortak + """
    var a = calkantiBloguKur();
    calkantiPerde = {yakit: {halka_sayisi: 3}}; calkantiPerdeMotoru = currentMotorResult;
    var b = calkantiBloguKur(); currentMotorResult = {m: 2}; var c = calkantiBloguKur();
    console.log(JSON.stringify([a.perde_dizileri || null, b.perde_dizileri || null,
                                c.perde_dizileri || null, calkantiPerde]));""")
    assert r == [None, {'yakit': {'halka_sayisi': 3}}, None, None]


def test_istek_alani_ucta_taniniyor():
    from hrma import app
    assert 'perde_dizileri' in app._CALKANTI_6DOF_ALANLARI


def test_metinler_iki_dilde():
    for k in ('Fit', 'Unfit', 'Fitted', 'FittedTank', 'CurePlainAll',
              'CurePartialAll'):
        assert SOZLUK.count("'site.slosh%s':" % k) == 2, k
