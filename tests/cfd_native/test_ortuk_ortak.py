# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük kulvar — ortak ölçüm altyapısı ve sıvı lüle vakası.

ÖLÇÜM ALT SÜREÇTE: eklenti her zaman ``bilgi['python']`` alt sürecinde yüklenir
(debug'da ASan çalışma zamanı ve tuzak sinyalleri pytest'i öldürmesin —
tests/cfd_native/__init__.py). ``olcum(cfg, modül, işlev)`` verilen test
modülünün ``olc_*`` işlevini alt süreçte koşturur ve JSON sonucunu döndürür;
aynı (cfg, modül, işlev) oturumda bir kez koşar.

``ref``: sözleşmedeki 1e-12 kâhin toleransının yapılandırması. ``debug``: aynı
ölçümler ASan + UBSan + sınır denetimi + kayan nokta tuzağı altında; numba
kapalıdır (``HRMA_CFD_DISABLE_NUMBA=1``; kâhin saf NumPy yolunda aynı sayıyı
üretir — tests/cfd/test_performans.py).

ATLAMA: önkoşul yoksa ``derle`` "yerel çekirdek derlenmedi: " sınıfıyla atlar.
CI NOTU (bağlama kartına devir): ana pytest işi yalnız test_iskelet.py'yi
yok sayıyor; bu dosyalar da oraya eklenmeli, yoksa atlama bütçesine girer.
"""

from __future__ import annotations

import functools
import json
import subprocess

import pytest

from tests.cfd_native import KOK, METIN, calistir_ortami, derle
from tests.support.esikler import PLATFORM_GURULTU_TABANI_REL

YAPILAR = ('ref', 'debug')

#: Tek ölçümün üst süresi (s): debug uçtan uca koşusu ref'in ~20 katı sürebilir.
OLCUM_ZAMAN_ASIMI = 300

#: HRMA sıvı örneği, ``/api/cfd/nozzle`` isteği (22 Ara 2026; 67 noktalı iç
#: kontur [m], ``nozzle_design.sample_nozzle_inner_contour`` çıktısı). Sayılar
#: istekten AYNEN alınmıştır; açık yol bu ızgarada 2643 iterasyonda yakınsar.
SIVI_KONTUR = (
    (0, 0.06652396427697871), (0.0022158247317043103, 0.0664027056272187),
    (0.004431649463408621, 0.06604069790210289), (0.006647474195112932, 0.06544321998943388),
    (0.008863298926817241, 0.06461898446258144), (0.011079123658521553, 0.06358001053154388),
    (0.013294948390225865, 0.06234144877580126), (0.015510773121930173, 0.06092136021475048),
    (0.017726597853634483, 0.05934045293737262), (0.019942422585338793, 0.057621780131664996),
    (0.022158247317043106, 0.05579040391724895), (0.024374072048747416, 0.053873029883230755),
    (0.02658989678045173, 0.0518976176605767), (0.028805721512156036, 0.04989297320773403),
    (0.031021546243860346, 0.047888328754891345), (0.03323737097556465, 0.0459129165322373),
    (0.035453195707268965, 0.043995542498219097), (0.03766902043897328, 0.04216416628380305),
    (0.039884845170677585, 0.04044549347809544), (0.0421006699023819, 0.038864586200717574),
    (0.04431649463408621, 0.03744449763966679), (0.04653231936579052, 0.03620593588392417),
    (0.04874814409749483, 0.035166961952886606), (0.05096396882919914, 0.034342726426034184),
    (0.05317979356090346, 0.03374524851336516), (0.055395618292607765, 0.03338324078824935),
    (0.05761144302431207, 0.033261982138489354), (0.05808653842452364, 0.0332708674374174),
    (0.05856096936085836, 0.033297510907307544), (0.05903407229875221, 0.03334187528485798),
    (0.05950518556096706, 0.03340389852247511), (0.059973650253006126, 0.0334834938750528),
    (0.06043881118463752, 0.03358055002129318), (0.06090001778623702, 0.03369493121939965),
    (0.06135662501866851, 0.0338264774969239), (0.06180799427542953, 0.03397500487450201),
    (0.062253494275800264, 0.034140305623166084), (0.06269250194774664, 0.03432214855487212),
    (0.06312440329934299, 0.03452027934583728), (0.06354859427749517, 0.03473442089223481),
    (0.06396448161276354, 0.03496427369774868), (0.07223495109580545, 0.03965438766038135),
    (0.08057717615101345, 0.044216242082467654), (0.08899115677838748, 0.048649836964007556),
    (0.09747689297792764, 0.05295517230500108), (0.10603438474963384, 0.05713224810544824),
    (0.11466363209350611, 0.06118106436534899), (0.12336463500954446, 0.06510162108470338),
    (0.1321373934977489, 0.06889391826351138), (0.14098190755811937, 0.072557955901773),
    (0.14989817719065596, 0.07609373399948825), (0.15888620239535856, 0.07950125255665708),
    (0.1679459831722273, 0.08278051157327956), (0.1770775195212621, 0.08593151104935566),
    (0.18628081144246295, 0.08895425098488537), (0.19555585893582986, 0.0918487313798687),
    (0.2049026620013629, 0.09461495223430566), (0.21432122063906198, 0.09725291354819622),
    (0.22381153484892713, 0.09976261532154039), (0.23337360463095835, 0.10214405755433818),
    (0.24300742998515565, 0.10439724024658961), (0.252713010911519, 0.10652216339829466),
    (0.26249034741004845, 0.1085188270094533), (0.27233943948074396, 0.11038723108006558),
    (0.28226028712360557, 0.11212737561013149), (0.2922528903386332, 0.11373926059965098),
    (0.30231724912582697, 0.11522288604862412),
)
SIVI_GAZ = dict(P0=5000000.0, T0=3328.4475602858874,
                gamma=1.2134176416309834, R=399.75889134960784)


@functools.lru_cache(maxsize=None)
def olcum(cfg, modul, islev):
    """``tests.cfd_native.<modul>.<islev>()`` sonucunu alt süreçten getirir."""
    bilgi = derle(cfg)
    ortam = calistir_ortami(bilgi)
    if cfg == 'debug':
        ortam['HRMA_CFD_DISABLE_NUMBA'] = '1'
    kod = (f'import json; from tests.cfd_native import {modul} as t; '
           f'print("SONUC" + json.dumps(t.{islev}()))')
    s = subprocess.run([bilgi['python'], '-c', kod], capture_output=True,
                       env=ortam, timeout=OLCUM_ZAMAN_ASIMI, cwd=str(KOK),
                       **METIN)
    if s.returncode != 0:
        pytest.fail(f'{modul}.{islev} [{cfg}] çıkış {s.returncode}:\n'
                    f'{s.stdout[-1500:]}\n{s.stderr[-3000:]}')
    satir = [x for x in s.stdout.splitlines() if x.startswith('SONUC')][-1]
    return json.loads(satir[len('SONUC'):])


# --- alt süreçte koşan yardımcılar -----------------------------------------

def soa(U):
    """(ni, nj, 4) → C-bitişik (4, ni, nj)."""
    import numpy as np
    return np.ascontiguousarray(np.moveaxis(np.asarray(U, dtype=float), -1, 0))


def aos(U):
    """(4, ni, nj) → (ni, nj, 4)."""
    import numpy as np
    return np.ascontiguousarray(np.moveaxis(np.asarray(U, dtype=float), 0, -1))


def goreli(a, b):
    """maks|a − b| / maks|b|."""
    import numpy as np
    return float(np.max(np.abs(np.asarray(a) - np.asarray(b)))
                 / np.max(np.abs(b)))


def alan_farki(Ua, Ub):
    """Değişken başına maks|ΔU_q|/maks|U_q|; en büyüğü (SoA)."""
    return max(goreli(Ua[q], Ub[q]) for q in range(4))


def hata_adi(f, *a, **k):
    """İstisna sınıfı ve iletisi; istisna yoksa ('KABUL', '')."""
    try:
        f(*a, **k)
    except Exception as e:                       # noqa: BLE001 — adı ölçülüyor
        return type(e).__name__, str(e)
    return 'KABUL', ''


def sivi_vaka(ni=60, nj=12):
    """(ızgara, gaz) — ürün ucunun ızgara kuralı (app._cfd_build_grid)."""
    import numpy as np

    from hrma.cfd.grid_axisym import build_grid_from_wall
    pts = np.array(SIVI_KONTUR)
    z = np.linspace(pts[0, 0], pts[-1, 0], ni + 1)
    return build_grid_from_wall(z, np.interp(z, pts[:, 0], pts[:, 1]), nj), \
        dict(SIVI_GAZ)


def izgara_args(g):
    return g.volume, g.area_planar, g.face_i, g.face_j


def baslangic(g, k, Pb=None):
    from hrma.cfd.steady import _isentropic_initial_state
    return _isentropic_initial_state(g, k['P0'], k['T0'], k['gamma'], k['R'],
                                     Pb=Pb)[0]


def kahin_kalinti(g, k, Pb=None, second_order=True, sayac=None):
    """Python kâhin kalıntısı: SoA U → (SoA dudt, [ṁ_giriş, ṁ_çıkış, M_boğaz])."""
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import steady as st
    geom = ec.precompute_geometry(g)
    i_t = int(np.argmin(np.pi * st._column_wall_radius(g) ** 2))

    def f(u):
        if sayac is not None:
            sayac[0] += 1
        U = aos(u)
        r, a = ec.residual_axisym(U, g, k['gamma'], k['R'], k['P0'], k['T0'],
                                  Pb=Pb, second_order=second_order, geom=geom)
        _, m, _ = st._section_averages(U, g, k['gamma'])
        return soa(r), np.array([a['mass_flow_in_kg_s'],
                                 a['mass_flow_out_kg_s'], m[i_t]])
    return f


def karisik_durum(g, k, tohum=7):
    """Tohumlu, fiziksel, pürüzsüz OLMAYAN durum (kâhin fark girdisi).

    İzantropik tahmin + ρ, u, p'de %10'a kadar rastgele bozulma ve sıfır
    olmayan radyal hız: her jakobiyen girişini sıfırdan farklı kılar.
    """
    import numpy as np

    from hrma.cfd import euler_core as ec
    w = ec.cons_to_prim_axisym(baslangic(g, k), k['gamma'])
    r = np.random.default_rng(tohum)
    bozma = 1.0 + 0.1 * r.uniform(-1.0, 1.0, w.shape)
    w = w * bozma
    w[..., 2] = 0.1 * w[..., 1] * r.uniform(-1.0, 1.0, w.shape[:2])
    return ec.prim_to_cons_axisym(w[..., 0], w[..., 1], w[..., 2], w[..., 3],
                                  k['gamma'])


# --- altyapının kendi bekçisi ----------------------------------------------

def olc_kayit():
    import hrma_cfd_native as m
    return {'kayit': list(m._registered), 'islevler': sorted(
        n for n in dir(m.implicit) if not n.startswith('_')),
        'build': m.build_info()['build']}


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kayit_ve_alt_modul(cfg):
    s = olcum(cfg, 'test_ortuk_ortak', 'olc_kayit')
    assert s['build'] == cfg
    assert 'bind_implicit' in s['kayit']
    assert {'solve_block_tridiag', 'line_implicit_j', 'assemble_two_way',
            'relax_two_way', 'gmres', 'solve_steady',
            'SingularBlockError'} <= set(s['islevler'])


def test_sivi_izgarasi_urun_ucuyla_ayni():
    """Kontur dizisi ürün isteğinin ızgarasını verir (yayımlanan uç ölçüler)."""
    g, _ = sivi_vaka()
    assert (g.ni, g.nj) == (60, 12)
    # /api/cfd/nozzle yanıtı, 22 Ara 2026: grid.r_inlet_m, r_exit_m, z_exit_m
    # (dondurulmuş sayı: platformlar arası bant, tests/support/esikler.py)
    bant = PLATFORM_GURULTU_TABANI_REL
    assert g.R[0, -1] == pytest.approx(0.06652396427697871, rel=bant)
    assert g.R[-1, -1] == pytest.approx(0.11522288604862412, rel=bant)
    assert g.Z[-1, 0] == pytest.approx(0.30231724912582697, rel=bant)
