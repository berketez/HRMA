# tests/cfd_native — EULER kulvarı: aynı testler debug ve fast çekirdeğinde
"""Süreç başına tek yapılandırma yüklenebildiği için (test_euler_ortak.cekirdek)
``debug`` ve ``fast`` kendi alt süreçlerinde koşar.

* ``debug`` (ASan + UBSan + sınır denetimi + kayan nokta tuzağı): sözleşme ve
  kâhin testlerinin TAMAMI + kısa doğrulamalar. ASan çalışma zamanı ön
  yüklenir (``calistir_ortami``); numba kapalıdır (JIT, ASan ön yüklemesiyle
  ÖLÇÜLMEDİ).
* ``fast`` (FMA serbest, yapışkan bayrak güvencesi YOK — fpe.hpp): sözleşme
  testleri (fail-closed durum kapısı bayrağa değil açık denetime dayanır) +
  kısa doğrulamalar. Kâhin toleransı SOZLESME.md'ye göre ``ref``'indir;
  burada istenmez.

Uzun kararlı-hâl ve carbuncle koşuları burada seçilmez (ref'te koşar).
"""

from __future__ import annotations

import re
import subprocess
import sys

import pytest

from tests.cfd_native import KOK, METIN, calistir_ortami, derle
from tests.cfd_native.test_euler_ortak import EKLENTI_DEGISKENI, YAPI_DEGISKENI, eklenti_yolu

DOSYA = 'tests/cfd_native/test_euler_%s.py'
KISA_DOGRULAMA = [
    (DOSYA % 'dogrulama') + '::' + ad for ad in (
        'test_sod_kutle_ve_enerji_korunumu',
        'test_durgun_duzgun_gaz_dalgali_duvarda_korunur',
        'test_duzgun_eksenel_akis_carpik_izgarada_korunur')]
#: yapılandırma → (düğümler, en az geçen test)
SECIM = {'debug': ([DOSYA % 'ortak', DOSYA % 'kahin', *KISA_DOGRULAMA], 70),
         'fast': ([DOSYA % 'ortak', *KISA_DOGRULAMA], 25)}


@pytest.mark.parametrize('yapi', SECIM)
def test_euler_testleri_baska_yapilandirmada_gecer(yapi):
    bilgi = derle(yapi)
    secim, en_az = SECIM[yapi]
    ortam = calistir_ortami(bilgi)
    ortam.update({YAPI_DEGISKENI: yapi, EKLENTI_DEGISKENI: eklenti_yolu(bilgi),
                  'HRMA_CFD_DISABLE_NUMBA': '1'})
    ortam['PYTHONPATH'] = str(KOK)
    s = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                        '--no-header', *secim], capture_output=True, env=ortam, cwd=str(KOK),
                       timeout=600, **METIN)
    kuyruk = s.stdout[-3000:] + s.stderr[-3000:]
    assert s.returncode == 0, kuyruk
    assert 'skipped' not in s.stdout.splitlines()[-1], kuyruk
    gecen = int(re.search(r'(\d+) passed', s.stdout).group(1))
    assert gecen >= en_az, kuyruk
    print(f'BİLGİ {yapi}: {gecen} geçti')
