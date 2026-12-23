"""Oda akışının doğrulaması (CFD-R2): kayıtlı sonuçların hükmü ve TUM vakasının canlı koşusu.

Ölçütler: docs/scofield/raw/OH/V310/oda-akisi/KABUL.md. TUM'da duvar ısısı ölçütü (O14)
TUTMADI: ürün duvar ısısını yayımlamaz, bu dosya o kararı da bekler.
"""
import json
import pathlib
import sys

import numpy as np
import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
VERI = KOK / 'data/cfd_referans/chamber'
sys.path.insert(0, str(KOK / 'native/cfd/tools/oda'))
import hukum                                                     # noqa: E402


def test_hukum_dosyasi_sayilardan_hesaplanan_hukumle_ayni():
    kayit = json.loads((VERI / 'hukum.json').read_text(encoding='utf-8'))
    assert kayit == json.loads(json.dumps(hukum.satirlar()))


def test_analitik_olcutler_tutuyor():
    s = {x['no']: x for x in hukum.satirlar() if 'vaka' not in x}
    assert set(s) == {'O1', 'O2', 'O3 (Taylor–Culick)', 'O4'}
    assert all(x['tuttu'] for x in s.values()), s


def test_duvar_isisi_yayimlanmaz_cunku_olcut_tutmadi():
    o14 = [x for x in hukum.satirlar() if x['no'] == 'O14']
    assert o14 and not any(x['tuttu'] for x in o14)
    from hrma.cfd import chamber_post
    metin = pathlib.Path(chamber_post.__file__).read_text(encoding='utf-8')
    assert 'q_W_m2' not in metin and 'heat_flux' not in metin


def test_tum_kamarasi_canli_kosu():
    """Isı bölgesi kipinin TUM koşusu kayıtla aynı sayıları verir (yakınsar, kütle kapanır)."""
    from hrma.cfd_native import available, reason
    if not available('cfd'):
        pytest.skip(f'yerel çekirdek yok: {reason("cfd")}')
    pytest.importorskip('rocketcea')
    import tum
    k = tum.kur('kaba', 0.9).start()
    k.run(seconds=200)
    s, kayit = tum.degerlendir(k), json.loads((VERI / 'tum_kaba_sc0.9.json').read_text(encoding='utf-8'))['isi_bolgesi']
    assert k.converged and abs(s['kutle']) <= 1e-6
    for a in ('O12', 'O13', 'O14_oran', 'q_ort_MW_m2'):
        assert s[a] == pytest.approx(kayit[a], rel=0.02), a
    assert np.isfinite(s['p_bar']).all()
