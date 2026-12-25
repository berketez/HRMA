# -*- coding: utf-8 -*-
"""N-0a · cpp-iskelet — C++ CFD yerel çekirdeğinin derleme iskeleti bekçisi.

Kart: T-2 v4 A4c-3 (N-0a kısmı; karar §28-4). Kalem 4 a-g:

a. Üç yapılandırma (debug|ref|fast) -Werror ile derlenir, sıfır derleyici
   uyarısı; -Werror gerçekten hata üretir (uyarı üreten kaynak DERLENMEZ).
b. debug: sınır taşması (span_checked::at; ASan'ın göremediği görünüm
   taşması), ASan yığın taşması, UBSan işaretli taşma, 0/0'da donanım
   tuzağı (SIGILL arm64 / SIGFPE x86) ve tuzağın çekirdek dışına SIZMAMASI.
c. ref'te FMA kapalı: a*b+c, iki ayrı yuvarlamalı bağımsız formülle
   (NumPy) bit-aynı; fast'taki fark bilgi satırı.
d. SoA gidiş-dönüş bit-aynı (NDIM=2 ve 3).
e. registry: _selftest kaydı görünür; bindings.cpp'ye dokunmadan eklenen
   geçici .cpp'nin kaydı da görünür (ters kanıt; geçici ağaç tmp_path'te).
   İLERİ UYUMLU (2. tur, Ş2): tam liste değil üç koşul — beklenen adlar ⊆
   kayıt, kayıt sıralı, kayıt yinelenmesiz; sonraki kartların meşru
   kayıtları bekçiyi kırmaz. Yinelenen ad modülü ImportError ile düşürür.
f. OpenMP varsayılan KAPALI; OpenMP bulunamazken AÇIK yapılandırma
   anlaşılır mesajla durur.
g. Ürün yalıtımı: ürün hrma.cfd_native'i içe aktarmaz.
h. Kayan nokta kapsamı (2. tur, Ş3): fpe::Guard YALNIZ HRMA_FPE_SCOPE ile
   ve gövdenin başında kurulur; makro FENV_ACCESS pragmasını taşır
   (statik bekçi + clang derleyici ters kanıtı). 3. tur (denetçi Ş1, Ş2):
   bekçi native/cfd/src'nin BÜTÜN ağacını tarar (alt dizinler, .h/.inl/
   .ipp/...); dosya kapsamlı HRMA_FENV_ACCESS_FILE kuralı (fpe.hpp) statik
   olarak zorlanır; ref'te yardımcı işlevdeki 0/0 yapışkan bayrağı
   yakalanır (davranış).
i. Fuzz dumanı (2. tur, Ş6): tohumlu fiziksel durum üreteci (ρ>0, p>0,
   NDIM 2/3, ≥1000 örnek) + SoA gidiş-dönüş, NaN yok.
d (3. tur, denetçi Ş3): store_cons çıkışı, prim(v) ve work(k) görünümleri
   bit-aynı gidiş-dönüş; debug'da görünüm dizini aralık dışı → "HRMA sınır
   hatası".

İçe aktarma kapısının süreç İÇİ sınaması (derleme gerektirmez; ana CI
işinde koşar, kapsam ölçümüne girer) ayrı dosyadadır: test_kapi.py.

Derleme isteyen düğümler önkoşul eksikse "yerel çekirdek derlenmedi: "
sınıfıyla atlanır (tests/cfd_native/__init__.py); derleme HATASI kırmızıdır.
Eklenti her zaman ALT SÜREÇTE yüklenir (debug'da ASan çalışma zamanı ve
tuzak/abort sinyalleri pytest sürecini öldürmesin diye).
"""

from __future__ import annotations

import fractions
import hashlib
import json
import os
import pathlib
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import textwrap

import pytest

from tests.cfd_native import (CALISMA_ZAMAN_ASIMI, FUZZ_ORNEK, KOK, METIN,
                              N0A_TOHUM, NATIVE, YAPILANDIRMALAR,
                              asan_on_yukleme_degiskeni, calistir,
                              calistir_ortami, derle, fiziksel_durum_uret,
                              makine, yerel_atla)

DARWIN_ARM64 = sys.platform == 'darwin' and platform.machine() == 'arm64'
WINDOWS = sys.platform == 'win32'

#: FMA duyarlılık örneği (tohum: tests/cfd_native/__init__.py N0A_TOHUM).
FMA_N = 100_000
#: Fraction ile doğru yuvarlanmış FMA'nın hesaplandığı alt örnek.
FMA_KESIN_N = 4_000


def _md5(yol):
    return hashlib.md5(pathlib.Path(yol).read_bytes()).hexdigest()


def _derleme_komutlari(bilgi):
    yol = pathlib.Path(bilgi['compile_commands'])
    if not yol.is_file():
        pytest.fail(f'compile_commands.json yok: {yol} (CMAKE_EXPORT_COMPILE_'
                    'COMMANDS açık olmalı; Visual Studio üreteci bunu yazmaz)')
    return json.loads(yol.read_text(encoding='utf-8'))


def _json_cikti(sonuc):
    """Alt sürecin son stdout satırını JSON olarak çözer."""
    assert sonuc.returncode == 0, (
        f'alt süreç çıkış {sonuc.returncode}\nSTDOUT:\n{sonuc.stdout[-2000:]}'
        f'\nSTDERR:\n{sonuc.stderr[-4000:]}')
    return json.loads(sonuc.stdout.strip().splitlines()[-1])


def _sinyal_ile_oldu(sonuc, *sinyaller):
    return any(sonuc.returncode == -int(s) for s in sinyaller)


# ---------------------------------------------------------------------------
# a. Üç yapılandırma, -Werror, sıfır uyarı
# ---------------------------------------------------------------------------

#: Yapılandırma başına ZORUNLU derleyici bayrakları (clang/gcc).
BAYRAKLAR = {
    'debug': ('-O1', '-g', '-fno-omit-frame-pointer', '-ffp-contract=off',
              '-fsanitize=address,undefined',
              '-fno-sanitize-recover=undefined',
              '-DHRMA_BOUNDS_CHECK=1', '-DHRMA_FPE_TRAP=1',
              '-DHRMA_FENV_FILE_ACCESS=1'),
    'ref': ('-O2', '-ffp-contract=off', '-fno-fast-math',
            '-DHRMA_BOUNDS_CHECK=0', '-DHRMA_FPE_TRAP=0',
            '-DHRMA_FENV_FILE_ACCESS=1'),
    'fast': ('-O3', '-ffp-contract=fast',
             '-DHRMA_BOUNDS_CHECK=0', '-DHRMA_FPE_TRAP=0',
             '-DHRMA_FENV_FILE_ACCESS=0'),
}
UYARI_HATA = ('-Wall', '-Wextra', '-Werror')
#: Yalnız sözdizimi/anlam denetimi yapan derleyici seçeneği.
SOZDIZIMI = '-fsyntax-only'
#: Tek başına gelen ``-c`` / ``-o x`` yanında atılacak MSVC çıktı seçenekleri.
MSVC_CIKTI = ()
if WINDOWS:
    # MSVC karşılıkları (native/cfd/CMakeLists.txt if(MSVC) dalı; Ninja ile derlenir).
    _TANIM = {c: tuple(b for b in v if b.startswith('-D')) for c, v in BAYRAKLAR.items()}
    BAYRAKLAR = {
        'debug': ('/Od', '/Zi', '/fsanitize=address', '/fp:strict', *_TANIM['debug']),
        'ref': ('/O2', '/fp:precise', *_TANIM['ref']),
        'fast': ('/O2', '/fp:precise', '/fp:contract', *_TANIM['fast']),
    }
    UYARI_HATA = ('/W4', '/WX', '/permissive-', '/utf-8', '/bigobj')
    SOZDIZIMI = '/Zs'
    MSVC_CIKTI = ('/Fo', '/Fd', '/FS', '/showIncludes')


def _girdisiz_komut(komut):
    """compile_commands girdisinden kaynak ve çıktı argümanlarını çıkarır."""
    parcalar = (shlex.split(komut['command'], posix=not WINDOWS)
                if 'command' in komut else list(komut['arguments']))
    sonuc, atla = [], False
    for p in parcalar:
        if atla:
            atla = False
        elif p == '-c' and WINDOWS:
            continue                       # MSVC: ardındaki kaynak ayrıca atılır
        elif p in ('-MT', '-MD') and WINDOWS:
            # MSVC'de bunlar çalışma kitaplığı seçimidir, argüman ALMAZ. GCC'nin
            # bağımlılık seçeneği sanılınca ardındaki /W4 düşüyordu; /WX tek
            # başına kaldığından uyarı hiç doğmuyordu (CI 51312…–51412771664).
            sonuc.append(p)
        elif p in ('-o', '-c', '-MF', '-MT'):
            atla = True
        elif p == '-MD' or p.strip('"') == komut['file'] or (
                pathlib.PurePath(p.strip('"')) == pathlib.PurePath(komut['file'])) or (
                MSVC_CIKTI and p.startswith(MSVC_CIKTI)):
            continue
        else:
            sonuc.append(p.strip('"') if WINDOWS else p)
    return sonuc


def test_a_msvc_komutundan_uyari_seviyesi_dusmez(monkeypatch):
    """MSVC komutu ayıklanırken /W4 kalır, kaynak ve çıktı gider (Mac'te de koşar)."""
    modul = sys.modules[__name__]
    monkeypatch.setattr(modul, 'WINDOWS', True)
    monkeypatch.setattr(modul, 'MSVC_CIKTI', ('/Fo', '/Fd', '/FS', '/showIncludes'))
    dosya = 'D:/a/HRMA/native/cfd/src/selftest.cpp'
    for kitaplik in ('-MT', '-MD'):
        komut = {'file': dosya, 'command': (
            f'cl.exe /nologo /TP -std:c++17 {kitaplik} /W4 /WX /utf-8 /O2 '
            f'/FoCMakeFiles/x.obj /FdCMakeFiles/ /FS -c {dosya}')}
        assert _girdisiz_komut(komut) == [
            'cl.exe', '/nologo', '/TP', '-std:c++17', kitaplik, '/W4', '/WX',
            '/utf-8', '/O2']


def _derleme_gereksinimleri():
    """native/cfd/requirements-build.txt → {ad: sürüm} (TEK kaynak, §11)."""
    pin = {}
    for satir in (NATIVE / 'requirements-build.txt').read_text(
            encoding='utf-8').splitlines():
        satir = satir.split('#', 1)[0].strip()
        if satir:
            m = re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)', satir)
            assert m, f'requirements-build.txt: "==" ile sabitlenmemiş: {satir}'
            pin[m.group(1)] = m.group(2)
    return pin


def test_a_derleme_bagimliliklari_tek_kaynak():
    """Statik (3. tur Ş7, §11): sürümler yalnız requirements-build.txt'te."""
    pin = _derleme_gereksinimleri()
    assert set(pin) == {'pybind11', 'scikit-build-core'}, pin
    derle_sh = (NATIVE / 'derle.sh').read_text(encoding='utf-8')
    assert 'requirements-build.txt' in derle_sh
    for ad, surum in pin.items():
        assert f'{ad}=={surum}' not in derle_sh, (ad, 'derle.sh içinde kopya')


@pytest.mark.parametrize('cfg', YAPILANDIRMALAR)
def test_a_yapilandirma_werror_ile_sifir_uyari(cfg):
    bilgi = derle(cfg)
    assert bilgi['derleyici_uyari_sayisi'] == 0, bilgi['derleyici_uyarilari']
    # Derleme, requirements-build.txt'teki sürümlerle yapıldı (derle.sh denetler).
    assert bilgi['derleme_bagimliliklari'] == _derleme_gereksinimleri(), bilgi
    komutlar = _derleme_komutlari(bilgi)
    kaynaklar = sorted(pathlib.Path(k['file']).name for k in komutlar)
    assert {'bindings.cpp', 'selftest.cpp'} <= set(kaynaklar), kaynaklar
    for k in komutlar:
        parcalar = shlex.split(k['command']) if 'command' in k else k['arguments']
        eksik = [b for b in UYARI_HATA + BAYRAKLAR[cfg] if b not in parcalar]
        assert not eksik, f'{k["file"]} ({cfg}): eksik bayrak {eksik}'
        # Optimizasyon düzeyinin TEK kaynağı CMakeLists.txt: başka -O yok.
        o_bayraklari = [p for p in parcalar if re.fullmatch(r'[-/]O\w*', p)]
        assert o_bayraklari == [BAYRAKLAR[cfg][0]], (k['file'], o_bayraklari)
        if cfg != 'fast':
            assert '-ffp-contract=fast' not in parcalar
            assert '-ffast-math' not in parcalar
    sonuc = calistir(bilgi, 'import json, hrma_cfd_native as m; '
                            'print(json.dumps(m.build_info()))')
    info = _json_cikti(sonuc)
    assert info['build'] == cfg
    assert info['bounds_check'] is (cfg == 'debug')
    assert info['fpe_trap'] is (cfg == 'debug')
    # Dosya kapsamlı FENV (3. tur Ş2): debug ve ref'te açık, fast'ta kapalı.
    assert info['fenv_file_access'] is (cfg != 'fast')
    assert info['fp_contract'] == ('fast' if cfg == 'fast' else 'off')
    assert info['cxx_standard'] >= 201703


def test_a_msvc_dali_uyari_hata_ve_utf8():
    """Statik (derleme gerektirmez): MSVC dalı /W4 /WX /permissive- /utf-8 taşır.

    Bu düğüm yalnız CMake metnini kilitler; gerçek MSVC derlemesi
    ``cfd-native-windows`` CI işindedir. /bigobj: NO_EXTRAS pybind11'in
    windows_extras'ını (dolayısıyla /bigobj'u) kapatır.
    """
    cmake = (NATIVE / 'CMakeLists.txt').read_text(encoding='utf-8')
    dal = re.search(r'^if\(MSVC\)\n(.*?)^else\(\)', cmake, re.M | re.S)
    assert dal, 'CMakeLists.txt MSVC dalı yok'
    satir = re.search(r'^\s*target_compile_options\(hrma_cfd_native PRIVATE (/W4[^)]*)\)',
                      dal.group(1), re.M)
    assert satir, dal.group(1)[:400]
    bayraklar = satir.group(1).split()
    for b in ('/W4', '/WX', '/permissive-', '/utf-8', '/bigobj'):
        assert b in bayraklar, (b, bayraklar)


def test_a_werror_uyariyi_gercekten_hataya_cevirir(tmp_path):
    """Ters kanıt: ref derleme komutuyla uyarı üreten kaynak DERLENMEZ."""
    bilgi = derle('ref')
    komut = next(k for k in _derleme_komutlari(bilgi)
                 if pathlib.Path(k['file']).name == 'selftest.cpp')
    kaynak = tmp_path / 'uyari_uretir.cpp'
    # MSVC'de tek uyarıya güvenilmez: C4189 /Zs'te, C4244 (daraltan dönüşüm)
    # gerçek derlemede de çıkmadı (ölçüldü, CI 51354285788 ve 51379412929).
    # Dört ayrı uyarı: kullanım dışı işlev (C4996), kullanılmayan parametre
    # (C4100), kullanılmayan yerel (C4189), işaretli/işaretsiz kıyas (C4018).
    kaynak.write_text(
        '[[deprecated("eski")]] int hrma_eski(int);\n'
        'int hrma_uyari(int x, unsigned u, int p) {\n'
        '  int kullanilmayan = x;\n'
        '  return x < u ? hrma_eski(x) : 0;\n}\n' if WINDOWS
        else 'int hrma_uyari(int x) { int kullanilmayan = x; '
             'return 0; }\n', encoding='utf-8')
    # MSVC'nin /Zs kipi bu uyarıyı vermiyor (ölçüldü, CI 51368442105): orada
    # gerçekten derlenir, çıktı geçici dizine gider.
    son = (['/c', f'/Fo{tmp_path / "uyari.obj"}'] if WINDOWS else [SOZDIZIMI])
    yeni = _girdisiz_komut(komut) + son + [str(kaynak)]
    sonuc = subprocess.run(yeni, capture_output=True,
                           cwd=komut['directory'], timeout=CALISMA_ZAMAN_ASIMI,
                           **METIN)
    assert sonuc.returncode != 0, (
        '-Werror etkin değil: uyarı üreten kaynak derlendi\nkomut: '
        + ' '.join(yeni) + '\n' + sonuc.stdout + sonuc.stderr)
    metin = sonuc.stdout + sonuc.stderr                # MSVC tanıyı stdout'a yazar
    beklenen = ('error C2220',) if WINDOWS else ('error:', 'unused')
    assert all(b in metin for b in beklenen), metin


# ---------------------------------------------------------------------------
# b. debug: sanitizer, sınır denetimi, kayan nokta tuzağı
# ---------------------------------------------------------------------------

def _debug():
    bilgi = derle('debug')
    if asan_on_yukleme_degiskeni() and not bilgi.get('asan_runtime'):
        pytest.fail('debug derlemesinde ASan çalışma zamanı yolu yok '
                    f'(derleme.json asan_runtime; {sys.platform})')
    return bilgi


def test_b_asan_on_yukleme_platform_tablosu(monkeypatch):
    """Derleme gerektirmez: macOS DYLD_INSERT_LIBRARIES (ölçüldü), Linux
    LD_PRELOAD (ölçüldü, CI 23 Ara 2026), Windows yok; mevcut ön yükleme
    ezilmez."""
    assert asan_on_yukleme_degiskeni('darwin') == 'DYLD_INSERT_LIBRARIES'
    assert asan_on_yukleme_degiskeni('linux') == 'LD_PRELOAD'
    assert asan_on_yukleme_degiskeni('win32') is None
    sahte = {'site': '/yok/site', 'asan_runtime': '/yok/libasan.so'}
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setenv('LD_PRELOAD', '/onceki.so')
    ortam = calistir_ortami(sahte)
    # Linux'ta sona libstdc++ eklenir (istisna yakalama); sıra değişmez.
    assert ortam['LD_PRELOAD'].split(os.pathsep)[:2] == [
        '/yok/libasan.so', '/onceki.so']
    assert ortam['ASAN_OPTIONS'].split(':')[0] == 'detect_leaks=0'
    assert 'DYLD_INSERT_LIBRARIES' not in ortam or (
        ortam['DYLD_INSERT_LIBRARIES'] == os.environ.get('DYLD_INSERT_LIBRARIES'))
    monkeypatch.setattr(sys, 'platform', 'win32')
    assert 'ASAN_OPTIONS' not in calistir_ortami(sahte) or (
        os.environ.get('ASAN_OPTIONS') is not None)
    # ASan'sız yapılandırmada ön yükleme yok.
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.delenv('LD_PRELOAD', raising=False)
    assert 'LD_PRELOAD' not in calistir_ortami({'site': '/yok/site'})


def test_b_sinir_tasmasi_span_checked_at_yakalar():
    """Görünüm 8, blok 16: ASan susar; yalnız span_checked::at yakalar."""
    sonuc = calistir(_debug(), 'import hrma_cfd_native as m; '
                               'print(m._selftest.bounds_view_overflow())')
    assert sonuc.returncode != 0, ('sınır taşması YAKALANMADI; çıktı: '
                                   + sonuc.stdout)
    assert 'HRMA sınır hatası: dizin 8, boyut 8' in sonuc.stderr, sonuc.stderr
    if not WINDOWS:
        assert _sinyal_ile_oldu(sonuc, signal.SIGABRT), sonuc.returncode


def test_b_asan_yigin_tasmasini_yakalar():
    sonuc = calistir(_debug(), 'import hrma_cfd_native as m; '
                               'm._selftest.heap_overflow()')
    assert sonuc.returncode != 0
    # GCC'de aynı taşmayı UBSan'ın nesne boyu denetimi (object-size) ASan'dan
    # ÖNCE yakalar (ölçüldü, CI 51329531153): ikisi de süreci durdurur.
    assert ('AddressSanitizer: heap-buffer-overflow' in sonuc.stderr
            or 'with insufficient space for an object' in sonuc.stderr), (
        sonuc.stderr[-3000:])


def test_b_ubsan_isaretli_tasmayi_yakalar():
    bilgi = _debug()
    info = _json_cikti(calistir(bilgi, 'import json, hrma_cfd_native as m; '
                                       'print(json.dumps(m.build_info()))'))
    if 'undefined' not in info['sanitizers'].split(','):
        if info['compiler'].startswith('msvc'):
            # Gerekçeli atlama: derleyici UBSan SUNMAZ (önkoşul değil,
            # yetenek yok). ÖLÇÜLMEDİ; ölçüm devri A4c-4 + Windows turu.
            pytest.skip('UBSan yok: MSVC UBSan sunmaz (debug yalnız ASan; '
                        f'derleyici {info["compiler"]})')
        pytest.fail(f'debug UBSan\'sız derlenmiş (clang/gcc): {info}')
    sonuc = calistir(bilgi, 'import hrma_cfd_native as m; '
                            'm._selftest.signed_overflow(2**31 - 1)')
    assert sonuc.returncode != 0, 'UBSan işaretli taşmayı yakalamadı'
    assert 'signed integer overflow' in sonuc.stderr, sonuc.stderr[-3000:]


def test_b_fp_tuzagi_0_0_da_sureci_durdurur():
    """ÖLÇÜLDÜ: M4 Max'ta 0/0 tuzağı SIGILL; x86/Linux SIGFPE."""
    sonuc = calistir(_debug(), 'import hrma_cfd_native as m; '
                               'print("SURDU", m._selftest.fpe_zero_div())')
    assert 'SURDU' not in sonuc.stdout, 'tuzak tetiklenmedi: 0/0 sonuç döndü'
    if WINDOWS:
        assert sonuc.returncode != 0
    else:
        assert _sinyal_ile_oldu(sonuc, signal.SIGILL, signal.SIGFPE), (
            f'beklenen SIGILL/SIGFPE, çıkış {sonuc.returncode}\n'
            f'{sonuc.stderr[-2000:]}')
    if DARWIN_ARM64:
        assert _sinyal_ile_oldu(sonuc, signal.SIGILL), sonuc.returncode


TUZAK_SIZINTI_KODU = textwrap.dedent('''
    import json, numpy as np, hrma_cfd_native as m
    s = m._selftest
    once = s.fpe_trap_bits()
    r = s.fpe_clean_kernel()
    sonra = s.fpe_trap_bits()
    with np.errstate(invalid='ignore', divide='ignore'):
        a = np.zeros(4) / np.zeros(4)
        b = np.float64(0.0) / np.float64(0.0)
        c = np.ones(4) / np.zeros(4)
    print(json.dumps({"once": once, "sonra": sonra, "ic": r,
                      "nan": bool(np.isnan(a).all() and np.isnan(b)),
                      "inf": bool(np.isinf(c).all())}))
''')


def test_b_fp_tuzagi_cekirdek_disina_sizmaz():
    """Çekirdekten sonra NumPy 0/0 → nan, 1/0 → inf; süreç yaşar."""
    r = _json_cikti(calistir(_debug(), TUZAK_SIZINTI_KODU))
    assert r['once'] == 0 and r['sonra'] == 0, r
    assert r['nan'] and r['inf'], r
    if DARWIN_ARM64 or platform.machine() in ('x86_64', 'AMD64'):
        # Testin boş olmadığının kanıtı: kapsam İÇİNDE tuzak gerçekten açıktı.
        assert r['ic']['trap_active_inside'] is True, r
        assert r['ic']['trap_bits_inside'] != 0, r
    assert r['ic']['value'] == 10.0


def test_b_ref_yapiskan_bayrak_FloatingPointError_ve_sizinti_yok():
    """Taşınabilir ikinci yol: tuzaksız yapılandırmada bayrak → istisna."""
    kod = textwrap.dedent('''
        import json, numpy as np, hrma_cfd_native as m
        try:
            m._selftest.fpe_zero_div()
            hata = None
        except FloatingPointError as e:
            hata = str(e)
        with np.errstate(invalid='ignore'):
            nan = bool(np.isnan(np.float64(0.0) / np.float64(0.0)))
        print(json.dumps({"hata": hata, "nan": nan,
                          "bit": m._selftest.fpe_trap_bits()}))
    ''')
    r = _json_cikti(calistir(derle('ref'), kod))
    assert r['hata'] and 'FE_INVALID' in r['hata'], r
    assert r['nan'] is True and r['bit'] == 0, r


#: Denetçinin yardimci.cpp senaryosu (2. tur yeniden denetim): HRMA_FPE_SCOPE
#: gövdesinden çağrılan pragmasız YARDIMCI işlevde 0/0 — dört durum.
YARDIMCI_DURUMLARI = ('fpe_helper_used', 'fpe_helper_unused',
                      'fpe_helper_const', 'fpe_inline_const')

YARDIMCI_KODU = textwrap.dedent('''
    import json, sys, hrma_cfd_native as m
    sonuc = {}
    for ad in sys.argv[1:]:
        try:
            sonuc[ad] = ["KACTI", repr(getattr(m._selftest, ad)())]
        except FloatingPointError as e:
            sonuc[ad] = ["YAKALANDI", str(e)]
    print(json.dumps({"durum": sonuc, "bi": m.build_info()}))
''')


def _yardimci_kos(cfg, adlar=YARDIMCI_DURUMLARI):
    bilgi = derle(cfg)
    sonuc = subprocess.run(
        [bilgi['python'], '-c', YARDIMCI_KODU, *adlar],
        capture_output=True, timeout=CALISMA_ZAMAN_ASIMI,
        env=calistir_ortami(bilgi), cwd=str(KOK), **METIN)
    return _json_cikti(sonuc)


def test_b_ref_yardimci_islevde_0_0_yapiskan_bayrak_kacmaz():
    """3. tur Ş2: dosya kapsamlı FENV ile ref'te dört durumun DÖRDÜ yakalanır.

    ÖLÇÜLDÜ (6 Eki): HRMA_FENV_ACCESS_FILE olmadan ref'te 'unused' ve
    'const' KAÇAR (mutasyon.md, 3. tur). fast'ta iki makro da boştur (4. tur
    Ş1); fast'ın dört sonucu BİLGİ satırıdır (fast'ın NaN güvencesi
    fuzz/özellik testleri).
    """
    r = _yardimci_kos('ref')
    assert r['bi']['fenv_file_access'] is True, r['bi']
    kacan = {ad: d for ad, d in r['durum'].items() if d[0] != 'YAKALANDI'}
    if r['bi']['compiler'].startswith(('gcc', 'msvc')):
        # MSVC 19.5x'te de silinir (ölçüldü, CI 51354285788). GCC'de FENV pragması yoktur ve SONUCU KULLANILMAYAN 0/0 derlemede
        # silinir (ölçüldü, GCC 13.3, CI 51329531153). Silinen işlemin NaN'ı
        # hiçbir sayıya giremez; öteki üç durum burada da yakalanır.
        assert set(kacan) <= {'fpe_helper_unused'}, kacan
        r['durum'].pop('fpe_helper_unused')
        kacan = {}
    assert not kacan, f'ref\'te yapışkan bayrak KAÇTI: {kacan}'
    for ad, (_, ileti) in r['durum'].items():
        assert 'FE_INVALID' in ileti and f'selftest.{ad}' in ileti, (ad, ileti)
    # fast BİLGİ'sine gövde içi volatile 0/0 (fpe_zero_div) da eklenir.
    fast_adlar = YARDIMCI_DURUMLARI + ('fpe_zero_div',)
    f = _yardimci_kos('fast', fast_adlar)
    assert f['bi']['fenv_file_access'] is False, f['bi']
    assert set(f['durum']) == set(fast_adlar), f['durum']
    # 4. tur Ş1 (ana model kararı (a)): fast'ta gövde pragması da yok;
    # yapışkan bayrak EN İYİ ÇABA — beş durum da yalnız BİLGİ satırıdır
    # (3. turdaki 'used/inline_const YAKALANDI' iddiası buraya indi).
    print('BİLGİ fast (FENV_ACCESS yok; yapışkan bayrak en iyi çaba): ' + ', '.join(
        f'{ad}={d[0]}' for ad, d in sorted(f['durum'].items())) + f' ({makine()})')


def test_b_ref_eklentisinde_sinir_denetimi_derlenmez():
    """Sıfır maliyet kanıtı: hrma_bounds_fail yalnız debug'da var.

    Windows'ta .pyd simge tablosu taşımaz; kanıt işlevin kendi ileti dizgisidir
    (bindings.cpp'de aynı ``#if HRMA_BOUNDS_CHECK`` içindedir).
    """
    nm = shutil.which('nm')
    if nm is None and not WINDOWS:
        pytest.fail('nm yok — sıfır maliyet kanıtı ölçülemiyor')
    sayi = {}
    for cfg in ('debug', 'ref', 'fast'):
        bilgi = derle(cfg)
        eklenti = [p for p in bilgi['eklenti'] if p.endswith(('.so', '.pyd'))]
        assert len(eklenti) == 1, bilgi['eklenti']
        if WINDOWS:
            sayi[cfg] = pathlib.Path(eklenti[0]).read_bytes().count(
                'HRMA sınır hatası'.encode())
            continue
        cikti = subprocess.run([nm, eklenti[0]], capture_output=True,
                               timeout=CALISMA_ZAMAN_ASIMI, **METIN).stdout
        sayi[cfg] = cikti.count('hrma_bounds_fail')
    assert sayi['debug'] >= 1 and sayi['ref'] == 0 and sayi['fast'] == 0, sayi


# ---------------------------------------------------------------------------
# c. ref'te FMA kapalı
# ---------------------------------------------------------------------------

FMA_KODU = textwrap.dedent('''
    import json, sys, numpy as np, hrma_cfd_native as m
    r = np.random.default_rng(int(sys.argv[1]))
    n = int(sys.argv[2])
    a, b, c = (r.standard_normal(n) for _ in range(3))
    o = m._selftest.muladd(a, b, c)
    iki_yuvarlama = a * b + c          # NumPy: her işlem ayrı yuvarlanır
    fark = np.nonzero(o.view(np.uint64) != iki_yuvarlama.view(np.uint64))[0]
    k = int(sys.argv[3])
    print(json.dumps({"fark_sayisi": int(fark.size),
                      "fark_ornek": [[float(a[i]), float(b[i]), float(c[i]),
                                      float(o[i])] for i in fark[:k]],
                      "ilk": [[float(a[i]), float(b[i]), float(c[i]),
                               float(iki_yuvarlama[i])] for i in range(k)]}))
''')


def _fma_kos(cfg):
    bilgi = derle(cfg)
    sonuc = subprocess.run(
        [bilgi['python'], '-c', FMA_KODU, str(N0A_TOHUM), str(FMA_N),
         str(FMA_KESIN_N)],
        capture_output=True, timeout=CALISMA_ZAMAN_ASIMI,
        env=calistir_ortami(bilgi), cwd=str(KOK), **METIN)
    return _json_cikti(sonuc)


def _kesin_fma(a, b, c):
    """Tek yuvarlamalı a*b+c (Fraction ile tam hesap → en yakın double)."""
    F = fractions.Fraction
    return float(F(a) * F(b) + F(c))


def test_c_ref_fma_kapali_bit_ayni():
    r = _fma_kos('ref')
    assert r['fark_sayisi'] == 0, (
        f"ref'te {r['fark_sayisi']}/{FMA_N} sonuç iki-yuvarlamalı formülden "
        f"farklı (FMA sızmış): {r['fark_ornek'][:3]}")
    # Testin dişi var mı: aynı girdilerde tek yuvarlamalı FMA, iki
    # yuvarlamadan ölçülebilir sayıda farklıdır (Fraction ile tam hesap).
    farkli = sum(1 for a, b, c, iki in r['ilk']
                 if _kesin_fma(a, b, c) != iki)
    assert farkli > FMA_KESIN_N // 100, (
        f'girdi FMA\'ya duyarsız ({farkli}/{FMA_KESIN_N}); test boş kalır')


def test_c_fast_fma_farki_bilgi_satiri():
    """fast: fark yalnız BİLGİ; ama her farklı sonuç tam FMA olmalı."""
    r = _fma_kos('fast')
    for a, b, c, o in r['fark_ornek']:
        assert o == _kesin_fma(a, b, c), (a, b, c, o)
    print(f"BİLGİ fast FMA farkı: {r['fark_sayisi']}/{FMA_N} "
          f"(tohum {N0A_TOHUM}; {makine()})")


# ---------------------------------------------------------------------------
# d. SoA gidiş-dönüş
# ---------------------------------------------------------------------------

SOA_KODU = textwrap.dedent('''
    import json, sys, numpy as np, hrma_cfd_native as m
    ndim = int(sys.argv[1]); s = m._selftest
    nvar = s.num_vars2 if ndim == 2 else s.num_vars3
    gidis = s.soa_roundtrip2 if ndim == 2 else s.soa_roundtrip3
    r = np.random.default_rng(int(sys.argv[2]))
    x = r.standard_normal((nvar, 257)) * 10.0 ** r.integers(-300, 300, (nvar, 257))
    ozel = np.array([0.0, -0.0, 5e-324, -5e-324, np.inf, -np.inf,
                     np.finfo(float).max, np.finfo(float).tiny], dtype=float)
    x[:, :ozel.size] = ozel
    yuk = np.array([0x7ff8_0000_dead_beef, 0xfff4_0000_0000_0001], dtype=np.uint64)
    x[:, ozel.size:ozel.size + 2] = yuk.view(np.float64)
    y = gidis(x)
    sonuc = {"nvar": nvar, "sekil": list(y.shape),
             "bit_ayni": bool((x.view(np.uint64) == y.view(np.uint64)).all()),
             "ayri_bellek": not np.shares_memory(x, y)}
    for ad, girdi in (("yanlis_sekil", np.zeros((nvar + 1, 3))),
                      ("float32", np.zeros((nvar, 3), dtype=np.float32)),
                      ("bitisik_degil", np.zeros((3, nvar)).T)):
        try:
            gidis(girdi); sonuc[ad] = "KABUL"
        except (ValueError, TypeError) as e:
            sonuc[ad] = type(e).__name__
    print(json.dumps(sonuc))
''')


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
@pytest.mark.parametrize('ndim', (2, 3))
def test_d_soa_gidis_donus_bit_ayni(cfg, ndim):
    bilgi = derle(cfg) if cfg == 'ref' else _debug()
    sonuc = subprocess.run(
        [bilgi['python'], '-c', SOA_KODU, str(ndim), str(N0A_TOHUM)],
        capture_output=True, timeout=CALISMA_ZAMAN_ASIMI,
        env=calistir_ortami(bilgi), cwd=str(KOK), **METIN)
    r = _json_cikti(sonuc)
    assert r['nvar'] == ndim + 2
    assert r['sekil'] == [ndim + 2, 257]
    assert r['bit_ayni'] is True and r['ayri_bellek'] is True, r
    assert r['yanlis_sekil'] == 'ValueError', r
    assert r['float32'] == 'TypeError', r
    assert r['bitisik_degil'] == 'TypeError', r


STORE_KODU = textwrap.dedent('''
    import json, sys, numpy as np, hrma_cfd_native as m
    ndim = int(sys.argv[1]); s = m._selftest
    nvar = s.num_vars2 if ndim == 2 else s.num_vars3
    store = s.soa_store2 if ndim == 2 else s.soa_store3
    views = s.state_views2 if ndim == 2 else s.state_views3
    r = np.random.default_rng(int(sys.argv[2]))
    n, nwork = 257, 3          # nwork != nvar: adım hatası görünür olsun
    def rasgele(sekil):
        x = r.standard_normal(sekil) * 10.0 ** r.integers(-300, 300, sekil)
        x.flat[:4] = [0.0, -0.0, 5e-324, np.inf]
        return x
    x = rasgele((nvar, n))
    yuk = np.array([0x7ff8_0000_dead_beef], dtype=np.uint64)
    x[:, 5] = yuk.view(np.float64)[0]
    y = store(x)
    c, p, w = rasgele((nvar, n)), rasgele((nvar, n)), rasgele((nwork, n))
    co, po, wo, nc, nw = views(c, p, w)
    bit = lambda a, b: bool(a.shape == b.shape and
                            (a.view(np.uint64) == b.view(np.uint64)).all())
    sonuc = {"store_bit_ayni": bit(x, y), "store_ayri": not np.shares_memory(x, y),
             "cons": bit(c, co), "prim": bit(p, po), "work": bit(w, wo),
             "nc": nc, "nw": nw, "sekil_w": list(wo.shape)}
    for ad, args in (("store_yanlis_sekil", (np.zeros((nvar + 1, 3)),)),
                     ("views_yanlis_prim", (c, np.zeros((nvar, n + 1)), w)),
                     ("views_yanlis_work", (c, p, np.zeros((nwork, n - 1))))):
        f = store if ad.startswith("store") else views
        try:
            f(*args); sonuc[ad] = "KABUL"
        except (ValueError, TypeError) as e:
            sonuc[ad] = type(e).__name__
    print(json.dumps(sonuc))
''')


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
@pytest.mark.parametrize('ndim', (2, 3))
def test_d_store_cons_prim_work_gidis_donus_bit_ayni(cfg, ndim):
    """3. tur Ş3: store_cons memcpy'si, prim(v) ve work(k) görünümleri."""
    bilgi = derle(cfg) if cfg == 'ref' else _debug()
    sonuc = subprocess.run(
        [bilgi['python'], '-c', STORE_KODU, str(ndim), str(N0A_TOHUM)],
        capture_output=True, timeout=CALISMA_ZAMAN_ASIMI,
        env=calistir_ortami(bilgi), cwd=str(KOK), **METIN)
    r = _json_cikti(sonuc)
    assert r['store_bit_ayni'] is True and r['store_ayri'] is True, r
    assert r['cons'] is True and r['prim'] is True and r['work'] is True, r
    assert r['nc'] == 257 and r['nw'] == 3 and r['sekil_w'] == [3, 257], r
    assert r['store_yanlis_sekil'] == 'ValueError', r
    assert r['views_yanlis_prim'] == 'ValueError', r
    assert r['views_yanlis_work'] == 'ValueError', r


@pytest.mark.parametrize('gorunum,dizin,boyut', (('work', 24, 16),
                                                  ('prim', 40, 32),
                                                  ('cons', 40, 32)))
def test_d_debug_state_gorunum_siniri(gorunum, dizin, boyut):
    """debug: work(num_work), prim(kNumVars), cons(kNumVars) → sınır hatası.

    State<2>(8 hücre, 2 çalışma dizisi): work tamponu 16, cons/prim 32.
    """
    sonuc = calistir(_debug(), 'import hrma_cfd_native as m; '
                               f'print(m._selftest.state_view_overflow({gorunum!r}))')
    assert sonuc.returncode != 0, f'{gorunum} taşması YAKALANMADI: {sonuc.stdout}'
    assert f'HRMA sınır hatası: dizin {dizin}, boyut {boyut}' in sonuc.stderr, (
        sonuc.stderr[-2000:])
    if not WINDOWS:
        assert _sinyal_ile_oldu(sonuc, signal.SIGABRT), sonuc.returncode


# ---------------------------------------------------------------------------
# e. registry
# ---------------------------------------------------------------------------

#: N-0a'nın kendi kaydı. Sonraki kartların kayıtları (bind_geometry2d ...)
#: bu bekçiyi KIRMAZ: denetim tam liste değil, alt küme + sıra + tekillik.
N0A_KAYITLARI = frozenset({'bind_selftest'})


def _kayit_kosullari(kayit, beklenen):
    """İleri uyumlu kayıt koşulları (Ş2): ⊆, sıralı, yinelenmesiz."""
    eksik = sorted(set(beklenen) - set(kayit))
    assert not eksik, f'beklenen kayıt eksik: {eksik} (kayıt {kayit})'
    assert kayit == sorted(kayit), f'kayıt ad sırasında değil: {kayit}'
    assert len(set(kayit)) == len(kayit), f'yinelenen kayıt: {kayit}'


KAYIT_KODU = textwrap.dedent('''
    import json, hrma_cfd_native as m
    print(json.dumps({"kayit": list(m._registered),
                      "selftest": hasattr(m, "_selftest"),
                      "gecici": (m._gecici_kayit() if hasattr(m, "_gecici_kayit")
                                 else None)}))
''')


def test_e_registry_selftest_kaydi_gorunur():
    r = _json_cikti(calistir(derle('ref'), KAYIT_KODU))
    _kayit_kosullari(r['kayit'], N0A_KAYITLARI)
    assert r['selftest'] is True


def test_e_kayit_kosullari_ters_kanit():
    """Bekçinin dişi (derleme gerektirmez): her koşul ayrı ayrı kırmızı."""
    _kayit_kosullari(['bind_geometry2d', 'bind_selftest'], N0A_KAYITLARI)
    for kotu in (['bind_geometry2d'],                      # eksik
                 ['bind_selftest', 'bind_geometry2d'],     # sırasız
                 ['bind_selftest', 'bind_selftest']):      # yinelenen
        with pytest.raises(AssertionError):
            _kayit_kosullari(kotu, N0A_KAYITLARI)


GECICI_CPP = textwrap.dedent('''
    // Geçici kayıt — tests/cfd_native/test_iskelet.py ters kanıtı (tmp_path).
    #include <pybind11/pybind11.h>
    #include "registry.hpp"
    namespace {
    void bind_gecici_kayit(pybind11::module_& m) {
        m.def("_gecici_kayit", [] { return 42; });
    }
    }  // namespace
    REGISTER_BINDINGS(bind_gecici_kayit)
''')

#: Aynı adı (bind_selftest) ikinci kez kaydeden geçici .cpp: bağlayıcı
#: hatası YOK (kayıt nesnesi ve işlev iç bağlantılı), yinelemeyi yalnız
#: bindings.cpp'nin yükleme anı reddi yakalar.
YINELENEN_CPP = textwrap.dedent('''
    // Geçici YİNELENEN kayıt — test_iskelet.py ters kanıtı (tmp_path).
    #include <pybind11/pybind11.h>
    #include "registry.hpp"
    namespace {
    void bind_selftest(pybind11::module_& m) {
        m.def("_yinelenen", [] { return 7; });
    }
    }  // namespace
    REGISTER_BINDINGS(bind_selftest)
''')


def _gecici_agac(tmp_path, ad, kaynak_metni):
    kaynak = tmp_path / 'cfd'
    shutil.copytree(NATIVE, kaynak, ignore=shutil.ignore_patterns('build'))
    (kaynak / 'src' / ad).write_text(kaynak_metni, encoding='utf-8')
    for dosya in ('CMakeLists.txt', 'src/bindings.cpp', 'src/registry.hpp'):
        assert _md5(kaynak / dosya) == _md5(NATIVE / dosya), dosya
    return kaynak


def test_e_registry_bindings_cpp_dokunmadan_yeni_kayit(tmp_path):
    """Ters kanıt: yeni .cpp, ne CMake'e ne bindings.cpp'ye dokunarak kaydolur."""
    kaynak = _gecici_agac(tmp_path, 'zz_gecici_kayit.cpp', GECICI_CPP)
    bilgi = derle('ref', kaynak=kaynak, cikti_kok=tmp_path / 'build')
    r = _json_cikti(calistir(bilgi, KAYIT_KODU))
    _kayit_kosullari(r['kayit'], N0A_KAYITLARI | {'bind_gecici_kayit'})
    assert r['gecici'] == 42
    assert not (NATIVE / 'src' / 'zz_gecici_kayit.cpp').exists()


def test_e_registry_yinelenen_ad_import_error(tmp_path):
    """Çift kayıt: modül YÜKLENMEZ, ImportError yinelenen adı söyler."""
    kaynak = _gecici_agac(tmp_path, 'zz_yinelenen_kayit.cpp', YINELENEN_CPP)
    bilgi = derle('ref', kaynak=kaynak, cikti_kok=tmp_path / 'build')
    sonuc = calistir(bilgi, textwrap.dedent('''
        import json
        try:
            import hrma_cfd_native
            print(json.dumps({"hata": None}))
        except ImportError as e:
            print(json.dumps({"hata": str(e), "tur": type(e).__name__}))
    '''))
    r = _json_cikti(sonuc)
    assert r['hata'] is not None, 'yinelenen kayıtlı modül YÜKLENDİ'
    assert r['tur'] == 'ImportError', r
    assert "HRMA kayıt hatası: 'bind_selftest'" in r['hata'], r
    assert not (NATIVE / 'src' / 'zz_yinelenen_kayit.cpp').exists()


# ---------------------------------------------------------------------------
# f. OpenMP varsayılan KAPALI; bulunamazsa AÇIK yapılandırma durur
# ---------------------------------------------------------------------------

def test_f_openmp_varsayilan_kapali_build_info():
    cmake = (NATIVE / 'CMakeLists.txt').read_text(encoding='utf-8')
    assert re.search(r'option\(HRMA_NATIVE_OPENMP\s+"[^"]*"\s+OFF\)', cmake)
    pyproject = (NATIVE / 'pyproject.toml').read_text(encoding='utf-8')
    assert re.search(r'^HRMA_NATIVE_OPENMP\s*=\s*"OFF"', pyproject, re.M)
    for cfg in YAPILANDIRMALAR:
        info = _json_cikti(calistir(derle(cfg), 'import json, hrma_cfd_native '
                                    'as m; print(json.dumps(m.build_info()))'))
        assert info['openmp'] is False, (cfg, info)


def test_f_openmp_acik_bulunamazsa_anlasilir_hatayla_durur(tmp_path):
    """OpenMP yokluğu CMAKE_DISABLE_FIND_PACKAGE_OpenMP ile taşınabilir kurulur.

    Yapılandırma pybind11'den ÖNCE durur; bu düğüm yalnız cmake ister.
    """
    cmake = shutil.which('cmake')
    if cmake is None:
        yerel_atla('cmake PATH\'te yok')
    sonuc = subprocess.run(
        [cmake, '-S', str(NATIVE), '-B', str(tmp_path / 'b'),
         '-DHRMA_NATIVE_OPENMP=ON', '-DCMAKE_DISABLE_FIND_PACKAGE_OpenMP=TRUE'],
        capture_output=True, timeout=CALISMA_ZAMAN_ASIMI, **METIN)
    metin = sonuc.stdout + sonuc.stderr
    assert sonuc.returncode != 0, 'OpenMP yokken AÇIK yapılandırma GEÇTİ\n' + metin
    tek = re.sub(r'\s+', ' ', metin)
    assert 'HRMA_NATIVE_OPENMP=ON ama OpenMP (libomp) BULUNAMADI' in tek, metin
    assert 'sessizce seri derlemeye düşmez' in tek, metin


# ---------------------------------------------------------------------------
# g. İçe aktarma kapısı + ürün yalıtımı (derleme gerektirmez)
# ---------------------------------------------------------------------------

def _python3(kod, ortam_ek=None):
    ortam = dict(os.environ)
    ortam['PYTHONPATH'] = str(KOK)
    ortam.update(ortam_ek or {})
    return subprocess.run([sys.executable, '-c', kod], capture_output=True,
                          env=ortam, cwd=str(KOK),
                          timeout=CALISMA_ZAMAN_ASIMI, **METIN)


def test_g_kapi_eklenti_yokken_acik_neden_verir():
    r = _json_cikti(_python3(textwrap.dedent('''
        import json, sys
        sys.modules["hrma_cfd_native"] = None   # eklenti yok (zorla)
        import hrma.cfd_native as n
        try:
            n.build_info(); bi = "DONDU"
        except n.NotAvailable as e:
            bi = str(e)
        print(json.dumps({"var": n.available(), "neden": n.reason(), "bi": bi}))
    ''')))
    assert r['var'] is False
    assert 'hrma_cfd_native' in r['neden'] and 'derle.sh' in r['neden'], r
    assert r['bi'] == r['neden'], r


def test_g_kapi_derlenmis_eklentiyi_gorur():
    r = _json_cikti(calistir(derle('ref'), textwrap.dedent('''
        import json, hrma.cfd_native as n
        print(json.dumps({"var": n.available(), "neden": n.reason(),
                          "bi": n.build_info(),
                          "ozet": n.source_digest("native/cfd")}))
    '''), ek_yol=(KOK,)))
    assert r['var'] is True and r['neden'] is None, r
    assert r['bi']['build'] == 'ref'
    # CMake'in yazdığı kaynak özeti, kapının Python'da hesapladığıyla aynı.
    assert r['bi']['source_digest'] == r['ozet'], r


@pytest.mark.skipif(sys.platform != 'darwin', reason='yalnız macOS: minos')
def test_g_macos_alt_surumu_uygulamaninki():
    """Eklenti, uygulamanın açıldığı her macOS'ta yüklenebilmeli (LSMinimumSystemVersion).

    ÖLÇÜLDÜ (23 Ara 2026): alt sürüm verilmeden derlenen eklenti ``minos 27.2``
    taşıyordu; paket 11.0 beyan ederken çekirdek yalnız 27.2+'da yüklenirdi.
    """
    plist = (KOK / 'packaging' / 'build_mac_app.sh').read_text(encoding='utf-8')
    beklenen = re.search(r'LSMinimumSystemVersion</key><string>([\d.]+)<', plist).group(1)
    so = [y for y in derle('ref')['eklenti'] if y.endswith('.so')][0]
    cikti = subprocess.run(['otool', '-l', so], capture_output=True, **METIN).stdout
    minos = re.search(r'minos ([\d.]+)', cikti).group(1)
    assert [int(x) for x in minos.split('.')] <= [int(x) for x in beklenen.split('.')]


def test_g_urun_ithali_cfd_native_sokmaz():
    r = _json_cikti(_python3(textwrap.dedent('''
        import json, sys
        import hrma, hrma.cfd
        print(json.dumps(sorted(k for k in sys.modules
                                if "cfd_native" in k)))
    ''')))
    assert r == [], f'ürün ithali yerel çekirdeği yükledi: {r}'


def test_g_urun_kodunda_cfd_native_yalniz_kendi_paketinde():
    git = shutil.which('git')
    hrma = KOK / 'hrma'
    if git and (KOK / '.git').exists():
        sonuc = subprocess.run([git, 'grep', '--untracked', '-l', 'cfd_native',
                                '--', 'hrma/'],
                               capture_output=True, cwd=str(KOK),
                               timeout=CALISMA_ZAMAN_ASIMI, **METIN)
        assert sonuc.returncode in (0, 1), sonuc.stderr
        dosyalar = sonuc.stdout.split()
    else:
        dosyalar = [p.relative_to(KOK).as_posix() for p in hrma.rglob('*')
                    if p.is_file() and '__pycache__' not in p.parts
                    and b'cfd_native' in p.read_bytes()]
    # hrma/olcum: kullanıcının elle koştuğu ölçüm paketi; hiçbir uç onu çağırmaz.
    # Ürün modülleri bağlandıkça buraya ADIYLA eklenir (kapı dışından içe aktarma
    # yine yasaktır: ``import hrma_cfd_native`` yalnız kapıdadır).
    izinli = ('hrma/cfd_native/', 'hrma/olcum/',
              # 3.1.0: 3B akış koşucusu ve onun ekran ucu (kapıdan okurlar)
              'hrma/cfd3d/run3d.py', 'hrma/api_akis.py',
              # 3B jet koşucusu, yanma ekranının ucu ve onun metin dosyası
              'hrma/cfd3d/plume3d.py', 'hrma/api_yanma.py',
              # 2B akış ucunun şoklu kökü (A13): C++ varsa oradan başlar
              'hrma/cfd_section_mach.py',
              # oda içi akış (A14): çekirdeği ``hrma.cfd_native.load`` ile ister
              'hrma/cfd/chamber_core.py', 'hrma/cfd/chamber_post.py',
              # nozul cidar ısı akısı koşusu (G7): çekirdeği kapıdan ister
              'hrma/cfd/wall_heat.py',
              'hrma/api_oda.py', 'hrma/api_jet3b.py',
              'hrma/static/ui/i18n/i18n_ui_yanma.js')
    disari = [d for d in dosyalar if not d.startswith(izinli)]
    assert disari == [], f'ürün kodu cfd_native anıyor: {disari}'
    dogrudan = [d for d in dosyalar if d.endswith('.py') and re.search(
        r'^\s*(?:import|from)\s+hrma_(?:cfd|liquid)_native\b',
        (KOK / d).read_text(encoding='utf-8'), re.M)]
    assert dogrudan == [], f'kapıyı atlayan içe aktarma: {dogrudan}'
    assert 'hrma/cfd_native/__init__.py' in dosyalar


# ---------------------------------------------------------------------------
# h. Kayan nokta kapsamı: Guard YALNIZ HRMA_FPE_SCOPE ile (2. tur, Ş3)
# ---------------------------------------------------------------------------

FPE_BASLIGI = NATIVE / 'src' / 'fpe.hpp'


def _cpp_yorum_ve_dizgi_sil(metin):
    """C++ yorumlarını, dizgi ve karakter değişmezlerini boşlukla değiştirir.

    Satır sonları korunur (ihlal satırı doğru raporlansın). Ham dizgi
    (R"ayraç( ... )ayraç") da silinir.
    """
    cikti = []
    i, n = 0, len(metin)
    while i < n:
        c = metin[i]
        if metin.startswith('//', i):
            j = metin.find('\n', i)
            j = n if j < 0 else j
            cikti.append(' ' * (j - i))
            i = j
        elif metin.startswith('/*', i):
            j = metin.find('*/', i + 2)
            j = n if j < 0 else j + 2
            cikti.append(re.sub(r'[^\n]', ' ', metin[i:j]))
            i = j
        elif c == 'R' and metin.startswith('R"', i):
            m = re.match(r'R"([^(\s]{0,16})\(', metin[i:])
            if m is None:
                cikti.append(c)
                i += 1
                continue
            kapanis = ')' + m.group(1) + '"'
            j = metin.find(kapanis, i + m.end())
            j = n if j < 0 else j + len(kapanis)
            cikti.append(re.sub(r'[^\n]', ' ', metin[i:j]))
            i = j
        elif c in '"\'':
            j = i + 1
            while j < n and metin[j] != c:
                j += 2 if metin[j] == '\\' else 1
            j = min(j + 1, n)
            cikti.append(re.sub(r'[^\n]', ' ', metin[i:j]))
            i = j
        else:
            cikti.append(c)
            i += 1
    return ''.join(cikti)


def _fpe_kapsam_ihlalleri(metin, ad='<metin>'):
    """Bir kaynak dosyasında Guard'ın makro dışı kurulumu / yanlış yeri.

    Kurallar (fpe.hpp başlığı):
      1. ``Guard`` ya da ``ScopeKey`` adı fpe.hpp DIŞINDA geçmez (kurulum
         yalnız ``HRMA_FPE_SCOPE`` ile; anahtar türünü yalnız makro verir).
      2. ``HRMA_FPE_SCOPE(`` bileşik deyimin BAŞINDADIR (öncesindeki ilk
         boş olmayan karakter ``{``) — clang FENV_ACCESS pragmasının şartı.
    """
    temiz = _cpp_yorum_ve_dizgi_sil(metin)
    ihlaller = []
    for m in re.finditer(r'\b(Guard|ScopeKey)\b', temiz):
        satir = temiz.count('\n', 0, m.start()) + 1
        ihlaller.append(f'{ad}:{satir}: {m.group(1)} makro dışında')
    for m in re.finditer(r'\bHRMA_FPE_SCOPE\s*\(', temiz):
        once = temiz[:m.start()].rstrip()
        if not once.endswith('{'):
            satir = temiz.count('\n', 0, m.start()) + 1
            ihlaller.append(f'{ad}:{satir}: HRMA_FPE_SCOPE gövdenin başında değil')
    return ihlaller


def _fpe_basligi_ihlalleri(metin):
    """fpe.hpp: makro pragmayı taşıyor mu; derleyici dalları boş mu."""
    birlesik = re.sub(r'\\\n', ' ', metin)          # satır devamları
    ihlaller = []
    tanim = re.search(r'^#define HRMA_FPE_SCOPE\(guard_name, kernel_name\)\s*(.*)$',
                      birlesik, re.M)
    if tanim is None:
        ihlaller.append('HRMA_FPE_SCOPE tanımı yok')
    else:
        govde = tanim.group(1).strip()
        if not govde.startswith('HRMA_FENV_ACCESS'):
            ihlaller.append(f'HRMA_FPE_SCOPE pragmayı taşımıyor: {govde[:80]}')
        if 'detail::ScopeKey{}' not in govde:
            ihlaller.append('HRMA_FPE_SCOPE Guard\'ı anahtarla kurmuyor')
    ihlaller += _fenv_dallari_ihlalleri(birlesik)
    if re.search(r'\bGuard\(\s*const char\s*\*', birlesik):
        ihlaller.append('Guard anahtarsız (const char*) kurulabiliyor')
    if not re.search(r'\bGuard\(detail::ScopeKey, const char\* kernel\)', birlesik):
        ihlaller.append('Guard(detail::ScopeKey, const char*) kurucusu yok')
    # 3. tur Ş2: dosya kapsamlı FENV makrosu, yapılandırmaya bağlı.
    if not re.search(r'^#ifndef HRMA_FENV_FILE_ACCESS\n#error ', birlesik, re.M):
        ihlaller.append('HRMA_FENV_FILE_ACCESS tanımsızken #error yok')
    return ihlaller


#: fpe.hpp derleyici dallarının beklenen değerlendirmesi (4. tur Ş1; ana
#: model kararı (a)). Anahtar: (derleyici, HRMA_FENV_FILE_ACCESS). Değer:
#: (HRMA_FENV_ACCESS, HRMA_FENV_ACCESS_FILE, etkin '#pragma fenv_access(on)').
#: '*' = boş olmayan herhangi bir tanım (MSVC'nin static_assert imi).
FENV_PRAGMA = '_Pragma("STDC FENV_ACCESS ON")'
FENV_DAL_BEKLENEN = {
    ('clang', 1): (FENV_PRAGMA, FENV_PRAGMA, False),
    ('clang', 0): ('', '', False),
    ('msvc', 1): ('*', '', True),
    ('msvc', 0): ('', '', False),
    ('gcc', 1): ('', '', False),
    ('gcc', 0): ('', '', False),
}


def _fenv_dallari_degerlendir(birlesik, derleyici, fenv_file):
    """fpe.hpp'nin derleyici seçim bloğunu küçük bir önişlemciyle çözer.

    Yalnız ``#if defined(_MSC_VER) && !defined(__clang__)`` ile başlayan
    bloğa bakar. Tanınan koşullar: o seçim ifadesi, ``defined(__clang__)``,
    ``HRMA_FENV_FILE_ACCESS``, ``0``, ``1``. Başka bir koşul TANINMAZ ve
    ihlaldir (fail-closed). Döner: (tanımlar, etkin fenv_access(on) sayısı,
    ihlaller).
    """
    satirlar = birlesik.splitlines()
    try:
        bas = satirlar.index('#if defined(_MSC_VER) && !defined(__clang__)')
    except ValueError:
        return {}, 0, ['derleyici seçim bloğu (#if defined(_MSC_VER) && '
                       '!defined(__clang__)) yok']
    kosullar = {
        'defined(_MSC_VER) && !defined(__clang__)': derleyici == 'msvc',
        'defined(__clang__)': derleyici == 'clang',
        'HRMA_FENV_FILE_ACCESS': bool(fenv_file),
        '0': False, '1': True,
    }
    yigin = []           # (bu dal etkin mi, önceki bir dal seçildi mi)
    tanimlar, pragma, ihlaller = {}, 0, []

    def etkin():
        return all(e for e, _ in yigin)

    for satir in satirlar[bas:]:
        d = re.sub(r'\s*//.*$', '', satir).strip()
        if not d.startswith('#'):
            continue
        m = re.match(r'#\s*(if|elif|else|endif|ifdef|ifndef|define|pragma)\b\s*(.*)$', d)
        if m is None:
            continue
        yonerge, arguman = m.group(1), m.group(2).strip()
        if yonerge in ('ifdef', 'ifndef'):
            ihlaller.append(f'seçim bloğunda tanınmayan koşul: {d}')
            yigin.append((False, True))
        elif yonerge in ('if', 'elif'):
            if arguman not in kosullar:
                ihlaller.append(f'seçim bloğunda tanınmayan koşul: {d}')
            deger = kosullar.get(arguman, False)
            if yonerge == 'if':
                yigin.append((deger, deger))
            else:
                _, secildi = yigin.pop()
                yigin.append((deger and not secildi, secildi or deger))
        elif yonerge == 'else':
            _, secildi = yigin.pop()
            yigin.append((not secildi, True))
        elif yonerge == 'endif':
            yigin.pop()
            if not yigin:
                break
        elif not etkin():
            continue
        elif yonerge == 'define':
            t = re.match(r'(\w+)(.*)$', arguman)
            if t.group(1) in tanimlar:
                ihlaller.append(f'{t.group(1)} aynı dalda iki kez tanımlı')
            tanimlar[t.group(1)] = t.group(2).strip()
        elif yonerge == 'pragma' and re.fullmatch(r'fenv_access\s*\(\s*on\s*\)',
                                                 arguman):
            pragma += 1
    return tanimlar, pragma, ihlaller


def _fenv_dallari_ihlalleri(birlesik):
    """Her (derleyici, HRMA_FENV_FILE_ACCESS) için gövde ve dosya pragması
    beklenen değerde mi (4. tur Ş1: fast'ta İKİSİ de boş)."""
    ihlaller = []
    adlar = {'clang': 'clang', 'msvc': 'MSVC', 'gcc': 'GCC'}
    for (derleyici, ff), (govde, dosya, msvc_pragma) in FENV_DAL_BEKLENEN.items():
        tanimlar, pragma, hata = _fenv_dallari_degerlendir(birlesik, derleyici, ff)
        yap = 'debug/ref' if ff else 'fast'
        on = f'{adlar[derleyici]} dalında ({yap}, HRMA_FENV_FILE_ACCESS={ff})'
        ihlaller += [f'{on}: {h}' for h in hata]
        for ad, bek in (('HRMA_FENV_ACCESS', govde), ('HRMA_FENV_ACCESS_FILE', dosya)):
            if ad not in tanimlar:
                ihlaller.append(f'{on}: {ad} tanımlı değil')
                continue
            gercek = tanimlar[ad]
            if bek == '*':
                if not gercek:
                    ihlaller.append(f'{on}: {ad} BOŞ (pragma imi yok)')
            elif gercek != bek:
                if bek == FENV_PRAGMA:
                    ihlaller.append(f'{on}: {ad} pragması yok ({gercek!r})')
                else:
                    ihlaller.append(f'{on}: {ad} boş değil ({gercek!r}) — '
                                    'fast\'ta pragma koşulsuz (4. tur Ş1)')
        if msvc_pragma and pragma != 1:
            ihlaller.append(f'{on}: dosya kapsamlı fenv_access(on) yok ({pragma})')
        if not msvc_pragma and pragma:
            ihlaller.append(f'{on}: fenv_access(on) etkin ({pragma}) — '
                            'fast\'ta pragma koşulsuz (4. tur Ş1)')
    return ihlaller


#: Statik bekçilerin taradığı C++ uzantıları (3. tur Ş1; küçük harfe
#: indirgenerek karşılaştırılır). 4. tur Ş2: liste KAPALI ama bekçi
#: fail-closed — src altında bu uzantıların DIŞINDA kalan her dosya
#: (.inc, .def, .ixx, .cppm, uzantısız …) 'tanınmayan uzantı' diye KIRMIZI.
KAPSAM_UZANTILARI = frozenset({'.cpp', '.cc', '.cxx', '.hpp', '.hh', '.hxx',
                               '.h', '.inl', '.ipp', '.tpp'})

#: Taranmayan ve KIRMIZI da verilmeyen tek ad: macOS Finder'ın dizin
#: meta dosyası. Muafiyet ADA DEĞİL İÇERİĞE bağlıdır (4. tur yeniden
#: denetim Ş1): adı '.DS_Store' olan her dosya #include EDİLEBİLİR; yalnız
#: Finder imiyle (ilk 8 bayt b'\x00\x00\x00\x01Bud1') başlayan dosya muaftır.
#: Başka içerikli '.DS_Store' uzantısız dosya gibi KIRMIZI verir.
KAPSAM_YOKSAY = frozenset({'.DS_Store'})
FINDER_IMI = b'\x00\x00\x00\x01Bud1'


def _finder_meta_dosyasi_mi(p):
    """Gerçek Finder meta dosyası mı (ad + içerik imi; sembolik bağ değil)?"""
    if p.name not in KAPSAM_YOKSAY or p.is_symlink() or not p.is_file():
        return False
    with open(p, 'rb') as f:
        return f.read(len(FINDER_IMI)) == FINDER_IMI


def _kapsam_dosyalari(src=None):
    """src altındaki BÜTÜN dosyalar (özyinelemeli; 3. tur Ş1, 4. tur Ş2).

    Uzantıdan BAĞIMSIZ: tanınmayan uzantılı dosya ve sembolik bağ da
    döner (``_kapsam_taramasi`` onları KIRMIZI verir). Yalnız
    ``src/fpe.hpp`` (YOLUYLA; alt dizindeki aynı adlı dosya değil) ve
    gerçek Finder meta dosyaları (ad + içerik imi) hariç tutulur.
    """
    src = (NATIVE / 'src') if src is None else pathlib.Path(src)
    return sorted(p for p in src.rglob('*')
                  if (p.is_symlink() or p.is_file())
                  and not _finder_meta_dosyasi_mi(p)
                  and p != src / 'fpe.hpp')


def _kapsam_taramasi(src=None, kok=None):
    """(ihlaller, HRMA_FPE_SCOPE kullanım sayısı) — test_h statik bekçisi."""
    kok = KOK if kok is None else pathlib.Path(kok)
    ihlaller = []
    kullanim = 0
    for yol in _kapsam_dosyalari(src):
        ad = yol.relative_to(kok).as_posix()
        if yol.is_symlink():
            ihlaller.append(f'{ad}: sembolik bağ — bekçi hedefini izlemez '
                            '(gerçek dosya olarak koy)')
            continue
        if yol.suffix.lower() not in KAPSAM_UZANTILARI:
            ihlaller.append(f'{ad}: tanınmayan uzantı '
                            f'({yol.suffix or "uzantısız"}) — bekçi taramaz; '
                            'KAPSAM_UZANTILARI\'na eklenmeli ya da src dışına '
                            'taşınmalı (4. tur Ş2, fail-closed)')
            continue
        metin = yol.read_text(encoding='utf-8')
        ihlaller += _fpe_kapsam_ihlalleri(metin, ad)
        ihlaller += _fenv_dosya_ihlalleri(metin, ad,
                                          muaf=_fenv_muaf_mi(yol, src))
        kullanim += len(re.findall(r'\bHRMA_FPE_SCOPE\s*\(',
                                   _cpp_yorum_ve_dizgi_sil(metin)))
    return ihlaller, kullanim


#: Dosya kapsamlı FENV kuralından MUAF dosyalar (src köküne göre YOL). Dördü
#: de kayan nokta hesabı yapmaz ve N-0a'dan sonra donar (bindings.cpp
#: başlığı; state.hpp, registry.hpp, span_checked.hpp sonraki kartların
#: Do-not-edit listesinde). Muaf dosyada HRMA_FPE_SCOPE geçerse KIRMIZI.
FENV_MUAF = frozenset({'bindings.cpp', 'registry.hpp', 'span_checked.hpp',
                       'state.hpp'})


def _fenv_muaf_mi(yol, src=None):
    src = (NATIVE / 'src') if src is None else pathlib.Path(src)
    return pathlib.Path(yol).relative_to(src).as_posix() in FENV_MUAF


def _on_islemci_sil(temiz):
    """Önişlemci satırlarını (devam satırlarıyla) boşlukla değiştirir."""
    return re.sub(r'^[ \t]*#(?:[^\n]*\\\n)*[^\n]*',
                  lambda m: re.sub(r'[^\n]', ' ', m.group(0)), temiz, flags=re.M)


#: Önişlemci koşul yönergeleri (4. tur Ş2: FENV satırı bunların içinde olamaz).
_KOSUL_YONERGESI = re.compile(r'^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|else|endif)\b',
                              re.M)
#: Süslü ayraç ya da onun digrafı '<%' (C++'ta aynı belirteç).
_AYRAC = r'\{|<%'


#: 4. tur yeniden denetim Ş2 (E6/E7): fpe.hpp DIŞINDA FENV kapsamını kapatan
#: ya da makroyu yeniden tanımlayan yönergeler YASAK. _Pragma biçimi dizgi
#: içerdiği için yorumları silinmiş ama dizgisi duran metinde aranır.
_FENV_KAPATAN_YONERGE = re.compile(
    r'^[ \t]*#[ \t]*(?:pragma[ \t]+STDC[ \t]+FENV_ACCESS[ \t]+(?:OFF|DEFAULT)\b'
    r'|pragma[ \t]+clang[ \t]+fp[ \t]+exceptions\b'
    r'|pragma[ \t]+float_control\b'
    r'|undef[ \t]+HRMA_FENV_ACCESS\w*'
    r'|define[ \t]+HRMA_FENV_ACCESS\w*)', re.M)
_FENV_KAPATAN_PRAGMA = re.compile(
    r'_Pragma[ \t]*\([ \t]*"[ \t]*STDC[ \t]+FENV_ACCESS[ \t]+(?:OFF|DEFAULT)[ \t]*"')


def _yorum_sil(metin):
    """Yalnız // ve /* */ yorumlarını siler (dizgiler kalır)."""
    metin = re.sub(r'/\*.*?\*/', lambda k: '\n' * k.group(0).count('\n'), metin,
                   flags=re.S)
    return re.sub(r'//[^\n]*', '', metin)


def _fenv_kapatan_yonergeler(metin, temiz, ad='<metin>'):
    """FENV kapsamını kapatan ya da HRMA_FENV_ACCESS* makrosunu yeniden
    tanımlayan yönerge varsa ihlal listesi döner (4. tur yeniden denetim Ş2)."""
    ihlaller = []
    for y in _FENV_KAPATAN_YONERGE.finditer(temiz):
        satir = temiz.count('\n', 0, y.start()) + 1
        ihlaller.append(f'{ad}:{satir}: FENV kapsamını kapatan ya da makroyu '
                        f'yeniden tanımlayan yönerge ({y.group(0).strip()}) — '
                        'yalnız fpe.hpp tanımlar')
    yorumsuz = _yorum_sil(metin)
    for y in _FENV_KAPATAN_PRAGMA.finditer(yorumsuz):
        satir = yorumsuz.count('\n', 0, y.start()) + 1
        ihlaller.append(f'{ad}:{satir}: FENV kapsamını kapatan _Pragma — '
                        'yalnız fpe.hpp tanımlar')
    return ihlaller


def _fenv_dosya_ihlalleri(metin, ad='<metin>', muaf=False):
    """Dosya kapsamlı FENV kuralı (fpe.hpp başlığı, 3. tur Ş2; 4. tur Ş2).

    Muaf olmayan her dosya ``HRMA_FENV_ACCESS_FILE``'ı kendi satırında ve
    ad alanı açılışları dışındaki İLK ``{``'den (ilk işlev/sınıf
    tanımından) ÖNCE taşır. 4. tur Ş2 ekleri:
      * satır hiçbir önişlemci koşulunun (#if/#ifdef/#ifndef/#elif/#else)
        içinde olamaz — '#if 0' içine alınmış satır KIRMIZI; başlıklar
        include guard yerine '#pragma once' kullanır (include guard içindeki
        satır da KIRMIZI: kural bilerek basit);
      * satırdan ÖNCE gövdesinde '{' (ya da '<%') taşıyan bir '#define'
        KIRMIZI (makroyla üretilen işlev tanımı, satırdan önce çağrılırsa
        pragmasız derlenir);
      * '<%' digrafı '{' gibi sayılır.
    Muaf dosya ``HRMA_FPE_SCOPE`` kullanamaz.
    """
    temiz = _cpp_yorum_ve_dizgi_sil(metin)
    if muaf:
        if re.search(r'\bHRMA_FPE_SCOPE\s*\(', temiz):
            return [f'{ad}: FENV muafı dosya HRMA_FPE_SCOPE kullanıyor']
        return []
    kapatan = _fenv_kapatan_yonergeler(metin, temiz, ad)
    if kapatan:
        return kapatan
    m = re.search(r'^[ \t]*HRMA_FENV_ACCESS_FILE[ \t]*$', temiz, re.M)
    if m is None:
        return [f'{ad}: HRMA_FENV_ACCESS_FILE yok (dosya kapsamında, kendi '
                'satırında)']
    satir_fenv = temiz.count('\n', 0, m.start()) + 1
    once_metin = temiz[:m.start()]
    derinlik = 0
    for y in _KOSUL_YONERGESI.finditer(once_metin):
        if y.group(1) in ('if', 'ifdef', 'ifndef'):
            derinlik += 1
        elif y.group(1) == 'endif':
            derinlik -= 1
    if derinlik > 0:
        return [f'{ad}:{satir_fenv}: HRMA_FENV_ACCESS_FILE önişlemci koşulunun '
                'içinde (#if/#ifdef/#ifndef/#elif/#else) — koşulsuz olmalı']
    for d in re.finditer(r'^[ \t]*#[ \t]*define\b(?:[^\n]*\\\n)*[^\n]*', once_metin,
                         re.M):
        if re.search(_AYRAC, d.group(0)):
            satir = temiz.count('\n', 0, d.start()) + 1
            return [f'{ad}:{satir}: HRMA_FENV_ACCESS_FILE\'dan ÖNCE gövde üreten '
                    "makro ('#define' içinde '{') — makroyla üretilen işlev "
                    'pragmasız derlenir']
    govde = _on_islemci_sil(once_metin)
    for k in re.finditer(_AYRAC, govde):
        once = govde[:k.start()].rstrip()
        # Ad alanı açılışı (adlı/adsız, iç içe A::B) ve extern "C" bloğu
        # (dizgi silindiği için yalnız 'extern' kalır) dosya kapsamı sayılır.
        if re.search(r'\bnamespace(\s+[A-Za-z_][\w:]*)?$', once) or (
                re.search(r'\bextern$', once)):
            continue
        satir = temiz.count('\n', 0, k.start()) + 1
        return [f'{ad}:{satir}: HRMA_FENV_ACCESS_FILE ilk işlev/sınıf '
                'tanımından SONRA']
    return []


def test_h_fpe_guard_yalniz_makroyla_ve_govde_basinda():
    """Statik bekçi: native/cfd/src'nin BÜTÜN ağacı (3. tur Ş1; fpe.hpp
    hariç) — Guard kapsamı ve dosya kapsamlı FENV kuralı."""
    dosyalar = _kapsam_dosyalari()
    assert any(p.name == 'selftest.cpp' for p in dosyalar), dosyalar
    ihlaller, kullanim = _kapsam_taramasi()
    assert not ihlaller, ihlaller
    # Bekçi boş değil: selftest'in çekirdekleri makroyu kullanıyor.
    assert kullanim >= 6, kullanim


def test_h_fpe_basligi_makro_pragmayi_tasir():
    ihlaller = _fpe_basligi_ihlalleri(FPE_BASLIGI.read_text(encoding='utf-8'))
    assert not ihlaller, ihlaller


DOGRU_KAPSAM = '''
double k(double x) {
    HRMA_FPE_SCOPE(g, "k");  // yorum: Guard burada geçebilir
    const char* s = "Guard ScopeKey";
    double r = x / x;
    g.finish();
    return r + (s != nullptr);
}
'''
SONRA_KAPSAM = '''
double k(double x) {
    double y = x + 1.0;
    HRMA_FPE_SCOPE(g, "k");
    return y;
}
'''
DOGRUDAN_GUARD = '''
double k(double x) {
    HRMA_FENV_ACCESS
    hrma::native::fpe::Guard g(hrma::native::fpe::detail::ScopeKey{}, "k");
    return x;
}
'''

#: Anahtarsız (eski biçim) kurulum: derleyici reddeder (kurucu ScopeKey ister).
ANAHTARSIZ_GUARD = '''
double k(double x) {
    HRMA_FENV_ACCESS
    hrma::native::fpe::Guard g("k");
    return x;
}
'''


def test_h_bekci_ters_kanit_sentetik():
    """Bekçinin dişi (derleme gerektirmez)."""
    assert _fpe_kapsam_ihlalleri(DOGRU_KAPSAM) == []
    assert any('başında değil' in i for i in _fpe_kapsam_ihlalleri(SONRA_KAPSAM))
    assert any('Guard makro dışında' in i
               for i in _fpe_kapsam_ihlalleri(DOGRUDAN_GUARD))
    asil = FPE_BASLIGI.read_text(encoding='utf-8')
    pragmasiz = asil.replace(
        '#define HRMA_FPE_SCOPE(guard_name, kernel_name)                               \\\n'
        '    HRMA_FENV_ACCESS                                                          \\\n',
        '#define HRMA_FPE_SCOPE(guard_name, kernel_name)                               \\\n')
    assert pragmasiz != asil, 'ters kanıt kalıbı fpe.hpp ile eşleşmedi'
    assert any('pragmayı taşımıyor' in i for i in _fpe_basligi_ihlalleri(pragmasiz))
    clang_bos = asil.replace('#define HRMA_FENV_ACCESS _Pragma("STDC FENV_ACCESS ON")',
                             '#define HRMA_FENV_ACCESS')
    assert clang_bos != asil
    assert any('clang dalında' in i for i in _fpe_basligi_ihlalleri(clang_bos))
    msvc_pragmasiz = asil.replace('#pragma fenv_access(on)\n', '')
    assert msvc_pragmasiz != asil
    assert any('fenv_access(on) yok' in i
               for i in _fpe_basligi_ihlalleri(msvc_pragmasiz))
    # 3. tur Ş2: dosya kapsamlı FENV makrosu debug/ref'te boşaltılırsa ya da
    # yapılandırma koşulu kaldırılırsa KIRMIZI.
    dosya_bos = asil.replace(
        '#define HRMA_FENV_ACCESS_FILE _Pragma("STDC FENV_ACCESS ON")\n',
        '#define HRMA_FENV_ACCESS_FILE\n')
    assert dosya_bos != asil
    assert any('HRMA_FENV_ACCESS_FILE pragması yok' in i
               for i in _fpe_basligi_ihlalleri(dosya_bos))
    kosulsuz = asil.replace('#if HRMA_FENV_FILE_ACCESS\n', '#if 1\n')
    assert kosulsuz != asil
    assert any('HRMA_FENV_ACCESS_FILE boş değil' in i
               for i in _fpe_basligi_ihlalleri(kosulsuz))
    # 4. tur Ş1 (ana model kararı (a)): gövde pragması fast'ta da boş.
    # (i) 3. turun yapısı — gövde pragması koşulsuz — KIRMIZI.
    yeni_clang = ('#if HRMA_FENV_FILE_ACCESS\n'
                  '#define HRMA_FENV_ACCESS _Pragma("STDC FENV_ACCESS ON")\n'
                  '#define HRMA_FENV_ACCESS_FILE _Pragma("STDC FENV_ACCESS ON")\n'
                  '#else\n#define HRMA_FENV_ACCESS\n#define HRMA_FENV_ACCESS_FILE\n'
                  '#endif\n')
    eski_clang = ('#define HRMA_FENV_ACCESS _Pragma("STDC FENV_ACCESS ON")\n'
                  '#if HRMA_FENV_FILE_ACCESS\n'
                  '#define HRMA_FENV_ACCESS_FILE _Pragma("STDC FENV_ACCESS ON")\n'
                  '#else\n#define HRMA_FENV_ACCESS_FILE\n#endif\n')
    assert asil.count(yeni_clang) == 1, 'fpe.hpp clang dalı beklenen biçimde değil'
    ucuncu_tur = asil.replace(yeni_clang, eski_clang)
    assert any(i.startswith('clang dalında (fast') and 'HRMA_FENV_ACCESS boş değil' in i
               for i in _fpe_basligi_ihlalleri(ucuncu_tur))
    # (ii) MSVC: fenv_access(on) yapılandırma koşulunun dışına → KIRMIZI.
    msvc_kosulsuz = asil.replace('#if HRMA_FENV_FILE_ACCESS\n#pragma fenv_access(on)\n',
                                 '#pragma fenv_access(on)\n#if HRMA_FENV_FILE_ACCESS\n')
    assert msvc_kosulsuz != asil
    assert any(i.startswith('MSVC dalında (fast') and 'fenv_access(on) etkin' in i
               for i in _fpe_basligi_ihlalleri(msvc_kosulsuz))
    # (iii) '#ifdef HRMA_FENV_FILE_ACCESS' (0 tanımlıyken de doğru) tanınmaz.
    ifdef = asil.replace('#if HRMA_FENV_FILE_ACCESS\n', '#ifdef HRMA_FENV_FILE_ACCESS\n')
    assert ifdef != asil
    assert any('tanınmayan koşul' in i for i in _fpe_basligi_ihlalleri(ifdef))


DOSYA_FENV_DOGRU = '''
#pragma once
#include "fpe.hpp"
#define KARE(x) ((x) * (x))
namespace hrma::native {
namespace {
HRMA_FENV_ACCESS_FILE
#define YARDIM(x) { (x) }
#if 0
double eski(double a) { return a; }
#endif
double yardimci(double a) { return KARE(a) / a; }
}  // namespace
}  // namespace hrma::native
'''
DOSYA_FENV_GEC = '''
#include "fpe.hpp"
namespace {
double yardimci(double a) { return a / a; }
}
HRMA_FENV_ACCESS_FILE
'''
DOSYA_FENV_YOK = '''
#include "fpe.hpp"
// HRMA_FENV_ACCESS_FILE yorumda sayılmaz
double yardimci(double a) { return a / a; }
'''


#: 4. tur Ş2 ters kanıtları (denetçi-3 D7 ve makro sınıfı).
DOSYA_FENV_IF0 = '''
#include "fpe.hpp"
#if 0
HRMA_FENV_ACCESS_FILE
#endif
double yardimci(double a) { return a / a; }
'''
DOSYA_FENV_IFDEF = '''
#include "fpe.hpp"
#ifdef HRMA_YOK
#else
HRMA_FENV_ACCESS_FILE
#endif
double yardimci(double a) { return a / a; }
'''
DOSYA_FENV_INCLUDE_GUARD = '''
#ifndef YARDIMCI_HPP
#define YARDIMCI_HPP
#include "fpe.hpp"
HRMA_FENV_ACCESS_FILE
inline double yardimci(double a) { return a / a; }
#endif
'''
DOSYA_FENV_MAKRO_GOVDE = '''
#include "fpe.hpp"
#define MAKE_DIV(n) \\
    inline double n(double a, double b) { return a / b; }
MAKE_DIV(mdiv)
HRMA_FENV_ACCESS_FILE
double kullan() { return mdiv(0.0, 0.0); }
'''
DOSYA_FENV_DIGRAF = '''
#include "fpe.hpp"
double yardimci(double a) <% return a / a; %>
HRMA_FENV_ACCESS_FILE
'''


def test_h_dosya_kapsamli_fenv_kurali_ters_kanit_sentetik():
    """3. tur Ş2 + 4. tur Ş2 bekçisinin dişi (derleme gerektirmez)."""
    assert _fenv_dosya_ihlalleri(DOSYA_FENV_DOGRU) == []
    for ornek in (DOSYA_FENV_IF0, DOSYA_FENV_IFDEF, DOSYA_FENV_INCLUDE_GUARD):
        assert any('önişlemci koşulunun içinde' in i
                   for i in _fenv_dosya_ihlalleri(ornek)), ornek
    assert any('gövde üreten makro' in i
               for i in _fenv_dosya_ihlalleri(DOSYA_FENV_MAKRO_GOVDE))
    # 4. tur yeniden denetim Ş2: E6 (satırdan sonra FENV_ACCESS OFF), E7
    # (makroyu boşaltan #undef/#define), _Pragma biçimi ve ucuz akrabalar.
    e6 = DOSYA_FENV_DOGRU.replace('HRMA_FENV_ACCESS_FILE\n',
                                  'HRMA_FENV_ACCESS_FILE\n#pragma STDC FENV_ACCESS OFF\n')
    e7 = DOSYA_FENV_DOGRU.replace('HRMA_FENV_ACCESS_FILE\n',
                                  '#undef HRMA_FENV_ACCESS_FILE\n#define HRMA_FENV_ACCESS_FILE\n'
                                  'HRMA_FENV_ACCESS_FILE\n')
    e6p = DOSYA_FENV_DOGRU.replace('HRMA_FENV_ACCESS_FILE\n',
                                   'HRMA_FENV_ACCESS_FILE\n_Pragma("STDC FENV_ACCESS OFF")\n')
    ek = DOSYA_FENV_DOGRU.replace('HRMA_FENV_ACCESS_FILE\n',
                                  'HRMA_FENV_ACCESS_FILE\n#pragma float_control(except, off)\n')
    for ornek in (e6, e7, e6p, ek):
        assert ornek != DOSYA_FENV_DOGRU
        assert any('FENV kapsamını kapatan' in i
                   for i in _fenv_dosya_ihlalleri(ornek)), ornek
    # Yorumdaki söz ihlal değildir (yanlış pozitif yok).
    yorumlu = DOSYA_FENV_DOGRU + '// #pragma STDC FENV_ACCESS OFF burada YASAK\n'
    assert _fenv_dosya_ihlalleri(yorumlu) == []
    assert any('SONRA' in i for i in _fenv_dosya_ihlalleri(DOSYA_FENV_DIGRAF))
    assert any('SONRA' in i for i in _fenv_dosya_ihlalleri(DOSYA_FENV_GEC))
    assert any('yok' in i for i in _fenv_dosya_ihlalleri(DOSYA_FENV_YOK))
    # Muaf dosya makro taşımak zorunda değil, ama kapsam kuramaz.
    assert _fenv_dosya_ihlalleri(DOSYA_FENV_YOK, muaf=True) == []
    assert any('muafı' in i for i in _fenv_dosya_ihlalleri(DOGRU_KAPSAM, muaf=True))
    # Gerçek ağaçta muaflar yalnız src KÖKÜNDEKİ dört dosya.
    src = NATIVE / 'src'
    assert all((src / ad).is_file() for ad in FENV_MUAF), FENV_MUAF
    assert _fenv_muaf_mi(src / 'state.hpp') is True
    assert _fenv_muaf_mi(src / 'ic' / 'state.hpp') is False
    assert _fenv_muaf_mi(src / 'selftest.cpp') is False


#: Ş1 ters kanıtı (denetçinin MM'si): alt dizindeki başlıkta pragmasız
#: Guard makrosu; çekirdek .cpp onu kullanır.
ALT_DIZIN_BASLIK = '''
#pragma once
#include "../fpe.hpp"
HRMA_FENV_ACCESS_FILE
#define KAPSAM_ATLAT(g) ::hrma::native::fpe::Guard g( \\
    ::hrma::native::fpe::detail::ScopeKey{}, "atlatma")
'''
ATLATMA_CPP = '''
#include "fpe.hpp"
#include "ic/kapsam.hpp"
HRMA_FENV_ACCESS_FILE
double atlatma(double x) {
    KAPSAM_ATLAT(g);
    const double r = x / x;
    g.finish();
    return r;
}
'''
UST_DUZEY_H = '''
#include "fpe.hpp"
HRMA_FENV_ACCESS_FILE
inline double h_cesitleme(double x) {
    HRMA_FENV_ACCESS
    ::hrma::native::fpe::Guard g(::hrma::native::fpe::detail::ScopeKey{}, "h");
    return x;
}
'''


#: Denetçi-3 D6 senaryosu (4. tur Ş2 ters kanıtı): .inc içinde pragmasız
#: kayan nokta yardımcısı; onu içeren .cpp kurala uyar.
INC_YARDIMCI = '''
inline double inc_div(double a, double b) { return a / b; }
'''
INC_KULLANAN_CPP = '''
#include "fpe.hpp"
#include "ic/yard.inc"
HRMA_FENV_ACCESS_FILE
double zz_inc() {
    HRMA_FPE_SCOPE(g, "zz.inc");
    const double r = inc_div(0.0, 0.0);
    g.finish();
    return r;
}
'''


def test_h_bekci_butun_src_agacini_tarar_ters_kanit(tmp_path):
    """3. tur Ş1 (derleme gerektirmez): alt dizin başlığı ve üst düzey .h
    çeşitlemesi KIRMIZI; alt dizindeki fpe.hpp adlı dosya hariç TUTULMAZ."""
    src = tmp_path / 'src'
    (src / 'ic').mkdir(parents=True)
    shutil.copy2(NATIVE / 'src' / 'fpe.hpp', src / 'fpe.hpp')
    (src / 'zz_atlatma.cpp').write_text(ATLATMA_CPP, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert ihlaller == [], ihlaller           # başlık yokken temiz taban
    (src / 'ic' / 'kapsam.hpp').write_text(ALT_DIZIN_BASLIK, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/ic/kapsam.hpp:') and 'Guard makro dışında' in i
               for i in ihlaller), ihlaller
    (src / 'ic' / 'kapsam.hpp').unlink()
    (src / 'kotu.h').write_text(UST_DUZEY_H, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/kotu.h:') for i in ihlaller), ihlaller
    (src / 'kotu.h').unlink()
    for uzanti in sorted(KAPSAM_UZANTILARI):
        yol = src / 'ic' / f'derin{uzanti.upper()}'
        yol.write_text(UST_DUZEY_H, encoding='utf-8')
        ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
        assert any(i.startswith(f'src/ic/derin{uzanti.upper()}:')
                   for i in ihlaller), (uzanti, ihlaller)
        yol.unlink()
    # Alt dizindeki 'fpe.hpp' adlı dosya muaf DEĞİL (yalnız src/fpe.hpp).
    (src / 'ic' / 'fpe.hpp').write_text(UST_DUZEY_H, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/ic/fpe.hpp:') for i in ihlaller), ihlaller
    # Dosya kapsamlı FENV kuralı da alt dizinde geçerli.
    (src / 'ic' / 'fpe.hpp').unlink()
    (src / 'ic' / 'yardimci.inl').write_text(DOSYA_FENV_YOK, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/ic/yardimci.inl:') and 'yok' in i
               for i in ihlaller), ihlaller
    (src / 'ic' / 'yardimci.inl').unlink()
    # 4. tur Ş2 (denetçi-3 D6): listede olmayan uzantı fail-closed KIRMIZI.
    # D6 senaryosu birebir: src/ic/yard.inc içinde pragmasız yardımcı,
    # FENV satırlı ve kayıtlı bir .cpp onu içerir.
    (src / 'ic' / 'yard.inc').write_text(INC_YARDIMCI, encoding='utf-8')
    (src / 'zz_inc.cpp').write_text(INC_KULLANAN_CPP, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/ic/yard.inc:') and 'tanınmayan uzantı' in i
               for i in ihlaller), ihlaller
    assert not any(i.startswith('src/zz_inc.cpp') for i in ihlaller), ihlaller
    (src / 'ic' / 'yard.inc').unlink()
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert ihlaller == [], ihlaller           # .inc yokken yine temiz
    for ad in ('yard.def', 'yard.ixx', 'yard.cppm', 'yard.INC', 'yard', 'yard.txt'):
        (src / 'ic' / ad).write_text(INC_YARDIMCI, encoding='utf-8')
        ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
        assert any(i.startswith(f'src/ic/{ad}:') and 'tanınmayan uzantı' in i
                   for i in ihlaller), (ad, ihlaller)
        (src / 'ic' / ad).unlink()
    # Sembolik bağ (bekçi hedefini izlemez) KIRMIZI; .DS_Store yok sayılır.
    (src / 'ic' / 'bag.hpp').symlink_to(src / 'zz_inc.cpp')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/ic/bag.hpp:') and 'sembolik bağ' in i
               for i in ihlaller), ihlaller
    (src / 'ic' / 'bag.hpp').unlink()
    (src / 'ic' / '.DS_Store').write_bytes(b'\x00\x00\x00\x01Bud1')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert ihlaller == [], ihlaller
    # E3b (4. tur yeniden denetim Ş1): Finder imi taşımayan '.DS_Store'
    # #include edilebilir; adı muafiyet sağlamaz → KIRMIZI.
    (src / 'ic' / '.DS_Store').write_text(INC_YARDIMCI, encoding='utf-8')
    ihlaller, _ = _kapsam_taramasi(src, kok=tmp_path)
    assert any(i.startswith('src/ic/.DS_Store:') and 'tanınmayan uzantı' in i
               for i in ihlaller), ihlaller


def test_h_clang_kapsam_yerini_ve_anahtari_derleyicide_zorlar(tmp_path):
    """ref derleme komutuyla: doğru kullanım derlenir; anahtarsız Guard
    derlenmez; clang'da gövde ortasındaki HRMA_FPE_SCOPE derlenmez.
    (Anahtarı ELLE veren kurulum derlenir — onu statik bekçi yakalar.)"""
    bilgi = derle('ref')
    komut = next(k for k in _derleme_komutlari(bilgi)
                 if pathlib.Path(k['file']).name == 'selftest.cpp')
    taban = _girdisiz_komut(komut)
    sonuc = {}
    for ad, govde in (('dogru', DOGRU_KAPSAM), ('anahtarsiz', ANAHTARSIZ_GUARD),
                      ('sonra', SONRA_KAPSAM)):
        kaynak = tmp_path / f'{ad}.cpp'
        kaynak.write_text('#include "fpe.hpp"\n' + govde, encoding='utf-8')
        sonuc[ad] = subprocess.run(taban + [SOZDIZIMI, str(kaynak)],
                                   capture_output=True, cwd=komut['directory'],
                                   timeout=CALISMA_ZAMAN_ASIMI, **METIN)
    dogru = sonuc['dogru'].stdout + sonuc['dogru'].stderr
    assert sonuc['dogru'].returncode == 0, dogru
    assert sonuc['anahtarsiz'].returncode != 0, 'anahtarsız Guard derlendi'
    tani = sonuc['anahtarsiz'].stdout + sonuc['anahtarsiz'].stderr
    assert 'no matching constructor' in tani or 'Guard' in tani, tani
    derleyici = _json_cikti(calistir(bilgi, 'import json, hrma_cfd_native as m; '
                                            'print(json.dumps(m.build_info()))'))
    if derleyici['compiler'].startswith('clang'):
        assert sonuc['sonra'].returncode != 0, 'gövde ortasında pragma derlendi'
        assert 'FENV_ACCESS' in sonuc['sonra'].stderr, sonuc['sonra'].stderr
    else:
        print(f"BİLGİ {derleyici['compiler']}: gövde ortası kapsam "
              f"derleyicide zorlanmaz (çıkış {sonuc['sonra'].returncode}); "
              'statik bekçi test_h_fpe_guard_yalniz_makroyla_ve_govde_basinda')


#: 4. tur Ş1 ölçüm kaynağı: kapsamlı çekirdek gövdesinde düz döngü
#: (denetçi-3'ün fastvec/k.cpp'siyle aynı biçim).
VEKTOR_KAPSAMLI = '''
#include <cstddef>
#include "fpe.hpp"
HRMA_FENV_ACCESS_FILE
void scoped_muladd(const double* a, const double* b, const double* c,
                   double* o, std::size_t n) {
    HRMA_FPE_SCOPE(g, "olcum.scoped_muladd");
    for (std::size_t i = 0; i < n; ++i) o[i] = a[i] * b[i] + c[i];
    g.finish();
}
'''


def _derleme_tabani(cfg):
    """selftest.cpp'nin gerçek derleme komutu, girdi/çıktı argümanları
    çıkarılmış hâliyle: (argüman listesi, çalışma dizini, build_info)."""
    bilgi = derle(cfg)
    komut = next(k for k in _derleme_komutlari(bilgi)
                 if pathlib.Path(k['file']).name == 'selftest.cpp')
    taban = _girdisiz_komut(komut)
    info = _json_cikti(calistir(bilgi, 'import json, hrma_cfd_native as m; '
                                       'print(json.dumps(m.build_info()))'))
    return taban, komut['directory'], info


def test_h_fast_kapsamli_govde_vektorlesir(tmp_path):
    """4. tur Ş1 (ana model kararı (a)): fast'ta HRMA_FPE_SCOPE gövdesi
    pragmasızdır, kapsamlı döngü VEKTÖRLEŞİR (clang -Rpass). ref'teki
    sonuç BİLGİ satırıdır (orada pragma vektörleşmeyi bilerek kısar).

    ÖLÇÜLDÜ (denetçi-3, 6 Eki): gövde pragması fast'ta dururken aynı döngü
    'loop not vectorized' veriyordu (fastvec/rpass_fast.txt).
    """
    kaynak = tmp_path / 'vektor.cpp'
    kaynak.write_text(VEKTOR_KAPSAMLI, encoding='utf-8')
    dongu_satiri = VEKTOR_KAPSAMLI.splitlines().index(
        '    for (std::size_t i = 0; i < n; ++i) o[i] = a[i] * b[i] + c[i];') + 1
    sonuc = {}
    for cfg in ('fast', 'ref'):
        taban, dizin, info = _derleme_tabani(cfg)
        if not info['compiler'].startswith('clang'):
            print(f"BİLGİ {info['compiler']}: -Rpass yok; fast vektörleşme "
                  'denetimi yalnız clang\'da (4. tur Ş1)')
            return
        r = subprocess.run(taban + ['-Rpass=loop-vectorize',
                                    '-Rpass-missed=loop-vectorize', '-S',
                                    '-o', os.devnull, str(kaynak)],
                           capture_output=True, cwd=dizin,
                           timeout=CALISMA_ZAMAN_ASIMI, **METIN)
        assert r.returncode == 0, (cfg, r.stderr)
        uyan = [l for l in r.stderr.splitlines()
                if f'vektor.cpp:{dongu_satiri}:' in l and 'remark:' in l]
        sonuc[cfg] = uyan
    assert any('vectorized loop' in l for l in sonuc['fast']), (
        'fast\'ta kapsamlı gövde vektörleşmedi (gövde pragması fast\'ta '
        f'boş olmalı — 4. tur Ş1): {sonuc["fast"]}')
    print('BİLGİ ref kapsamlı gövde: ' + ' | '.join(
        l.split('remark: ', 1)[-1] for l in sonuc['ref']) + f' ({makine()})')


# ---------------------------------------------------------------------------
# i. Fuzz dumanı: tohumlu fiziksel durum + SoA gidiş-dönüş (2. tur, Ş6)
# ---------------------------------------------------------------------------

def test_i_fuzz_ureteci_fiziksel_ve_tohumlu():
    """Derleme gerektirmez: üretecin kendi sözleşmesi."""
    import numpy as np
    for ndim in (2, 3):
        d = fiziksel_durum_uret(ndim)
        cons = d['cons']
        assert cons.shape == (ndim + 2, FUZZ_ORNEK) and FUZZ_ORNEK >= 1000
        assert cons.dtype == np.float64 and cons.flags.c_contiguous
        assert np.isfinite(cons).all()
        assert (d['rho'] > 0).all() and (d['p'] > 0).all()
        # Korunumludan geri kazanılan basınç pozitif ve tutarlı.
        kin = 0.5 * np.sum(cons[1:1 + ndim] ** 2, axis=0) / cons[0]
        p_geri = (d['gamma'] - 1.0) * (cons[ndim + 1] - kin)
        assert (p_geri > 0).all()
        assert np.allclose(p_geri, d['p'], rtol=1e-9, atol=0.0)
        tekrar = fiziksel_durum_uret(ndim)['cons']
        assert tekrar.view(np.uint64).tobytes() == cons.view(np.uint64).tobytes()
    assert not np.array_equal(fiziksel_durum_uret(2, tohum=N0A_TOHUM + 1)['cons'],
                              fiziksel_durum_uret(2)['cons'])


FUZZ_KODU = textwrap.dedent('''
    import json, sys, numpy as np, hrma_cfd_native as m
    ndim, giris, cikis = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    x = np.load(giris)
    gidis = m._selftest.soa_roundtrip2 if ndim == 2 else m._selftest.soa_roundtrip3
    y = gidis(x)
    np.save(cikis, y)
    print(json.dumps({"nan": int(np.isnan(y).sum()), "sekil": list(y.shape)}))
''')


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
@pytest.mark.parametrize('ndim', (2, 3))
def test_i_fuzz_dumani_soa_gidis_donus(tmp_path, cfg, ndim):
    import numpy as np
    bilgi = derle(cfg) if cfg == 'ref' else _debug()
    d = fiziksel_durum_uret(ndim)
    giris, cikis = tmp_path / 'giris.npy', tmp_path / 'cikis.npy'
    np.save(giris, d['cons'])
    sonuc = subprocess.run(
        [bilgi['python'], '-c', FUZZ_KODU, str(ndim), str(giris), str(cikis)],
        capture_output=True, timeout=CALISMA_ZAMAN_ASIMI,
        env=calistir_ortami(bilgi), cwd=str(KOK), **METIN)
    r = _json_cikti(sonuc)
    assert r == {'nan': 0, 'sekil': [ndim + 2, FUZZ_ORNEK]}, r
    y = np.load(cikis)
    assert y.view(np.uint64).tobytes() == d['cons'].view(np.uint64).tobytes()
