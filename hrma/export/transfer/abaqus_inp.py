# -*- coding: utf-8 -*-
"""Abaqus / CalculiX girdi destesi (``.inp``).

Kaynaklar (B1 §2.6): Abaqus 2016 Analysis User's Guide, "Axisymmetric solid
element library" (x = r, y = z; yüz 4 = 4-1; yük ``Pn``, film ``Fn``) ve
"Solid (continuum) elements"; CalculiX CrunchiX User's Manual ``*ELEMENT``,
``*DLOAD``, ``*FILM``, ``*HEAT TRANSFER``. Deste ASCII'dir; dışarıdan gelen
metin yalnız ``textsafe`` süzgecinden geçerek açıklama satırına girer.
"""
from hrma.export.transfer.limits import ABAQUS_IDS_PER_LINE
from hrma.export.transfer.model import MESH_ONLY, STRUCTURAL
from hrma.export.transfer.numfmt import deck_number as num
from hrma.export.transfer.textsafe import card_name, comment_text

ELEMENT_TYPE = {'structural': 'CAX4', 'thermal': 'DCAX4', 'mesh_only': 'CAX4'}


def write_inp(model):
    """``AxisymModel`` → deste metni (ASCII, ``\\n`` satır sonu)."""
    out = ['*HEADING', ' ' + comment_text(f'HRMA {model.kind} model {model.title}')]
    out += [f'** {comment_text(line)}' for line in header_lines(model)]
    out.append('*NODE, NSET=NALL')
    out += [f'{i}, {num(x)}, {num(y)}'
            for i, (x, y) in enumerate(model.deck_coords(), start=1)]
    out.append(f'*ELEMENT, TYPE={ELEMENT_TYPE[model.kind]}, ELSET=EALL')
    out += [f'{i}, ' + ', '.join(str(n + 1) for n in conn)
            for i, conn in enumerate(model.deck_elems.tolist(), start=1)]
    for name, ids in model.surface_nodes().items():
        out.append(f'*NSET, NSET={name}')
        out += _id_lines(ids + 1)
    for name, ids in model.groups.items():
        out.append(f'*ELSET, ELSET={card_name(name, "GROUP")}')
        out += _id_lines(ids + 1)
    for name, faces in model.surfaces.items():
        out.append(f'*SURFACE, NAME=SURF_{name}, TYPE=ELEMENT')
        out += [f'{e + 1}, S{f}' for e, f in faces]
    if model.kind == MESH_ONLY:
        out.append('** Mesh only: no material, load or step was published.')
        return _finish(out)
    out += material_cards(model.material)
    out.append(f'*SOLID SECTION, ELSET=EALL, MATERIAL={model.material.name}')
    out += _structural_step(model) if model.kind == STRUCTURAL else _thermal_step(model)
    return _finish(out)


def header_lines(model):
    frame = ('y = z_cad = z_hrma + L_k, L_k = %s %s (y = 0: injector face)'
             % (num(model.z_offset_m), model.length_unit) if model.frame == 'cad'
             else 'y = z_hrma (y = 0: chamber-nozzle junction); CAD offset not proven')
    return (f'Units: {model.unit_text}',
            'Axisymmetric: x = r, ' + frame,
            f'Mesh signature: {model.signature()}') + tuple(model.notes)


def material_cards(material):
    """``*MATERIAL`` bloğu: yalnız yayımlanan özellikler yazılır."""
    out = [f'*MATERIAL, NAME={material.name}']
    if material.E_Pa is not None:
        out += ['*ELASTIC', f'{num(material.E_Pa)}, {num(material.nu)}']
    for keyword, value in (('*DENSITY', material.density_kg_m3),
                           ('*EXPANSION', material.expansion_1_K),
                           ('*CONDUCTIVITY', material.conductivity_W_mK),
                           ('*SPECIFIC HEAT', material.specific_heat_J_kgK)):
        if value is not None:
            out += [keyword, num(value)]
    return out


def _structural_step(model):
    out = ['*STEP', '*STATIC', '*BOUNDARY']
    out += [f'{name}, 2, 2, 0.0' for name in model.fixed_axial_sets]
    out.append('*DLOAD')
    out += [f'{e + 1}, P{f}, {num(p)}' for e, f, p in model.pressures]
    out += ['*NODE FILE', 'U', '*EL FILE', 'S',
            '*NODE PRINT, NSET=NALL', 'U',
            '*EL PRINT, ELSET=EALL', 'S']
    # TOTALS=YES iki araçta da geçerlidir (CalculiX'in ONLY değeri Abaqus'ta yok).
    for name in model.fixed_axial_sets:
        out += [f'*NODE PRINT, NSET={name}, TOTALS=YES', 'RF']
    return out + ['*END STEP']


def _thermal_step(model):
    step = model.thermal_step
    out = ['*INITIAL CONDITIONS, TYPE=TEMPERATURE',
           f'NALL, {num(step.T_initial_K)}',
           f'*STEP, INC={2 * step.n_steps}', '*HEAT TRANSFER, DIRECT',
           f'{num(step.dt_s)}, {num(step.t_end_s)}',
           '** Outer surface and end sections: adiabatic (no card).', '*FILM']
    out += [f'{e + 1}, F{f}, {num(t_gas)}, {num(h)}'
            for e, f, t_gas, h in model.films]
    out += [f'*NODE FILE, FREQUENCY={step.n_steps}', 'NT',
            f'*NODE PRINT, NSET=NALL, FREQUENCY={step.n_steps}', 'NT']
    return out + ['*END STEP']


def _id_lines(ids):
    ids = [str(int(i)) for i in ids]
    return [', '.join(ids[k:k + ABAQUS_IDS_PER_LINE])
            for k in range(0, len(ids), ABAQUS_IDS_PER_LINE)]


def _finish(lines):
    text = '\n'.join(lines) + '\n'
    text.encode('ascii')                     # ASCII dışı karakter → hata
    return text
