# -*- coding: utf-8 -*-
"""Yerel çekirdeklerin CI işleri ve platform aracı (A15) — DERLEME GEREKTİRMEZ.

Bekçinin işi: yerel derleme isteyen bir test dosyası ya da platform bayrağı
sessizce kapsam dışında kalmasın. Küme ve bölme tek yerden gelir
(``tools/cfd_native_platform_olcum.py``); burada o yerin iş akışlarına gerçekten
bağlı olduğu ve doğru türettiği ölçülür. Ana CI işinde koşar, atlama içermez.
"""

from __future__ import annotations

import pathlib
import re
import struct

import pytest

from tests.cfd_native import KOK
from tools import cfd_native_platform_olcum as arac

yaml = pytest.importorskip('yaml')          # tests.yml bunu fail-closed kurar

TESTS_YML = KOK / '.github' / 'workflows' / 'tests.yml'
RELEASE_YML = KOK / '.github' / 'workflows' / 'release.yml'
YEREL_ISLER = ('cfd-native-linux', 'cfd-native-windows')


def _isler(yol):
    return yaml.safe_load(yol.read_text(encoding='utf-8'))['jobs']


def _adim(is_, parca):
    bulunan = [a for a in is_['steps'] if parca in str(a.get('run', ''))]
    assert len(bulunan) == 1, (parca, [a.get('name') for a in is_['steps']])
    return bulunan[0]


# --- küme -------------------------------------------------------------------------

def test_kume_yerel_dizinleri_kapsar():
    kume = set(arac.yerel_test_dosyalari())
    assert {'tests/cfd_native/test_iskelet.py', 'tests/liquid_native/test_liquid_yapi.py',
            'tests/chemistry/test_advance.py',                      # dolaylı: chemistry/common.py
            'tests/cfd/dogrulama_v310/test_mms_2b.py'} <= kume      # dolaylı: conftest fikstürü
    # Derleme istemeyenler ana işte kalır (kapsam ölçümüne girerler).
    assert not kume & {'tests/cfd_native/test_kapi.py', 'tests/cfd_native/test_platform.py',
                       'tests/chemistry/test_mechanism_files.py'}


def test_yeni_dosya_kendiliginden_kumeye_girer(tmp_path):
    """Ters kanıt: doğrudan, dolaylı ve göreli ithal; yalnız METIN alan dosya girmez."""
    d = tmp_path / 'tests' / 'cfd_native'
    d.mkdir(parents=True)
    (d / '__init__.py').write_text('def derle(c): ...\nMETIN = {}\n', encoding='utf-8')
    (d / 'ortak.py').write_text('from tests.cfd_native import derle\n', encoding='utf-8')
    for ad, govde in (('dogrudan', 'def test_x():\n    from tests.cfd_native import derle\n'),
                      ('dolayli', 'from tests.cfd_native import ortak\n'),
                      ('goreli', 'from .ortak import derle\n'),
                      ('istemez', 'from tests.cfd_native import METIN\n')):
        (d / f'test_{ad}.py').write_text(govde, encoding='utf-8')
    assert arac.yerel_test_dosyalari(tmp_path) == tuple(
        f'tests/cfd_native/test_{a}.py' for a in ('dogrudan', 'dolayli', 'goreli'))


@pytest.mark.parametrize('n', [1, 2, 3, 5])
def test_parcalar_kumeyi_tam_ve_ayrik_boler(n):
    dosyalar = arac.yerel_test_dosyalari()
    parcalar = [l for _, l in arac.parcala(dosyalar, n)]
    assert sorted(sum(parcalar, [])) == sorted(dosyalar)
    assert all(parcalar)


def test_sure_tablosu_curumuyor():
    """Silinen/yeniden adlandırılan dosya tabloda kalmaz (denge körleşir)."""
    assert set(arac.SURELER) <= set(arac.yerel_test_dosyalari())


def test_ana_is_eklentisi_yalniz_kumeyi_dislar(monkeypatch):
    dosya = KOK / arac.yerel_test_dosyalari()[0]
    monkeypatch.delenv(arac.HARIC_DEGISKENI, raising=False)
    assert arac.pytest_ignore_collect(dosya, None) is None           # yerel koşuda hepsi
    monkeypatch.setenv(arac.HARIC_DEGISKENI, 'haric')
    assert arac.pytest_ignore_collect(dosya, None) is True
    for p in (pathlib.Path(__file__), dosya.parent, KOK / 'tests' / 'test_ci_dilim.py'):
        assert arac.pytest_ignore_collect(p, None) is None, p


# --- iş akışları --------------------------------------------------------------------

@pytest.mark.parametrize('yol, is_adi', [(TESTS_YML, 'pytest'), (RELEASE_YML, 'testler')])
def test_ana_is_yerel_kumeyi_toplamaz(yol, is_adi):
    env = next(a for a in _isler(yol)[is_adi]['steps'] if a.get('name') == 'Test paketi')['env']
    assert env[arac.HARIC_DEGISKENI] == 'haric'
    assert '-p tools.cfd_native_platform_olcum' in env['PYTEST_ADDOPTS']


@pytest.mark.parametrize('ad', YEREL_ISLER)
def test_yerel_is_butun_parcalari_kosar_ve_olcer(ad):
    i = _isler(TESTS_YML)[ad]
    parca = i['strategy']['matrix']['parca']
    assert parca == list(range(1, len(parca) + 1)), 'matris boşluklu: parça eksik kalır'
    kos = _adim(i, ' testler ')['run']
    assert '${{ matrix.parca }}/${{ strategy.job-total }}' in kos
    olc = _adim(i, ' olc ')
    assert olc['if'] == 'matrix.parca == 1' and '--yapilar' not in olc['run']   # ref + fast
    # Sessiz yeşil yok: hata yutulmaz.
    assert 'continue-on-error' not in str(i) and '|| true' not in str(i)
    yapit = [a for a in i['steps'] if a.get('with', {}).get('name', '').startswith('hrma-cekirdek-')]
    assert len(yapit) == 1 and 'tekerlek/*.whl' in yapit[0]['with']['path']
    assert 'platform_olcum.json' in yapit[0]['with']['path']


def test_eszamanli_is_sayisi_ana_takimi_bekletmez():
    """Genel depo sınırı 20 eşzamanlı iş: Windows, Linux'tan sonra başlar."""
    j = _isler(TESTS_YML)
    ilk = sum(len(next(iter(v['strategy']['matrix'].values()))) if 'strategy' in v else 1
              for v in j.values() if 'needs' not in v)
    assert ilk <= 20, ilk
    assert j['cfd-native-windows']['needs'] == 'cfd-native-linux'
    assert '!cancelled()' in j['cfd-native-windows']['if']


def test_windows_isi_msvc_ve_ninja():
    i = _isler(TESTS_YML)['cfd-native-windows']
    assert i['env']['CMAKE_GENERATOR'] == 'Ninja'
    assert i['defaults']['run']['shell'] == 'bash'
    assert 'vcvars64.bat' in _adim(i, 'vswhere')['run']


def test_yayin_hatti_windows_cekirdegini_zorunlu_kilar():
    j = _isler(RELEASE_YML)
    assert 'win-cekirdek' in j['win-paket']['needs']
    payload = next(a for a in j['win-paket']['steps'] if a.get('name') == 'Windows payload derle')
    assert payload['env']['HRMA_CEKIRDEK_ZORUNLU'] == '1'
    indir = next(a for a in j['win-paket']['steps']
                 if 'download-artifact' in str(a.get('uses')))['with']
    yukle = next(a for a in j['win-cekirdek']['steps']
                 if 'upload-artifact' in str(a.get('uses')))['with']
    assert '--yapilar dagitilan' in _adim(j['win-cekirdek'], ' olc ')['run']
    assert indir['name'] == yukle['name'] and yukle['if-no-files-found'] == 'error'
    assert payload['env']['HRMA_WIN_TEKERLEK_DIZINI'].endswith(f"/{indir['path']}/tekerlek")


# --- platform bayrakları ---------------------------------------------------------------

@pytest.mark.parametrize('core', sorted(arac.CEKIRDEKLER))
def test_msvc_kullanici_makinesinde_ek_kitaplik_istemez(core):
    """Duruk vcruntime/msvcp + devingen ucrt; gömülü Python msvcp140 TAŞIMAZ."""
    ad, kaynak = arac.CEKIRDEKLER[core]
    cmake = (KOK / kaynak / 'CMakeLists.txt').read_text(encoding='utf-8')
    assert re.search(r'^set\(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded"\)', cmake, re.M)
    assert cmake.index('CMAKE_MSVC_RUNTIME_LIBRARY') < cmake.index('pybind11_add_module(')
    assert '/NODEFAULTLIB:libucrt.lib /DEFAULTLIB:ucrt.lib' in cmake
    assert '-static-libstdc++ -static-libgcc' in cmake
    assert '/bigobj' in cmake


def test_iki_cekirdegin_derleme_bloklari_ayni():
    """native/liquid CMakeLists.txt, native/cfd'nin kopyasıdır: biri değişip öteki kalmaz."""
    def govde(core):
        ad, kaynak = arac.CEKIRDEKLER[core]
        t = (KOK / kaynak / 'CMakeLists.txt').read_text(encoding='utf-8').replace(ad, 'MODUL')
        t = '\n'.join(s for s in t.splitlines() if s.strip() and not s.lstrip().startswith('#'))
        return re.sub(r'option\(HRMA_NATIVE_OPENMP "[^"]*"', 'option(HRMA_NATIVE_OPENMP', t)
    assert govde('cfd') == govde('liquid')


def test_kapi_ve_arac_ayni_cekirdekleri_tanir():
    from hrma.cfd_native import CORES
    assert arac.CEKIRDEKLER == CORES


# --- PE okuyucu -----------------------------------------------------------------------

def sahte_pe(dll, ek=b''):
    """En küçük geçerli PE32+ gövdesi: tek bölüm, verilen DLL'lerin ithal tablosu."""
    rva, ham = 0x1000, 0x200
    tablo = 20 * (len(dll) + 1)
    adlar, yer = b'', []
    for d in dll:
        yer.append(rva + tablo + len(adlar))
        adlar += d.encode() + b'\0'
    veri = b''.join(struct.pack('<IIIII', 0, 0, 0, y, 0) for y in yer) + b'\0' * 20 + adlar + ek
    dos = b'MZ' + b'\0' * 58 + struct.pack('<I', 0x40)
    coff = b'PE\0\0' + struct.pack('<HHIIIHH', 0x8664, 1, 0, 0, 0, 240, 0x2022)
    opt = struct.pack('<H', 0x20B) + b'\0' * 110 + struct.pack('<IIII', 0, 0, rva, tablo)
    opt += b'\0' * (240 - len(opt))
    bolum = b'.rdata\0\0' + struct.pack('<IIII', len(veri), rva, len(veri), ham) + b'\0' * 16
    bas = dos + coff + opt + bolum
    return bas + b'\0' * (ham - len(bas)) + veri


def test_pe_ithal_tablosu_okunur():
    dll = ['python312.dll', 'KERNEL32.dll', 'api-ms-win-crt-math-l1-1-0.dll']
    assert arac.pe_bagimliliklari(sahte_pe(dll)) == dll
    assert all(arac.IZINLI_DLL.match(d) for d in dll + ['VCRUNTIME140_1.dll', 'python3.dll'])
    assert not any(arac.IZINLI_DLL.match(d) for d in ('MSVCP140.dll', 'VCOMP140.DLL', 'evil.dll'))
    with pytest.raises(ValueError):
        arac.pe_bagimliliklari(b'\x7fELF' + b'\0' * 100)
