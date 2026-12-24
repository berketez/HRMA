# -*- coding: utf-8 -*-
"""``hrma-mesh3d/1`` diske: ``<ad>.npz`` (düğümler) + ``<ad>.json`` (gerisi).

JSON düğümlerin SHA-256 özetini taşır; okurken özet, şema ve (istenirse) dört
değişmez denetlenir. Eşi olmayan ya da değişmiş dosya adlı ret alır.
"""

from __future__ import annotations

import hashlib
import json
import pathlib

import numpy as np

from .mesh3d import MeshError, _check_blocks, validate


def _paths(path):
    p = pathlib.Path(path)
    p = p.with_suffix('') if p.suffix in ('.npz', '.json') else p
    return p.with_name(p.name + '.npz'), p.with_name(p.name + '.json')


def _digest(blocks):
    h = hashlib.sha256()
    for b in blocks:
        h.update(b['name'].encode())
        h.update(repr(b['nodes'].shape).encode())
        h.update(memoryview(b['nodes']).cast('B'))
    return h.hexdigest()


def _plain(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f'JSON\'a yazılamaz: {type(o).__name__}')


def save_mesh(mesh, path, *, compress=False):
    """Ağı yazar; (npz yolu, json yolu). Sıkıştırma varsayılan KAPALI (hız)."""
    _check_blocks(mesh)
    npz, js = _paths(path)
    (np.savez_compressed if compress else np.savez)(
        npz, **{f'block_{i}': b['nodes'] for i, b in enumerate(mesh['blocks'])})
    head = {k: v for k, v in mesh.items() if k != 'blocks'}
    head['blocks'] = [{'name': b['name'], 'array': f'block_{i}',
                       'shape': list(b['nodes'].shape)}
                      for i, b in enumerate(mesh['blocks'])]
    head['nodes_sha256'] = _digest(mesh['blocks'])
    js.write_text(json.dumps(head, ensure_ascii=False, indent=1, default=_plain,
                             allow_nan=False), encoding='utf-8')
    return npz, js


def load_mesh(path, *, check=True):
    """Ağı okur; özet tutmazsa ``digest_mismatch``."""
    npz, js = _paths(path)
    try:
        head = json.loads(js.read_text(encoding='utf-8'))
        with np.load(npz, allow_pickle=False) as z:
            blocks = [{'name': b['name'],
                       'nodes': np.ascontiguousarray(z[b['array']])}
                      for b in head['blocks']]
    except (OSError, KeyError, TypeError, ValueError) as e:
        raise MeshError('unreadable_mesh', f'{npz.name}/{js.name}: {e}') from e
    want = head.pop('nodes_sha256', None)
    mesh = dict(head, blocks=blocks)
    _check_blocks(mesh)
    if _digest(blocks) != want:
        raise MeshError('digest_mismatch', f'{npz.name} JSON ile eşleşmiyor')
    if check:
        validate(mesh)
    return mesh
