# -*- coding: utf-8 -*-
"""Yerel C++ çekirdeklerinin pakete girişi (A15) — PAKET ÜRETMEZ, DERLEMEZ.

Ölçülen: tekerlek denetimi (etiket, sürüm, kaynak özeti, yapı, DLL bağımlılığı),
Windows'ta üç hâl (yapıt yok → beyanla çekirdeksiz; yanlış → derleme DURUR; sağlam
→ libs/'e kurulur), betiklerdeki sıra ve duman testinin gerçekten bağlı oluşu.
Tekerlekler burada kurulan küçük sahte dosyalardır (test altyapısı).
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import zipfile

import pytest

import hrma
from hrma import cfd_native as kapi
from tests.cfd_native.test_platform import sahte_pe
from tools import cfd_native_platform_olcum as arac

KOK = arac.KOK
MAC = KOK / 'packaging' / 'build_mac_app.sh'
WIN = KOK / 'packaging' / 'build_win_payload.sh'
SURUM = arac._proje_surumu('native/cfd')


def _tekerlek(dizin, core, *, hedef='windows', surum=SURUM, etiket=None, ozet=None,
              yapi=kapi.DEFAULT_BUILD, api=kapi.CORE_API, dll=('python312.dll', 'KERNEL32.dll'),
              kunye=True):
    ad, kaynak = arac.CEKIRDEKLER[core]
    ozet = ozet or kapi.source_digest(KOK / kaynak)
    k = f'HRMA-KUNYE api={api} core={surum} build={yapi} digest={ozet}'.encode() if kunye else b''
    son = '.cp312-win_amd64.pyd' if hedef == 'windows' else '.cpython-312-darwin.so'
    yol = dizin / f'{ad}-{surum}-{etiket or arac.ETIKET[hedef]}.whl'
    bilgi = f'{ad}-{surum}.dist-info'
    icerik = {ad + son: sahte_pe(list(dll), k + b'\0') if hedef == 'windows' else k,
              f'{bilgi}/METADATA': f'Metadata-Version: 2.1\nName: {ad}\nVersion: {surum}\n',
              f'{bilgi}/WHEEL': 'Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: false\n'
                                f'Tag: {etiket or arac.ETIKET[hedef]}\n'}
    icerik[f'{bilgi}/RECORD'] = ''.join(f'{n},,\n' for n in (*icerik, f'{bilgi}/RECORD'))
    with zipfile.ZipFile(yol, 'w') as z:
        for n, v in icerik.items():
            z.writestr(n, v)
    return yol


@pytest.fixture
def paket(tmp_path):
    for d in ('tekerlek', 'libs'):
        (tmp_path / d).mkdir()
    (tmp_path / 'BUILD_INFO.json').write_text('{"schema": 1, "sha": "a"}', encoding='utf-8')
    return tmp_path


def _koy(paket, hedef='windows'):
    return arac.paketle(hedef, paket / 'tekerlek', paket / 'libs', paket / 'BUILD_INFO.json')


def _beyan(paket):
    b = json.loads((paket / 'BUILD_INFO.json').read_text(encoding='utf-8'))
    assert b['sha'] == 'a'                            # köken kaydı bozulmadı
    return b.get('native_cores')


# --- üç hâl -------------------------------------------------------------------------

def test_yapit_yoksa_beyanla_cekirdeksiz(paket, capsys):
    assert _koy(paket) == 3
    assert 'YEREL ÇEKİRDEKSİZ' in capsys.readouterr().out
    assert {c: b['status'] for c, b in _beyan(paket).items()} == {
        'cfd': 'absent', 'liquid': 'absent'}
    assert not list((paket / 'libs').iterdir())


def test_saglam_yapit_kurulur(paket):
    for c in arac.CEKIRDEKLER:
        _tekerlek(paket / 'tekerlek', c)
    assert _koy(paket) == 0
    adlar = {p.name for p in (paket / 'libs').iterdir()}
    assert {'hrma_cfd_native.cp312-win_amd64.pyd', 'hrma_liquid_native.cp312-win_amd64.pyd'} <= adlar
    beyan = _beyan(paket)
    assert beyan['cfd']['status'] == 'bundled'
    assert beyan['cfd']['source_digest'] == kapi.source_digest(KOK / 'native/cfd')


@pytest.mark.parametrize('bozma, iz', [
    (dict(ozet='0' * 64), 'source_digest'),                         # başka ağaçtan
    (dict(yapi='debug'), 'build'),
    (dict(api=kapi.CORE_API + 1), 'api'),
    (dict(surum='0.0.0'), 'core_version'),
    (dict(etiket='cp313-cp313-win_amd64'), 'cp313'),
    (dict(kunye=False), 'HRMA-KUNYE yok'),
    (dict(dll=('python312.dll', 'MSVCP140.dll')), 'MSVCP140.dll'),  # yeniden dağıtılabilir ister
])
def test_yanlis_yapit_derlemeyi_durdurur(paket, capsys, bozma, iz):
    _tekerlek(paket / 'tekerlek', 'cfd', **bozma)
    _tekerlek(paket / 'tekerlek', 'liquid')
    assert _koy(paket) == 1
    assert iz in capsys.readouterr().out
    assert not list((paket / 'libs').iterdir()), 'reddedilen tekerlek yine kuruldu'
    assert _beyan(paket) is None


def test_bozuk_zip_yarim_kume_ve_cift_tekerlek_durdurur(paket, capsys):
    d = paket / 'tekerlek'
    _tekerlek(d, 'cfd')
    assert _koy(paket) == 1 and 'yarım küme' in capsys.readouterr().out
    _tekerlek(d, 'liquid').write_bytes(b'bozuk')
    assert _koy(paket) == 1 and 'okunamadı' in capsys.readouterr().out
    _tekerlek(d, 'liquid')
    _tekerlek(d, 'liquid', surum='0.0.0')
    assert _koy(paket) == 1 and 'birden çok' in capsys.readouterr().out


# --- betikler -------------------------------------------------------------------------

def _kod(yol):
    return '\n'.join(s for s in yol.read_text(encoding='utf-8').splitlines()
                     if not s.lstrip().startswith('#'))


@pytest.mark.parametrize('yol, sonra', [(MAC, 'codesign --force --no-strict'),
                                        (WIN, '-m compileall')])
def test_cekirdek_adimi_dogru_sirada(yol, sonra):
    """BUILD_INFO'dan sonra (beyan ona yazılır), lisans taramasından ve imzadan önce."""
    s = _kod(yol).splitlines()
    cagri = [i for i, x in enumerate(s) if re.match(r'cekirdek_adimi "\$(RES|W)/libs"', x)]
    assert len(cagri) == 1 and '||' not in s[cagri[0]]
    yer = [next(i for i, x in enumerate(s) if p in x and i > 0) for p in (
        'BUILD_INFO.json yazılamadı', 'lisans_paketle.py', sonra)]
    assert yer[0] < cagri[0] < yer[1] < yer[2], (yer, cagri)


def test_bilinmeyen_secenek_paket_uretmeye_baslamaz():
    for yol in (MAC, WIN):
        r = subprocess.run(['bash', str(yol), '--yok'], capture_output=True, text=True, timeout=30)
        assert r.returncode == 64 and 'bilinmeyen seçenek' in r.stdout, r


def test_win_betigi_tek_adim_uc_hal(paket):
    """Betiğin kendisi: yapıt yok → 0 + uyarı; ZORUNLU → hata; yanlış → hata."""
    def kos(**ek):
        return subprocess.run(
            ['bash', str(WIN), '--yalniz-cekirdek', str(paket / 'libs'),
             str(paket / 'BUILD_INFO.json')], capture_output=True, text=True, timeout=120,
            env={**os.environ, 'PATH': os.pathsep.join([str(pathlib.Path(sys.executable).parent),
                                                          os.environ['PATH']]),
                 'HRMA_WIN_TEKERLEK_DIZINI': str(paket / 'tekerlek'), **ek})
    r = kos()
    assert r.returncode == 0 and 'ÇEKİRDEKSİZ' in r.stdout, r
    assert kos(HRMA_CEKIRDEK_ZORUNLU='1').returncode == 1
    _tekerlek(paket / 'tekerlek', 'cfd', ozet='0' * 64)
    _tekerlek(paket / 'tekerlek', 'liquid')
    assert kos().returncode == 1


def test_duman_testi_cekirdegi_olcer():
    kod = (KOK / 'packaging' / 'test_bundle_mac.sh').read_text(encoding='utf-8')
    for parca in ('from hrma.cfd_native.vakalar import smoke', 'native_cores', 'smoke()',
                  'startswith(res)'):
        assert parca in kod, parca


def test_macos_etiketi_uygulamanin_alt_surumu():
    def uclu(s):
        return tuple(map(int, re.split(r'[._]', s)))
    uygulama = uclu(re.search(r'LSMinimumSystemVersion</key><string>([\d.]+)<',
                              MAC.read_text(encoding='utf-8')).group(1))
    etiket = re.search(r'macosx_(\d+_\d+)_arm64$', arac.ETIKET['macos']).group(1)
    assert uclu(etiket) <= uygulama, 'çekirdek, uygulamanın açıldığı en eski macOS\'ta yüklenmez'
    for _, kaynak in arac.CEKIRDEKLER.values():
        betik = (KOK / kaynak / 'derle.sh').read_text(encoding='utf-8')
        assert f'MACOSX_DEPLOYMENT_TARGET:-{etiket.replace("_", ".")}' in betik, kaynak


def test_cekirdek_surumu_urun_surumuyle_birlikte_yurur():
    """3.1.0 ilk dağıtım: ürün 3.1.0'a geçince iki pyproject aynı numarayı taşımalı."""
    def uclu(s):
        return tuple(map(int, s.split('.')[:3]))
    surumler = {arac._proje_surumu(k) for _, k in arac.CEKIRDEKLER.values()}
    beyan = (KOK / 'packaging' / 'requirements_bundle.txt').read_text(encoding='utf-8')
    surumler |= {re.search(rf'^# 2\. AŞAMA: {ad}==(\S+)', beyan, re.M).group(1)
                 for ad, _ in arac.CEKIRDEKLER.values()}
    assert len(surumler) == 1, surumler
    cekirdek = surumler.pop()
    if uclu(hrma.__version__) >= (3, 1, 0):
        assert cekirdek == hrma.__version__, 'sürüm adı commit\'i native/*/pyproject.toml\'u atlamış'
    else:
        assert cekirdek == '3.1.0'


def test_windows_olcum_kisayolu_ve_bat():
    nsi = (KOK / 'packaging' / 'hrma.nsi').read_text(encoding='utf-8')
    assert '"$INSTDIR\\app\\hrma_olcum.bat"' in nsi
    assert 'win/hrma_olcum.bat" "$W/app/hrma_olcum.bat"' in _kod(WIN)
    veri = (KOK / 'packaging' / 'win' / 'hrma_olcum.bat').read_bytes()
    veri.decode('ascii')                               # cmd.exe UTF-8 dosyayı yanlış okur
    assert b'-m hrma.olcum --out' in veri and b'Desktop' not in veri
