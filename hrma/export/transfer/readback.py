# -*- coding: utf-8 -*-
"""Üretilen dosyayı geri okuyan sayaç (B1 F12): ``counts`` buradan gelir.

Yazıcı modüllerini KULLANMAZ; yalnız dosya metnine bakar. Amaç, manifestin
yazıcının iddiasını değil dosyanın içeriğini söylemesidir.
"""
import re


def deck_counts(name, text):
    """``{nodes, elements, loaded_faces}``; biçim dosya uzantısından."""
    return _READERS[name.rsplit('.', 1)[-1]](text.splitlines())


def _inp(lines):
    counts, key = {'nodes': 0, 'elements': 0, 'loaded_faces': 0}, None
    column = {'*NODE': 'nodes', '*ELEMENT': 'elements', '*DLOAD': 'loaded_faces',
              '*FILM': 'loaded_faces'}
    for line in lines:
        if line.startswith('**'):
            continue
        if line.startswith('*'):
            key = column.get(line.split(',')[0].strip().upper())
        elif key and line.strip():
            counts[key] += 1
    return counts


def _cdb(lines):
    counts, key = {'nodes': 0, 'elements': 0, 'loaded_faces': 0}, None
    faces = set()
    for line in lines:
        if line.startswith(('NBLOCK', 'EBLOCK')):
            key = 'nodes' if line[0] == 'N' else 'elements'
        elif line.startswith('N,R5') or line.strip() == '-1':
            key = None
        elif key and not line.startswith('('):
            counts[key] += 1
        elif line.startswith('SFE,'):
            faces.add(tuple(p.strip() for p in line.split(',')[1:3]))
    counts['loaded_faces'] = len(faces)
    return counts


def _bdf(lines):
    first = [line[:8].strip().rstrip('*') for line in lines]
    return {'nodes': first.count('GRID'), 'elements': first.count('CQUADX4'),
            'loaded_faces': first.count('PLOADX1')}


def _vtu(lines):
    head = re.search(r'NumberOfPoints="(\d+)" NumberOfCells="(\d+)"', '\n'.join(lines[:8]))
    return {'nodes': int(head[1]), 'elements': int(head[2])}


def _csv(lines):
    return {'rows': len(lines) - 1}


_READERS = {'inp': _inp, 'cdb': _cdb, 'bdf': _bdf, 'vtu': _vtu, 'csv': _csv, 'txt': _csv}
