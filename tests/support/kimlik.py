# -*- coding: utf-8 -*-
"""Sonuç kimliği (``identity``) dışındaki gövde.

3.1.0'dan beri her motor sonucu, girdisinin özetini taşır: ``identity``
(``inputs_sha256``, ``result_id``). İki FARKLI istek aynı sayıları verse de bu
özet farklıdır. "Sayılar bit-aynı" diyen testler karşılaştırmadan önce özeti
bu işlevle çıkarır; başka hiçbir alan çıkarılmaz.
"""


def kimliksiz(o):
    if isinstance(o, dict):
        return {k: kimliksiz(v) for k, v in o.items() if k != 'identity'}
    if isinstance(o, list):
        return [kimliksiz(v) for v in o]
    return o
