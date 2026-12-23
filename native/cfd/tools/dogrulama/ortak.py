# -*- coding: utf-8 -*-
"""2B doğrulama araçlarının ortak parçaları: yerel çekirdeği yükleme, GCI, sütun ölçümleri.

Çekirdek ve ``hrma/`` DEĞİŞTİRİLMEZ; yalnız çağrılır.
"""
import json
import os
import sys

KOK = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 4))
if KOK not in sys.path:
    sys.path.insert(0, KOK)
CIKTI = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cikti')


def native(cfg='fast'):
    """``hrma_cfd_native`` (derlenmiş yapı); yoksa adlı ImportError."""
    yol = os.environ.get('HRMA_NATIVE_SITE') or os.path.join(
        KOK, 'native', 'cfd', 'build', cfg, 'site')
    if not os.path.isdir(yol):
        raise ImportError(f'yerel çekirdek derlenmedi: {yol}')
    for y in (KOK, yol):
        if y not in sys.path:
            sys.path.insert(0, y)
    import hrma_cfd_native as mod
    return mod


def yaz(ad, veri):
    os.makedirs(CIKTI, exist_ok=True)
    with open(os.path.join(CIKTI, ad), 'w', encoding='utf-8') as f:
        json.dump(veri, f, ensure_ascii=False, indent=1, default=float)


def oku(ad):
    with open(os.path.join(CIKTI, ad), encoding='utf-8') as f:
        return json.load(f)


def mertebe(h, e):
    """Ardışık ağ çiftlerinde gözlenen mertebe ln(e1/e2)/ln(h1/h2)."""
    import math
    return [math.log(e[k] / e[k + 1]) / math.log(h[k] / h[k + 1])
            if e[k] > 0 and e[k + 1] > 0 else float('nan')
            for k in range(len(e) - 1)]
