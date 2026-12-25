# -*- coding: utf-8 -*-
"""Zamana bağlı 3B akışın istatistikleri: ortalama ve RMS, Welch spektrumu ve güven
aralığı, çevresel kipler m = 0…4, yan kuvvet, Strouhal sayısı.

STROUHAL TANIMI bu dosyada DEĞİL, kilitli kabul ölçütündedir
(``data/cfd3d_referans/a5/olcut_a5.json``; :func:`load_criteria` md5'ini ve tanım
dizgelerini denetler, tutmazsa ret). ``St = f·D_j/U_j`` (Martelli 2020 Denk. 5.2–5.5);
boğaz çapı ve çıkış hızıyla kurulan sayı bunun 2,25 katıdır ve kullanılmaz.

YAN KUVVET duvar basıncının ``m = 1`` kipinin alan integralidir (Dumnov; Bakulu
2020 §6.2 Denk. 14–17). Tek noktanın RMS'i × alan yan yük DEĞİLDİR. Deney
vakalarında aerodinamik kuvvet ölçülmediğinden büyüklük her zaman
``unvalidated_quantity`` etiketi taşır.

Hesaplanamayan büyüklük ``None`` + neden; uydurma varsayılan yok.
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib

import numpy as np

__all__ = ['StatsError', 'CRITERIA_MD5', 'load_criteria', 'strouhal', 'jet_scales',
           'mean_rms', 'transient_end', 'welch', 'spectral_peak', 'window_verdict',
           'WallMap', 'mode_shares', 'side_force_report']

#: Kilitli ölçüt dosyasının özeti (sürüm 1, 96ce1d450). Yeni kilit sürümünde değişir.
CRITERIA_MD5 = '338393214391c2c3b4126ae2e44aa662'
#: Kilitteki tanım dizgeleri; metin değişirse formülümüz artık o tanım değildir.
_LOCKED = {'formul': 'St = f · D_j / U_j',
           'U_j': 'U_j = sqrt(γ · R · T0) · M_j / sqrt(1 + (γ−1)/2 · M_j²)',
           'M_j': 'p0 / p_a = (1 + (γ−1)/2 · M_j²)^(γ/(γ−1))',
           'D_j': ('D_j / D = [(1 + (γ−1)/2 · M_j²) / (1 + (γ−1)/2 · M_d²)]^((γ+1)/(4(γ−1))) '
                   '· (M_d / M_j)^(1/2)')}
#: Ayrıştırılan çevresel kipler (kart U-2).
MODES = (0, 1, 2, 3, 4)
SIDE_LOAD_LABEL = {
    'code': 'unvalidated_quantity', 'severity': 'warning',
    'tr': 'Yan kuvvet doğrulanmamış bir büyüklüktür: kıyaslanabilecek deneylerde '
          'aerodinamik kuvvet ölçülmedi.',
    'en': 'Side force is an unvalidated quantity: the reference experiments did not '
          'measure the aerodynamic force.'}


class StatsError(ValueError):
    """Adlı ret: ``code`` makine okur, ileti insan okur."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


def _series(x, name='sinyal', least=2):
    x = np.asarray(x, dtype=float)
    if x.ndim < 1 or x.shape[0] < least:
        raise StatsError('too_short', f'{name}: en az {least} örnek gerekir')
    if not np.isfinite(x).all():
        raise StatsError('not_finite', f'{name}: sonlu olmayan örnek var')
    return x


# ------------------------------------------------------- kilitli ölçüt, Strouhal


def load_criteria(path):
    """Kilitli A5 ölçütü; özet ya da tanım dizgesi tutmuyorsa ret."""
    try:
        raw = pathlib.Path(path).read_bytes()
    except OSError as e:
        raise StatsError('criteria_missing', f'kilitli ölçüt okunamadı: {e}') from e
    md5 = hashlib.md5(raw).hexdigest()
    if md5 != CRITERIA_MD5:
        raise StatsError('criteria_digest_mismatch',
                         f'{path}: md5 {md5}, beklenen {CRITERIA_MD5}')
    doc = json.loads(raw.decode('utf-8'))
    s = doc['tanimlar']['strouhal']
    found = {'formul': s['formul'], **s['bilesenler']}
    for key, text in _LOCKED.items():
        if not found.get(key, '').startswith(text):
            raise StatsError('strouhal_definition_changed',
                             f'kilitteki {key} tanımı bu kodun formülü değil: {found.get(key)!r}')
    return doc


def jet_scales(criteria, *, npr, T0, gamma, design_mach, exit_diameter, gas_constant=None):
    """Tam genişlemiş jetin ölçekleri: ``M_j``, ``U_j`` [m/s], ``D_j`` [m].

    ``gas_constant`` verilmezse kilitteki hava değeri. Aynı altılı (γ, R, T0, NPR,
    M_d, D) hem hesap hem deney tarafında kullanılmalıdır (kilit, tutarlılık kuralı)."""
    R = float(criteria['tanimlar']['strouhal']['R_hava']['deger']
              if gas_constant is None else gas_constant)
    values = dict(npr=npr, T0=T0, gamma=gamma, design_mach=design_mach,
                  exit_diameter=exit_diameter, gas_constant=R)
    for key, v in values.items():
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise StatsError('bad_input', f'{key} = {v!r} sonlu ve pozitif olmalı')
    if npr <= 1.0 or gamma <= 1.0:
        raise StatsError('bad_input', 'npr > 1 ve gamma > 1 olmalı')
    h = 0.5 * (gamma - 1.0)
    mj = math.sqrt((npr ** ((gamma - 1.0) / gamma) - 1.0) / h)
    uj = math.sqrt(gamma * R * T0) * mj / math.sqrt(1.0 + h * mj * mj)
    dj = exit_diameter * (((1.0 + h * mj * mj) / (1.0 + h * design_mach ** 2))
                          ** ((gamma + 1.0) / (4.0 * (gamma - 1.0)))
                          * math.sqrt(design_mach / mj))
    return dict(values, M_j=mj, U_j=uj, D_j=dj)


def strouhal(frequency, scales):
    """``St = f·D_j/U_j`` (:func:`jet_scales`)."""
    return np.asarray(frequency, float) * scales['D_j'] / scales['U_j']


# -------------------------------------------------------- zaman istatistikleri


def mean_rms(x):
    """(ortalama, RMS): RMS'te ortalama ÇIKARILIR (kilit K6). Zaman ilk eksendedir."""
    x = _series(x)
    m = x.mean(axis=0)
    return m, np.sqrt(np.mean((x - m) ** 2, axis=0))


def transient_end(x, least=16):
    """Başlangıç geçişinin bittiği örnek (MSER: White, Simulation 69, 1997, 323–334;
    künye bilgisi, metin okunmadı: kaynak doğrulanmadı).

    ``d`` = kalan örnek ortalamasının standart hatasını, Var(x[d:])/(n−d), en küçük
    yapan kesim. En küçük değer ilk yarıda bulunamazsa ``None``: koşu durağanlaşmadı."""
    x = _series(x, least=2 * least)
    n = len(x)
    tail = np.cumsum(x[::-1])[::-1]
    square = np.cumsum((x[::-1]) ** 2)[::-1]
    left = n - np.arange(n)
    var = np.maximum(square / left - (tail / left) ** 2, 0.0)
    score = (var / left)[:n - least]
    d = int(np.argmin(score))
    return d if d <= n // 2 else None


def welch(x, dt, *, segments=12, overlap=0.5, confidence=0.95):
    """Tek yanlı güç spektral yoğunluğu, Hann penceresi, güven aralığıyla.

    Welch, IEEE Trans. Audio Electroacoust. 15(2), 1967, 70–73 (künye bilgisi, metin
    okunmadı: kaynak doğrulanmadı). Örtüşen parçalar bağımsız değildir; eşdeğer
    serbestlik derecesi pencerenin öz ilintisinden hesaplanır:
        ν = 2K / [1 + 2Σ_{k=1}^{K−1}(1 − k/K)ρ_k],  ρ_k = (Σ wₙwₙ₊ₖₛ / Σw²)²,
    aralık [νP/χ²_{(1+c)/2}, νP/χ²_{(1−c)/2}]. Σ P·Δf = parçaların ortalama varyansı."""
    x = _series(x)
    if x.ndim != 1:
        raise StatsError('bad_input', 'tek boyutlu sinyal gerekir')
    if not (math.isfinite(dt) and dt > 0 and segments >= 1 and 0 <= overlap < 1
            and 0 < confidence < 1):
        raise StatsError('bad_input', 'dt, segments, overlap ya da confidence aralık dışı')
    n = len(x)
    length = int(n / (1.0 + (segments - 1) * (1.0 - overlap)))
    if length < 16:
        raise StatsError('too_short', f'{n} örnek {segments} parçaya yetmiyor')
    step = max(1, int(round(length * (1.0 - overlap))))
    starts = [k * step for k in range(segments) if k * step + length <= n]
    w = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(length) / length)
    power = float(np.sum(w * w))
    acc = np.zeros(length // 2 + 1)
    for s in starts:
        p = x[s:s + length]
        acc += np.abs(np.fft.rfft((p - p.mean()) * w)) ** 2
    count = len(starts)
    psd = acc / count * dt / power
    psd[1:(-1 if length % 2 == 0 else None)] *= 2.0
    rho = [(float(np.sum(w[k * step:] * w[:length - k * step])) / power) ** 2
           if k * step < length else 0.0 for k in range(1, count)]
    dof = 2.0 * count / (1.0 + 2.0 * sum((1.0 - (k + 1) / count) * r
                                         for k, r in enumerate(rho)))
    from scipy.stats import chi2
    lo, hi = chi2.ppf([0.5 * (1 + confidence), 0.5 * (1 - confidence)], dof)
    return dict(frequency=np.arange(length // 2 + 1) / (length * dt), psd=psd,
                lower=psd * dof / lo, upper=psd * dof / hi, dof=dof,
                resolution=1.0 / (length * dt), segments=count, segment_samples=length,
                overlap=overlap, confidence=confidence, window='hann')


def spectral_peak(spectrum, *, display='premultiplied', band=None):
    """En büyük tepe; frekansı komşu üç noktanın log-parabolüyle.

    ``display``: tepe hangi gösterimde aranıyor, 'premultiplied' (f·P) ya da 'psd'.
    Geniş bantlı tümsekte ikisi farklı frekans verir; deneyle AYNI gösterim
    kullanılmalıdır (kilit, spektral_tepe). Belirsizlik ±Δf/2."""
    if display not in ('premultiplied', 'psd'):
        raise StatsError('bad_input', f'display = {display!r}')
    f, p = spectrum['frequency'], spectrum['psd']
    y = f * p if display == 'premultiplied' else p
    use = (f > 0) if band is None else (f >= max(band[0], 1e-300)) & (f <= band[1])
    if not use.any() or not y[use].max() > 0:
        raise StatsError('no_peak', 'bantta sıfırdan büyük spektrum yok')
    k = int(np.flatnonzero(use)[np.argmax(y[use])])
    df = spectrum['resolution']
    shift, inside = 0.0, 0 < k < len(y) - 1 and min(y[k - 1:k + 2]) > 0
    if inside:
        a, b, c = np.log(y[k - 1:k + 2])
        if b > a and b > c:
            shift = 0.5 * (a - c) / (a - 2 * b + c)
    ratio = float(spectrum['lower'][k] / np.median(p[use])) if np.median(p[use]) > 0 else None
    return dict(frequency_hz=float(f[k] + shift * df), uncertainty_hz=0.5 * df,
                level=float(y[k]), display=display,
                at_band_edge=not (inside and use[k - 1] and use[k + 1]),
                lower_bound_over_median=ratio)


def window_verdict(duration, lowest_frequency, periods):
    """Örnekleme penceresi yeterli mi (kilit K4): ``T ≥ N/f_min``; pencere kısaltılmaz."""
    need = periods / lowest_frequency
    return dict(duration_s=float(duration), required_s=float(need),
                periods=float(duration * lowest_frequency), passed=bool(duration >= need))


# ----------------------------------------------------- duvar basıncı ve kuvvet


class WallMap:
    """Duvar yamalarının yüzlerini (istasyon, θ) düzenine dizer.

    ``patches``: ağdaki yama sıraları (ör. dört O bloğunun duvarı). Yüzün iki
    yönünden biri eksen boyunca istasyon, öteki çevre olmalıdır (nozul ağında
    (i, k)). Çevre TAM kapanmıyorsa ret: m = 1 kipi sektörden okunamaz."""

    def __init__(self, mesh, patches):
        from .mesh3d import _diag_cross, face_nodes, split_face
        self.patches = [int(q) for q in patches]
        centres, vectors, theta, width = [], [], [], []
        for q in self.patches:
            p = mesh['patches'][q]
            block = mesh['blocks'][p['block']]
            X = face_nodes(block, p['face'])
            (a0, a1), (b0, b1) = p['range']
            X = X[a0:a1 + 1, b0:b1 + 1]
            axis, side = split_face(p['face'])
            c = [X[:-1, :-1], X[1:, :-1], X[1:, 1:], X[:-1, 1:]]
            S = _diag_cross(*c) * side * (-1.0 if axis == 1 else 1.0)  # ağdan DIŞA
            t = np.arctan2(X[..., 2], X[..., 1])
            dt = np.angle(np.exp(1j * (t[:, 1:] - t[:, :-1])))
            if np.ptp(X[..., 0], axis=1).max() > 1e-9 * np.ptp(X[..., 0]):
                raise StatsError('bad_wall', f'yama {p["name"]}: istasyonlar düzlem değil')
            centres.append(0.25 * sum(c))
            vectors.append(S)
            theta.append(t[:, :-1] + 0.5 * dt)
            width.append(dt)
        try:
            C, S = np.concatenate(centres, 1), np.concatenate(vectors, 1)
            T, W = np.concatenate(theta, 1), np.concatenate(width, 1)
        except ValueError as e:
            raise StatsError('bad_wall', f'yamaların istasyonları eşleşmiyor: {e}') from e
        turn = W.sum(axis=1)
        if np.abs(np.abs(turn) - 2 * np.pi).max() > 1e-9:
            raise StatsError('wall_not_closed',
                             f'çevre {math.degrees(turn[0]):.3f}° kapanıyor; tam çevre gerekir')
        if np.ptp(T - T[:1], axis=0).max() > 1e-9:
            raise StatsError('bad_wall', 'θ dağılımı istasyondan istasyona değişiyor')
        self.order = np.argsort(np.mod(T[0], 2 * np.pi))
        self.theta = np.mod(T[0], 2 * np.pi)[self.order]
        self.weight = np.abs(W[0])[self.order] / (2 * np.pi)
        self.x = C[:, 0, 0]
        self.radius = np.hypot(C[..., 1], C[..., 2]).mean(axis=1)
        self.vector = S[:, self.order]
        # Kipler: Σ_{|m|≤4} a_m e^{imθ}'nin ağırlıklı en küçük kareler uyumu; eşit
        # aralıkta ayrık Fourier dönüşümünün kendisidir, eşit olmayanda sızıntı yapmaz.
        m = np.arange(-MODES[-1], MODES[-1] + 1)
        if len(self.theta) < 2 * len(m):
            raise StatsError('too_coarse', f'{len(self.theta)} çevresel hücre m = 4 için az')
        A = np.exp(1j * np.outer(self.theta, m)) * np.sqrt(self.weight)[:, None]
        inverse = np.linalg.pinv(A) * np.sqrt(self.weight)
        self._modes = inverse[MODES[-1]:]
        # p = … + p̂₁e^{iθ} + conj(p̂₁)e^{−iθ}: Σ p (S_y + iS_z)'de m = 1'in payı.
        S = self.vector[..., 1] + 1j * self.vector[..., 2]
        self._moment = (np.sum(S * np.exp(1j * self.theta), axis=1),
                        np.sum(S * np.exp(-1j * self.theta), axis=1))

    @property
    def shape(self):
        return len(self.x), len(self.theta)

    def gather(self, parts):
        """Yama başına (istasyon, çevre) dizileri → (istasyon, θ)."""
        return np.concatenate(parts, axis=1)[:, self.order]

    def modes(self, pressure):
        """p̂_m(x) = (1/2π)∫p e^{−imθ}dθ, m = 0…4: (…, istasyon, 5), karmaşık."""
        return np.asarray(pressure, float) @ self._modes.T

    def force(self, pressure):
        """Basıncın duvara uyguladığı kuvvet (…, 3) [N]: Σ p S (S gazdan dışa)."""
        return np.einsum('...xt,xta->...a', np.asarray(pressure, float), self.vector)

    def side_force_from_mode(self, first):
        """Yalnız m = 1 kipinden (…, istasyon) yan kuvvet (F_y, F_z) [N]."""
        a = np.asarray(first)
        f = a @ self._moment[0] + np.conj(a) @ self._moment[1]
        return np.stack([f.real, f.imag], axis=-1)


def mode_shares(modes):
    """Kiplerin dalgalanma enerjisi payı (zaman ilk eksen, m son eksen).

    m > 0 kipinin enerjisi iki yanlıdır (±m); paylar ayrıştırılan kiplerin toplamına
    göredir. Dalgalanma yoksa ``None``."""
    a = np.asarray(modes)
    e = np.mean(np.abs(a - a.mean(axis=0)) ** 2, axis=0) * np.array([1, 2, 2, 2, 2])
    total = e.sum(axis=-1, keepdims=True)
    return None if not (total > 0).any() else e / np.where(total > 0, total, np.nan)


def side_force_report(force, dt, *, scales=None, start=None, **spectrum):
    """Yan kuvvetin zaman istatistiği ve spektrumu; ``force``: (n, 2) [N], eşit Δt.

    ``start``: geçişin bittiği örnek; ``None`` ise |F| üstünden bulunur, bulunamazsa
    sonuç ``not_evaluated``."""
    f = _series(force, 'yan kuvvet', least=32)
    size = np.hypot(f[:, 0], f[:, 1])
    out = dict(status='ok', basis='wall pressure m=1 integral', warnings=[SIDE_LOAD_LABEL],
               source='Dumnov; Bakulu 2020 Denk. 14-17')
    start = transient_end(size) if start is None else int(start)
    if start is None:
        return dict(out, status='not_evaluated', basis='signal is not stationary',
                    mean_n=None, rms_n=None, peak_n=None, spectrum=None)
    f, size = f[start:], size[start:]
    mean, rms = mean_rms(f)
    py, pz = (welch(f[:, a], dt, **spectrum) for a in (0, 1))
    total = dict(py, **{k: py[k] + pz[k] for k in ('psd', 'lower', 'upper')})
    out.update(transient_samples=start, window_s=len(f) * dt, mean_n=mean.tolist(),
               rms_n=rms.tolist(), rms_total_n=float(np.hypot(*rms)),
               peak_n=float(size.max()), spectrum=total)
    if total['psd'][1:].max() > 0:
        out['peak'] = spectral_peak(total)
        if scales is not None:
            out['peak']['strouhal'] = float(strouhal(out['peak']['frequency_hz'], scales))
    return out
