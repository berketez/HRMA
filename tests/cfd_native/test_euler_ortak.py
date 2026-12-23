# tests/cfd_native — EULER kulvarı: ortak yükleyici, vakalar ve bağlama sözleşmesi
"""C++ Euler çekirdeğinin (native/cfd/src/bind_euler.cpp) ortak test altyapısı.

Eklenti SÜREÇ İÇİNDE, dosya yolundan yüklenir (``sys.path`` ve
``sys.modules`` değişmez; ``test_kapi.py`` etkilenmez). Yapılandırma
``HRMA_EULER_YAPI`` ile seçilir (varsayılan ``ref``: kâhin toleransının
yapılandırması). ``debug`` ASan ön yüklemesi istediği için kendi alt
sürecinde koşar: ``test_euler_debug.py`` aynı test dosyalarını debug
eklentisiyle yeniden çalıştırır.

Bu dosyanın testleri fail-closed sözleşmesini (native/cfd/SOZLESME.md) sınar:
bozuk şekil/tür/parametre ve fiziksel olmayan durum ADLI istisna verir, girdi
dizisi değişmez.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading

import numpy as np
import pytest

from hrma.cfd import euler_core as ec
from hrma.cfd import steady as st
from tests.cfd.conftest import (
    LULE_GAMMA, LULE_P0, LULE_PB, LULE_PB_SOK, LULE_R, LULE_T0, lule_gridi,
)
from tests.cfd_native import derle, yerel_atla

YAPI_DEGISKENI = 'HRMA_EULER_YAPI'
EKLENTI_DEGISKENI = 'HRMA_EULER_EKLENTI'
_modul = None


def eklenti_yolu(bilgi):
    """derleme.json'daki eklenti dosyası (.so/.pyd; dist-info dizini değil)."""
    adaylar = [p for p in bilgi['eklenti'] if p.endswith(('.so', '.pyd'))]
    assert len(adaylar) == 1, bilgi['eklenti']
    return adaylar[0]


def cekirdek():
    """``hrma_cfd_native`` modülü. SÜREÇ BAŞINA TEK yapılandırma: aynı adlı
    ikinci eklenti yüklenince ilk modül geri geliyor (ÖLÇÜLDÜ; build iddiası
    yakaladı). Başka yapılandırma başka süreçte koşar."""
    global _modul
    if _modul is None:
        yapi = os.environ.get(YAPI_DEGISKENI, 'ref')
        if sys.version_info[:2] != (3, 12):
            yerel_atla('eklenti cp312; bu Python %d.%d' % sys.version_info[:2])
        yol = os.environ.get(EKLENTI_DEGISKENI) or eklenti_yolu(derle(yapi))
        spec = importlib.util.spec_from_file_location('hrma_cfd_native', yol)
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
        assert modul.build_info()['build'] == yapi, modul.build_info()
        _modul = modul
    return _modul


def euler(grid, **ayar):
    """AxisymGrid'den EulerAxisym (ayar: gamma, R, P0, T0, Pb, …)."""
    return cekirdek().EulerAxisym(grid.face_i, grid.face_j, grid.volume,
                                  grid.area_planar, **ayar)


#: conftest'in lüle vakası: gaz + rezervuar.
LULE_GAZ = dict(gamma=LULE_GAMMA, R=LULE_R, P0=LULE_P0, T0=LULE_T0)


def lule_baslangici(grid, Pb, gaz=None):
    """steady.py'nin izantropik başlangıç alanı (kâhinle aynı işlev)."""
    gaz = LULE_GAZ if gaz is None else gaz
    U, i_bogaz = st._isentropic_initial_state(
        grid, gaz['P0'], gaz['T0'], gaz['gamma'], gaz['R'], Pb=Pb)
    return np.ascontiguousarray(U), i_bogaz


def kalinti_olcegi(grid, gaz):
    """steady.py'nin boyutsuzlaştırma ölçeği ρ0·a0/L."""
    rho0 = gaz['P0'] / (gaz['R'] * gaz['T0'])
    a0 = np.sqrt(gaz['gamma'] * gaz['R'] * gaz['T0'])
    return rho0 * a0 / float(grid.Z[-1, 0] - grid.Z[0, 0])


@pytest.fixture(scope='module')
def vaka():
    grid = lule_gridi(24, 6)
    U, _ = lule_baslangici(grid, LULE_PB)
    return grid, U


# ---------------------------------------------------------------------------
# Bağlama sözleşmesi (fail-closed)
# ---------------------------------------------------------------------------

def test_sabitler_kahinle_tek_deger():
    """C++ sensör eşikleri Python sabitlerinin kopyasıdır: ayrılırsa KIRMIZI."""
    s = cekirdek().euler_constants
    assert s['shock_sensor_threshold'] == ec.SHOCK_SENSOR_THRESHOLD
    assert s['shock_sensor_threshold_low'] == ec.SHOCK_SENSOR_THRESHOLD_LOW


def test_girdi_degismez_ve_cikti_bagimsiz(vaka):
    grid, U = vaka
    e = euler(grid, **LULE_GAZ)
    once = U.copy()
    r1, _ = e.residual(U)
    r1_kopya = r1.copy()
    e.advance(U, 3, cfl_start=0.5, cfl_max=0.5)
    e.residual(1.01 * U)
    assert np.array_equal(U, once)
    assert np.array_equal(r1, r1_kopya)      # çıktı iç tampona bakmıyor


@pytest.mark.parametrize('bozuk', (np.nan, np.inf, -np.inf))
@pytest.mark.parametrize('degisken', (0, 1, 2, 3))
def test_sonlu_olmayan_durum_adli_istisna(vaka, bozuk, degisken):
    grid, U = vaka
    e = euler(grid, **LULE_GAZ)
    V = U.copy()
    V[5, 2, degisken] = bozuk
    hata = cekirdek().EulerNonPhysicalStateError
    assert issubclass(hata, FloatingPointError)
    for cagri in (lambda: e.residual(V), lambda: e.local_dt(V, 0.5),
                  lambda: e.advance(V, 1, cfl_start=0.5, cfl_max=0.5)):
        with pytest.raises(hata, match=r'i=5, j=2'):
            cagri()


@pytest.mark.parametrize('ad', ('negatif_yogunluk', 'sifir_yogunluk',
                                'negatif_basinc', 'sifir_basinc'))
def test_fiziksel_olmayan_durum_adli_istisna(vaka, ad):
    grid, U = vaka
    e = euler(grid, **LULE_GAZ)
    V = U.copy()
    kin = 0.5 * (V[3, 1, 1] ** 2 + V[3, 1, 2] ** 2) / V[3, 1, 0]
    if ad == 'negatif_yogunluk':
        V[3, 1, 0] = -V[3, 1, 0]
    elif ad == 'sifir_yogunluk':
        V[3, 1, 0] = 0.0
    elif ad == 'negatif_basinc':
        V[3, 1, 3] = 0.5 * kin
    else:
        V[3, 1, 1:3] = 0.0
        V[3, 1, 3] = 0.0
    with pytest.raises(cekirdek().EulerNonPhysicalStateError, match=r'i=3, j=1'):
        e.residual(V)
    # Hatadan sonra nesne kullanılabilir kalır (iş parçacığı kilidi bırakıldı).
    r, _ = e.residual(U)
    assert np.isfinite(r).all()


def test_donmus_egim_yuz_pozitifligini_bozarsa_istisna(vaka):
    """Donmuş eğim sınırlayıcısızdır: yüz durumu negatife düşerse durur."""
    grid, U = vaka
    e = euler(grid, **LULE_GAZ)
    _, _, (s_i, s_j) = e.residual(U, return_slopes=True)
    s_i = s_i.copy()
    s_i[4, 2, 3] = 4.0 * LULE_P0            # p − s/2 < 0
    with pytest.raises(cekirdek().EulerNonPhysicalStateError, match='yüz'):
        e.residual(U, slopes=(s_i, s_j))


def test_bozuk_sekil_ve_tur(vaka):
    grid, U = vaka
    e = euler(grid, **LULE_GAZ)
    for kotu in (U[:-1], U[:, :-1], U[..., :3], U.reshape(-1, 4)):
        with pytest.raises(ValueError, match='şekli'):
            e.residual(np.ascontiguousarray(kotu))
    for kotu in (U.astype(np.float32), np.asfortranarray(U), U[::-1]):
        with pytest.raises(TypeError):
            e.residual(kotu)                 # sessiz dönüştürme yok
    _, _, (s_i, s_j) = e.residual(U, return_slopes=True)
    with pytest.raises(ValueError, match='slopes'):
        e.residual(U, slopes=(s_i[:-1].copy(), s_j))
    with pytest.raises(TypeError):
        e.residual(U, slopes=(s_i, None))
    bozuk = s_j.copy()
    bozuk[0, 0, 0] = np.nan
    with pytest.raises(ValueError, match='sonlu'):
        e.residual(U, slopes=(s_i, bozuk))


def test_bozuk_izgara_ve_parametre(vaka):
    grid, _ = vaka
    m = cekirdek()
    fi, fj, vol, alan = grid.face_i, grid.face_j, grid.volume, grid.area_planar

    def kur(**k):
        return m.EulerAxisym(k.pop('face_i', fi), k.pop('face_j', fj),
                             k.pop('volume', vol), k.pop('area_planar', alan),
                             **{**LULE_GAZ, **k})

    for ad, deger in (('gamma', 1.0), ('gamma', np.nan), ('R', 0.0), ('P0', -1.0),
                      ('T0', np.inf), ('Pb', 0.0), ('Pb', np.nan),
                      ('wall_bc', 'yok'), ('outlet_subsonic_anchor', 'yok'),
                      ('shock_band_flux', 'yok')):
        with pytest.raises(ValueError):
            kur(**{ad: deger})
    with pytest.raises(ValueError):
        kur(face_i=np.ascontiguousarray(fi[:-1]))
    for ad, dizi in (('volume', vol), ('area_planar', alan), ('face_j', fj)):
        kotu = dizi.copy()
        kotu.flat[3] = np.nan
        with pytest.raises(ValueError):
            kur(**{ad: kotu})
    sifir = vol.copy()
    sifir[2, 2] = 0.0
    with pytest.raises(ValueError):
        kur(volume=sifir)


def test_ilerletme_parametreleri_fail_closed(vaka):
    grid, U = vaka
    e = euler(grid, **LULE_GAZ)
    iyi = dict(cfl_start=0.5, cfl_max=0.9)
    for ek in (dict(cfl_start=0.0), dict(cfl_max=np.nan), dict(ramp_steps=0),
               dict(residual_scale=0.0), dict(residual_tol=-1.0),
               dict(t_end=1.0), dict(t_end=-1.0, global_dt=True)):
        with pytest.raises(ValueError):
            e.advance(U, 1, **{**iyi, **ek})
    # Sıfır adım: durum aynen döner.
    s = e.advance(U, 0, **iyi)
    assert s['steps'] == 0 and np.array_equal(s['U'], U)


def test_ayni_nesne_iki_is_parcaciginda_reddedilir():
    """Çalışma dizileri nesneye aittir: eşzamanlı ikinci çağrı sessiz yarış
    değil RuntimeError. Ayrı nesneler eşzamanlı çalışır ve aynı sonucu verir."""
    grid = lule_gridi(60, 12)
    U, _ = lule_baslangici(grid, LULE_PB)
    ayar = dict(cfl_start=0.5, cfl_max=0.9, ramp_steps=400)
    ortak = euler(grid, **LULE_GAZ)
    basladi = threading.Event()
    sonuc = {}

    def uzun():
        basladi.set()
        sonuc['uzun'] = ortak.advance(U, 1500, **ayar)

    t = threading.Thread(target=uzun)
    t.start()
    basladi.wait()
    red = 0
    while t.is_alive():
        try:
            ortak.local_dt(U, 0.5)
        except RuntimeError as h:
            assert 'iş parçacığı' in str(h)
            red += 1
            break
    t.join()
    assert red == 1
    ayri = [euler(grid, **LULE_GAZ) for _ in range(2)]
    cikti = [None, None]

    def kos(k):
        cikti[k] = ayri[k].advance(U, 200, **ayar)['U']

    isler = [threading.Thread(target=kos, args=(k,)) for k in range(2)]
    for i in isler:
        i.start()
    for i in isler:
        i.join()
    assert np.array_equal(cikti[0], cikti[1])
    assert np.isfinite(cikti[0]).all()


def test_iraksama_istisnasi_adim_numarasi_tasir(vaka):
    """Kararsız CFL: koşu NaN döndürmez, adım numaralı adlı istisna verir."""
    grid, U = vaka
    e = euler(grid, **{**LULE_GAZ, 'Pb': LULE_PB_SOK})
    with pytest.raises(cekirdek().EulerNonPhysicalStateError, match=r'adım \d+'):
        e.advance(U, 500, cfl_start=50.0, cfl_max=50.0)
