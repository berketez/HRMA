# -*- coding: utf-8 -*-
"""Destenin birim takımı: ``m`` (m, N, Pa, kg, s) ya da ``mm`` (mm, N, MPa, t, s).

Çevrim yazıcıdan ÖNCE, modelde yapılır; yazıcılar ve okuyucular tek takım
görür. ``mm`` takımında kütle birimi tondur (N = t·mm/s²) ve güç birimi
mW'tır (N·mm/s): ısı iletkenliğinin sayısı W/(m·K) ile aynıdır.
"""
from dataclasses import dataclass, replace

from hrma.export.transfer.model import AxisymModel, Material, TransferInputError


@dataclass(frozen=True)
class UnitSystem:
    """SI → deste çarpanları."""
    key: str
    length: float
    stress: float
    density: float
    specific_heat: float
    film: float
    labels: dict

    @property
    def text(self):
        v = self.labels
        return ', '.join(v[k] for k in ('length', 'force', 'stress', 'mass',
                                        'time', 'temperature', 'power'))


SYSTEMS = {
    'm': UnitSystem('m', 1.0, 1.0, 1.0, 1.0, 1.0, {
        'system': 'SI', 'length': 'm', 'force': 'N', 'stress': 'Pa',
        'mass': 'kg', 'time': 's', 'temperature': 'K', 'power': 'W',
        'energy': 'J'}),
    'mm': UnitSystem('mm', 1.0e3, 1.0e-6, 1.0e-12, 1.0e6, 1.0e-3, {
        'system': 'mm-N-MPa', 'length': 'mm', 'force': 'N', 'stress': 'MPa',
        'mass': 't', 'time': 's', 'temperature': 'K', 'power': 'mW',
        'energy': 'mJ'}),
}


def system(key):
    if key not in SYSTEMS:
        raise TransferInputError('invalid_unit', 'unit', repr(key))
    return SYSTEMS[key]


def _times(value, factor):
    return None if value is None else value * factor


def material(rec: Material, u: UnitSystem) -> Material:
    """Deste malzemesi, hedef takımda (sıcaklık birimi değişmez)."""
    if u.key == 'm':
        return rec
    return replace(rec, E_Pa=_times(rec.E_Pa, u.stress),
                   density_kg_m3=_times(rec.density_kg_m3, u.density),
                   specific_heat_J_kgK=_times(rec.specific_heat_J_kgK,
                                              u.specific_heat))


def axisym(model: AxisymModel, u: UnitSystem) -> AxisymModel:
    """2B modelin hedef takımdaki kopyası; imza SI ağınınkidir."""
    if u.key == 'm':
        return model
    return replace(
        model, nodes_zr_m=model.nodes_zr_m * u.length,
        z_offset_m=model.z_offset_m * u.length,
        material=None if model.material is None else material(model.material, u),
        pressures=[(e, f, p * u.stress) for e, f, p in model.pressures],
        films=[(e, f, t, h * u.film) for e, f, t, h in model.films],
        length_unit=u.labels['length'], unit_text=u.text,
        source_signature=model.signature())


def solid(model, u: UnitSystem):
    """``Model3D``ün hedef takımdaki kopyası."""
    if u.key == 'm':
        return model
    from hrma.fea3d.model import (CyclicSymmetry, Equation, MirrorSymmetry,
                                  ModelMeta, NodalForceLoad, PressureLoad,
                                  Pretension)
    L, S = u.length, u.stress

    def load(y):
        if isinstance(y, PressureLoad):
            return replace(y, pressure=y.pressure * S)
        if isinstance(y, NodalForceLoad):
            return y
        raise TransferInputError('unsupported_load', y.name, type(y).__name__)

    def tie(m):
        if isinstance(m, MirrorSymmetry):
            return replace(m, plane_point=m.plane_point * L)
        if isinstance(m, CyclicSymmetry):
            return replace(m, axis_point=m.axis_point * L)
        if isinstance(m, Equation) or (isinstance(m, Pretension)
                                       and m.kind == 'force'):
            return m
        raise TransferInputError('unsupported_constraint', m.name,
                                 type(m).__name__)
    if any(b.value for b in model.bcs):
        raise TransferInputError('unsupported_constraint', 'bcs',
                                 'prescribed non-zero displacement')
    return replace(
        model, nodes=model.nodes * L, meta=ModelMeta(None, None, None),
        materials={k: replace(m, E=m.E * S, rho=_times(m.rho, u.density),
                              yield_strength=None, ultimate_strength=None)
                   for k, m in model.materials.items()},
        loads=tuple(map(load, model.loads)), mpcs=tuple(map(tie, model.mpcs)),
        gaps=tuple(replace(g, initial_gap=g.initial_gap * L,
                           penalty_stiffness=_times(g.penalty_stiffness, 1 / L))
                   for g in model.gaps))
