# tests/cfd_native — C++ CFD yerel çekirdeği bekçileri (N-0a ve sonraki N-* kartları)
"""Ortak derleme/çalıştırma yardımcıları ve "derlenmedi" atlama sınıfı.

ATLAMA SINIFI — "yerel çekirdek derlenmedi" (TEK KAYNAK: bu dosya)
------------------------------------------------------------------
Yerel çekirdek ``native/cfd/derle.sh`` ile derlenir; bunun için cmake,
C++ derleyicisi ve pybind11 + scikit-build-core kurulu bir Python gerekir
(bu makinede ``/Users/apple/HRMA-calisma/venv-native``; ağsız kurulum YOK).
Önkoşul eksikse ``derle.sh`` 3 ile çıkar ve derleme isteyen düğüm
``ATLAMA_ONEKI`` önekli gerekçeyle ATLANIR. Kurallar:

1. Bu sınıf ``tests/support/kanit.py``'nin "kanıt yok: " sınıfından
   AYRIDIR; önekler çakışmaz (``tools/atlama_kapisi.py`` öneki gerekçenin
   BAŞINDA arar).
2. Atlama YALNIZ önkoşul eksikliğinde olur. Derleme ya da yapılandırma
   HATASI (``derle.sh`` çıkış 1) atlama DEĞİL, kırmızıdır.
3. ``HRMA_NATIVE_ZORUNLU=1`` iken önkoşul eksikliği de HATA olur
   (CI yerel derleme işi bu kipte koşar; tests.yml yaması).
4. Atlama yalnız TEST GÖVDESİNDE / fikstürde yapılır, modül düzeyinde
   ASLA (atlama kapısının "toplama düzeyi sıfır" kuralı).
5. Derleme gerektirmeyen düğümler (içe aktarma kapısı, ürün yalıtımı,
   OpenMP fail-closed yapılandırması) her ortamda koşar.

CI'DA SEÇME, ATLAMA DEĞİL (N-0a 2. tur seçenek b; 3. tur Ş5 seçenek ii):
``tools/atlama_kapisi.py`` DEĞİŞMEZ. Ana ``pytest`` işi ve release.yml
YALNIZ ``tests/cfd_native/test_iskelet.py``'yi
``--ignore=tests/cfd_native/test_iskelet.py`` ile toplamaya hiç almaz; bu
yüzden pybind11'siz ortamın atlamaları junit'e girmez ve ATLAMA_BUTCESI'ne
sayılmaz. ``test_kapi.py`` (derleme gerektirmez, atlamasız) ana işte koşar:
``hrma/cfd_native/__init__.py`` süreç İÇİNDE çalışır ve kapsam ölçümüne
girer (ölçüm: N-0a raporu, "Denetçi şartları (3. tur)" Ş5).
``test_iskelet.py`` CI'da yalnız ``cfd-native-mac`` işinde ve
``HRMA_NATIVE_ZORUNLU=1`` ile koşar (yamalar
docs/scofield/raw/OH/A4c/cpp-iskelet/patch/tests_yml.patch ve
release_yml.patch).

ASan ÖN YÜKLEMESİ: debug eklentisi ASan'sız Python yorumlayıcısına
yüklendiği için ASan çalışma zamanı önceden yüklenir
(``asan_on_yukleme_degiskeni``): macOS ``DYLD_INSERT_LIBRARIES`` (ÖLÇÜLDÜ),
Linux ``LD_PRELOAD`` (ÖLÇÜLMEDİ). Windows/MSVC'de ön yükleme yok
(ÖLÇÜLMEDİ; ölçüm devri A4c-4 Windows ölçüm paketi + Ayberk'in Windows
turu).

FUZZ DUMANI: ``fiziksel_durum_uret`` tohumlu, fiziksel (ρ>0, p>0) korunumlu
durum üretir; kâhin fark testlerinin (N-0b) ve çekirdek kartlarının girdi
üretecidir. Bugünkü tüketicisi SoA gidiş-dönüş dumanıdır (test_i).
"""

from __future__ import annotations

import functools
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys

import pytest

#: Atlama gerekçesinin sabit başı ("kanıt yok: " sınıfından AYRI).
ATLAMA_ONEKI = 'yerel çekirdek derlenmedi: '
#: ``1`` iken önkoşul eksikliği atlama değil HATA (CI yerel derleme işi).
NATIVE_ZORUNLU_DEGISKENI = 'HRMA_NATIVE_ZORUNLU'

#: Depo kökü (bu dosya ``tests/cfd_native/__init__.py``).
KOK = pathlib.Path(__file__).resolve().parents[2]
NATIVE = KOK / 'native' / 'cfd'
YAPILANDIRMALAR = ('debug', 'ref', 'fast')

#: Bir derlemenin üst süresi (s). Ölçülen: üç yapılandırma 4-6 s
#: (5 Eki 2026, M4 Max, yüklü makine). Tavan geniş: CI ve soğuk önbellek.
DERLEME_ZAMAN_ASIMI = 600
#: Bir alt süreç çağrısının üst süresi (s).
CALISMA_ZAMAN_ASIMI = 120

#: Alt süreç çıktısı UTF-8 çözülür (Türkçe iletiler; Windows'ta yerel kod
#: sayfası cp1252 olabilir — ÖLÇÜLMEDİ). Bozuk bayt testi düşürmez.
METIN = {'text': True, 'encoding': 'utf-8', 'errors': 'replace'}

#: N-0a girdi üreteçlerinin ortak tohumu (FMA duyarlılık örneği, SoA
#: gidiş-dönüş, fuzz dumanı). Sahte veri değil: tohumlu girdi üreteci.
N0A_TOHUM = 20261005

#: Fuzz dumanı örnek sayısı (kart A4c-3: ≥1000).
FUZZ_ORNEK = 1024
#: Girdi üretecinin aralıkları — fiziksel İDDİA değil, motor iç akışının
#: kaba zarfını kapsayan girdi aralığı (yoğunluk ve basınç log-düzgün).
FUZZ_YOGUNLUK_ARALIGI = (1.0e-4, 1.0e2)      # kg/m^3
FUZZ_BASINC_ARALIGI = (1.0e2, 1.0e8)         # Pa
FUZZ_GAMMA_ARALIGI = (1.1, 5.0 / 3.0)        # ideal gaz özgül ısı oranı
FUZZ_MACH_UST = 5.0

_derlemeler = {}


def yerel_atla(neden):
    """Önkoşul eksik: gerekçeli atlama, ``HRMA_NATIVE_ZORUNLU=1`` ise HATA."""
    gerekce = ATLAMA_ONEKI + neden
    if os.environ.get(NATIVE_ZORUNLU_DEGISKENI) == '1':
        pytest.fail(gerekce + f' ({NATIVE_ZORUNLU_DEGISKENI}=1: atlama yasak)')
    pytest.skip(gerekce)


def derle(cfg, kaynak=NATIVE, cikti_kok=None):
    """``derle.sh <cfg>`` koşturur, ``derleme.json`` sözlüğünü döndürür.

    Varsayılan kaynak/çıktı için oturumda bir kez derlenir (önbellek).
    Çıkış 3 (önkoşul yok) → ``yerel_atla``; diğer sıfır olmayan çıkış →
    ``pytest.fail`` (günlüğün sonu iletide).
    """
    if cfg not in YAPILANDIRMALAR:
        raise ValueError(cfg)
    anahtar = (str(kaynak), str(cikti_kok), cfg)
    if anahtar in _derlemeler:
        return _derlemeler[anahtar]
    # Tam yol: Windows'ta alt süreç 'bash' adını PATH'ten önce System32'de arar ve
    # Git Bash yerine WSL başlatıcısını bulur.
    bash = shutil.which('bash')
    if bash is None:
        yerel_atla('bash yok (derle.sh koşturulamaz)')
    ortam = dict(os.environ)
    if cikti_kok is not None:
        ortam['HRMA_NATIVE_BUILD_ROOT'] = str(cikti_kok)
    try:
        sonuc = subprocess.run(
            [bash, str(pathlib.Path(kaynak) / 'derle.sh'), cfg],
            capture_output=True, env=ortam, timeout=DERLEME_ZAMAN_ASIMI,
            **METIN)
    except subprocess.TimeoutExpired:
        pytest.fail(f'derle.sh {cfg} {DERLEME_ZAMAN_ASIMI} s içinde bitmedi')
    if sonuc.returncode == 3:
        yerel_atla(sonuc.stderr.strip().splitlines()[-1]
                   if sonuc.stderr.strip() else 'derle.sh çıkış 3')
    if sonuc.returncode != 0:
        pytest.fail(f'derle.sh {cfg} çıkış {sonuc.returncode}:\n'
                    f'{sonuc.stderr[-4000:]}')
    kok = pathlib.Path(cikti_kok) if cikti_kok is not None else (
        pathlib.Path(kaynak) / 'build')
    bilgi = json.loads((kok / cfg / 'derleme.json').read_text(encoding='utf-8'))
    _derlemeler[anahtar] = bilgi
    return bilgi


def asan_on_yukleme_degiskeni(sistem=None):
    """ASan çalışma zamanını önceden yükleyen ortam değişkeninin adı.

    macOS ``DYLD_INSERT_LIBRARIES`` — ÖLÇÜLDÜ (5 Eki 2026, Apple clang 21).
    Linux ``LD_PRELOAD`` — ÖLÇÜLMEDİ (gcc'de libasan.so, clang'da
    libclang_rt.asan-<mimari>.so; yol derle.sh'den gelir).
    Diğerleri (Windows/MSVC) ``None`` — ÖLÇÜLMEDİ.
    """
    sistem = sys.platform if sistem is None else sistem
    if sistem == 'darwin':
        return 'DYLD_INSERT_LIBRARIES'
    if sistem.startswith('linux'):
        return 'LD_PRELOAD'
    return None


@functools.lru_cache(maxsize=1)
def _linux_libstdcxx():
    """Linux'ta libasan'dan hemen sonra yüklenecek libstdc++ (yoksa ``None``).

    libasan ``__cxa_throw``'un asılını KENDİ açılışında arar. Python
    libstdc++'a bağlı değildir; eklentiyle sonradan gelir ve ilk C++
    istisnasında süreç "CHECK failed: asan_interceptors.cpp
    ((real___cxa_throw)) != (0)" ile ölür (ÖLÇÜLDÜ, CI 51329531153: istisna
    fırlatan her debug sınaması). Çare: libstdc++ da ön yüklenir."""
    try:
        yol = subprocess.run([os.environ.get('CXX') or 'c++',
                              '-print-file-name=libstdc++.so.6'],
                             capture_output=True, timeout=30,
                             **METIN).stdout.strip()
    except OSError:
        return None
    return yol if os.path.isabs(yol) and os.path.exists(yol) else None


def calistir_ortami(bilgi, ek_yol=()):
    """Eklentiyi yükleyecek alt sürecin ortamı (debug'da ASan çalışma zamanı).

    ÖLÇÜLDÜ (5 Eki 2026, macOS): ASan'lı eklenti Python'da yalnız
    ``DYLD_INSERT_LIBRARIES=<libclang_rt.asan_osx_dynamic.dylib>`` ile
    DOĞRUDAN çağrılan yorumlayıcıda çalışır; Homebrew ``timeout`` ile
    sarılınca "Interceptors are not working" hatası verir. Süre sınırı bu
    yüzden ``subprocess`` zaman aşımıyla konur. Linux'ta aynı yol
    ``LD_PRELOAD`` iledir (ÖLÇÜLMEDİ).
    """
    ortam = dict(os.environ)
    yollar = [bilgi['site'], *map(str, ek_yol)]
    ortam['PYTHONPATH'] = os.pathsep.join(yollar)
    ortam.pop('PYTHONHOME', None)
    degisken = asan_on_yukleme_degiskeni()
    if bilgi.get('asan_runtime') and degisken:
        onceki = ortam.get(degisken)
        ortam[degisken] = (bilgi['asan_runtime'] if not onceki
                           else bilgi['asan_runtime'] + os.pathsep + onceki)
        cxx = _linux_libstdcxx() if degisken == 'LD_PRELOAD' else None
        if cxx:
            ortam[degisken] += os.pathsep + cxx
        # handle_sigfpe=0: Linux'ta libasan SIGFPE'yi kendisi karşılayıp
        # çıkış 1 veriyordu; FP tuzağının sinyali çağırana ulaşsın.
        ortam['ASAN_OPTIONS'] = 'detect_leaks=0:handle_sigfpe=0'
    return ortam


def calistir(bilgi, kod, ek_yol=(), zaman_asimi=CALISMA_ZAMAN_ASIMI):
    """``bilgi['python']`` ile ``-c kod`` koşturur (eklenti yolda)."""
    return subprocess.run(
        [bilgi['python'], '-c', kod], capture_output=True,
        env=calistir_ortami(bilgi, ek_yol), timeout=zaman_asimi,
        cwd=str(KOK), **METIN)


def makine():
    """Rapor satırları için makine özeti (``yüklü makine`` imi dahil)."""
    try:
        yuk = os.getloadavg()
    except (OSError, AttributeError):
        yuk = None
    return {'sistem': platform.system(), 'mimari': platform.machine(),
            'python': sys.version.split()[0], 'yuk_ortalamasi': yuk}


def fiziksel_durum_uret(ndim, n=FUZZ_ORNEK, tohum=N0A_TOHUM):
    """Tohumlu fiziksel korunumlu durum (SoA, ``(ndim + 2, n)``).

    İlkel değişkenler önce üretilir, korunumlular onlardan hesaplanır:
    ρ ve p log-düzgün (pozitif), γ düzgün, hız Mach ≤ ``FUZZ_MACH_UST`` ve
    rastgele yönde. Dönüş sözlüğü: ``cons`` (state.hpp yerleşimi: ρ, ρu_0
    .. ρu_{ndim-1}, ρE), ``rho``, ``p``, ``gamma``, ``u`` (``(ndim, n)``).
    Aynı (ndim, n, tohum) her çağrıda bit-aynı diziyi verir.
    """
    import numpy as np                      # derlenmemiş ortamda da var

    if ndim not in (2, 3):
        raise ValueError(f'ndim yalnız 2 ya da 3 olabilir: {ndim}')
    if n < 1:
        raise ValueError(f'örnek sayısı pozitif olmalı: {n}')
    r = np.random.default_rng([int(tohum), int(ndim)])
    log_rho = np.log10(FUZZ_YOGUNLUK_ARALIGI)
    log_p = np.log10(FUZZ_BASINC_ARALIGI)
    rho = 10.0 ** r.uniform(log_rho[0], log_rho[1], n)
    p = 10.0 ** r.uniform(log_p[0], log_p[1], n)
    gamma = r.uniform(FUZZ_GAMMA_ARALIGI[0], FUZZ_GAMMA_ARALIGI[1], n)
    ses = np.sqrt(gamma * p / rho)
    mach = r.uniform(0.0, FUZZ_MACH_UST, n)
    yon = r.standard_normal((ndim, n))
    yon /= np.linalg.norm(yon, axis=0)
    u = yon * (mach * ses)
    cons = np.empty((ndim + 2, n), dtype=np.float64)
    cons[0] = rho
    cons[1:1 + ndim] = rho * u
    cons[ndim + 1] = p / (gamma - 1.0) + 0.5 * rho * np.sum(u * u, axis=0)
    return {'cons': cons, 'rho': rho, 'p': p, 'gamma': gamma, 'u': u}
