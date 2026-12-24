"""CalculiX (ccx) ikinci yol koşucusu + çıktı okuyucusu (V308 FEA3D kalem 6; F1b).

Karar §27-11: ccx pakete GİRMEZ; yalnız bağımsız doğrulama ikinci yoludur.
Bu modül ``inp3d`` ile yazılmış bir girdiyi AYRI SÜREÇTE, verilen geçici
dizinde koşturur ve sonuçları okur. İkili ``binaries.probe_ccx`` ile
denetlenir (sürüm 2.23); yoksa ``CcxUnavailableError`` (tüketici gri +
neden gösterir / test gerekçeyle atlar).

KAPILAR
-------
* ``subprocess.run([ccx, '-i', iş], shell=False)``, en küçük ortam
  (``PATH`` + iş parçacığı sayısı), ``stdin`` kapalı, süre tavanı
  ``CCX_TIMEOUT_S``; aşılırsa süreç öldürülür → ``CcxRunError``.
* Çalışma dizini var olan mutlak dizin olmalı; iş adı ``inp3d.INP_JOB_RE``.
* Çıktı dosyası boyut tavanı ``CCX_MAX_OUTPUT_BYTES`` (okumadan önce).
* ccx "*ERROR" yazarsa ya da çıkış kodu ≠ 0 ise → ``CcxRunError`` (adlı).

ÇIKTI BİÇİMİ (ccx 2.23)
-----------------------
* ``.dat``: ``*NODE PRINT`` → "displacements (vx,vy,vz) for set NALL" bloğu,
  düğüm başına 3 değer (E notasyonu, 7 anlamlı basamak). ``*EL PRINT S`` →
  "stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz)" bloğu (Voigt sırası
  HRMA ile AYNI: xx, yy, zz, xy, xz, yz).
* ``.frd`` (ASCII): ``-4 DISP`` ve ``-4 STRESS`` blokları; satır
  `` -1`` + düğüm (I10) + değerler (E12.5, 6 anlamlı basamak). STRESS
  sırası SXX SYY SZZ SXY SYZ SZX → HRMA sırasına (xx, yy, zz, xy, xz, yz)
  çevrilir. Düğüm değerleri ccx'in integrasyon noktasından dış değerleyip
  ortaladığı değerlerdir (HRMA SPR'sinden FARKLI yöntem).
"""

from __future__ import annotations

import os
import re
import subprocess
import time

import numpy as np

from hrma.fea3d import binaries
from hrma.fea3d.inp3d import INP_JOB_RE

__all__ = ['CCX_PATH', 'CCX_TIMEOUT_S', 'CCX_MAX_OUTPUT_BYTES', 'CCX_THREADS',
           'CcxUnavailableError', 'CcxRunError', 'probe', 'run_ccx',
           'read_dat', 'read_frd']

#: Kıyas ikilisi: F1a'nın TEK yükleyicisindeki yol (``binaries.CCX_DEV_PATH``,
#: FreeCAD.app içindeki ccx 2.23). Not (19 Kas ölçümü): Homebrew
#: ``/opt/homebrew/bin/ccx_2.23`` bu makinede ÇALIŞMIYOR — dyld
#: ``libarpack.2.dylib`` bulamıyor (bağımlılık kurulu değil; RAPOR).
CCX_PATH = binaries.CCX_DEV_PATH
#: HRMA seçimi (asılmaya karşı tavan): V1 kabul ağında (68 145 DOF) ccx
#: ölçülen duvar süresi RAPOR'da (yüklü makinede birkaç saniye); 600 s
#: o ölçümün iki mertebe üstü.
CCX_TIMEOUT_S = 600.0
#: HRMA seçimi: tek çıktı dosyası en çok 512 MiB (V1 kabul ağında .dat
#: ve .frd RAPOR'da ölçülü, ~10 MB mertebesi).
CCX_MAX_OUTPUT_BYTES = 512 * 1024 * 1024
#: ccx iş parçacığı (paylaşılan makine kuralı: en çok 2).
CCX_THREADS = 2

_SAYI = r'[-+]?\d+(?:\.\d*)?(?:[Ee][-+]?\d+)?'


class CcxUnavailableError(RuntimeError):
    """ccx ikilisi yok / sürümü beklenen değil."""


class CcxRunError(RuntimeError):
    """ccx koşusu başarısız (hata, süre, boyut, okunamayan çıktı)."""


def probe(path=CCX_PATH):
    r = binaries.probe_ccx(path)
    return r


def _boyut_kapisi(yol):
    if not os.path.isfile(yol):
        raise CcxRunError(f'ccx çıktısı yok: {os.path.basename(yol)}')
    boy = os.path.getsize(yol)
    if boy > CCX_MAX_OUTPUT_BYTES:
        raise CcxRunError(f'ccx çıktısı {boy} bayt > tavan '
                          f'{CCX_MAX_OUTPUT_BYTES}')
    return boy


def run_ccx(workdir, job_name, path=CCX_PATH, timeout=CCX_TIMEOUT_S):
    """``<workdir>/<job>.inp``'i koşturur. Dönüş: bilgi sözlüğü."""
    durum = probe(path)
    if durum['status'] != 'available':
        raise CcxUnavailableError(durum['reason'])
    if not isinstance(job_name, str) or not INP_JOB_RE.match(job_name):
        raise CcxRunError('iş adı geçersiz')
    wd = os.fspath(workdir)
    if not os.path.isabs(wd) or not os.path.isdir(wd):
        raise CcxRunError('çalışma dizini var olan mutlak bir dizin olmalı')
    if not os.path.isfile(os.path.join(wd, job_name + '.inp')):
        raise CcxRunError('girdi dosyası yok')
    ortam = {'PATH': '/usr/bin:/bin', 'OMP_NUM_THREADS': str(CCX_THREADS),
             'CCX_NPROC_EQUATION_SOLVER': str(CCX_THREADS)}
    t0 = time.perf_counter()
    try:
        p = subprocess.run([path, '-i', job_name], cwd=wd, env=ortam,
                           shell=False, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise CcxRunError(f'ccx {timeout:g} s içinde bitmedi') from exc
    except OSError as exc:
        raise CcxRunError(f'ccx çalıştırılamadı: {exc}') from exc
    duvar = time.perf_counter() - t0
    cikti = (p.stdout or '') + (p.stderr or '')
    if p.returncode != 0 or '*ERROR' in cikti:
        hata = [s for s in cikti.splitlines() if '*ERROR' in s][:3]
        raise CcxRunError(f'ccx başarısız (çıkış {p.returncode}): {hata}')
    uyarilar = [s.strip() for s in cikti.splitlines() if '*WARNING' in s]
    dat = os.path.join(wd, job_name + '.dat')
    frd = os.path.join(wd, job_name + '.frd')
    return {'wall_s': duvar, 'version': durum['version'], 'path': path,
            'dat': dat, 'frd': frd, 'dat_bytes': _boyut_kapisi(dat),
            'frd_bytes': _boyut_kapisi(frd), 'warnings': uyarilar[:20],
            'n_warnings': len(uyarilar)}


def _blok_zamani(satir):
    m = re.search(rf'time\s+({_SAYI})', satir)
    return float(m.group(1)) if m else None


def read_dat(yol, n_nodes, n_elems, time=None):
    """``.dat`` → (U (N, 3), S_ip (E, 4, 6)). Eksik/çift değer → hata.

    ``time`` verilirse yalnız başlığındaki zaman ona eşit bloklar okunur
    (çok adımlı / artımlı koşu: adım k'nın sonu zaman k'dır; V308
    FEA3D-F1B2). Verilmezse ikinci blok "çift" sayılır (eski davranış)."""
    _boyut_kapisi(yol)
    U = np.full((n_nodes, 3), np.nan)
    S = np.full((n_elems, 4, 6), np.nan)
    blok = None
    satir_re = re.compile(rf'^\s*(\d+)\s+((?:{_SAYI}\s+)*{_SAYI})\s*$')
    with open(yol, encoding='ascii', errors='strict') as f:
        for satir in f:
            if 'displacements' in satir or 'stresses' in satir:
                t = _blok_zamani(satir)
                if time is not None and (t is None or abs(t - time) > 1e-6 *
                                         max(1.0, abs(time))):
                    blok = None
                    continue
                blok = 'U' if 'displacements' in satir else 'S'
                continue
            if satir.strip() and not satir_re.match(satir) and \
                    'for set' in satir:
                blok = None
                continue
            m = satir_re.match(satir)
            if not m or blok is None:
                continue
            alanlar = satir.split()
            if blok == 'U' and len(alanlar) == 4:
                n = int(alanlar[0]) - 1
                if not 0 <= n < n_nodes or not np.isnan(U[n, 0]):
                    raise CcxRunError(f'.dat düğüm {n + 1} aralık dışı/çift')
                U[n] = [float(x) for x in alanlar[1:]]
            elif blok == 'S' and len(alanlar) == 8:
                e, ip = int(alanlar[0]) - 1, int(alanlar[1]) - 1
                if not (0 <= e < n_elems and 0 <= ip < 4) or \
                        not np.isnan(S[e, ip, 0]):
                    raise CcxRunError(f'.dat eleman {e + 1}/{ip + 1} '
                                      'aralık dışı/çift')
                S[e, ip] = [float(x) for x in alanlar[2:]]
    if np.isnan(U).any() or np.isnan(S).any():
        raise CcxRunError(f'.dat eksik: {int(np.isnan(U[:, 0]).sum())} düğüm, '
                          f'{int(np.isnan(S[:, :, 0]).sum())} nokta')
    return U, S


def _frd_sayilar(satir, n):
    """`` -1`` + I10 + n×E12.5 sabit genişlik (değerler bitişik olabilir)."""
    dugum = int(satir[3:13])
    return dugum, [float(satir[13 + 12 * i:25 + 12 * i]) for i in range(n)]


def read_frd(yol, n_nodes):
    """``.frd`` (ASCII) → (U (N, 3), S_düğüm (N, 6) HRMA Voigt sırası)."""
    _boyut_kapisi(yol)
    U = np.full((n_nodes, 3), np.nan)
    S = np.full((n_nodes, 6), np.nan)
    blok = None
    with open(yol, encoding='ascii', errors='strict') as f:
        for satir in f:
            if satir.startswith(' -4'):
                ad = satir[3:].split()[0]
                blok = {'DISP': 'U', 'STRESS': 'S'}.get(ad)
                continue
            if satir.startswith(' -3'):
                blok = None
                continue
            if blok and satir.startswith(' -1'):
                if blok == 'U':
                    n, v = _frd_sayilar(satir, 3)
                    U[n - 1] = v
                else:
                    n, v = _frd_sayilar(satir, 6)
                    # ccx: SXX SYY SZZ SXY SYZ SZX → HRMA: xx yy zz xy xz yz
                    S[n - 1] = [v[0], v[1], v[2], v[3], v[5], v[4]]
    if np.isnan(U).any() or np.isnan(S).any():
        raise CcxRunError('.frd DISP/STRESS eksik')
    return U, S
