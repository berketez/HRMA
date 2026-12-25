# tests/liquid_native — tank içi sıvı (native/liquid) bekçileri
"""Derleme, atlama sınıfı ve ASan ön yüklemesi ``tests.cfd_native``'den gelir.

Eklenti ALT SÜREÇTE yüklenir (debug'da ASan ve kayan nokta tuzağı pytest
sürecini öldürmesin). ``olcum`` tek alt süreçte bir modülün bütün ``olc_*``
işlevlerini koşar; ``dogrulama`` ``native/liquid/tools/verification.py``'nin bir
koşusunu çalıştırır. Kabul ölçütleri: ``native/liquid/KABUL.md``.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import traceback

from tests.cfd_native import METIN, KOK, calistir_ortami, derle, yerel_atla

NATIVE = KOK / 'native' / 'liquid'
TOOLS = NATIVE / 'tools'
ZAMAN_ASIMI = 420
_IM = '@@SIVI@@'
_onbellek = {}


def _bas_son(m, n=2500):
    """Denetleyici hatanın adını BAŞA, yığını sona yazar; ikisi de gerekir."""
    return m if len(m) <= 2 * n else m[:n] + '\n[...]\n' + m[-n:]


def _ortam(cfg):
    bilgi = derle(cfg, kaynak=NATIVE)
    if sys.version_info[:2] != (3, 12):
        yerel_atla('eklenti cp312; pytest yorumlayıcısı '
                   f'{sys.version_info[0]}.{sys.version_info[1]}')
    ortam = calistir_ortami(bilgi, ek_yol=(KOK, TOOLS))
    ortam['HRMA_LIQUID_BUILD'] = cfg
    for d in ('OMP_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'OPENBLAS_NUM_THREADS'):
        ortam[d] = '1'
    return ortam


def cocuk(modul):
    """Alt süreç gövdesi: modülün bütün ``olc_*`` işlevleri."""
    m = importlib.import_module(modul)
    for ad in sorted(a for a in dir(m) if a.startswith('olc_')):
        try:
            satir = {'ad': ad, 'sonuc': getattr(m, ad)()}
        except Exception:                                  # rapora taşınır
            satir = {'ad': ad, 'hata': traceback.format_exc()}
        print(_IM + json.dumps(satir, default=float), flush=True)


def olcum(cfg, modul, ad):
    if (cfg, modul) not in _onbellek:
        s = subprocess.run(
            [sys.executable, '-c',
             f'from tests.liquid_native import cocuk; cocuk({modul!r})'],
            capture_output=True, env=_ortam(cfg), cwd=str(KOK),
            timeout=ZAMAN_ASIMI, **METIN)
        satirlar = [json.loads(x[len(_IM):]) for x in s.stdout.splitlines()
                    if x.startswith(_IM)]
        _onbellek[cfg, modul] = ({d['ad']: d for d in satirlar}, s)
    sonuc, s = _onbellek[cfg, modul]
    assert ad in sonuc, (f'{cfg}: {ad} sonuç basmadı; alt süreç çıkış {s.returncode}, '
                         f'tamamlananlar {sorted(sonuc)}\n{_bas_son(s.stderr)}')
    assert 'hata' not in sonuc[ad], f'{cfg}: {ad}\n{sonuc[ad].get("hata")}'
    return sonuc[ad]['sonuc']


def dogrulama(kosu, cfg='ref'):
    """``verification.py <kosu>`` çıktısı (oturumda bir kez koşar)."""
    if (cfg, kosu) not in _onbellek:
        s = subprocess.run([sys.executable, str(TOOLS / 'verification.py'), kosu],
                           capture_output=True, env=_ortam(cfg), cwd=str(KOK),
                           timeout=ZAMAN_ASIMI, **METIN)
        assert s.returncode == 0, f'{cfg}: {kosu} çıkış {s.returncode}\n{_bas_son(s.stderr)}'
        _onbellek[cfg, kosu] = json.loads(s.stdout.splitlines()[-1])
    return _onbellek[cfg, kosu]


def arac_yukle(ad):
    """tools/<ad>.py (alt süreçte: PYTHONPATH'te; ana süreçte yol eklenir)."""
    if str(TOOLS) not in sys.path:
        sys.path.append(str(TOOLS))
    os.environ.setdefault('HRMA_LIQUID_BUILD', 'ref')
    return importlib.import_module(ad)
