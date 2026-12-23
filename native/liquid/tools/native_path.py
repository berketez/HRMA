# native/liquid/tools/native_path.py — derlenmiş eklentinin bulunması
"""``hrma_liquid_native``'i ``native/liquid/build/<yapılandırma>/site``'tan yükler."""

from __future__ import annotations

import importlib.util
import os
import pathlib


def load(cfg=None):
    cfg = cfg or os.environ.get('HRMA_LIQUID_BUILD', 'fast')
    root = pathlib.Path(os.environ.get('HRMA_NATIVE_BUILD_ROOT',
                                       pathlib.Path(__file__).resolve().parents[1] / 'build'))
    found = sorted((root / cfg / 'site').glob('hrma_liquid_native*.so')) + sorted(
        (root / cfg / 'site').glob('hrma_liquid_native*.pyd'))
    if not found:
        raise RuntimeError(f'hrma_liquid_native derlenmemiş: native/liquid/derle.sh {cfg}')
    spec = importlib.util.spec_from_file_location('hrma_liquid_native', found[0])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
