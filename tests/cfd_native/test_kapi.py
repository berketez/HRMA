# -*- coding: utf-8 -*-
"""``hrma.cfd_native`` içe aktarma kapısının SÜREÇ İÇİ bekçisi.

Bu dosya DERLEME GEREKTİRMEZ ve ATLAMA İÇERMEZ: ana CI ``pytest`` işinde koşar
(yerel derleme isteyen dosyalar ``cfd-native-*`` işlerindedir). Gerçek
eklentiyle uçtan uca sınama ``test_iskelet.py`` g bölümündedir.

Sınanan (23 Ara 2026, A15): her ``reason_code`` yolu — ``not_built``,
``not_installed``, ``abi_mismatch``, ``load_failed``, ``stamp_missing``,
``api_mismatch``, ``debug_build``, ``stale_build`` — ve sağlam yol; ``load``
hiçbir yolda ``None`` döndürmez (sessiz düşme yok); TR ve EN neden birlikte.

Sahte modül yalnız test altyapısıdır (``sys.modules`` üstünden
``monkeypatch``; kullanıcıya gösterilen veri değil).
"""

from __future__ import annotations

import importlib.machinery
import json
import pathlib
import sys
import types

import pytest

import hrma.cfd_native as kapi

ADLAR = [(c, ad) for c, (ad, _) in kapi.CORES.items()]


@pytest.fixture
def temiz_kapi(monkeypatch):
    """Önbellek, ortam ve eklenti kaydı temiz; test sonunda eski durum gelir."""
    monkeypatch.setattr(kapi, '_durum', {})
    monkeypatch.delenv(kapi.BUILD_VARIABLE, raising=False)
    for _, ad in ADLAR:
        monkeypatch.delitem(sys.modules, ad, raising=False)
    return kapi


def _sahte(ad, *, build='ref', kunye=None, core='cfd'):
    m = types.ModuleType(ad)
    m.build_info = lambda: {'build': build, 'compiler': 'sınama'}
    if kunye is not False:
        m._kunye = {'api': kapi.CORE_API, 'core_version': '3.1.0', 'python_abi': 'sınama',
                    'source_digest': kapi.source_digest(kapi._ROOT / kapi.CORES[core][1]),
                    **(kunye or {})}
    return m


def _reddedildi(k, core, kod):
    """Kapı kapalı: kod doğru, iki dil dolu, load NotAvailable, blok sözleşmede."""
    assert k.available(core) is False
    with pytest.raises(k.NotAvailable) as hata:
        k.load(core)
    e = hata.value
    assert (e.core, e.code) == (core, kod), (e.code, e.reason_tr)
    assert str(e) == e.reason_tr == k.reason(core) and e.reason_en
    assert e.reason_en != e.reason_tr
    with pytest.raises(k.NotAvailable):
        k.build_info(core)
    blok = json.loads(json.dumps(e.block()))
    assert blok['status'] == 'not_evaluated' and kod in blok['basis']
    assert blok['warnings'][0]['params'] == {'core': core, 'reason_code': kod}
    assert k.status()[core]['reason_code'] == kod
    return e


def test_disa_aktarilan_adlar():
    assert kapi.EXTENSION_NAME == 'hrma_cfd_native'
    assert set(kapi.CORES) == {'cfd', 'liquid'}
    for ad in kapi.__all__:
        assert hasattr(kapi, ad), ad
    assert issubclass(kapi.NotAvailable, RuntimeError)
    with pytest.raises(ValueError, match='bilinmeyen çekirdek'):
        kapi.load('yok')


def _bos_kok(monkeypatch, tmp_path, depo=True):
    """Depo kökünü boş bir ağaca çevirir (gerçek derleme sonucu karışmasın)."""
    if depo:
        for _, kaynak in kapi.CORES.values():
            (tmp_path / kaynak / 'src').mkdir(parents=True)
    monkeypatch.setattr(kapi, '_ROOT', tmp_path)
    monkeypatch.setattr(sys, 'path', [str(tmp_path / 'libs')])
    (tmp_path / 'libs').mkdir()
    return tmp_path


@pytest.mark.parametrize('core, ad', ADLAR)
def test_derlenmemis_depo(temiz_kapi, monkeypatch, tmp_path, core, ad):
    _bos_kok(monkeypatch, tmp_path)
    e = _reddedildi(temiz_kapi, core, 'not_built')
    for parca in (ad, f'derle.sh {kapi.DEFAULT_BUILD}', 'cp312', 'bu Python %d.%d' % sys.version_info[:2]):
        assert parca in e.reason_tr, (parca, e.reason_tr)
    assert f'derle.sh {kapi.DEFAULT_BUILD}' in e.reason_en


@pytest.mark.parametrize('core, ad', ADLAR)
def test_paketli_kurulumda_yok(temiz_kapi, monkeypatch, tmp_path, core, ad):
    """native/ yok (kurulu uygulama): 'derleyin' denmez, 'bu kurulum içermiyor' denir."""
    _bos_kok(monkeypatch, tmp_path, depo=False)
    e = _reddedildi(temiz_kapi, core, 'not_installed')
    assert 'derle.sh' not in e.reason_tr and 'derle.sh' not in e.reason_en


@pytest.mark.parametrize('yer', ['libs', 'depo'])
def test_baska_python_icin_derlenmis(temiz_kapi, monkeypatch, tmp_path, yer):
    kok = _bos_kok(monkeypatch, tmp_path)
    d = kok / 'libs' if yer == 'libs' else kok / f'native/cfd/build/{kapi.DEFAULT_BUILD}/site'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'hrma_cfd_native.cpython-313-darwin.so').write_bytes(b'')
    assert '313' in _reddedildi(temiz_kapi, 'cfd', 'abi_mismatch').reason_tr


@pytest.mark.parametrize('yer', ['libs', 'depo'])
def test_bozuk_dosya_fail_closed(temiz_kapi, monkeypatch, tmp_path, yer):
    """Uzantısı doğru, içi bozuk dosya: neden söylenir, sys.modules'ta iz kalmaz."""
    kok = _bos_kok(monkeypatch, tmp_path)
    d = kok / 'libs' if yer == 'libs' else kok / f'native/cfd/build/{kapi.DEFAULT_BUILD}/site'
    d.mkdir(parents=True, exist_ok=True)
    (d / ('hrma_cfd_native' + importlib.machinery.EXTENSION_SUFFIXES[0])).write_bytes(b'bozuk')
    e = _reddedildi(temiz_kapi, 'cfd', 'load_failed')
    assert 'ImportError' in e.reason_tr and 'KULLANILMAZ' in e.reason_tr
    assert 'hrma_cfd_native' not in sys.modules


def test_ice_aktarma_baska_istisna(temiz_kapi, monkeypatch):
    import importlib
    gercek = importlib.import_module

    def bozuk(ad, *a, **k):
        if ad == kapi.EXTENSION_NAME:
            raise ValueError('bozuk derleme (sınama)')
        return gercek(ad, *a, **k)
    monkeypatch.setattr(importlib, 'import_module', bozuk)
    e = _reddedildi(temiz_kapi, 'cfd', 'load_failed')
    assert 'ValueError: bozuk derleme (sınama)' in e.reason_tr


@pytest.mark.parametrize('core, ad', ADLAR)
@pytest.mark.parametrize('kod, ayar', [
    ('stamp_missing', dict(kunye=False)),
    ('api_mismatch', dict(kunye={'api': kapi.CORE_API + 1})),
    ('debug_build', dict(build='debug')),
    ('stale_build', dict(kunye={'source_digest': '0' * 64}))])
def test_denetimler(temiz_kapi, monkeypatch, core, ad, kod, ayar):
    monkeypatch.setitem(sys.modules, ad, _sahte(ad, core=core, **ayar))
    _reddedildi(temiz_kapi, core, kod)


def test_debug_yalniz_acikca_istenince(temiz_kapi, monkeypatch):
    monkeypatch.setenv(kapi.BUILD_VARIABLE, 'debug')
    m = _sahte(kapi.EXTENSION_NAME, build='debug')
    monkeypatch.setitem(sys.modules, kapi.EXTENSION_NAME, m)
    assert temiz_kapi.load('cfd') is m


@pytest.mark.parametrize('core, ad', ADLAR)
def test_saglam_eklenti(temiz_kapi, monkeypatch, core, ad):
    m = _sahte(ad, core=core)
    monkeypatch.setitem(sys.modules, ad, m)
    assert temiz_kapi.load(core) is m and temiz_kapi.reason(core) is None
    bilgi = temiz_kapi.build_info(core)
    assert bilgi['build'] == 'ref' and bilgi['api'] == kapi.CORE_API
    assert bilgi is not m._kunye                     # kopya; eklentinin nesnesi değil
    assert json.loads(json.dumps(temiz_kapi.status()))[core]['status'] == 'ok'


def test_sonuc_onbellekte(temiz_kapi, monkeypatch):
    """İlk sonuç önbelleğe alınır: sonradan değişen sys.modules onu değiştirmez."""
    monkeypatch.setitem(sys.modules, kapi.EXTENSION_NAME, None)      # bilerek kapalı
    neden = temiz_kapi.reason()
    assert neden and 'hrma_cfd_native' in neden
    monkeypatch.setitem(sys.modules, kapi.EXTENSION_NAME, _sahte(kapi.EXTENSION_NAME))
    assert temiz_kapi.available() is False and temiz_kapi.reason() == neden


def test_kaynak_ozeti_satir_sonundan_bagimsiz(tmp_path):
    """Windows checkout'u (CRLF) aynı özeti verir; tek bayt değişince özet değişir."""
    ozet = []
    for i, metin in enumerate((b'a\nb\n', b'a\r\nb\r\n', b'a\nc\n')):
        src = tmp_path / str(i) / 'src'
        src.mkdir(parents=True)
        (src / 'x.cpp').write_bytes(metin)
        ozet.append(kapi.source_digest(tmp_path / str(i)))
    assert ozet[0] == ozet[1] != ozet[2]


def test_arayuz_surumu_cmake_ile_ayni():
    for _, kaynak in kapi.CORES.values():
        metin = (pathlib.Path(kapi._ROOT) / kaynak / 'CMakeLists.txt').read_text(encoding='utf-8')
        assert f'set(HRMA_NATIVE_API {kapi.CORE_API})' in metin, kaynak


def test_bu_ortamin_gercek_durumu(temiz_kapi):
    """Atlama yok: eklenti varsa künyesi tam, yoksa nedeni var."""
    for core in kapi.CORES:
        if temiz_kapi.available(core):
            assert temiz_kapi.build_info(core)['build'] in ('ref', 'fast')
        else:
            assert temiz_kapi.status()[core]['reason_code'] and temiz_kapi.reason(core)
