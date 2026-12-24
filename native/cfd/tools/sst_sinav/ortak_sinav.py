# -*- coding: utf-8 -*-
"""SST sınavının ortak parçaları: yollar, ara değer, y⁺, kalıntı özeti, koşu kaydı.

Çekirdek ve ``hrma/`` DEĞİŞTİRİLMEZ; `tools/sst` ve `tools/dogrulama` betikleri çağrılır.
Her betik sonucu ``cikti/<ad>.json``e yazar; grafikler oradan çizilir.
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(BURASI, '..', 'sst'), os.path.join(BURASI, '..', 'dogrulama')]
from ortak import KOK, native  # noqa: E402,F401

CIKTI = os.path.join(BURASI, 'cikti')
#: KABUL.md: koşu bu eşiğin altındaysa yakınsamış sayılır.
ESIK = 1.0e-6


def yaz(ad, veri):
    os.makedirs(CIKTI, exist_ok=True)
    with open(os.path.join(CIKTI, ad), 'w', encoding='utf-8') as f:
        json.dump(veri, f, ensure_ascii=False, indent=1, default=float)


def oku(ad):
    with open(os.path.join(CIKTI, ad), encoding='utf-8') as f:
        return json.load(f)


def duvar_uzakligi(g):
    return 0.5 * (g.R[1:, -1] + g.R[:-1, -1])[:, None] - g.r_centers


def ara(gk, alan, g):
    """Kaba → ince: her sütunda kendi ln(duvar uzaklığı) ekseninde, sonra x'te doğrusal.

    Aynı ağda alanı aynen geri verir (devam koşusu bunu kullanır).
    """
    xk, yk = gk.z_centers[:, 0], np.log(duvar_uzakligi(gk))[:, ::-1]
    y, f = np.log(np.maximum(duvar_uzakligi(g), 1e-300)), alan[:, ::-1]
    x = np.clip(g.z_centers[:, 0], xk[0], xk[-1])
    i = np.clip(np.searchsorted(xk, x, side='right') - 1, 0, len(xk) - 2)
    t = (x - xk[i]) / (xk[i + 1] - xk[i])
    return np.ascontiguousarray([(1 - w) * np.interp(b, yk[a], f[a]) + w * np.interp(b, yk[a + 1], f[a + 1])
                                 for a, b, w in zip(i, y, t)])


def durum_yolu(ad):
    """Devam dosyası (geçici dizin; ``A30_DURUM`` verilmezse saklanmaz)."""
    d = os.environ.get('A30_DURUM')
    return os.path.join(d, ad + '.npz') if d else None


def sakla(ad, d):
    if durum_yolu(ad):
        np.savez(durum_yolu(ad), **{a: d[a] for a in ('U', 'k', 'omega', 'nu_tilde') if a in d})


def yukle(ad):
    y = durum_yolu(ad)
    return dict(np.load(y)) if y and os.path.exists(y) else None


def baslangic(gk, d, g, model):
    U0 = np.ascontiguousarray(np.stack([ara(gk, d['U'][..., q], g) for q in range(4)], -1))
    if model == 'sst':
        return U0, dict(k=np.maximum(ara(gk, d['k'], g), 0.0),
                        omega=np.exp(ara(gk, np.log(d['omega']), g)))
    return U0, dict(nu_tilde=np.maximum(ara(gk, d['nu_tilde'], g), 1e-14))


def turb_kalinti(d, model):
    return [d['k_residual'], d['omega_residual']] if model == 'sst' else [d['sa_residual']]


def gecmis(d, n=40):
    """Çevrim geçmişi (en çok n örnek): [çevrim, ortalama akış, türbülans, kalıntı çağrısı]."""
    c = [[q[a] for a in ('cycle', 'mean', 'sa', 'calls')] if isinstance(q, dict) else list(q)[:3] + [q[-1]]
         for q in d['cycles']]
    return c if len(c) <= n else [c[int(i)] for i in np.linspace(0, len(c) - 1, n)]


def kunye(g, d, model, **ek):
    t = turb_kalinti(d, model)
    return dict(model=model, ni=g.ni, nj=g.nj, neden=d['reason'], kalinti=d['residual'],
                turb_kalinti=t, yakinsadi=bool(d['residual'] <= ESIK and max(t) <= ESIK),
                cevrim=len(d['cycles']), sure_s=d['runtime_s'],
                son_ret=str(d.get('last_rejection', ''))[:200], gecmis=gecmis(d), **ek)


def bas(o):
    print(json.dumps({a: v for a, v in o.items() if not isinstance(v, (dict,)) and
                      not (isinstance(v, list) and len(v) > 6)}, default=float, ensure_ascii=False),
          flush=True)
