"""Dış ikililer için TEK yükleyici (F1a kalem 7; B2 Ş6): gmsh, CalculiX (ccx).

Sözleşme: her bileşen için ``{'component', 'status', 'reason', 'version',
'path', ...}``; ``status`` ∈ ``('available', 'not_available')``. Hiçbir
durumda istisna fırlatmaz ve ÇÖKMEZ — tüketici (F1b ikinci yol, F5 uç) gri +
neden gösterir, 500 değil.

* **gmsh** — bu sürümde ürüne GÖMÜLÜ DEĞİL (F1d kartı; F0 GPL lisans geçişi
  önkoşulu). Modül geliştirme ortamında kurulu olsa bile bu yükleyici onu
  İTHAL ETMEZ ve ``not_available`` döner; ``detected_module`` yalnız teşhis
  amaçlı ``importlib.util.find_spec`` sonucudur (ithal yok, yan etki yok).
* **ccx** (CalculiX) — yalnız bağımsız doğrulama ikinci yolu (karar §27-11;
  pakete girmez). Geliştirme yolu ``CCX_DEV_PATH`` (FreeCAD.app içindeki
  2.23). Dosya yoksa / çalıştırılamıyorsa / sürüm ``CCX_EXPECTED_VERSION``
  değilse ``not_available`` + neden. Sürüm, ikili ``-v`` ile ``shell=False``,
  boş olmayan en küçük ortam ve zaman aşımıyla okunur.

Not: yerel C++ CFD eklentisi bu yükleyicide YOKTUR — ürün kodu onu sürücü
kartı (N-7) bağlanana kadar anamaz (o paketin yalıtım bekçisi); yuvası
sonraki kartta açılır.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess

__all__ = ['CCX_DEV_PATH', 'CCX_EXPECTED_VERSION', 'PROBE_TIMEOUT_S',
           'STATUSES', 'probe_gmsh', 'probe_ccx', 'probe_all']

STATUSES = ('available', 'not_available')
#: Geliştirme makinesindeki CalculiX (T-2 A1 §4 ölçümünün ikilisi).
CCX_DEV_PATH = '/Applications/FreeCAD.app/Contents/Resources/bin/ccx'
#: Kıyas ölçümlerinin yapıldığı sürüm (A1 §4: 2.23).
CCX_EXPECTED_VERSION = '2.23'
#: ``ccx -v`` zaman aşımı [s]. Ölçüldü: yanıt < 0,1 s; 10 s yalnız asılmaya
#: karşı tavandır.
PROBE_TIMEOUT_S = 10.0
_SURUM = re.compile(r'Version\s+([0-9]+\.[0-9]+)')


def _sonuc(component, status, reason, **ek):
    d = {'component': component, 'status': status, 'reason': reason,
         'version': None, 'path': None}
    d.update(ek)
    return d


def probe_gmsh() -> dict:
    """gmsh: bu sürümde ürün bağımlılığı değil → her zaman ``not_available``."""
    try:
        bulundu = importlib.util.find_spec('gmsh') is not None
    except (ImportError, ValueError):
        bulundu = False
    return _sonuc(
        'gmsh', 'not_available',
        'gmsh bu sürümde ürüne gömülü değil (F1d kartı; F0 lisans geçişi '
        'önkoşulu) — ortamda kurulu olsa bile yüklenmez',
        detected_module=bool(bulundu))


def probe_ccx(path: str = CCX_DEV_PATH, timeout: float = PROBE_TIMEOUT_S) -> dict:
    """CalculiX ikilisi: var mı, çalışıyor mu, sürümü beklenen mi."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return _sonuc('ccx', 'not_available',
                      f'ccx yolu mutlak bir yol olmalı: {path!r}')
    if not os.path.isfile(path):
        return _sonuc('ccx', 'not_available', f'ccx bulunamadı: {path}',
                      path=path)
    if not os.access(path, os.X_OK):
        return _sonuc('ccx', 'not_available',
                      f'ccx çalıştırılabilir değil: {path}', path=path)
    try:
        cikti = subprocess.run(
            [path, '-v'], capture_output=True, text=True, timeout=timeout,
            shell=False, env={'PATH': '/usr/bin:/bin', 'OMP_NUM_THREADS': '1'},
            stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return _sonuc('ccx', 'not_available',
                      f'ccx -v {timeout:g} s içinde yanıt vermedi', path=path)
    except OSError as exc:
        return _sonuc('ccx', 'not_available', f'ccx çalıştırılamadı: {exc}',
                      path=path)
    m = _SURUM.search((cikti.stdout or '') + (cikti.stderr or ''))
    if not m:
        return _sonuc('ccx', 'not_available',
                      'ccx sürümü okunamadı ("Version x.y" yok)', path=path)
    surum = m.group(1)
    if surum != CCX_EXPECTED_VERSION:
        return _sonuc('ccx', 'not_available',
                      f'ccx sürümü {surum}, beklenen {CCX_EXPECTED_VERSION} '
                      '(kıyas tabanı bu sürümde ölçüldü)', path=path,
                      version=surum)
    return _sonuc('ccx', 'available', None, path=path, version=surum)


def probe_all() -> dict:
    """Bütün bileşenler: ``{'gmsh': {...}, 'ccx': {...}}``."""
    return {'gmsh': probe_gmsh(), 'ccx': probe_ccx()}
