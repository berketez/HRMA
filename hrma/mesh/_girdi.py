"""Ağ girdisi doğrulaması ve hata sınıfları — ``hrma.mesh`` modüllerinin ortak kapısı.

Fail-closed: geçersiz girdi isimli hatayla reddedilir, sessizce düzeltilmez
(kayan noktalı indeks yuvarlanmaz, NaN koordinat atlanmaz, aralık dışı
indeks kırpılmaz).
"""

from __future__ import annotations

import numpy as np

__all__ = [
    'MeshError', 'EmptySetError', 'MeshSignatureError', 'MeshQualityError',
    'UnsupportedMetricError', 'dugum_dizisi', 'tamsayi_dizi',
    'baglanti_dizisi',
]


class MeshError(ValueError):
    """``hrma.mesh`` girdisi geçersiz (ortak taban)."""


class EmptySetError(MeshError):
    """Boş küme: düğümsüz/elemansız ağ ya da üyesiz grup."""


class MeshSignatureError(MeshError):
    """İmza girdisi geçersiz (şekil, tür, aralık, sonluluk)."""


class MeshQualityError(MeshError):
    """Kalite ölçütü girdisi geçersiz."""


class UnsupportedMetricError(MeshQualityError):
    """Ölçüt bu eleman türü için KAYNAKLI tanımlı değil (uydurulmaz)."""


def dugum_dizisi(nodes, hata, boyutlar=(2, 3)) -> np.ndarray:
    """(N, d) sonlu kayan noktalı düğüm dizisi; d ∈ ``boyutlar``."""
    try:
        a = np.asarray(nodes)
    except Exception as exc:                                # noqa: BLE001
        raise hata(f'düğüm dizisi okunamadı: {exc}') from exc
    if a.dtype == np.bool_ or a.dtype.kind not in 'fiu':
        raise hata(f'düğüm koordinatları sayısal olmalı (dtype {a.dtype})')
    if a.ndim != 2 or a.shape[1] not in boyutlar:
        raise hata(f'düğüm dizisi (N, d), d ∈ {tuple(boyutlar)} olmalı; '
                   f'şekil {a.shape}')
    if a.shape[0] == 0:
        raise EmptySetError('ağda düğüm yok (boş düğüm kümesi)')
    a = a.astype(np.float64, copy=False)
    sonlu = np.isfinite(a).all(axis=1)
    if not sonlu.all():
        raise hata(f'{int(np.count_nonzero(~sonlu))} düğümde NaN/sonsuz '
                   'koordinat')
    return a


def tamsayi_dizi(x, ad, hata) -> np.ndarray:
    """Tamsayı dtype'lı dizi (bool ve kayan nokta REDDEDİLİR)."""
    try:
        a = np.asarray(x)
    except Exception as exc:                                # noqa: BLE001
        raise hata(f'{ad} okunamadı: {exc}') from exc
    if a.dtype == np.bool_ or a.dtype.kind not in 'iu':
        raise hata(f'{ad} tamsayı dizisi olmalı (dtype {a.dtype}); kayan '
                   'noktalı indeks sessizce yuvarlanmaz')
    return a.astype(np.int64, copy=False)


def baglanti_dizisi(elems, k, n_nodes, ad, hata) -> np.ndarray:
    """(E, k) bağlantı; indeksler [0, n_nodes) içinde, E ≥ 1."""
    a = tamsayi_dizi(elems, f'{ad} bağlantısı', hata)
    if a.ndim != 2 or a.shape[1] != k:
        raise hata(f'{ad} bağlantısı (E, {k}) olmalı; şekil {a.shape}')
    if a.shape[0] == 0:
        raise EmptySetError('ağda eleman yok (boş eleman kümesi)')
    lo, hi = int(a.min()), int(a.max())
    if lo < 0 or hi >= n_nodes:
        raise hata(f'eleman düğüm indeksi aralık dışı: [{lo}, {hi}], düğüm '
                   f'sayısı {n_nodes}')
    return a
