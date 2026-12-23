"""3B FEA ağ yakınsama merdiveni — GCI kapısı (V7; V308 FEA3D-F2A kalem 3).

TEK TANIM ÜSTÜNE İNCE KATMAN
----------------------------
Sayı dizisinin sınıflanması ve GCI ``hrma.utils.gci.gci``'dedir (Celik,
Ghia, Roache, Freitas, Coleman, Raad, J. Fluids Eng. 130(7):078001, 2008 —
Roache'un GCI'sının üç ızgaralı prosedürü; Fs = 1,25; işaretli mertebe).
Roache'un özgün tanımı: P. J. Roache, *Verification and Validation in
Computational Science and Engineering*, Hermosa, 1998 (sayfa doğrulanmadı).
Burada ikinci bir GCI formülü YAZILMAZ; bu modül 3B FEA'nın hüküm kapısı
için üç şey ekler:

1. **Seviye geçerlilik kapısı:** her seviyenin çözümü gerçekten bitmiş
   olmalı (``solver_ok`` True, ``residual_rel`` sonlu). Çözücü yakınsamazsa
   sonuç dönmez (``SolverNotConvergedError``); ölçüm betiği o seviyeyi
   ``solver_ok=False`` yazarsa üçlü ``level_invalid`` olur. Eksik alan
   "ölçülemedi" sayılır (fail-closed).
2. **Asimptotik aralık kapısı:** monoton yakınsamada gözlenen mertebe
   formel mertebenin yarısının altındaysa (p < ``P_MIN_FRACTION`` ·
   p_formel) çözüm asimptotik aralıkta sayılmaz; Richardson dışdeğeri ve
   GCI güvenilmez. Kaynak: ASME V&V 20-2009 §2-4; Oberkampf & Roy, 2010,
   Böl. 8 (sayfa doğrulanmadı). Aynı kural depoda
   ``hrma.fea.thermal_axisym.SPATIAL_P_MIN_ASYMPTOTIC`` (Q4, p_formel 2 →
   eşik 1,0) olarak duruyor; burada formel mertebeye oranla yazılır.
3. **Adlı 3B sınıfı** (``STATUS3D``): yalnız ``converged_asymptotic`` hüküm
   kapısını açar (``gate_open``).

| utils.gci ``status``            | ek koşul               | ``status3d``            |
|---------------------------------|------------------------|-------------------------|
| herhangi                        | bir seviye geçersiz     | ``level_invalid``       |
| monotonic                       | r < 1,3                 | ``refinement_ratio_low``|
| monotonic                       | p < P_MIN_FRACTION·p_f  | ``not_asymptotic``      |
| monotonic                       | —                       | ``converged_asymptotic``|
| oscillatory                     | —                       | ``not_monotonic``       |
| monotonic_divergent / osc._div. | —                       | ``divergent``           |
| equal_differences               | —                       | ``equal_differences``   |
| degenerate                      | —                       | ``degenerate``          |
| unsolved                        | —                       | ``unsolved``            |

``degenerate`` (iki ardışık seviye BİREBİR aynı) kapıyı açmaz: fark sıfırsa
mertebe ve hata ölçülemez — "ölçülemeyen geçerli sayılmaz".

FORMEL MERTEBE
--------------
tet10 (ikinci derece eleman) gerilmesi O(h²): ``P_FORMAL_BY_KIND['stress_tet10'] =
2`` (Zienkiewicz & Taylor, *The Finite Element Method* Cilt 1; sayfa
doğrulanmadı; F1a V1 ölçümü SPR'de 2,9, ortalamada 2,03 —
``tests/fea3d/test_v1_lame.py``). Üst sınır kapısı YOK: p > p_formel
(SPR süperyakınsaklığı) bilgi bayrağıdır (``p_above_formal``).
"""

from __future__ import annotations

import math
import numbers

from hrma.utils.gci import GCI_FS, GCI_R_MIN, gci

__all__ = ['P_FORMAL_BY_KIND', 'P_MIN_FRACTION', 'STATUS3D',
           'GATE_OPEN_STATUS',
           'GCI3DError', 'gci_ladder']

#: Formel (kuramsal) yakınsama mertebesi, büyüklük türüne göre.
P_FORMAL_BY_KIND = {'stress_tet10': 2.0}
#: Asimptotik aralık: p ≥ P_MIN_FRACTION · p_formel (ASME V&V 20-2009 §2-4;
#: Oberkampf & Roy 2010 Böl. 8 — sayfa doğrulanmadı; thermal_axisym ile aynı
#: kural).
P_MIN_FRACTION = 0.5
STATUS3D = ('converged_asymptotic', 'not_asymptotic', 'refinement_ratio_low',
            'not_monotonic', 'divergent', 'equal_differences', 'degenerate',
            'unsolved', 'level_invalid')
#: Hüküm kapısını açan TEK sınıf.
GATE_OPEN_STATUS = 'converged_asymptotic'

_UTILS_TO_3D = {
    'oscillatory': 'not_monotonic',
    'oscillatory_divergent': 'divergent',
    'monotonic_divergent': 'divergent',
    'equal_differences': 'equal_differences',
    'degenerate': 'degenerate',
    'unsolved': 'unsolved',
}


class GCI3DError(ValueError):
    """Merdiven girdisi biçim olarak geçersiz (üç seviye, sayısal alanlar)."""


def _seviye_gecerli(s):
    """(geçerli mi, neden)."""
    if not isinstance(s, dict):
        return False, 'seviye sözlük değil'
    if s.get('solver_ok') is not True:
        return False, 'çözücü sonucu yok ya da yakınsamadı (solver_ok)'
    r = s.get('residual_rel')
    if isinstance(r, bool) or not isinstance(r, numbers.Real) or \
            not math.isfinite(float(r)):
        return False, 'residual_rel ölçülmedi ya da sonlu değil'
    return True, None


def gci_ladder(levels, dim=3, quantity_kind='stress_tet10', Fs=GCI_FS):
    """Üç seviyeli merdivenin 3B sınıfı + Celik/Roache GCI (tek tanım).

    Args:
        levels: tam 3 sözlük; her biri ``n_cells`` (hücre/eleman sayısı),
            ``value`` (büyüklük), ``solver_ok`` (bool) ve ``residual_rel``.
            Sıra serbesttir; ``n_cells``'e göre ince → kaba sıralanır.
        dim: h = N^(−1/dim) için uzay boyutu (3B ağ 3; düzlem içi inceltilen
            dilim 2 — çağıran beyan eder).
        quantity_kind: ``P_FORMAL_BY_KIND`` anahtarı.
        Fs: güvenlik çarpanı (varsayılan Celik/Roache 1,25).

    Returns:
        dict: ``status3d``, ``gate_open`` (yalnız ``converged_asymptotic``),
        ``reason`` (kapı kapalıysa adlı neden), ``p_formal``, ``p_min``,
        ``utils`` (``hrma.utils.gci.gci`` çıktısı, değiştirilmeden), seviye
        sorunları; monotonsa ``p``, ``GCI_fine21``, ``f_ext``,
        ``asymptotic_ratio`` ve ``p_above_formal`` bilgi alanları.
    """
    if quantity_kind not in P_FORMAL_BY_KIND:
        raise GCI3DError(f'quantity_kind {quantity_kind!r}; izinli '
                         f'{sorted(P_FORMAL_BY_KIND)}')
    levels = list(levels)
    if len(levels) != 3:
        raise GCI3DError(f'tam üç seviye gerekli (verilen {len(levels)})')
    for s in levels:
        n = s.get('n_cells') if isinstance(s, dict) else None
        v = s.get('value') if isinstance(s, dict) else None
        if isinstance(n, bool) or not isinstance(n, numbers.Integral) or n < 1:
            raise GCI3DError(f'n_cells ≥ 1 tamsayı olmalı: {n!r}')
        if isinstance(v, bool) or not isinstance(v, numbers.Real) or \
                not math.isfinite(float(v)):
            raise GCI3DError(f'value sonlu sayı olmalı: {v!r}')
    sirali = sorted(levels, key=lambda s: -int(s['n_cells']))
    if len({int(s['n_cells']) for s in sirali}) != 3:
        raise GCI3DError('n_cells üç seviyede farklı olmalı')
    p_f = P_FORMAL_BY_KIND[quantity_kind]
    p_min = P_MIN_FRACTION * p_f
    out = {'dim': int(dim), 'quantity_kind': quantity_kind, 'p_formal': p_f,
           'p_min': p_min, 'Fs': float(Fs),
           'n_cells': [int(s['n_cells']) for s in sirali],
           'values': [float(s['value']) for s in sirali],
           'gate_open': False, 'source': (
               'Celik et al. 2008 (Roache GCI, Fs 1,25) via hrma.utils.gci; '
               'asimptotik kapı ASME V&V 20-2009 §2-4 (sayfa doğrulanmadı)')}
    sorun = []
    for k, s in enumerate(sirali):
        ok, neden = _seviye_gecerli(s)
        if not ok:
            sorun.append({'level': k, 'reason': neden})
    g = gci([s['n_cells'] for s in sirali], [s['value'] for s in sirali],
            Fs=Fs, dim=dim)
    out['utils'] = g
    if sorun:
        out.update(status3d='level_invalid', level_problems=sorun,
                   reason='seviye çözümü geçersiz: ' + '; '.join(
                       f"seviye {x['level']}: {x['reason']}" for x in sorun))
        return out
    st = g['status']
    if st != 'monotonic':
        out.update(status3d=_UTILS_TO_3D[st],
                   reason=f"mesh sequence: {g['sinif']} ({st}); no GCI is "
                          "written")
        return out
    p = float(g['p'])
    out.update(p=p, GCI_fine21=g['GCI_fine21'], f_ext=g['f_ext'],
               asymptotic_ratio=g['asymptotic_ratio'],
               p_above_formal=bool(p > p_f))
    if not g['refinement_ok']:
        out.update(status3d='refinement_ratio_low', reason=(
            f"inceltme oranı {min(g['r21'], g['r32']):.3f} < {GCI_R_MIN} "
            '(Celik 2008 adım 2)'))
        return out
    if p < p_min:
        out.update(status3d='not_asymptotic', reason=(
            f'gözlenen mertebe p = {p:.3f} < {p_min:.2f} (formel {p_f:.1f}'
            ' × 0,5): asimptotik aralık dışı, dışdeğer güvenilmez'))
        return out
    out.update(status3d=GATE_OPEN_STATUS, gate_open=True, reason=None)
    return out
