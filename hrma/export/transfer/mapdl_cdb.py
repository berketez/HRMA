# -*- coding: utf-8 -*-
"""ANSYS MAPDL blok arşivi (``.cdb``) ve termal çözüm makrosu.

Kaynaklar (B1 §2.6): Mechanical APDL Programmer's Reference 2025 R1 §3.2
"Coded Database File Commands" (NBLOCK/EBLOCK/CMBLOCK/MPDATA alanları),
Element Reference PLANE182 ve PLANE292 (KEYOPT(3)=1 eksenel simetrik, Y
simetri ekseni), Command Reference SFE/D. Alan genişlikleri ansys-mapdl-reader
paketindeki gerçek CDWRITE çıktısıyla (HexBeam.cdb, 2019 R2) aynıdır.

ANSYS bu makinede yok: içe aktarma DENENMEDİ.
"""
from hrma.export.transfer.abaqus_inp import header_lines
from hrma.export.transfer.model import MESH_ONLY, STRUCTURAL, THERMAL
from hrma.export.transfer.numfmt import deck_number as num
from hrma.export.transfer.numfmt import fortran_e21_13e3
from hrma.export.transfer.textsafe import card_name, comment_text
from hrma.utils.input_guard import safe_name

ELEMENT_NUMBER = {STRUCTURAL: 182, THERMAL: 292, MESH_ONLY: 182}


def write_cdb(model):
    """``AxisymModel`` → blok biçimli arşiv metni (ASCII)."""
    n_nodes, n_elems = len(model.nodes_zr_m), len(model.elems)
    out = [f'/COM, HRMA {comment_text(model.kind)} model {comment_text(model.title)}']
    out += [f'/COM, {comment_text(line)}' for line in header_lines(model)]
    out += ['/COM, Written by HRMA, not by MAPDL CDWRITE; import not tested.',
            '/PREP7', f'ET,        1,{ELEMENT_NUMBER[model.kind]}',
            'KEYOP,        1, 3,        1',
            f'NBLOCK,6,SOLID,{n_nodes:10d},{n_nodes:10d}', '(3i9,6e21.13e3)']
    out += [f'{i:9d}{0:9d}{0:9d}{fortran_e21_13e3(x)}{fortran_e21_13e3(y)}'
            for i, (x, y) in enumerate(model.deck_coords(), start=1)]
    out += ['N,R5.3,LOC,       -1,',
            f'EBLOCK,19,SOLID,{n_elems:10d},{n_elems:10d}', '(19i10)']
    material_of = [1] * n_elems
    for number, ids in enumerate(model.groups.values(), start=1):
        for elem in ids:
            material_of[int(elem)] = number
    # Alanlar: malzeme, tip, gerçek sabit, kesit, koordinat sistemi,
    # doğum/ölüm, katı model, şekil, düğüm sayısı, boş, eleman no, I J K L.
    out += [''.join(f'{v:10d}' for v in (
                material_of[k], 1, 1, 1, 0, 0, 0, 0, 4, 0, k + 1,
                *(n + 1 for n in conn)))
            for k, conn in enumerate(model.deck_elems.tolist())]
    out.append(f'{-1:10d}')
    for name, ids in model.surface_nodes().items():
        out += _component(name, 'NODE', ids + 1)
    for name, faces in model.surfaces.items():
        out += _component(f'E_{name}', 'ELEM', sorted(e + 1 for e, _ in faces))
    for name, ids in model.groups.items():
        out += _component(name, 'ELEM', ids + 1)
    if model.material is not None:
        out += mp_lines(model.material)
    for name in model.fixed_axial_sets:
        out += [f'D,{int(n) + 1:10d},UY  ,  0.000000000    ,  0.000000000'
                for n in model.surface_nodes()[name]]
    out += [f'SFE,{e + 1:10d},{f},PRES,0,{num(p)}' for e, f, p in model.pressures]
    for e, f, t_gas, h in model.films:
        out += [f'SFE,{e + 1:10d},{f},CONV,0,{num(h)}',
                f'SFE,{e + 1:10d},{f},CONV,2,{num(t_gas)}']
    out += ['/GO', 'FINISH']
    text = '\n'.join(out) + '\n'
    text.encode('ascii')
    return text


def mp_lines(material, number=1):
    """MPTEMP/MPDATA çiftleri (tek sıcaklık noktası: sabit özellik)."""
    out = []
    for label, value in (('EX', material.E_Pa), ('PRXY', material.nu),
                         ('DENS', material.density_kg_m3),
                         ('ALPX', material.expansion_1_K),
                         ('KXX', material.conductivity_W_mK),
                         ('C', material.specific_heat_J_kgK)):
        if value is not None:
            out += ['MPTEMP,R5.0, 1, 1,  0.00000000    ,',
                    f'MPDATA,R5.0, 1,{label:<4s},{number:8d}, 1, {num(value)},']
    return out


def write_thermal_macro(model, cdb_name):
    """Geçici çözüm ayarları (deneysel; MAPDL'de denenmedi).

    Command Reference: ANTYPE, TRNOPT, TINTP (THETA = 1: geri Euler), IC,
    KBC, DELTIM, TIME.
    """
    step = model.thermal_step
    stem = safe_name(cdb_name, default='HRMA_THERMAL')
    return '\n'.join([
        '! HRMA transient thermal run settings. EXPERIMENTAL: not run in MAPDL.',
        f'! 1) CDREAD,DB,{stem},cdb   2) read this macro',
        '/SOLU', 'ANTYPE,TRANS', 'TRNOPT,FULL', 'TINTP,,,,1.0',
        f'IC,ALL,TEMP,{num(step.T_initial_K)}', 'KBC,1', 'AUTOTS,OFF',
        f'DELTIM,{num(step.dt_s)}', f'TIME,{num(step.t_end_s)}',
        'OUTRES,NSOL,LAST', 'SOLVE', 'FINISH']) + '\n'


def _component(name, entity, ids):
    ids = [int(i) for i in ids]
    out = [f'CMBLOCK,{card_name(name, "COMP")},{entity},{len(ids):8d}', '(8i10)']
    return out + [''.join(f'{i:10d}' for i in ids[k:k + 8])
                  for k in range(0, len(ids), 8)]
