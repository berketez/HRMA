# -*- coding: utf-8 -*-
"""3B viskoz onarım vakaları (C3): gerçek viskoziteli nozulda kalıntı (R1), üretilmiş
çözümde iyi konmuş sınır (R4).

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/ns3d/onarim_ns.py kalinti | mms

Ölçütler ``../euler3d/KABUL_ONARIM.md``, sonuçlar ``../euler3d/OLCUM_ONARIM.md``.
"""

from __future__ import annotations

import importlib.util
import json
import math
import pathlib
import sys

import numpy as np

BURASI = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(BURASI.parents[3]))

#: Nozulun çıkış basıncı [Pa]: 2B çözümün son duvar hücresi (`cikti/kiyas_sa_240.json`,
#: `p_cikis`; nozul.py'nin kuralı). Kıyas 2B gerektirmesin diye dosyadan okunur.
CIKIS = BURASI / 'cikti' / 'kiyas_sa_240.json'


def _nozul():
    spec = importlib.util.spec_from_file_location('c3_nozul', BURASI / 'nozul.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def gercek_viskozite(ni=240, nj=32, ilk_um=10.0, T_w=2000.0, derece=5.0, turb=True,
                     secenek=None, cagri=2500, **sema):
    """HRMA sıvı nozulunun 2 × ``derece``'lik dilimi, gerçek viskozite, SA; 1e-8 hedefi."""
    import hrma_cfd_native as mod

    from tests.cfd_native.test_e3_cozucu import cevir
    from tests.cfd_native.test_ortuk_ortak import baslangic
    z = _nozul()
    g, k, tr = z.vaka(ni, nj, ilk_um)
    p = json.loads(CIKIS.read_text())['p_cikis']
    a, teta = z.dilim(g, derece, T_w, p, 2)
    s = mod.ns3.NavierStokes3D(a, gamma=k['gamma'], R=k['R'], **sema, viscous=dict(
        law='power', mu_ref=tr.mu_ref, T_ref=tr.T_ref, exponent=tr.viscosity_exponent,
        prandtl=tr.prandtl, prandtl_turbulent=tr.prandtl_turbulent, turbulent=turb))
    U = cevir(z.sinir_tabakali(g, k, baslangic(g, k), T_w, ilk_um), teta)
    if turb:
        T = (k['gamma'] - 1) * (U[4] - 0.5 * np.sum(U[1:4] ** 2, 0) / U[0]) / (U[0] * k['R'])
        U = np.ascontiguousarray(np.concatenate(
            [U, 3.0 * tr.mu_ref * (T / tr.T_ref)[None] ** tr.viscosity_exponent]))
    o = dict(tol_residual=1e-8, settle_tol=1e-6, max_steps=5000, max_residual_calls=cagri,
             **z.SECENEK['sa' if turb else 'laminer'])
    o.update(secenek or {})
    v = s.solve_steady([U], options=o)
    w = next(s.wall(q) for q, y in enumerate(a['patches']) if y['kind'].startswith('noslip'))
    debi = next(f['mass'] for q, f in s.patch_fluxes().items() if q.startswith('outlet'))
    return dict(neden=v['reason'], kalinti=v['residual'], kalinti_sa=v['residual_turbulence'],
                canli=v['residual_live'], dondurma=v['limiter_freezes'],
                cagri=v['residual_calls'], saniye=v['seconds'],
                kisa_adim=sum(1 for q in v['steps'][-15:] if q[5] < 1.0),
                q_tepe=float(w['q'].mean(-1).max()), debi=debi * 180.0 / derece)


def uretilmis_iyi_konmus(n, tur=8, bosluk=1e-8):
    """V3 alanı; çıkış yüzlerinde (i+, j+, k+; hız dışa) basınç İÇERİDEN gelir.

    V3'ün 'external' sınırı bütün değişkenleri her yüzde dışarıdan verir. Sıkıştırılabilir
    viskoz akışta girişte beş, çıkışta dört koşul konur: u ve T (difüzyon) verilir, yoğunluk
    yalnız taşındığı için içeriden gelir. Burada çıkış hayaletinin p'si iki iç hücreden doğrusal
    uzatılır, ρ = p/T; u ve T kesindir. Hayalet çözüme bağlı olduğu için dıştan yinelenir."""
    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native import test_n3_viskoz as t
    w, kaynak = t.uretilmis(t.MU_SUTH)
    N = (n,) * 3
    xc, _ = t.genis_alan(N, o.bukum)
    a = o.tek_blok(o.izgara_dugumleri(N, o.bukum), o.hepsi('external'))
    s = t.cekirdek(a, t.MU_SUTH, limiter='none',
                   reference=dict(rho=1.0, a=math.sqrt(1.4), length=1.0))
    W = w(xc)
    ic = (slice(None),) + (slice(2, -2),) * 3
    gradyan = t.hayalet_gradyani(N, o.bukum, t.MU_SUTH, w, False)
    s.set_source([np.ascontiguousarray(kaynak(xc[ic]))])
    T, tam = W[4] / W[0], W[ic]
    U, son = [o.cons(tam, 1.4)], None
    for q in range(tur):
        p = W[4].copy()
        p[2:-2, 2:-2, 2:-2] = o.prim(U[0], 1.4)[4]
        H = W.copy()
        for d in range(3):
            A, B = np.moveaxis(p, d, 0), np.moveaxis(H[4], d, 0)
            B[-2], B[-1] = 2 * A[-3] - A[-4], 3 * A[-3] - 2 * A[-4]
        H[0] = H[4] / T
        t.disari_ver(s, a, H, xc, None, gradyan)
        v = s.solve_steady(U, options=dict(tol_residual=1e-9, settle_tol=1e-8, max_steps=100,
                                           max_residual_calls=6000))
        U = v['U']
        yeni = o.prim(U[0], 1.4)
        fark = 1.0 if son is None else float(np.max(np.abs(yeni[4] - son)))
        son = yeni[4]
        if fark < bosluk:
            break
    e = yeni - tam
    V = s.volume(0) / s.volume(0).sum()
    return dict(neden=v['reason'], tur=q + 1, fark=fark,
                L2=[float(x) for x in np.sqrt(np.sum(e ** 2 * V, axis=(1, 2, 3)))],
                ortalama_p=float(np.sum(e[4] * V)))


if __name__ == '__main__':
    if sys.argv[1] == 'mms':
        for n in (6, 12, 24):
            print(n, json.dumps(uretilmis_iyi_konmus(n)), flush=True)
    else:
        for ad, k in {'minmod': {}, 'minmod, dondurma': dict(secenek=dict(
                freeze_limiter_below=1e-6)), 'van_albada': dict(limiter='van_albada')}.items():
            for derece in (1.0, 5.0):
                print(ad, derece, json.dumps(gercek_viskozite(derece=derece, **k)), flush=True)
