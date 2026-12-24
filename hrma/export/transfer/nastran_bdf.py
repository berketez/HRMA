# -*- coding: utf-8 -*-
"""Simcenter (NX) Nastran destesi (``.bdf``) — KART KAPISI KAPALI.

Lehçe kararı: Berke, 24 Eyl 2026 §19 — Simcenter (NX) Nastran, CQUADX4.
Kural (B1 §2.2.3): bir kartın alan anlamı satıcının Quick Reference Guide'ında
sayfa künyesiyle doğrulanmadan ``.bdf`` pakete girmez. QRG okunamadı
(24 Eyl ve 22 Ara 2026); eldeki kaynaklar pyNastran belgesi ve Autodesk /
Altair'in kardeş kartlarıdır. Bu yüzden yazıcı vardır ve geri okumayla
sınanır, ama ``package`` onu ``not_published`` satırıyla DIŞARIDA bırakır.
"""
from hrma.export.transfer.abaqus_inp import header_lines
from hrma.export.transfer.model import STRUCTURAL, TransferInputError
from hrma.export.transfer.numfmt import nastran_field
from hrma.export.transfer.textsafe import comment_text

#: Kapı kapalıyken manifestin taşıdığı neden.
_GATE_TR = ('Nastran kart sözleşmesi satıcının Quick Reference Guide belgesinden '
            'doğrulanmadı')
_GATE_EN = ('the Nastran card contract is not verified against the vendor Quick '
            'Reference Guide')

#: Kart → (ikincil kaynak, birincil QRG sayfa künyesi | None).
#: ``qrg`` dolmadan kart doğrulanmış SAYILMAZ.
NASTRAN_CARD_SOURCES = {
    'GRID': {'secondary': 'pyNastran 1.4.1 GRID', 'qrg': None},
    'CQUADX4': {'secondary': 'pyNastran 1.4.1 CQUADX4 ("NX card only")', 'qrg': None},
    'PSOLID': {'secondary': 'pyNastran 1.4.1 PSOLID', 'qrg': None},
    'MAT1': {'secondary': 'pyNastran 1.4.1 MAT1', 'qrg': None},
    'PLOADX1': {'secondary': 'Autodesk Nastran 2017 Reference PLOADX1 (belge '
                             'yalnız CTRIAX6 der; CQUADX4 için geçerliliği '
                             'doğrulanmadı)', 'qrg': None},
    'SPC1': {'secondary': 'pyNastran 1.4.1 SPC1', 'qrg': None},
}


def card_gate():
    """(açık mı, iki dilli neden | None)."""
    missing = [name for name, src in NASTRAN_CARD_SOURCES.items() if not src['qrg']]
    if missing:
        cards = ', '.join(missing)
        return False, {'tr': f'{_GATE_TR} ({cards})', 'en': f'{_GATE_EN} ({cards})'}
    return True, None


def write_bdf(model):
    """Yapısal model → SOL 101 destesi (X = r, Y = 0, Z = eksenel)."""
    if model.kind != STRUCTURAL:
        raise TransferInputError('unsupported_model', 'nastran',
                                 'only the structural model has a Nastran deck')
    out = [f'$ HRMA structural model {comment_text(model.title, 40)}']
    out += [f'$ {comment_text(line, 70)}' for line in header_lines(model)]
    out += ['$ Basic X-Z plane: X = r, Z = axial. Card contract NOT verified;',
            '$ import into Nastran was not tested.',
            'SOL 101', 'CEND', 'SPC = 1', 'LOAD = 1',
            'DISPLACEMENT = ALL', 'STRESS = ALL', 'SPCFORCES = ALL',
            'BEGIN BULK']
    for i, (x, z) in enumerate(model.deck_coords(), start=1):
        out += _large('GRID', i, '', nastran_field(x), '0.0',
                      nastran_field(z), '', '2456')
    out += [_small('CQUADX4', i, 1, *(n + 1 for n in conn))
            for i, conn in enumerate(model.deck_elems.tolist(), start=1)]
    mat = model.material
    out.append(_small('PSOLID', 1, 1))
    out += _large('MAT1', 1, nastran_field(mat.E_Pa), '', nastran_field(mat.nu),
                  nastran_field(mat.density_kg_m3) if mat.density_kg_m3 else '',
                  nastran_field(mat.expansion_1_K) if mat.expansion_1_K else '')
    for e, f, p in model.pressures:
        a, b = model.face_nodes(e, f)
        value = nastran_field(p)
        out += _large('PLOADX1', 1, e + 1, value, value, a + 1, b + 1, '0.0')
    for name in model.fixed_axial_sets:
        out += [_small('SPC1', 1, 3, int(n) + 1) for n in model.surface_nodes()[name]]
    out.append('ENDDATA')
    text = '\n'.join(out) + '\n'
    text.encode('ascii')
    return text


def _small(name, *fields):
    cells = [str(v) for v in fields]
    if any(len(c) > 8 for c in cells) or len(cells) > 8:
        raise ValueError(f'{name}: field does not fit the 8-character format')
    return (f'{name:<8s}' + ''.join(f'{c:>8s}' for c in cells)).rstrip()


def _large(name, *fields):
    cells = [str(v) for v in fields]
    if any(len(c) > 16 for c in cells) or len(cells) > 8:
        raise ValueError(f'{name}: field does not fit the 16-character format')
    first = f'{name + "*":<8s}' + ''.join(f'{c:>16s}' for c in cells[:4])
    rest = '*       ' + ''.join(f'{c:>16s}' for c in cells[4:])
    return [f'{first:<72s}*', rest.rstrip()]
