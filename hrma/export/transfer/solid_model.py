# -*- coding: utf-8 -*-
"""Bitmiş 3B gerilme işinden (``hrma/api_gerilme.py``) çözülen modeli kurar.

Kayıtlı sonuç ağı, yer değiştirmeyi ve gerilmeyi taşır; yük, mesnet ve
malzemeyi taşımaz. Bunlar AYNI vaka kurucusundan (``api_gerilme.CASES``) alınır:
kurucu en ince ağa kadar yürütülür, çözücü çağrılacağı anda model yakalanır ve
çözüm YAPILMAZ. Böylece vaka tanımının ikinci kopyası yoktur.

KAPI. Yeniden kurulan ağın düğüm ve eleman baytları kayıtlı alanınkiyle aynı
olmalıdır; değilse ``mesh_not_reproduced`` ve dosya yazılmaz. Sonuç sayıları
(yer değiştirme, gerilme, sıcaklık) kayıtlı alandan okunur.

Yalnız iş sürecinde kullanılır: yakalama, vaka modüllerinin çözücü adını o
süreç içinde geçici olarak değiştirir.
"""
import contextlib
import dataclasses
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

import numpy as np

from hrma.export.transfer.model import TransferInputError

#: Aktarılabilen parçalar (``api_gerilme.PARTS`` − titreşim montajı).
SOLID_PARTS = ('channel', 'plate', 'dome', 'flange', 'gimbal')
#: Parça → ``api_gerilme`` düzey sözlüğü: yalnız son (en ince) ağ kurulur.
_LEVEL_TABLES = {'channel': 'CHANNEL_LEVELS', 'plate': 'PLATE_LEVELS',
                 'dome': 'DOME_LEVELS', 'flange': 'FLANGE_LEVELS',
                 'gimbal': 'LUG_LEVELS'}
MM = 1.0e-3


@dataclass
class LoadCase:
    """Tek yük hâli: ``name`` dosya adına girer."""
    name: str
    model: object                               # hrma.fea3d.model.Model3D
    temperature_K: Optional[np.ndarray] = None
    reference_K: Optional[float] = None
    #: Ortak hareket eden düzlem yüz: (eksen 0..2, düğümler). Tek zincirli bağ
    #: ``constraints3d`` bileşen tavanını (600 DOF) aştığı için yazıcı ekler.
    tied: Optional[Tuple[int, np.ndarray]] = None


@dataclass
class SolidResult:
    """Paketin gördüğü nesne: modeller + kayıtlı sonuç alanları (SI)."""
    part: str
    result: dict                                # işin yanıtı (JSON)
    cases: List[LoadCase]
    #: Yayımlanan alanın ağı [m]; flanşta ön yük kesiti açılmış ağdır.
    nodes_m: np.ndarray
    elems: np.ndarray
    bodies: List[str]
    body_of: np.ndarray
    scalars: Dict[str, Tuple[str, np.ndarray]] = field(default_factory=dict)
    displacement_m: Optional[np.ndarray] = None

    @property
    def has_contact(self):
        return any(c.model.gaps for c in self.cases)


class _Captured(Exception):
    """Çözücüye verilen argümanlar (çözüm yapılmadan)."""

    def __init__(self, args):
        super().__init__('captured')
        self.args_seen = args


def _stop(*args, **_):
    raise _Captured(args)


@contextlib.contextmanager
def _replaced(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield original
    finally:
        setattr(module, name, original)


def read_field(result, blob):
    """Kayıtlı ham alan → ``{ad: dizi}`` (düzen yanıttaki ``field``dir)."""
    layout = result.get('field') or {}
    if layout.get('bytes') != len(blob):
        raise TransferInputError('stress_result_broken', 'field.bytes',
                                 f"{layout.get('bytes')} expected, got {len(blob)}")
    out = {}
    for a in layout['arrays']:
        flat = np.frombuffer(blob, '<' + a['dtype'], a['count'] * a['width'],
                             a['offset'])
        out[a['name']] = flat.reshape(a['count'], a['width']) \
            if a['width'] > 1 else flat
    return out


def _capture(results, motor_type, result, workdir):
    """Vaka kurucusunu çözücünün eşiğine kadar yürütür → yakalanan argümanlar."""
    from hrma import api_gerilme as ag
    from hrma.fea3d import (cases_channel_wall, cases_dome, cases_gimbal,
                            cases_manifold, contact3d)
    part, level = result['part'], result['level']
    ctx = ag._Context({'results': results, 'motor_type': motor_type,
                       'level': level, 'inputs': result['inputs']}, workdir, None)
    solver = {'channel': (cases_channel_wall, 'solve_channel_wall'),
              'plate': (cases_manifold, 'solve_static'),
              'dome': (cases_dome, 'solve_static'),
              'flange': (contact3d, 'solve_steps'),
              'gimbal': (cases_gimbal, 'solve_static')}[part]
    levels = getattr(ag, _LEVEL_TABLES[part])
    finest = {level: levels[level][-1:]}
    # Kademeli plakanın ağ boyları vaka işlevinin içindedir (tablo yok): kaba
    # ağın çözümü atlanır, ikincisi yakalanır.
    seen, stepped_mesh = [], cases_manifold.stepped_plate_mesh
    stepped_solve, skipped = cases_manifold.solve_stepped_plate, SimpleNamespace(
        nodes=())

    def second_mesh(*args, **kwargs):
        seen.append(1)
        return skipped if len(seen) == 1 else stepped_mesh(*args, **kwargs)

    def second_solve(case, mesh, *args, **kwargs):
        return None if mesh is skipped else stepped_solve(case, mesh, *args, **kwargs)
    try:
        with _replaced(ag, _LEVEL_TABLES[part], finest), \
                _replaced(cases_manifold, 'stepped_plate_mesh', second_mesh), \
                _replaced(cases_manifold, 'solve_stepped_plate', second_solve), \
                _replaced(*solver, _stop):
            ag.CASES[part](ctx)
    except _Captured as caught:
        return caught.args_seen
    except ag.CaseRefused as exc:
        raise TransferInputError('case_not_built', f'stress3d.{part}',
                                 str(exc) or exc.code) from exc
    raise TransferInputError('case_not_built', f'stress3d.{part}',
                             'the case builder never reached the solver')


def _channel_cases(captured, arrays):
    """Kanal kesiti: basınç ve basınç + ısıl hâl.

    HRMA eksenel serbestliği birim uzama çözümünü üst üste bindirerek sağlar;
    burada aynı koşul bağla yazılır: z = L yüzünün u_z'si ortaktır, net kuvvet
    sıfırdır (``cases_channel_wall._eksenel_denge``)."""
    from hrma.fea3d.cases_channel_wall import mechanical_model
    from hrma.fea3d.model import TemperatureField
    case, mesh = captured[:2]
    if case.axial_force_n:
        raise TransferInputError('unsupported_load', 'axial_force_n',
                                 'a net axial force on the section is not written')
    tied = (2, np.sort(np.asarray(mesh.groups['N_Z1'].ids)))

    def free(model):
        return dataclasses.replace(
            model, bcs=tuple(b for b in model.bcs if b.name != 'z1'))
    out = [LoadCase('pressure', free(mechanical_model(case, mesh)),
                    tied=tied)]
    if 'scalar:temperature' in arrays:
        T = arrays['scalar:temperature'].astype(float)
        full = mechanical_model(case, mesh, TemperatureField(T, case.T_ref_K))
        out.insert(0, LoadCase('pressure_thermal', free(full), T,
                               float(case.T_ref_K), tied))
    return out


def rebuild(results, motor_type, result, blob, workdir):
    """Motor yanıtı + kayıtlı 3B sonuç → ``SolidResult`` (ya da adlı ret)."""
    part = result.get('part')
    if part not in SOLID_PARTS:
        raise TransferInputError('part_not_supported', 'stress3d.part', repr(part))
    arrays = read_field(result, blob)
    captured = _capture(results, motor_type, result, workdir)
    cases = _channel_cases(captured, arrays) if part == 'channel' \
        else [LoadCase('load', captured[0])]
    model = cases[0].model
    nodes, elems = model.nodes, model.elements
    if any(type(m).__name__ == 'Pretension' for m in model.mpcs):
        from hrma.fea3d.pretension3d import build_pretension_mesh
        cut = build_pretension_mesh(model)
        nodes, elems = cut.nodes, cut.elements
    same = (np.array_equal((np.asarray(nodes, float) / MM).astype('<f4'),
                           arrays['nodes'])
            and np.array_equal(np.asarray(elems).astype('<u4'), arrays['elements']))
    if not same:
        raise TransferInputError(
            'mesh_not_reproduced', f'stress3d.{part}',
            'the mesh built now is not the mesh of the saved result; run the 3D '
            'stress analysis again')
    layout = result['field']
    scalars = {s['id']: (s['unit'], arrays['scalar:' + s['id']])
               for s in layout['scalars']}
    moved = arrays.get('vector:displacement')
    return SolidResult(
        part, json.loads(json.dumps(result)), cases, np.asarray(nodes, float),
        np.asarray(elems), list(layout['bodies']), arrays['body'], scalars,
        None if moved is None else moved.astype(float) * MM)
