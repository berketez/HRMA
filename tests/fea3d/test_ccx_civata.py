"""V308 FEA3D-F1B2 kalem 4 — HRMA ↔ ccx 2.23: ön yük + aralık (ikinci yol).

Bantlar RAPOR §5 / §5.1'de ccx koşmadan ÖNCE yazıldı
(``ccx_civata.BANT``). ccx yoksa gerekçeyle ATLANIR (CI'da ccx yok); kuruluysa
ve yol bozuksa KIRMIZI. İlk kaydın (NLGEOM'suz) başarısız iki ölçüsü RAPOR'da
kayıtlıdır; burada ikinci kayıt (NLGEOM'lu deste) + temassız CA koşulur.
"""

import pytest

from hrma.fea3d import binaries, ccx_run
from tests.fea3d import ccx_civata as cc

_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)
ccx_gerekli = pytest.mark.skipif(
    _CCX['status'] != 'available',
    reason=f'CalculiX 2.23 bu ortamda yok ({_CCX["reason"]}); ikinci yol '
           'yalnız ccx kurulu makinede koşar')


@ccx_gerekli
@pytest.mark.parametrize('kosu', ['CA', 'CBN', 'CC2N', 'CC05N'])
def test_ccx_civata_onceden_yazilmis_bantta(tmp_path, kosu):
    s = cc.karsilastir(kosu, str(tmp_path))
    assert s['ccx']['version'] == '2.23'
    for ad, v in s['vakalar'].items():
        assert all(v['kabul'].values()), (ad, v)
