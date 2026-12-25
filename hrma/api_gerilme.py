"""3B gerilme ve titreşim iş uçları (kartlar F5, F7, MD-3; Flask Blueprint).

Uçlar:
  POST /api/stress-jobs/parts             → bu motorda hangi parça, hangi girdi
  POST /api/stress-jobs                   → 202 {job_id, …}; bayat motor 409
  GET  /api/stress-jobs/<id>              → durum, gerçek sayaç, geçen süre
  POST /api/stress-jobs/<id>/cancel       → süreç öldürülür
  GET  /api/stress-jobs/<id>/result       → hüküm satırları, alan düzeni
  GET  /api/stress-jobs/<id>/field        → ham alan (küçük uçlu)
  POST /api/stress-results                → bu motorun kayıtlı sonuçları
  POST /api/stress-results/<id>/open      → kayıtlı sonuç; başka motorsa 409
  GET  /api/stress-results/<id>/field     → kayıtlı ham alan

Gerilmeyi HRMA'nın kendi 3B sonlu eleman çözücüsü (``hrma/fea3d``) hesaplar;
burada yalnız motor yanıtından vaka kurulur, iş koşturulur, satırlar yazılır.

HÜKÜM. Satır ``pass`` / ``warning`` / ``not_evaluated`` / ``info``; tepe
gerilmeleri (delik kenarı, keskin köşe) ``info``dur, hüküm vermez. Hedef
emniyet motorun ya da parça planının YAYIMLADIĞI sayıdır; yoksa satır hükümsüz
kalır. Kuvvet dengesi ya da ağ farkı kapısı kapanırsa da öyle (fail-closed).

SAYAÇ. Adım listesi koşudan önce bellidir (ağ, çözüm, …); sayaç gerçekten
biten adımdır. Süreden kestirim yoktur.
"""

import hashlib
import io
import json
import math
import os
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
import zlib

from flask import Blueprint, Response, jsonify, request

from hrma.mesh import stale_gate
from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_gerilme = Blueprint('api_gerilme', __name__)

PREFIX = '/api/stress-jobs'
SAVED = '/api/stress-results'
SCHEMA = 'hrma-stress3d/1'
FIELD_SCHEMA = 'hrma-fe-field/1'

PARTS = ('channel', 'plate', 'dome', 'flange', 'gimbal', 'modal')
LEVELS = ('coarse', 'fine')
SUPPORTS = ('free', 'gimbal', 'clamped')

#: Süre sınırı [s]: raporlardaki en uzun parça koşusu 202 s, montaj titreşimi
#: 146 s (FEA3D_KANIT, MONTAJ_TITRESIM); sınır yüklü makine payıyla üstünde.
TIME_LIMIT_S = {'coarse': 600.0, 'fine': 1800.0}
#: Montaj titreşimi: 24 Ara 2026'da yüklü makinede örnek hibrit (64 452
#: bilinmeyen) kaba ağda 600 s içinde 11 adımın 9'unu bitirip durdu. Koşu
#: ilerlemesini yazar ve durdurulabilir; kaba ağda da ince ağın sınırı geçerlidir.
MODAL_TIME_LIMIT_S = 1800.0


def _time_limit_s(part, level):
    limit = TIME_LIMIT_S[level]
    return max(limit, MODAL_TIME_LIMIT_S) if part == 'modal' else limit


#: Bellek sınırı [bayt]: aynı raporlarda en yüksek 4,9 GB (ince titreşim).
MEMORY_LIMIT_BYTES = {'coarse': 4 * 1024 ** 3, 'fine': 7 * 1024 ** 3}
MAX_RUNNING = 1
MAX_FINISHED = 6
#: Bu süre boyunca durumu sorulmayan iş sahipsizdir (sayfası kapanmış): yeni
#: bir iş istenince durdurulur. Gizli sekmenin zamanlayıcısı dakikada bire iner
#: (https://developer.chrome.com/blog/timer-throttling-in-chrome-88).
ABANDONED_S = 90.0
JOB_THREADS = 2
#: Yayımlama kapıları (OLCUT.md S4, S5): bağıl kuvvet dengesi ve hükme giren
#: satırın son iki ağ arasındaki farkı.
EQUILIBRIUM_LIMIT = 1e-6
MESH_CHANGE_LIMIT = 0.05
MPA = 1e6
MM = 1e-3
SAVED_DIRNAME = '_stress_results'


class CaseRefused(Exception):
    """Vaka bu motordan ya da bu girdiyle kurulamıyor (kod + alan)."""

    def __init__(self, code, message='', field=None, **params):
        super().__init__(message or code)
        self.code, self.field, self.params = code, field, params


# ---------------------------------------------------------------------------
# Motor yanıtı
# ---------------------------------------------------------------------------
def _engine(results, motor_type):
    """(motor sözlüğü, enjektör bloğu); hibritte ``motor`` sarmalı açılır."""
    if motor_type == 'hybrid' and isinstance(results.get('motor'), dict):
        motor = results['motor']
        return motor, (results.get('injector_design')
                       or motor.get('injector_design'))
    return results, results.get('injector_design')


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _at(node, path):
    for key in path.split('.'):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _wall_layer(results, role):
    layers = _at(results, 'structural_analysis.chamber_structure.wall_layers')
    return next((k for k in layers or () if isinstance(k, dict)
                 and k.get('role') == role), None)


def _has_dome_case():
    import importlib.util
    return importlib.util.find_spec('hrma.fea3d.cases_dome') is not None


def _has_gmsh():
    import importlib.util
    return importlib.util.find_spec('gmsh') is not None


def _no_cad_mesh():
    """CAD katısından ağ kuran parçaların ortak gereği; neden kodu ya da None."""
    import importlib.util
    if importlib.util.find_spec('build123d') is None:
        return 'cad_missing'
    return None if _has_gmsh() else 'gmsh_missing'


def _input(name, unit, value=None, *, low=None, high=None, kind='number',
           options=None, assumed=False, required=True):
    return {'id': name, 'unit': unit, 'value': value, 'min': low, 'max': high,
            'kind': kind, 'options': options, 'assumed': assumed,
            'required': required}


def _lug_materials():
    """Kulakta kullanılabilen kayıtlar: akma ve kopma dayanımı olan metal."""
    from hrma.data.materials_db import get_material_safe
    out = []
    for key in ('inconel_718', 'ss_304', 'ss_316', 'steel_4130',
                'aluminum_7075', 'titanium_ti6al4v'):
        try:
            record, name = get_material_safe(key)
        except KeyError:
            continue
        if _number(record.get('yield_strength')) and _number(
                record.get('ultimate_strength')) and name not in out:
            out.append(name)
    return out


def part_options(results, motor_type):
    """Bu motorda koşulabilen parçalar; kapalı olanın nedeni koduyla.

    Yalnız yanıtta alan var mı diye bakar (hızlı); vakanın kendisi iş
    sürecinde kurulur ve orada da adıyla reddedebilir."""
    motor, injector = _engine(results, motor_type)
    out = {}

    def row(part, code=None, inputs=()):
        out[part] = {'available': code is None, 'code': code,
                     'inputs': list(inputs)}
    # soğutma kanalı kesiti
    if motor_type != 'liquid':
        row('channel', 'not_regenerative')
    elif _wall_layer(results, 'liner') is None or not _at(
            results, 'thermal_protection.station_march.march_inputs'):
        # Vaka RP-1 istasyon marşının girdilerinden kurulur; başka soğutucuda
        # kanal vardır ama bu hesap yoktur (V310/T13: 133 kanallı metan
        # motorunda kart "kanal yok" diyordu).
        row('channel', 'channel_other_coolant'
            if _number(_at(results, 'cooling_channels.n_channels'))
            else 'no_cooling_channels')
    else:
        from hrma.analysis.liner_life import DEFAULTS
        row('channel', None, (
            _input('station', '', 'throat', kind='select',
                   options=['throat', 'governing']),
            _input('life', '', 'yes', kind='select', options=['yes', 'no']),
            _input('required_cycles', '', None, low=1, high=1e6,
                   required=False),
            _input('corner_radius_mm', 'mm', DEFAULTS['corner_radius_m'] / MM, low=0.02,
                   high=5.0, assumed=True)))
    if motor_type == 'solid':
        row('plate', 'solid_has_no_injector')
        row('dome', 'solid_has_no_injector')
    else:
        row('plate', None if injector else 'no_injector')
        row('dome', 'only_liquid_dome' if motor_type != 'liquid' else
            _no_cad_mesh() if _has_dome_case() else 'dome_case_missing')
    # Katının arka kapağı segmanla tutuluyorsa cıvatalı flanş yoktur
    # (``part_aft_ring``; hangisinin seçildiği yanıtta yazar).
    row('flange', 'retaining_ring_joint' if motor_type == 'solid' and _at(
        results, 'structural_analysis.aft_closure_joint.type') ==
        'retaining_ring' else None)
    if _number(motor.get('thrust')) or _number(motor.get('average_thrust')) \
            or _number(motor.get('max_thrust')):
        materials = _lug_materials()
        row('gimbal', None, (
            _input('gimbal_angle_deg', '°', None, low=0.0, high=15.0),
            _input('lug_material', '', None, kind='select',
                   options=materials),
            _input('safety_target', '', None, low=1.0, high=10.0)))
    else:
        row('gimbal', 'no_thrust')
    row('modal', _no_cad_mesh(), (
        _input('support', '', 'free', kind='select',
               options=list(SUPPORTS)),))
    return out


def _clean_inputs(part, specs, given):
    """Beyan edilen girdiler; eksik ya da sınır dışı olan adıyla reddedilir."""
    given = given if isinstance(given, dict) else {}
    unknown = sorted(set(given) - {s['id'] for s in specs})
    if unknown:
        raise CaseRefused('unknown_input', field=unknown[0])
    out = {}
    for s in specs:
        v = given.get(s['id'], s['value'] if s['kind'] == 'select'
                      and s['value'] is not None else None)
        if v is None or v == '':
            if s['required']:
                raise CaseRefused('input_required', field=s['id'])
            continue
        if s['kind'] == 'select':
            if v not in s['options']:
                raise CaseRefused('input_out_of_range', field=s['id'])
        else:
            v = _number(v)
            if v is None or not s['min'] <= v <= s['max']:
                raise CaseRefused('input_out_of_range', field=s['id'],
                                  low=s['min'], high=s['max'])
        out[s['id']] = v
    return out


# ---------------------------------------------------------------------------
# İş sürecinin içi: ortak
# ---------------------------------------------------------------------------
class _Steps:
    """Adım listesi önceden bellidir; ``done`` gerçekten biten adım sayısı."""

    def __init__(self, progress):
        self._progress = progress or (lambda *a, **k: None)
        self.done, self.total = 0, None

    def plan(self, total):
        self.done, self.total = 0, int(total)

    def start(self, stage, **detail):
        """Adım başlıyor. Liste uzadıysa (ek çözüm) toplam da uzar."""
        if self.total is not None and self.done >= self.total:
            self.total = self.done + 1
        self._progress(stage, None if self.total is None else self.done,
                       self.total, detail or None)

    def finish(self):
        self.done += 1


class _Context:
    def __init__(self, body, out_dir, progress):
        self.results = body['results']
        self.motor_type = body['motor_type']
        self.level = body['level']
        self.inputs = body['inputs']
        self.motor, self.injector = _engine(self.results, self.motor_type)
        self.out_dir = out_dir
        self.steps = _Steps(progress)
        self._plan = None

    @property
    def fine(self):
        return self.level == 'fine'

    def full_plan(self):
        """Bütün parçaların boyutlanmış kaydı (CAD montajıyla aynı kaynak)."""
        if self._plan is None:
            from hrma.export.assembly_full import size_full_motor
            self._plan = size_full_motor(self.motor, self.motor_type,
                                         injector=self.injector)
        return self._plan

    def record(self, part_id):
        return next((p for p in self.full_plan()['parts']
                     if p['id'] == part_id), None)


def _row(name, verdict, value, unit, **more):
    """Denetim satırı. ``program_value``: programın yayımladığı karşılık."""
    base = dict(id=name, verdict=verdict, value=value, unit=unit, limit=None,
                safety_factor=None, target=None, program_value=None,
                program_safety_factor=None, difference_pct=None,
                mesh_change_pct=None, reason=None, params={}, where=None)
    base.update(more)
    p, v = base['program_value'], base['value']
    if base['difference_pct'] is None and p and v is not None:
        base['difference_pct'] = 100.0 * (v / p - 1.0)
    return base


def _strength_row(name, stress_pa, yield_pa, target, coarse_pa=None, **more):
    """Gerilme satırı: kapılar açıksa emniyet hedefle karşılaştırılır."""
    change = None if coarse_pa is None else stress_pa / coarse_pa - 1.0
    sf = yield_pa / stress_pa if yield_pa and stress_pa > 0 else None
    reason = ('no_yield' if not yield_pa else 'no_target' if not target
              else 'mesh_change' if change is None
              or abs(change) > MESH_CHANGE_LIMIT else None)
    verdict = ('not_evaluated' if reason else
               'pass' if sf >= target else 'warning')
    return _row(name, verdict, stress_pa / MPA, 'MPa',
                limit=None if not yield_pa else yield_pa / MPA,
                safety_factor=sf, target=target, reason=reason,
                mesh_change_pct=None if change is None else 100.0 * change,
                **more)


def _overall(rows):
    """En kötü satır belirler: uyarı > değerlendirilmedi > uygun."""
    judged = [r for r in rows if r['verdict'] != 'info']
    for state in ('warning', 'not_evaluated', 'pass'):
        hit = [r for r in judged if r['verdict'] == state]
        if hit:
            return {'status': state, 'rows': [r['id'] for r in hit]}
    return {'status': 'not_evaluated', 'rows': []}


def _close(rows, equilibrium):
    """Denge kapısı: tutmazsa hiçbir satır hüküm vermez."""
    if not equilibrium <= EQUILIBRIUM_LIMIT:
        for r in rows:
            if r['verdict'] in ('pass', 'warning'):
                r.update(verdict='not_evaluated', reason='equilibrium')
    return rows


class _Field:
    """Yayımlanan alan: düğümler [mm], elemanlar, düğüm skalerleri."""

    def __init__(self, nodes_m, elems, bodies, body_index):
        import numpy as np
        self.np = np
        self.nodes = np.asarray(nodes_m, float) / MM
        self.elems = np.asarray(elems, np.uint32)
        self.bodies, self.body = list(bodies), np.asarray(body_index,
                                                          np.uint32)
        self.scalars, self.vectors, self.copies = [], [], [
            [1, 0, 0, 0, 1, 0, 0, 0, 1]]
        self.axis = 'z'

    def scalar(self, name, unit, values, *, skip=None, top=None,
               note=None):
        """``skip``: tekil köşe düğümleri (tepe aranmaz). ``top``: renk
        ölçeğinin üst ucu; yoksa aranan tepe."""
        np = self.np
        v = np.asarray(values, float)
        seen = np.ones(v.size, bool)
        if skip is not None and len(skip):
            seen[np.asarray(skip)] = False
        used = np.zeros(v.size, bool)
        used[self.elems.ravel()] = True
        look = np.where(seen & used, v, -np.inf)
        i = int(np.argmax(look))
        self.scalars.append({
            'id': name, 'unit': unit, 'values': v,
            'min': float(v[used].min()), 'max': float(v[used].max()),
            'scale_max': float(v[i] if top is None else top),
            'peak': {'node': i, 'value': float(v[i]),
                     'xyz_mm': self.nodes[i].tolist()},
            'excluded_nodes': int((~seen).sum()), 'note': note})

    def vector(self, name, values, **meta):
        self.vectors.append(dict(meta, id=name, values=values))

    def turn_z(self, count, mirrored):
        """``count`` eş dilim; ``mirrored``: her dilim y → −y aynasıyla. Sıra
        −θ yönünedir: ilk dilimin ekseninden geçen kesit, sonrakileri tutar."""
        out = []
        for k in range(count):
            a = -2.0 * math.pi * k / count
            c, s = math.cos(a), math.sin(a)
            for m in ((1, -1) if mirrored else (1,)):
                out.append([c, -s * m, 0.0, s, c * m, 0.0, 0.0, 0.0, 1.0])
        self.copies = out

    def write(self, path):
        """Diziler art arda; dönüş yayımlanan düzen (JSON)."""
        np = self.np
        arrays = [('nodes', self.nodes.astype('<f4'), 3),
                  ('elements', self.elems.astype('<u4'),
                   self.elems.shape[1]),
                  ('body', self.body.astype('<u4'), 1)]
        arrays += [('scalar:' + s['id'], s['values'].astype('<f4'), 1)
                   for s in self.scalars]
        arrays += [('vector:' + v['id'],
                    np.asarray(v['values']).astype('<f4'), 3)
                   for v in self.vectors]
        layout, offset, digest = [], 0, hashlib.sha256()
        with open(path, 'wb') as handle:
            for name, a, width in arrays:
                raw = np.ascontiguousarray(a).tobytes()
                handle.write(raw)
                digest.update(raw)
                layout.append({'name': name, 'dtype': a.dtype.str[1:],
                               'width': width, 'count': len(a),
                               'offset': offset})
                offset += len(raw)
        return {
            'schema': FIELD_SCHEMA, 'bytes': offset, 'arrays': layout,
            'sha256': digest.hexdigest(), 'length_unit': 'mm',
            'axis': self.axis, 'bodies': self.bodies, 'copies': self.copies,
            'scalars': [{k: v for k, v in s.items() if k != 'values'}
                        for s in self.scalars],
            'vectors': [{k: v for k, v in q.items() if k != 'values'}
                        for q in self.vectors]}


def _von_mises_mpa(field):
    from hrma.fea3d.elements_tet10 import von_mises
    return von_mises(field.nodal) / MPA


def _mesh_note(summary):
    return {'n_dof': int(summary['mesh']['n_dof'])}


# ---------------------------------------------------------------------------
# Soğutma kanalı kesiti
# ---------------------------------------------------------------------------
#: (genel boyut / astar kalınlığı, köşe boyutu / köşe yarıçapı). FEA3D_KANIT
#: merdiveninin ilk iki ve ikinci–üçüncü basamağı (1 mm astarda 0,34, 0,22 ve
#: 0,15 mm).
CHANNEL_LEVELS = {'coarse': ((0.34, 1 / 3), (0.22, 1 / 5)),
                  'fine': ((0.22, 1 / 5), (0.15, 1 / 7.5))}


def _channel(ctx):
    import numpy as np
    from hrma.fea3d.cases_channel_wall import (CaseError, case_from_engine,
                                               channel_wall_mesh,
                                               solve_channel_wall)
    life = ctx.inputs['life'] == 'yes'
    ctx.steps.plan(1 + 4 + (1 if life else 0))
    ctx.steps.start('case')
    rho = ctx.inputs['corner_radius_mm'] * MM
    station = ctx.inputs['station']
    try:
        case, program = case_from_engine(ctx.results, rho, station, 'channel')
    except (CaseError, KeyError, StopIteration, TypeError) as exc:
        raise CaseRefused('case_not_built', str(exc)) from exc
    ctx.steps.finish()
    liner = _wall_layer(ctx.results, 'liner')
    runs = []
    for h, hf in CHANNEL_LEVELS[ctx.level]:
        ctx.steps.start('mesh')
        mesh = channel_wall_mesh(case, h * case.t_liner_m, hf * rho)
        ctx.steps.finish()
        ctx.steps.start('solve', unknowns=3 * len(mesh.nodes))
        runs.append((mesh, solve_channel_wall(case, mesh)))
        ctx.steps.finish()
    (_, a), (mesh, b) = runs
    A, B = a['summary'], b['summary']
    target = _number(liner.get('safety_factor_target'))
    pressure = B['P']['liner_scl_max_pa']
    both = B['PQ']['liner_scl_max_pa']
    # denge: kanal ortası düzleminin tepkisi ⟷ serbest cisim (p_g·r_g + p_c·h)
    reaction = -float(b['results']['P'].reaction[
        mesh.groups['N_SYM0'].ids, 1].sum())
    free = (case.p_gas_pa * case.r_gas_m + case.p_coolant_pa
            * case.h_channel_m) * mesh.info['length']
    balance = abs(reaction / free - 1.0)
    sy = program['yield_pa']
    rows = [_strength_row(
        'pressure_strength', pressure, sy, target, A['P'][
            'liner_scl_max_pa'],
        program_value=program['pressure_only_pa'] / MPA,
        program_safety_factor=sy / program['pressure_only_pa'],
        where='liner')]
    assumptions = [{'code': 'corner_radius', 'value': rho / MM, 'unit': 'mm'}]
    if life:
        ctx.steps.start('life')
        rows.append(_life_row(ctx, rho, assumptions))
        ctx.steps.finish()
    else:
        rows.append(_row('cycle_life', 'not_evaluated', None, '',
                         reason='life_not_requested', where='liner'))
    rows.append(_row(
        'pressure_thermal', 'info', both / MPA, 'MPa', limit=sy / MPA,
        program_value=program['equivalent_pa'] / MPA,
        mesh_change_pct=100 * (both / A['PQ']['liner_scl_max_pa'] - 1),
        params={'yields': bool(both > sy), 'shakedown': 2 * sy / both},
        where='liner'))
    peak = B['PQ'].get('fillet_peak_vm_pa')
    if peak:
        rows.append(_row('corner_peak', 'info', peak / MPA, 'MPa',
                         limit=sy / MPA, where='corner', mesh_change_pct=100
                         * (peak / A['PQ']['fillet_peak_vm_pa'] - 1)))
    names, body = b['models']['PQ'].element_materials()
    f = _Field(mesh.nodes, mesh.elems, names, body)
    # Kanal tavanı ile dış kabuğun birleştiği keskin köşe tekildir (vaka
    # modülünün beyanı): iki parçanın ortak düğümleri tepe aramasına girmez.
    k = np.asarray(body)
    seam = np.intersect1d(mesh.elems[k == 0], mesh.elems[k == 1])
    f.scalar('stress_thermal', 'MPa', _von_mises_mpa(b['fields']['PQ']),
             skip=seam, note='seam')
    f.scalar('stress_pressure', 'MPa', _von_mises_mpa(b['fields']['P']),
             skip=seam, note='seam')
    f.scalar('temperature', 'K', b['temperature'])
    f.vector('displacement', b['results']['PQ'].displacement / MM)
    f.turn_z(case.n_channels, True)
    T = B['temperature']
    return {
        'rows': _close(rows, balance), 'field': f,
        'mesh': dict(_mesh_note(B), coarse_n_dof=A['mesh']['n_dof']),
        'equilibrium_rel_error': balance, 'assumptions': assumptions,
        'facts': [
            {'id': 'station_x', 'value': program['x_mm'], 'unit': 'mm'},
            {'id': 'hot_face', 'value': T['hot_max_K'], 'unit': 'K',
             'program': program['T_hot_K']},
            {'id': 'closeout_mean', 'value': T['closeout_mean_K'],
             'unit': 'K'},
            {'id': 'coolant_pressure', 'value': case.p_coolant_pa / 1e5,
             'unit': 'bar'},
            {'id': 'gas_pressure', 'value': case.p_gas_pa / 1e5,
             'unit': 'bar'}],
        'materials': [liner['material_key'],
                      _wall_layer(ctx.results, 'closeout')['material_key']],
        'not_modelled': ['axial_curvature', 'plasticity', 'soot_free_start',
                         'property_temperature']}


def _life_row(ctx, rho, assumptions):
    """Çevrim ömrü (karar K11): ayrı satır; istek verilmeden hüküm yoktur."""
    from hrma.analysis import liner_life
    need = ctx.inputs.get('required_cycles')
    r = liner_life.assess(ctx.results, required_cycles=None if need is None
                          else int(need), corner_radius_m=rho)
    life = r.get('cycle_life') or {}
    low, high = life.get('cycles_low'), life.get('cycles_high')
    if r.get('status') != 'ok' or low is None:
        return _row('cycle_life', 'not_evaluated', None, '',
                    reason='life_not_available', where='liner',
                    params={'detail': str(r.get('basis') or '')[:300]})
    for a in r.get('assumptions') or ():
        if a['name'] != 'corner_radius_m':
            assumptions.append({'code': 'life_' + a['name'],
                                'value': a['value'], 'unit': 's' if a[
                                    'name'].endswith('_s') else 'K'})
    verdict, reason = {
        'pass': ('pass', None), 'fail': ('warning', 'life_below_requested'),
        'uncertain': ('not_evaluated', 'life_band_covers_request')}.get(
            life.get('verdict'), ('not_evaluated', 'life_no_request'))
    return _row(
        'cycle_life', verdict, float(low), 'cycles', reason=reason,
        limit=None if need is None else float(need), where='liner',
        params={'low': low, 'high': high, 'analog': life.get(
            'fatigue_status') == 'analog_only', 'strain_pct': [
                life.get('strain_range_pct_low'),
                life.get('strain_range_pct_high')]})


# ---------------------------------------------------------------------------
# Enjektör plakası
# ---------------------------------------------------------------------------
#: (h / yarıçap, delik boyutu / çap, et boyunca kat). FEA3D_KANIT P2 ağları.
PLATE_LEVELS = {'coarse': ((0.09, 0.30, 2), (0.07, 0.20, 4)),
                'fine': ((0.07, 0.20, 4), (0.05, 0.13, 6))}
#: Halka delik sayılarını ortak bölene yuvarlarken izin verilen en büyük
#: değişim (FEA3D_KANIT: 29 → 28, %3,4).
RING_COUNT_CHANGE = 0.04


def _common_sector(counts):
    """En ince dilimi veren ortak bölen; sayılar en çok %4 oynar (beyanlı)."""
    for g in range(max(counts), 3, -1):
        used = [max(g, int(round(n / g)) * g) for n in counts]
        if all(abs(u - n) <= RING_COUNT_CHANGE * n for u, n in
               zip(used, counts)):
            return g, used
    return None, counts


def _plate(ctx):
    from hrma.analysis.part_manifold import Body
    from hrma.fea3d.cases_channel_wall import CaseError, _malzeme
    from hrma.fea3d import cases_manifold as cm
    ctx.steps.plan(5)
    ctx.steps.start('case')
    record = ctx.record('H03' if ctx.motor_type == 'hybrid' else 'L01')
    if record is None or not record.get('safety'):
        raise CaseRefused('plate_not_sized')
    # Desen, et, yük ve emniyet çizilen plakanın kaydından okunur.
    safety = record['safety']
    name = safety['governing_case']
    load = safety['load_cases'][name]
    counterbore = max((float(f.get('d_ratio') or 1.0) for f in
                       record['geometry'].get('features') or ()
                       if f.get('op') == 'counterbore'), default=None)
    # Galerili (kademeli) plaka sıvıya özgüdür; hibritte havşalı düz plaka ve
    # eksende ateşleyici deliği vardır.
    if counterbore and ctx.motor_type == 'liquid':
        if not hasattr(cm, 'stepped_plate_from_engine'):
            raise CaseRefused('stepped_plate_missing')
        return _stepped_plate(ctx, cm, name)
    bore, _ = Body(dict(ctx.motor, injector=ctx.injector),
                   ctx.motor_type).length_mm('chamber_diameter')
    material = record['material']['key']
    thickness = _dim(record, 'thickness_mm')
    rings = [r for r in record['geometry'].get('holes') or ()
             if r.get('ring_r_mm') and r.get('n', 0) > 1
             and r.get('circuit') != 'bore']
    if not bore:
        raise CaseRefused('plate_not_sized')
    if not rings:
        raise CaseRefused('plate_without_rings')
    g, counts = _common_sector([int(r['n']) for r in rings])
    if g is None:
        raise CaseRefused('plate_no_common_sector')
    # Orta delik çizilen kesitin iç yarıçapıdır; delikler programın bağ
    # verimindeki gibi havşa çapıyla, bütün kalınlık boyunca (temkinli).
    opening = min(float(q[1]) for q in record['geometry']['profile_rz_mm'])
    wide = counterbore or 1.0
    try:
        case = cm.PerforatedPlate(
            'plate', bore / 2 * MM, thickness * MM,
            load['load_bar'] * 1e5, _malzeme(material, None),
            tuple(cm.HoleRing(n, r['d_mm'] * wide * MM, r['ring_r_mm'] * MM)
                  for n, r in zip(counts, rings)), bore_radius_m=opening * MM)
    except CaseError as exc:
        raise CaseRefused('case_not_built', str(exc)) from exc
    ctx.steps.finish()
    runs, support = [], _plate_support(ctx.motor_type)
    for h, hr, nz in PLATE_LEVELS[ctx.level]:
        ctx.steps.start('mesh')
        mesh = cm.plate_mesh(case, h * case.radius_m, hr, nz)
        ctx.steps.finish()
        ctx.steps.start('solve', unknowns=3 * len(mesh.nodes))
        runs.append((mesh, cm.solve_plate(case, mesh, support=support)))
        ctx.steps.finish()
    (_, a), (mesh, b) = runs
    A, B = a['summary'], b['summary']
    sy = load['yield_strength_MPa'] * MPA
    published = sy / load['safety_factor'] / MPA
    common = dict(program_value=published,
                  program_safety_factor=load['safety_factor'])
    rows = [] if support == 'simple' else [
        _strength_row('plate_edge', B['edge_mb_vm_pa'], sy, load['target'],
                      A['edge_mb_vm_pa'], where='edge', **common)]
    if opening:
        rows.append(_strength_row(
            'plate_bore', B['bore_mb_vm_pa'], sy, load['target'],
            A['bore_mb_vm_pa'], where='bore', **common))
    rows = rows + [
            _strength_row('plate_ligament', B['ligament_max']['mb_vm_pa'],
                          sy, load['target'],
                          A['ligament_max']['mb_vm_pa'], where='ligament',
                          **common),
            _row('hole_peak', 'info', B['hole_peak_vm_pa'] / MPA, 'MPa',
                 limit=sy / MPA, where='hole', mesh_change_pct=100 * (
                     B['hole_peak_vm_pa'] / A['hole_peak_vm_pa'] - 1),
                 params={'yields': bool(B['hole_peak_vm_pa'] > sy)})]
    f = _Field(mesh.nodes, mesh.elems, ['plate'], [0] * len(mesh.elems))
    # Ankastre köşe tekildir (vaka modülü): kenardan bir et boyu dışarıda.
    import numpy as np
    r = np.hypot(mesh.nodes[:, 0], mesh.nodes[:, 1])
    f.scalar('stress', 'MPa', _von_mises_mpa(b['field']), note='clamp',
             skip=np.flatnonzero(r > case.radius_m - 0.5
                                 * case.thickness_m))
    f.vector('displacement', b['result'].displacement / MM)
    f.turn_z(case.g, True)
    assumptions = [{'code': 'ring_counts', 'value': [
        f"{r['n']} → {n}" for r, n in zip(rings, counts) if r['n'] != n],
        'unit': ''}] if any(r['n'] != n for r, n in zip(rings, counts)) \
        else []
    if wide > 1.0:
        assumptions.append({'code': 'counterbore_through', 'unit': 'mm',
                            'value': max(r['d_mm'] for r in rings) * wide})
    if opening:
        assumptions.append({'code': 'plug_load', 'unit': 'mm',
                            'value': 2.0 * opening})
    return {
        'rows': _close(rows, B['equilibrium_rel_error']), 'field': f,
        'mesh': dict(_mesh_note(B), coarse_n_dof=A['mesh']['n_dof']),
        'equilibrium_rel_error': B['equilibrium_rel_error'],
        'assumptions': assumptions, 'load_case': name,
        'facts': [
            {'id': 'plate_thickness', 'value': thickness, 'unit': 'mm'},
            {'id': 'plate_diameter', 'value': bore, 'unit': 'mm'},
            {'id': 'pressure_difference', 'value': load['load_bar'],
             'unit': 'bar'},
            {'id': 'orifices', 'value': sum(int(r['n']) for r in rings),
             'unit': ''},
            {'id': 'deflection', 'value': B['centre_w_m'] / MM,
             'unit': 'mm'}],
        'materials': [material],
        'not_modelled': ['inclined_holes', 'plate_thermal', 'hole_pressure']}


def _plate_support(motor_type):
    """3B plakanın kenarı programınkiyle aynı tutulur (3.1.0, D10): ankastre
    çözülünce örnek hibritte 3B emniyet 3,88, programınki 1,43 görünüyordu."""
    from hrma.analysis.part_injector_plate import EDGE_CONDITION
    return {'clamped': 'clamped', 'simply_supported': 'simple'}[
        EDGE_CONDITION[motor_type]]


def _stepped_plate(ctx, cm, name):
    """Galerili (kademeli) sıvı plakası: ``cases_manifold.SteppedPlate``."""
    import numpy as np
    from hrma.fea3d.cases_channel_wall import CaseError
    try:
        case = cm.stepped_plate_from_engine(ctx.results, name)
    except CaseError as exc:
        raise CaseRefused('case_not_built', str(exc)) from exc
    if not case.bore_radius_m > 0.0:
        # Kendiliğinden tutuşan çiftte ateşleyici deliği yoktur: dilim ağı
        # eksende tekildir (eleman boyu sıfıra iner) ve kurulamaz.
        raise CaseRefused('plate_solid_centre')
    ctx.steps.finish()
    runs, support = [], _plate_support(ctx.motor_type)
    for h in ((0.10, 0.07) if not ctx.fine else (0.07, 0.045)):
        ctx.steps.start('mesh')
        mesh = cm.stepped_plate_mesh(case, h * case.thickness_m * 2)
        ctx.steps.finish()
        ctx.steps.start('solve', unknowns=3 * len(mesh.nodes))
        runs.append((mesh, cm.solve_stepped_plate(case, mesh, support)))
        ctx.steps.finish()
    (_, a), (mesh, b) = runs
    A, B = a['summary'], b['summary']
    p = case.program
    common = dict(program_value=p['stress_pa'] / MPA,
                  program_safety_factor=p['safety_factor'])

    def tepe(summary, kenar):
        # Ankastrede kenar momenti; dönebilen kenarda deliksiz iç kuşak
        # (eksendeki ateşleyici deliğinin çevresi).
        return max(q['mb_vm_pa'] for q in summary['profile']
                   if q['where'].startswith('rim') == kenar
                   and (kenar or not q['in_hole_band']))
    ankastre = support == 'clamped'
    rows = [_strength_row('plate_edge' if ankastre else 'plate_bore',
                          tepe(B, ankastre), case.yield_pa, p['target'],
                          tepe(A, ankastre), where='edge' if ankastre
                          else 'bore', **common)]
    if B['ligament_max'] and A['ligament_max']:
        rows.append(_strength_row(
            'plate_ligament', B['ligament_max']['net_vm_pa'], case.yield_pa,
            p['target'], A['ligament_max']['net_vm_pa'], where='ligament',
            **common))
    f = _Field(mesh.nodes, mesh.elems, ['plate'], [0] * len(mesh.elems))
    r = np.hypot(mesh.nodes[:, 1], mesh.nodes[:, 2])
    f.scalar('stress', 'MPa', _von_mises_mpa(b['field']), note='clamp',
             skip=np.flatnonzero(r > case.radius_m - 0.15
                                 * case.thickness_m))
    f.vector('displacement', b['result'].displacement / MM)
    f.axis = 'x'
    beta = mesh.params['beta_deg']
    f.copies = [[1, 0, 0, 0, math.cos(q), -math.sin(q), 0, math.sin(q),
                 math.cos(q)] for q in (math.radians(beta * k)
                                        for k in range(round(360 / beta)))]
    return {
        'rows': _close(rows, B['equilibrium_rel_error']), 'field': f,
        'mesh': {'n_dof': int(B['n_dof']), 'coarse_n_dof': int(A['n_dof'])},
        'equilibrium_rel_error': B['equilibrium_rel_error'],
        'assumptions': [], 'load_case': name,
        'facts': [
            {'id': 'plate_thickness', 'value': case.thickness_m / MM,
             'unit': 'mm'},
            {'id': 'plate_diameter', 'value': 2 * case.radius_m / MM,
             'unit': 'mm'},
            {'id': 'pressure_difference', 'value': case.pressure_pa / 1e5,
             'unit': 'bar'},
            {'id': 'orifices', 'value': sum(q[3] for q in case.rings),
             'unit': ''},
            {'id': 'deflection', 'value': B['deflection_m'] / MM,
             'unit': 'mm'}],
        'materials': [case.material.source.split(':')[-1]],
        'not_modelled': ['holes_by_efficiency', 'plate_thermal']}


# ---------------------------------------------------------------------------
# Oksitleyici kubbesi ve giriş ağzı
# ---------------------------------------------------------------------------
#: (en büyük / kubbe eti, en küçük / kubbe eti, et boyunca eleman, kaynak
#: dibindeki boy / kubbe eti). Merdiven: V310 BİT-GERİLME, kubbe_kose.txt.
DOME_LEVELS = {'coarse': ((3.0, 0.33, 1, 0.35), (3.0, 0.33, 1, 0.25)),
               'fine': ((3.0, 0.33, 1, 0.25), (3.0, 0.33, 1, 0.18))}
#: Kaba düzeyin iki ağı 107 ve ~125 bin serbestlik; ince düzeye pay.
DOME_MAX_DOF = 450_000


def _dome(ctx):
    from hrma.fea3d import cases_dome as cd
    ctx.steps.plan(4)
    ctx.steps.start('case')
    try:
        case, models = cd.dome_case_from_engine(ctx.results)
        ctx.steps.finish()
        ctx.steps.start('cad')
        toe = cd.WELD_TOE_RADIUS_MM
        path = cd.write_dome_step(case, models, os.path.join(
            ctx.out_dir, 'dome.step'), fillet_mm=toe)
        ctx.steps.finish()
        runs = []
        for h, least, n, at_toe in DOME_LEVELS[ctx.level]:
            ctx.steps.start('solve')
            runs.append(cd.solve_dome(
                case, path, h_max_m=h * case.thickness_m,
                h_min_m=least * case.thickness_m, n_through=n,
                max_dof=DOME_MAX_DOF, fillet_mm=toe,
                h_toe_m=at_toe * case.thickness_m))
            ctx.steps.finish()
    except (cd.DomeCaseError, cd.MeshPrimitiveError) as exc:
        raise CaseRefused('case_not_built', str(exc)) from exc
    a, b = runs
    A, B = a['summary'], b['summary']
    target = case.program['target']
    common = dict(program_value=case.program['stress_pa'] / MPA,
                  program_safety_factor=case.program['yield_safety_factor'])
    # Karar (KARARLAR, C7 kubbe ağzı): kalınlığı UG-37 alan defteri ve ortalama
    # gerilme belirler; ağız kenarındaki eğilme yanında bilgi olarak durur
    # (yerel ve kendini sınırlayan gerilme).
    edge, first = B['mb_max']['mb_vm_pa'], A['mb_max']['mb_vm_pa']
    area = case.program['ug37_ledger']
    rows = [_strength_row('dome_membrane',
                          B['membrane_max']['membrane_vm_pa'], case.yield_pa,
                          target, A['membrane_max']['membrane_vm_pa'],
                          where='port', **common),
            _row('dome_reinforcement', 'pass' if area['ok'] else 'warning',
                 area['available_mm2'], 'mm²', limit=area['required_mm2'],
                 safety_factor=area['available_mm2'] / area['required_mm2'],
                 target=1.0, where='port'),
            _row('dome_edge', 'info', edge / MPA, 'MPa', where='port',
                 limit=case.yield_pa / MPA,
                 safety_factor=case.yield_pa / edge, target=target,
                 mesh_change_pct=100.0 * (edge / first - 1.0),
                 program_value=common['program_value']),
            _row('dome_corner_peak', 'info', B['peak_vm_pa'] / MPA, 'MPa',
                 limit=case.yield_pa / MPA, where='port',
                 params={'singular': True})]
    mesh = b['mesh']
    f = _Field(mesh.nodes, mesh.elems, ['dome'], [0] * len(mesh.elems))
    f.scalar('stress', 'MPa', b['von_mises'] / MPA, note='corner',
             top=B['mb_max']['mb_vm_pa'] / MPA)
    f.vector('displacement', b['result'].displacement / MM)
    f.axis = 'x'
    f.copies = [[1, 0, 0, 0, sy, 0, 0, 0, sz] for sy in (1, -1)
                for sz in (1, -1)]
    balance = float(B['equilibrium_rel_error'])
    return {
        'rows': _close(rows, balance), 'field': f,
        'mesh': {'n_dof': int(b['model'].n_dof),
                 'coarse_n_dof': int(a['model'].n_dof)},
        'equilibrium_rel_error': balance, 'assumptions': [
            {'code': 'weld_toe_radius', 'value': toe, 'unit': 'mm'}],
        'facts': [
            {'id': 'dome_thickness', 'value': case.thickness_m / MM,
             'unit': 'mm'},
            {'id': 'dome_diameter', 'value': 2 * case.radius_m / MM,
             'unit': 'mm'},
            {'id': 'manifold_pressure', 'value': case.pressure_pa / 1e5,
             'unit': 'bar'}],
        'materials': [case.material.source.split(':')[-1]],
        'not_modelled': ['weld_profile', 'thrust_load', 'dome_thermal']}


# ---------------------------------------------------------------------------
# Cıvatalı flanş
# ---------------------------------------------------------------------------
#: (cıvata kaydı, flanş 1: somun yanı, flanş 2: baş yanı) — plan kimlikleri.
FLANGES = {
    'solid': (('aft_closure', 'S14', 'S01-aft', 'S03'),),
    'hybrid': (('forward_closure', 'H14', 'H01-fwd', 'H04-flange'),
               ('aft_closure', 'H14-aft', 'H01-aft', 'H12')),
    'liquid': (('head_end', 'L15-bolts', 'L12', 'L12-dome'),)}
FLANGE_LEVELS = {'coarse': ({'nq': 2, 'n_rad': 2}, {'nq': 2, 'n_rad': 4}),
                 'fine': ({'nq': 2, 'n_rad': 4}, {'nq': 4, 'n_rad': 4})}
#: Pul altındaki temas, ön yükün bu payına inince birleşim ayrılmış sayılır.
SEPARATED_SHARE = 0.02


def _flange_meshes(level, arc_cells):
    """Düzeyin iki ağı. Sık cıvatada çeyrek yay ``arc_cells``ten seyrek
    ağlanamaz (``flange_arc_cells``); düzeyin yay hücreleri o kadar artar.
    Ağ başına kural: aktarım modülü (``solid_model``) yalnız son ağı kurar."""
    return [dict(m, nq=m['nq'] + arc_cells - 2) for m in FLANGE_LEVELS[level]]


def _dim(record, name):
    return float(record['dims'][name]['value'])


def _flange(ctx):
    import dataclasses

    import numpy as np
    from hrma.analysis.bolted_joint import BoltedJointAnalyzer
    from hrma.data import fastener_tables as ft
    from hrma.fea3d import cases_flange as cf
    from hrma.fea3d.assembly_modal import default_material
    from hrma.fea3d.blok_aglari import (BlockMeshError, FlangeGeometry,
                                        flange_arc_cells)
    from hrma.fea3d.contact3d import CONDENSED_PATH, solve_steps
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    from hrma.fea3d.recovery3d import recover_stresses
    ctx.steps.plan(5)
    ctx.steps.start('case')
    joints = (ctx.full_plan().get('checks') or {}).get('joints') or {}
    found = [q for q in FLANGES[ctx.motor_type] if q[0] in joints and all(
        ctx.record(i) for i in q[1:])]
    if not found:
        raise CaseRefused('no_bolted_flange')
    # birden çok birleşim varsa programın payı en düşük olanı
    name, bolt_id, one, two = min(found, key=lambda q: min(
        v / joints[q[0]]['bolt_limits'][k] for k, v in joints[q[0]][
            'bolt_safety_factors'].items() if v is not None))
    joint, bolt = joints[name], ctx.record(bolt_id)
    f1, f2 = ctx.record(one), ctx.record(two)
    size = bolt['geometry']['designation'].split(' - ')[1].split(' x ')[0]
    count = int(bolt['count'])
    try:
        geometry = FlangeGeometry(
            count, joint['bolt_circle_diameter_mm'] / 2 * MM,
            _dim(bolt, 'nominal_diameter_mm') * MM,
            joint['bolt_hole_diameter_mm'] * MM,
            float(ft.PLAIN_WASHER[size]['d2']) * MM,
            max(r['bbox_mm']['r_mm'][0] for r in (f1, f2)) * MM,
            joint['flange_outer_diameter_mm'] / 2 * MM,
            _dim(f1, 'thickness_mm') * MM, _dim(f2, 'thickness_mm') * MM,
            _dim(bolt, 'head_height_mm') * MM,
            float(ft.HEX_NUT[size]['m']) * MM)
        meshes = _flange_meshes(ctx.level, flange_arc_cells(geometry))
    except (BlockMeshError, KeyError) as exc:
        raise CaseRefused('case_not_built', str(exc)) from exc
    keys = (f1['material']['key'], f2['material']['key'])
    mats = [default_material(k, k) for k in keys]
    # Birleşimi ayıran gerçek kuvvet, boru cidarının yarıçapından girer: flanşı
    # döndüren kaldıraç payını 3B'nin kendisi çözer. Kaldıraçla büyütülmüş
    # cıvata yükü (programın kapalı formu) uygulansaydı pay iki kez sayılırdı.
    load = joint['separating_force_n'] / count
    pried = joint['bolt_load_with_prying_n'] / count
    preload = float(joint['preload_n'])
    radius = _number((joint.get('prying') or {}).get('load_radius_mm'))
    if radius is None:
        raise CaseRefused('case_not_built', 'load radius of the joint')
    a = BoltedJointAnalyzer(
        size=size, property_class=bolt['property_class'], bolt_count=count,
        grip_length_mm=joint['grip_mm'], member_material=keys[0],
        temperature_k=joint.get('bolt_temperature_k'))
    # Sıcak birleşimde farklı genleşmenin eklediği ön yük (program denetimi).
    warm = max([0.0] + list((joint.get('bolt_temperature') or {}).get(
        'thermal_preload_change_n') or ()))
    scatter = a.TORQUE_PRELOAD_UNCERTAINTY
    sfs, limits = joint['bolt_safety_factors'], joint['bolt_limits']
    # Temas çözümü (ön yük, yük) çiftinde birinci derecedir: en düşük ön
    # yükte λ·T, anma ön yükünde λ·T/(1 − saçılma) ile aynıdır.
    knee = sfs['separation_at_min_preload'] * load / (1 - scatter)
    ctx.steps.finish()

    def build(forces, levels):
        try:
            m, _ = cf.concentric_flange_model(
                geometry, mats[0], default_material(a.bolt_material, 'bolt'),
                preload, forces, levels, ('radius', radius * MM))
        except (BlockMeshError, cf.FlangeCaseError) as exc:
            raise CaseRefused('case_not_built', str(exc)) from exc
        return dataclasses.replace(
            m, materials={'one': mats[0], 'two': mats[1],
                          'bolt': m.materials['civata']},
            sections={'FL1_ALL': 'one', 'FL2_ALL': 'two',
                      'BOLT_ALL': 'bolt'})
    seen = []
    for levels in meshes:
        ctx.steps.start('mesh')
        # Ekrandaki hâl: ön yük + gerçek yük (dışa aktarım bu modeli yazar).
        # Ayrılma yükü aynı modelde, yük çarpanı büyütülerek aranır.
        model = build([load], levels)
        ctx.steps.finish()
        ctx.steps.start('solve', unknowns=model.n_dof)
        second = solve_steps(model, method=CONDENSED_PATH)[1]
        seen.append({
            'n_dof': model.n_dof,
            'gain': float(second.info['pretension']['on_yuk'][
                'section_force']) - preload,
            'parting': cf.separation_load(
                second.info['condensed'], second.info['step'], load,
                float(second.info['pretension_shortening'][0]), geometry,
                SEPARATED_SHARE, knee)})
        ctx.steps.finish()
    ctx.steps.start('recover')
    contact_n = float(second.info['contact']['ara_yuz']['total_force'])
    held = float(np.abs(second.reaction[:, 2].sum()))
    balance = held / max(preload, load)
    # Programın cıvata denetiminin aynısı (``part_flange_joint.
    # evaluate_bolts``): ön yükün üst ucunda cıvata gerilmesi, alt ucunda
    # ayrılma. Tek fark: cıvatanın yük artışı ve ayrılma yükü 3B'den okunur.
    first, last = seen
    proof = a.A_t_mm2 * a.props['S_p'] / 1e6
    worst = (1 + scatter) * preload + last['gain'] + warm
    dw = (last['gain'] - first['gain']) / ((1 + scatter) * preload
                                           + first['gain'])
    parts_at = (1 - scatter) * last['parting']
    dp = last['parting'] / first['parting'] - 1

    def judged(sf, key, change):
        if abs(change) > MESH_CHANGE_LIMIT:
            return dict(verdict='not_evaluated', reason='mesh_change')
        return dict(verdict='pass' if sf >= limits[key] * (1 - 1e-9)
                    else 'warning')
    sf = proof / worst
    rows = [
        _row('bolt_proof', value=worst / 1e3, mesh_change_pct=100 * dw,
             **judged(sf, 'proof_at_max_preload', dw),
             unit='kN', limit=proof / 1e3, safety_factor=sf,
             target=limits['proof_at_max_preload'], where='bolt',
             program_value=proof / sfs['proof_at_max_preload'] / 1e3,
             program_safety_factor=sfs['proof_at_max_preload']),
        _row('joint_separation', unit='kN', mesh_change_pct=100 * dp,
             value=parts_at / 1e3,
             **judged(parts_at / load, 'separation_at_min_preload', dp),
             limit=load / 1e3, safety_factor=parts_at / load,
             where='contact', target=limits['separation_at_min_preload'],
             program_value=sfs['separation_at_min_preload'] * load / 1e3,
             program_safety_factor=sfs['separation_at_min_preload'])]
    names, index = model.element_materials()
    D = np.stack([elasticity_matrix(model.materials[k].E,
                                    model.materials[k].nu) for k in names])
    # Ön yük kesitinde düğümler kopyalıdır ve kısalma kadar açılır: gerilme
    # bu ağda okunur (asıl ağda kesitte sahte bir sıçrama çıkar).
    cut = second.info['augmented']
    stress = recover_stresses(cut['nodes'], cut['elements'],
                              cut['displacement'], D, index,
                              method='average')
    f = _Field(cut['nodes'], cut['elements'], names, index)
    vm = _von_mises_mpa(stress)
    # Oturma halkasının kenarı ve baş–gövde köşesi tekildir: cıvata ile
    # flanşların oturma düğümleri ve cıvatanın köşesi tepe aramasına girmez.
    X = cut['nodes']
    rb = geometry.bolt_circle_radius
    rr = np.hypot(X[:, 0] - rb, X[:, 1])
    t = geometry.thickness_1 + geometry.thickness_2
    band = 0.35 * geometry.bolt_diameter
    seat = (rr < geometry.bearing_diameter / 2 + band) & (
        (np.abs(X[:, 2]) < band) | (np.abs(X[:, 2] - t) < band))
    f.scalar('stress', 'MPa', vm, skip=np.flatnonzero(seat), note='seat')
    f.vector('displacement', cut['displacement'] / MM)
    f.turn_z(count, False)
    ctx.steps.finish()
    ring = np.zeros(len(X), bool)
    kinds = np.array([k != 'bolt' for k in names])[np.asarray(index)]
    ring[np.unique(cut['elements'][kinds])] = True
    rows.append(_row('flange_peak', 'info', float(vm[ring & ~seat].max()),
                     'MPa', where='flange'))
    rows.append(_row('load_share', 'info', 100 * last['gain'] / load, '%',
                     where='bolt', program_value=100 * a.stiffness()[
                         'joint_constant_C'] * pried / load))
    ctx.steps.start('save')
    return {
        'rows': _close(rows, balance), 'field': f,
        'mesh': {'n_dof': int(model.n_dof), 'coarse_n_dof': first['n_dof']},
        'equilibrium_rel_error': balance, 'assumptions': [
            # ağın uygulayabildiği yer; hibrit ve sıvıda boru cidarı flanş
            # halkasının iç kenarında kalır, yük oradan girer
            {'code': 'flange_load_radius', 'unit': 'mm', 'value': (
                geometry.bolt_circle_radius + model.mesh_params[
                    'load_resultant_offset_m']) / MM}],
        'joint': name,
        'facts': [
            {'id': 'bolts', 'value': f'{count} × {size}',
             'unit': bolt['property_class']},
            {'id': 'preload', 'value': preload / 1e3, 'unit': 'kN'},
            {'id': 'bolt_load', 'value': load / 1e3, 'unit': 'kN'},
            {'id': 'contact_left', 'value': contact_n / 1e3, 'unit': 'kN'},
            {'id': 'open_fraction', 'value': 100 * float(1 - np.mean(
                second.info['contact']['ara_yuz']['active'])), 'unit': '%',
             'program': None}],
        'materials': [*dict.fromkeys(keys), 'steel'],
        'not_modelled': ['load_from_shell', 'thread_contact', 'seal_load']}


# ---------------------------------------------------------------------------
# Gimbal kulağı
# ---------------------------------------------------------------------------
#: (h / genişlik, delik boyutu / çap, et boyunca kat). FEA3D_KANIT G1 ağları.
LUG_LEVELS = {'coarse': ((1 / 8, 0.10, 2), (1 / 11, 0.065, 4)),
              'fine': ((1 / 11, 0.065, 4), (1 / 13, 0.045, 4))}


def _gimbal(ctx):
    import numpy as np
    from hrma.analysis.gimbal_hardware import size_pin_and_lugs
    from hrma.data.materials_db import get_material
    from hrma.fea3d.cases_channel_wall import _malzeme
    from hrma.fea3d.cases_gimbal import (LUG_KTN_RANGE, Lug, lug_closed_form,
                                         PinJoint, lug_mesh, solve_lug,
                                         solve_pin_joint)
    from hrma.fea3d.verdict3d import linearize_scl
    ctx.steps.plan(6)
    ctx.steps.start('case')
    thrust = next(v for v in (_number(ctx.motor.get(k)) for k in (
        'thrust', 'max_thrust', 'average_thrust')) if v)
    key = ctx.inputs['lug_material']
    target = ctx.inputs['safety_target']
    delta = ctx.inputs['gimbal_angle_deg']
    design = size_pin_and_lugs(
        pivot_reaction_N=thrust, pin_material=key, lug_material=key,
        safety_factor=target, pins_sharing_load=2, gimbal_type='cross')
    if design.get('status') != 'computed':
        raise CaseRefused('lug_not_sized', str(design.get('reason') or ''))
    lug, pin = design['lug'], design['pin']
    W = lug['width_mm'] * MM
    case = Lug('lug', W, lug['inner_thickness_mm'] * MM,
               pin['diameter_mm'] * MM, W, design['load_per_pin_N'],
               delta, _malzeme(key, None))
    closed = lug_closed_form(case)
    ctx.steps.finish()
    phi = math.radians(case.angle_deg)
    # Yük kulağı ÇEKER (programın kabulü: tepkinin tamamı kulak ekseninde;
    # itmede yük net kesite hiç uğramaz). Net kesit, yüke dik doğrultuda
    # delik kenarından düz kenara uzanır.
    normal = np.array([-math.sin(phi), math.cos(phi)])
    half = case.width_m / 2 / normal[1]
    runs = []
    for h, hr, nz in LUG_LEVELS[ctx.level]:
        ctx.steps.start('mesh')
        mesh = lug_mesh(case, h * W, hr, nz)
        ctx.steps.finish()
        ctx.steps.start('solve', unknowns=3 * len(mesh.nodes))
        s = solve_lug(case, mesh)
        z = case.thickness_m / 2
        p0, p1 = (np.array([*(q * normal), z]) for q in (
            case.hole_m / 2 * 1.0005, half * 0.9995))
        s['net'] = linearize_scl(s['model'], s['result'].displacement, p0,
                                 p1)['vm_membrane']
        runs.append((mesh, s))
        ctx.steps.finish()
    (_, a), (mesh, b) = runs
    A, B = a['summary'], b['summary']
    sy = float(get_material(key)['yield_strength'])
    # Pim eğilince yük dış kulağın iç kenarına kayar: pim ile dış kulağın
    # temaslı yarım modeli (``PinJoint``). Tepe temas kenarında tekildir;
    # okunan, iç çeyreğin payıdır (ağla değişmez).
    ctx.steps.start('solve')
    joint = PinJoint(
        'lug', W, lug['outer_thickness_mm'] * MM, case.hole_m, W,
        lug['gap_mm'] * MM, lug['inner_thickness_mm'] * MM, case.load_n / 2,
        case.material, sy)
    pin_fit = solve_pin_joint(joint)['summary']
    ctx.steps.finish()
    rows = [
        _strength_row('lug_net_section', b['net'], sy, target, a['net'],
                      program_value=closed['net_pa'] / MPA,
                      program_safety_factor=lug['net_section_SF'],
                      where='net_section'),
        _row('hole_peak', 'info', B['hole_vm_max_pa'] / MPA, 'MPa',
             limit=sy / MPA, where='hole', mesh_change_pct=100 * (
                 B['hole_vm_max_pa'] / A['hole_vm_max_pa'] - 1),
             params={'yields': bool(B['hole_vm_max_pa'] > sy)}),
        _row('lug_bearing', 'info', lug['bearing_pressure_MPa'], 'MPa',
             limit=lug['bearing_pressure_limit_MPa'], where='hole',
             program_value=lug['bearing_pressure_MPa'],
             program_safety_factor=lug['bearing_SF']),
        _row('lug_bearing_inner', 'info',
             pin_fit['bearing_inner_quarter_pa'] / MPA, 'MPa', where='hole',
             program_value=pin_fit['bearing_nominal_pa'] / MPA,
             params={'times': pin_fit['bearing_inner_quarter_share'] / 0.25})]
    f = _Field(mesh.nodes, mesh.elems, ['lug'], [0] * len(mesh.elems))
    X = mesh.nodes
    f.scalar('stress', 'MPa', _von_mises_mpa(b['field']), note='root',
             skip=np.flatnonzero(X[:, 0] < -case.root_length_m + 0.15 * W))
    f.vector('displacement', b['result'].displacement / MM)
    ctx.steps.start('save')
    lo, hi = LUG_KTN_RANGE
    assert lo <= case.hole_m / case.width_m <= hi
    return {
        'rows': _close(rows, B['equilibrium_rel_error']), 'field': f,
        'mesh': dict(_mesh_note(B), coarse_n_dof=A['mesh']['n_dof']),
        'equilibrium_rel_error': B['equilibrium_rel_error'],
        'assumptions': [{'code': 'lug_pull', 'value': None, 'unit': ''},
                        {'code': 'lug_root', 'value': W / MM, 'unit': 'mm'},
                        {'code': 'pins_share', 'value': 2, 'unit': ''},
                        {'code': 'bearing_limit_mean', 'value': lug[
                            'bearing_pressure_limit_MPa'], 'unit': 'MPa'}],
        'facts': [
            {'id': 'lug_width', 'value': W / MM, 'unit': 'mm'},
            {'id': 'lug_thickness', 'value': case.thickness_m / MM,
             'unit': 'mm'},
            {'id': 'pin_diameter', 'value': case.hole_m / MM, 'unit': 'mm'},
            {'id': 'pin_load', 'value': case.load_n / 1e3, 'unit': 'kN'}],
        'materials': [key],
        'not_modelled': ['pin_contact_peak', 'actuator_load', 'lug_side_load']}


# ---------------------------------------------------------------------------
# Montajın doğal frekansı
# ---------------------------------------------------------------------------
#: Titreşim montajına giren yapısal parçalar (plan kimliği) ve bağlama yüzü.
MODAL_PARTS = {
    'solid': (('S01', 'S02', 'S09', 'S01-aft', 'S01-aft-weld', 'S03',
               'S01-fwd', 'S01-fwd-weld', 'S04', 'S04-aft'), 'S02'),
    'hybrid': (('H01', 'H10', 'H01-fwd', 'H01-fwd-weld', 'H04-flange',
                'H01-aft', 'H01-aft-weld', 'H12'), 'H04-flange'),
    'liquid': (('L05', 'L07', 'L08', 'L12', 'L12-weld', 'L12-dome'),
               'L12-dome')}
#: Kanalları kesitte dolu görünen parçalar: rijitlik ve kütle dolgu oranıyla.
HOMOGENIZED = ('L05', 'L07', 'L08', 'L12', 'L12-dome')
#: Kesit eleman boyu / en büyük yarıçap ve 90° başına en az dilim
#: (MONTAJ_TITRESIM ağ 1 ve ağ 2: R = 80,5 mm'de 20 ve 10 mm).
MODAL_LEVELS = {'coarse': (0.25, 4), 'fine': (0.125, 8)}
MODAL_COUNT = 10
#: Bir kip, düğüm hareketinin yarıdan çoğu tek çevresel harmonikteyse o adı
#: alır (pay yanıtta ``share_pct``); gerisi kabuk kipidir ve sayısıyla
#: yayımlanmaz (karar K16). Frekansı yakın bir kabuk kipi eğilme ya da
#: burulmaya karışabilir; bu yüzden pay da yazılır.
HARMONIC_SHARE = 0.5


def _modal_joints(records, names):
    """Ara yüz → bağlantı türü; plan kayıtlarının kendi alanlarından."""
    from hrma.fea3d.assembly_modal import BoltPattern, Joint
    by_name = {r['name']: r for r in records.values()}
    bolts = {r.get('joint'): r for r in records.values()
             if r.get('role') == 'fastener' and r['id'] in (
                 'S14', 'H14', 'H14-aft', 'L15-bolts')}

    def kind(a, b):
        ra, rb = by_name[a], by_name[b]
        ids = {ra['id'], rb['id']}
        if any(r['geometry']['kind'] == 'weld_bead' for r in (ra, rb)):
            return Joint(a, b, 'weld', reason='weld bead')
        if ra.get('joins') == rb['id'] or rb.get('joins') == ra['id']:
            return Joint(a, b, 'weld', reason='welded ring')
        if ids <= {'L05', 'L07', 'L08', 'L12'}:
            return Joint(a, b, 'weld', reason='brazed or welded jacket')
        if ids & {'S04', 'S04-aft'}:
            return Joint(a, b, 'seat', reason='retaining ring')
        if ra.get('retains') == rb['id'] or rb.get('retains') == ra['id']:
            return Joint(a, b, 'seat', reason='clamped seat')
        same = ra.get('joint')
        if same and same == rb.get('joint') and same in bolts:
            q = bolts[same]
            return Joint(a, b, 'bolted', BoltPattern(
                int(q['count']), _dim(q, 'bolt_circle_diameter_mm') / 2 * MM,
                _dim(q, 'nominal_diameter_mm') * MM), 'washer zone only')
        return Joint(a, b, 'open', reason='contact only')
    return kind, bolts


def _slices(counts, least):
    """90° başına dilim: her cıvata bir düğüm düzlemine düşer."""
    step = 1
    for n in counts:
        step = math.lcm(step, n // 4)
    return step * max(1, math.ceil(least / step))


def _cut_angle(counts, channels):
    """Deliklerin (ve kanalların) arasından geçen kesit açısı [derece]."""
    pick = None
    for k in range(1, 900):
        a = 0.05 * k
        gap = min(abs(a - 360 / n * round(a * n / 360)) / (360 / n)
                  for n in counts) if counts else 0.5
        if channels:
            rib = abs(a * channels / 360 % 1 - 0.5)
            if rib > 0.05:
                continue
        if pick is None or gap > pick[0]:
            pick = (gap, a)
    return pick[1]


def _mode_kind(shape, rm, source, symmetry):
    """``(ad, pay)``: 'bending' | 'axial' | 'torsion' | None (kabuk).

    Süpürme ağında her kesit noktasının çevresinde aynı açılarda düğüm vardır:
    hareket çevresel harmoniklere ayrılır. n = 1 → eğilme, n = 0 eksenel /
    burulma. Çeyrek ağda simetri sınıfı sinüs/kosinüs takımını belirler."""
    import numpy as np
    r, th = rm.node_xr[source, 1], rm.node_theta[source]
    c, s = np.cos(th), np.sin(th)
    ur = shape[:, 1] * c + shape[:, 2] * s
    ut = -shape[:, 1] * s + shape[:, 2] * c
    ux = shape[:, 0]
    total = float(np.sum(ux * ux + ur * ur + ut * ut))
    ring = np.round(rm.node_xr[source] * 1e7).astype(np.int64)
    _, inv = np.unique(ring, axis=0, return_inverse=True)
    inv = np.ravel(inv)

    def explained(v, basis):
        a = np.bincount(inv, v * basis)
        b = np.bincount(inv, basis * basis)
        with np.errstate(divide='ignore', invalid='ignore'):
            return np.where(b > 1e-12, a * a / b, 0.0).sum()
    one = np.ones_like(r)
    # sınıfın 1. harmoniği: SA → hareket ±y (kosinüs), AS → ±z (sinüs)
    if symmetry in ('SA', 'AS'):
        first = [(ux, c), (ur, c), (ut, s)] if symmetry == 'SA' else [
            (ux, s), (ur, s), (ut, c)]
        part = sum(explained(v, b) for v, b in first)
        return ('bending' if part >= HARMONIC_SHARE * total else None,
                part / total)
    if symmetry == 'AA':
        part = explained(ut, one)
        return ('torsion' if part >= HARMONIC_SHARE * total else None,
                part / total)
    axial = explained(ux, one)
    return ('axial' if axial >= HARMONIC_SHARE * total else None,
            axial / total)


def _modal(ctx):
    import numpy as np
    from hrma.export.assembly_model import build_models
    from hrma.export.assembly_solids import (_adaptive_volume,
                                             build_part_solids,
                                             write_assembly_step)
    from hrma.fea3d import assembly_modal as am, modal3d
    from hrma.fea3d.mesh_gmsh import FilledHoles, mesh_revolved
    from hrma.fea3d.mesh_primitives import MeshPrimitiveError
    from hrma.fea3d.solve3d import SolverError
    # LU sıralaması: MONTAJ_TITRESIM yaması (aynı sonuç, daha az bellek);
    # yalnız bu süreçte.
    modal3d.PERMC_SPEC = 'MMD_AT_PLUS_A'
    ctx.steps.plan(3 + 8)
    ctx.steps.start('case')
    plan = ctx.full_plan()
    wanted, mount_id = MODAL_PARTS[ctx.motor_type]
    models = build_models(plan, drop_invalid=True)
    used = {i: models[i] for i in wanted if i in models}
    if mount_id not in used:
        raise CaseRefused('modal_part_missing', field=mount_id)
    ctx.steps.finish()
    ctx.steps.start('cad', parts=len(used))
    solids = build_part_solids(used)
    many = [i for i, s in solids.items() if len(s) != 1]
    if many:
        raise CaseRefused('modal_part_split', field=many[0])
    path = os.path.join(ctx.out_dir, 'assembly.step')
    write_assembly_step(used, solids, path, ctx.motor_type, 'modal')
    ctx.steps.finish()
    records = {p['id']: p for p in plan['parts']}
    name = {i: solids[i][0].label for i in used}
    records = {i: dict(r, name=name.get(i, r['name']))
               for i, r in records.items()}
    kind, bolts = _modal_joints(records, name)
    counts = sorted({int(b['count']) for b in bolts.values()})
    if any(n % 4 for n in counts):
        raise CaseRefused('modal_bolt_count')
    channels = _number(_at(ctx.results, 'cooling_channels.n_channels')) \
        if ctx.motor_type == 'liquid' else None
    R = max(records[i]['bbox_mm']['r_mm'][1] for i in used
            if records[i].get('bbox_mm')) * MM
    size, least = MODAL_LEVELS[ctx.level]
    h = {name[i]: size * R * (2.0 if i in ('S01', 'H01') else 1.0)
         for i in used}
    filled = {}
    for i, m in used.items():
        holes = [q for q in m.holes if q.incline_deg == 0]
        if holes and i not in HOMOGENIZED:
            q = holes[0]
            filled[name[i]] = FilledHoles(
                len(holes), q.d * MM, sum(abs(w.x1 - w.x0) for w in holes)
                / len(holes) * MM)
    homogen = tuple(name[i] for i in used if i in HOMOGENIZED)
    ctx.steps.start('mesh')
    try:
        rm = mesh_revolved(
            path, tuple(name.values()), h_m=h,
            n_quarter=_slices(counts, least),
            cut_angle_deg=_cut_angle(counts, channels), filled_holes=filled,
            homogenized=homogen, cad_volumes_m3={
                name[i]: _adaptive_volume(solids[i][0]) * MM ** 3
                for i in used})
    except MeshPrimitiveError as exc:
        raise CaseRefused('mesh_not_built', str(exc)) from exc
    ctx.steps.finish()
    keys = {name[i]: records[i]['material']['key'] for i in used}
    base = {n: am.default_material(k, n) for n, k in keys.items()}
    materials = {n: am.homogenized_material(m, rm.info['fill_factor'][n])
                 if n in homogen else m for n, m in base.items()}
    joints = [kind(a, b) for a, b in rm.interfaces]
    solved, original = [], am.solve_modal

    def counted(model, *args, **kwargs):
        ctx.steps.start('modes', unknowns=model.n_dof)
        r = original(model, *args, **kwargs)
        solved.append((model, r))
        ctx.steps.finish()
        return r
    am.solve_modal = counted
    support = ctx.inputs['support']
    face = records[mount_id]['bbox_mm']['x_mm'][0] * MM
    if records[mount_id].get('joint_method') == 'butt_weld':
        # Karar K5: bombeli kapağın ön ucu bir noktadır; motor, kapağın
        # kaynaklandığı kasa ağzından (tüpün ön alnı) bağlanır.
        mount_id = records[mount_id]['joins']
        face = records[mount_id]['bbox_mm']['x_mm'][0] * MM
    try:
        band = am.joint_band(
            rm, joints, materials, support=support, n_modes=MODAL_COUNT,
            mount=None if support == 'free' else (name[mount_id], face),
            max_dof=80_000)
    except SolverError as exc:
        raise CaseRefused('modes_not_solved', str(exc)) from exc
    finally:
        am.solve_modal = original
    return _modal_result(ctx, rm, joints, band, solved, used, records, plan,
                         am, np)


def _modal_result(ctx, rm, joints, band, solved, used, records, plan, am, np):
    """Bantlar ve kip şekilleri. Yalnız eğilme, eksenel, burulma (K16)."""
    source = {c: am.connect(rm, joints, c)[2] for c in ('bolt_only',
                                                        'bonded')}
    found = {c: {} for c in source}
    dropped = {c: 0 for c in source}
    latest = {}
    for model, r in solved:             # aynı sınıf yinelenirse sonuncusu
        p = model.mesh_params
        latest[p['connection'], p['symmetry']] = (model, r)
    for (connection, symmetry), (model, r) in latest.items():
        limit = min(q.frequencies_hz[-1] for (c, _), (_, q) in
                    latest.items() if c == connection)
        for f, shape in zip(r.frequencies_hz[r.n_rigid:],
                            r.modes[r.n_rigid:]):
            if f > limit * (1 + 1e-9):
                continue
            k, share = _mode_kind(shape, rm, source[connection], symmetry)
            if k is None:
                dropped[connection] += 1
                continue
            if symmetry == 'AS':        # SA'nın 90° döndürülmüşü (çift kip)
                continue
            found[connection].setdefault(k, []).append(
                (float(f), symmetry, shape, model, share))
    modes = []
    f = None
    for k in ('bending', 'axial', 'torsion'):
        low = sorted(found['bolt_only'].get(k, ()), key=lambda q: q[0])
        high = sorted(found['bonded'].get(k, ()), key=lambda q: q[0])
        for i, (a, b) in enumerate(zip(low, high)):
            if i > 1:
                break
            if f is None:
                f = _Field(b[3].nodes, b[3].elements, rm.parts,
                           rm.element_part)
            shape = b[2] / np.max(np.linalg.norm(b[2], axis=1))
            f.vector(f'{k}_{i + 1}', shape, kind=k, order=i + 1,
                     mirror_z=1 if b[1][0] == 'S' else -1,
                     mirror_y=1 if b[1][1] == 'S' else -1)
            modes.append({'id': f'{k}_{i + 1}', 'kind': k, 'order': i + 1,
                          'low_hz': min(a[0], b[0]), 'high_hz': max(
                              a[0], b[0]), 'share_pct': 100 * min(a[4], b[4]),
                          'degenerate': k == 'bending'})
    if f is None:
        raise CaseRefused('no_beam_modes')
    f.axis = 'x'
    f.copies = [[1, 0, 0, 0, sy, 0, 0, 0, sz] for sy in (1, -1)
                for sz in (1, -1)]
    complete = {c: min(q.frequencies_hz[-1] for (d, _), (_, q) in
                       latest.items() if d == c) for c in source}
    rows = [_row(m['id'], 'not_evaluated', m['low_hz'], 'Hz',
                 reason='unverified', params={'high': m['high_hz'],
                                              'kind': m['kind'],
                                              'order': m['order'],
                                              'share_pct': m['share_pct']})
            for m in modes]
    for k in ('bending', 'axial', 'torsion'):
        if not any(m['kind'] == k for m in modes):
            rows.append(_row(f'{k}_1', 'not_evaluated', None, 'Hz',
                             reason='not_found_below', params={
                                 'kind': k, 'order': 1, 'below_hz': min(
                                     complete.values())}))
    left = [p for p in plan['parts'] if p['id'] not in used and
            p.get('drawn') is not False and p['geometry']['kind']
            not in ('groove',)]
    return {
        'rows': rows, 'field': f, 'modes': modes,
        'mesh': {'n_dof': int(3 * len(rm.mesh.nodes)), 'coarse_n_dof': None},
        'equilibrium_rel_error': None, 'assumptions': [
            {'code': 'filled_bolt_holes', 'value': None, 'unit': ''}] + (
            [{'code': 'homogenized_channels', 'value': round(float(min(
                rm.info['fill_factor'].values())), 3), 'unit': ''}]
            if rm.info['fill_factor'] else []),
        'support': ctx.inputs['support'], 'label': band['label'],
        'n_rigid': band['n_rigid'],
        'shell_modes_dropped': max(dropped.values()),
        'complete_below_hz': min(complete.values()),
        'joints': [{'a': j.a, 'b': j.b, 'kind': j.kind} for j in joints],
        'facts': [
            {'id': 'modal_mass', 'value': band['total_mass_kg'],
             'unit': 'kg'},
            {'id': 'modal_parts', 'value': len(used), 'unit': ''},
            {'id': 'parts_left_out', 'value': len(left), 'unit': ''}],
        'left_out': [p['name'] for p in left],
        'materials': [*dict.fromkeys(records[i]['material']['key']
                                     for i in used)],
        'not_modelled': ['propellant_stiffness', 'bolt_flexibility',
                         'hot_stiffness', 'pressure_stiffening']}


CASES = {'channel': _channel, 'plate': _plate, 'dome': _dome,
         'flange': _flange, 'gimbal': _gimbal, 'modal': _modal}


def run_part(input_path, out_dir, progress=None):
    """İŞ SÜRECİNDE: vaka, çözüm, satırlar; alan ``out_dir/field.bin``."""
    from hrma.fea3d.mesh_primitives import MeshPrimitiveError
    from hrma.fea3d.solve3d import SolverError
    from hrma.utils import result_identity
    started = time.perf_counter()
    if progress is not None:
        progress('load')
    with open(input_path, encoding='utf-8') as handle:
        body = json.load(handle)
    ctx = _Context(body, out_dir, progress)
    try:
        try:
            r = CASES[body['part']](ctx)
        except (SolverError, MeshPrimitiveError) as exc:
            raise CaseRefused('not_solved', str(exc)) from exc
    except CaseRefused as exc:
        return {'http_status': 422, 'result': {
            'status': 'not_evaluated', 'part': body['part'],
            'refused': {'code': exc.code, 'field': exc.field,
                        'params': exc.params, 'detail': str(exc)[:600]}}}
    result = {
        'schema': SCHEMA, 'status': 'ok', 'part': body['part'],
        'level': body['level'], 'motor_type': body['motor_type'],
        'inputs': body['inputs'], 'solver': 'hrma.fea3d',
        'verdict': _overall(r['rows'])}
    field = r.pop('field')
    result.update(r)
    result['field'] = field.write(os.path.join(out_dir, 'field.bin'))
    result['mesh'].update(n_elements=int(len(field.elems)))
    result['source_identity'] = body['source_identity']
    result_identity.attach_identity(
        result, 'fea3d', {k: body[k] for k in ('part', 'level', 'inputs')},
        parent=body['source_identity'])
    result['elapsed_s'] = time.perf_counter() - started
    return {'http_status': 200, 'result': result}


# ---------------------------------------------------------------------------
# Kayıtlı sonuçlar
# ---------------------------------------------------------------------------
def saved_dir():
    """Sonuç dosyaları proje dizininin yanında durur (proje listesi yalnız
    ``.hrma`` dosyalarını okur)."""
    from hrma.utils.projects import projects_dir
    path = os.path.join(projects_dir(), SAVED_DIRNAME)
    os.makedirs(path, exist_ok=True)
    return path


def _saved_name(result):
    """Aynı motor + parça + girdi + düzey aynı dosyadır: yinelenen koşu
    birikmez, üzerine yazılır."""
    from hrma.utils.result_identity import canonical_digest
    return canonical_digest({
        'part': result['part'], 'level': result['level'],
        'inputs': result['inputs'],
        'source': result['source_identity']['result_id']})[:24]


def save_result(result, field):
    """Tek dosya (zip): sonuç, alan, ikisinin özeti. Atomik yazılır."""
    text = json.dumps(result, ensure_ascii=False).encode('utf-8')
    note = {'schema': SCHEMA, 'saved_at': time.time(),
            'result_sha256': hashlib.sha256(text).hexdigest(),
            'field_sha256': hashlib.sha256(field).hexdigest(),
            'part': result['part'], 'level': result['level'],
            'motor_type': result['motor_type'], 'inputs': result['inputs'],
            'verdict': result['verdict'],
            'source_result_id': result['source_identity']['result_id']}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json', json.dumps(note))
        z.writestr('result.json', text)
        z.writestr('field.bin', field)
    name = _saved_name(result)
    path = os.path.join(saved_dir(), name + '.zip')
    part = path + '.' + secrets.token_hex(4)
    with open(part, 'wb') as handle:
        handle.write(buffer.getvalue())
    os.replace(part, path)
    return name


class SavedResultBroken(ValueError):
    """Dosya okunamıyor ya da özeti tutmuyor."""


#: Kayıtlı dosyanın üyeleri: açılmış hâlin üst sınırı [bayt] (HRMA seçimi).
#: Dosya proje klasöründedir ve başkasından gelmiş olabilir; 398 KB'lık bir zip
#: 400 MB'a açılıyordu. Alan, işin kendi bellek sınırının altında kalır.
SAVED_MEMBER_LIMITS = {'manifest.json': 1024 ** 2,
                       'result.json': 64 * 1024 ** 2,
                       'field.bin': 1024 ** 3}
#: Bozuk zip bu sınıfların hepsini atabilir: şifreli üye ``RuntimeError``,
#: bilinmeyen sıkıştırma ``NotImplementedError``, bozuk akış ``zlib.error``.
_BROKEN_ZIP = (OSError, EOFError, KeyError, ValueError, TypeError,
               RuntimeError, zlib.error, zipfile.BadZipFile)


def _member(z, name):
    """Üyenin içeriği; beyan edilen ya da gerçek boyu sınırı aşarsa ret."""
    limit = SAVED_MEMBER_LIMITS[name]
    if z.getinfo(name).file_size > limit:
        raise SavedResultBroken(f'{name} is larger than {limit} bytes')
    with z.open(name) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise SavedResultBroken(f'{name} is larger than {limit} bytes')
    return data


def _manifest(z):
    """``manifest.json``; listede okunan alanları doğru türde değilse ret."""
    note = json.loads(_member(z, 'manifest.json'))
    if not isinstance(note, dict):
        raise SavedResultBroken('manifest is not an object')
    at = note.get('saved_at')
    if isinstance(at, bool) or not isinstance(at, (int, float)) \
            or not math.isfinite(at):
        raise SavedResultBroken('manifest has no save time')
    for key, kind in (('part', str), ('level', str), ('verdict', dict),
                      ('source_result_id', str), ('inputs', dict)):
        if not isinstance(note.get(key), kind):
            raise SavedResultBroken(f'manifest field {key} is malformed')
    return note


def read_manifest(path):
    """Kaydın künyesi; okunamıyorsa nedeni ne olursa olsun
    ``SavedResultBroken`` (tek bozuk dosya bütün listeyi düşürmesin)."""
    try:
        with zipfile.ZipFile(path) as z:
            return _manifest(z)
    except SavedResultBroken:
        raise
    except _BROKEN_ZIP as exc:
        raise SavedResultBroken(type(exc).__name__) from exc


def load_result(name, with_field=False):
    """``None``: dosya yok. Bozuksa ``SavedResultBroken``."""
    if not (isinstance(name, str) and len(name) == 24
            and all(c in '0123456789abcdef' for c in name)):
        return None
    path = os.path.join(saved_dir(), name + '.zip')
    if not os.path.isfile(path):
        return None
    try:
        with zipfile.ZipFile(path) as z:
            note = _manifest(z)
            text = _member(z, 'result.json')
            field = _member(z, 'field.bin') if with_field else None
    except SavedResultBroken:
        raise
    except _BROKEN_ZIP as exc:
        raise SavedResultBroken(type(exc).__name__) from exc
    if note.get('schema') != SCHEMA or note.get(
            'result_sha256') != hashlib.sha256(text).hexdigest() or (
            field is not None and note.get('field_sha256')
            != hashlib.sha256(field).hexdigest()):
        raise SavedResultBroken('digest mismatch')
    try:
        result = json.loads(text)
    except _BROKEN_ZIP as exc:
        raise SavedResultBroken(type(exc).__name__) from exc
    if not isinstance(result, dict):
        raise SavedResultBroken('result is not an object')
    return {'manifest': note, 'result': result, 'field': field}


# ---------------------------------------------------------------------------
# İş kaydı
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, part, process, folder, source):
        self.id = secrets.token_hex(12)
        self.part, self.process, self.folder = part, process, folder
        self.source_identity = source
        self.created = self.seen = time.monotonic()
        self.saved = self.save_error = None
        self._field = None
        self._collected = False
        self._lock = threading.Lock()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING

    def collect(self):
        """Biten işin alanı belleğe alınır, sonuç dosyası yazılır, geçici
        dizin silinir. Dosya yazılamazsa sonuç yine verilir (neden yazılı)."""
        with self._lock:
            if self._collected or not self.finished():
                return self._field
            self._collected = True
            try:
                with open(os.path.join(self.folder, 'field.bin'),
                          'rb') as handle:
                    self._field = handle.read()
            except OSError:
                self._field = None
            shutil.rmtree(self.folder, ignore_errors=True)
            if self.process.state == job_process.STATE_DONE and self._field:
                answer = self.process.result()
                if answer['http_status'] == 200:
                    try:
                        self.saved = save_result(answer['result'],
                                                 self._field)
                    except OSError as exc:
                        self.save_error = str(exc)
            return self._field

    def drop(self):
        self.process.cancel()
        shutil.rmtree(self.folder, ignore_errors=True)


_jobs = {}
_jobs_lock = threading.Lock()


def _error(code, message, http, **more):
    return jsonify(dict({'status': 'error', 'error': code,
                         'message': message}, **more)), http


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _unknown():
    return _error('unknown_stress_job', 'Unknown or expired job id.', 404)


def _status(job):
    r = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'part': job.part,
            'state': r['state'], 'elapsed_s': r['elapsed_s'],
            'time_limit_s': r['timeout_s'], 'progress': r['progress'],
            'peak_memory_bytes': r['peak_memory_bytes'],
            'message': r['message'], 'source_identity': job.source_identity}


def _request_motor():
    """``(gövde, motor_type, results)`` ya da ``CaseRefused``."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise CaseRefused('invalid_request_body')
    motor_type = body.get('motor_type')
    if motor_type not in FLANGES:
        raise CaseRefused('invalid_motor_type', field='motor_type')
    if not isinstance(body.get('results'), dict) or not body['results']:
        raise CaseRefused('results_required', field='results')
    return body, motor_type, body['results']


def _refused(exc, http=422):
    return jsonify({
        'status': 'error', 'error': exc.code, 'field': exc.field,
        'params': exc.params,
        'message': f'{exc.code}: {exc.field or str(exc)}'}), http


@api_gerilme.route(PREFIX + '/parts', methods=['POST'])
def parts():
    """Gövde: ``{'motor_type', 'results'}`` (motor yanıtının kendisi)."""
    try:
        _, motor_type, results = _request_motor()
    except CaseRefused as exc:
        return _refused(exc)
    return jsonify({
        'status': 'success', 'motor_type': motor_type,
        'levels': list(LEVELS), 'time_limit_s': TIME_LIMIT_S,
        'memory_limit_bytes': MEMORY_LIMIT_BYTES,
        'stale': stale_gate.check_motor(results, motor_type),
        'parts': part_options(results, motor_type)})


@api_gerilme.route(PREFIX, methods=['POST'])
def start():
    """Gövde: ``part``, ``level``, ``motor_type``, ``results``, ``inputs``,
    isteğe bağlı ``plan_signature`` (ekrandaki 3B modelin imzası)."""
    try:
        body, motor_type, results = _request_motor()
        part, level = body.get('part'), body.get('level', 'coarse')
        if part not in PARTS:
            raise CaseRefused('invalid_part', field='part')
        if level not in LEVELS:
            raise CaseRefused('invalid_level', field='level')
        problems = stale_gate.check_motor(results, motor_type)
        if not problems and body.get('plan_signature') is not None:
            from hrma.export.motor_assembly import (AssemblyPlanError,
                                                    build_plan)
            try:
                current = build_plan(_engine(results, motor_type)[0],
                                     motor_type)['plan_signature']
            except AssemblyPlanError as exc:
                raise CaseRefused('cad_plan_rejected', str(exc)) from exc
            problems = stale_gate.check_plan(body['plan_signature'], current)
        if problems:
            answer, http = stale_gate.refusal(problems)
            return jsonify(answer), http
        option = part_options(results, motor_type)[part]
        if not option['available']:
            raise CaseRefused(option['code'], field=part)
        inputs = _clean_inputs(part, option['inputs'], body.get('inputs'))
    except CaseRefused as exc:
        return _refused(exc)
    from hrma.utils import result_identity
    source = result_identity.identity_of(results)
    payload = {'part': part, 'level': level, 'motor_type': motor_type,
               'results': results, 'inputs': inputs,
               'source_identity': source}
    with _jobs_lock:
        for job in _jobs.values():
            if not job.finished() and \
                    time.monotonic() - job.seen > ABANDONED_S:
                job.process.cancel()
                job.process.wait(5.0)
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for job in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[job.id]
            job.drop()
        running = sum(1 for j in _jobs.values() if not j.finished())
        if running >= MAX_RUNNING:
            return _error('stress_jobs_busy', 'Another 3D stress job is '
                          'running: wait for it or stop it.', 503,
                          running=running, max_running=MAX_RUNNING)
        folder = tempfile.mkdtemp(prefix='hrma-gerilme-')
        try:
            path = os.path.join(folder, 'input.json')
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump(payload, handle)
            process = ProcessJob(
                'hrma.api_gerilme:run_part',
                {'input_path': path, 'out_dir': folder},
                timeout_s=_time_limit_s(part, level), threads=JOB_THREADS,
                memory_limit_bytes=MEMORY_LIMIT_BYTES[level])
        except (JobProcessError, OSError) as exc:
            shutil.rmtree(folder, ignore_errors=True)
            return _error('stress_job_not_started', str(exc), 500)
        job = _Job(part, process, folder, source)
        _jobs[job.id] = job
    url = f'{PREFIX}/{job.id}'
    return jsonify({
        'status': 'queued', 'job_id': job.id, 'part': part, 'poll_url': url,
        'cancel_url': url + '/cancel', 'result_url': url + '/result',
        'field_url': url + '/field', 'time_limit_s': _time_limit_s(part, level)
    }), 202


@api_gerilme.route(PREFIX + '/<job_id>', methods=['GET'])
def status(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    job.seen = time.monotonic()
    return jsonify(_status(job))


@api_gerilme.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel(job_id):
    """Süreci öldürür; durum ``cancelled`` olunca süreç kalmamıştır."""
    job = _find(job_id)
    if job is None:
        return _unknown()
    asked = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(asked)))


@api_gerilme.route(PREFIX + '/<job_id>/result', methods=['GET'])
def result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    if not job.finished():
        return _error('stress_job_running', 'The job is still running.', 409)
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        stopped = exc.code == job_process.STATE_CANCELLED
        return _error('stress_job_' + exc.code, str(exc),
                      409 if stopped else 500, state=exc.code)
    job.collect()
    return jsonify(dict(answer['result'], saved_id=job.saved,
                        save_error=job.save_error)), answer['http_status']


@api_gerilme.route(PREFIX + '/<job_id>/field', methods=['GET'])
def field(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    data = job.collect()
    if data is None:
        return _error('field_not_published', 'This job published no field.',
                      404)
    return Response(data, mimetype='application/octet-stream',
                    headers={'Cache-Control': 'no-store'})


def _claimed_identity():
    from hrma.utils import result_identity
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    return result_identity.identity_of(body.get('source_identity') or {})


@api_gerilme.route(SAVED, methods=['POST'])
def saved():
    """Gövde ``{'source_identity'}``: bu motorun kayıtlı sonuçları (yeniden
    eskiye). Başka motorun ya da bozuk dosyalar sayısıyla bildirilir."""
    source = _claimed_identity()
    if source is None:
        answer, http = stale_gate.refusal(stale_gate.check_motor({}))
        return jsonify(answer), http
    with _jobs_lock:
        finished = [j for j in _jobs.values() if j.finished()]
    for job in finished:            # sayfası kapanmış işin sonucu da yazılır
        job.collect()
    rows, other, broken = [], 0, 0
    folder = saved_dir()
    for entry in os.listdir(folder):
        if not entry.endswith('.zip'):
            continue
        try:
            note = read_manifest(os.path.join(folder, entry))
        except SavedResultBroken:
            broken += 1
            continue
        if note['source_result_id'] != source['result_id']:
            other += 1
            continue
        rows.append({'id': entry[:-4], **{k: note[k] for k in (
            'part', 'level', 'inputs', 'verdict', 'saved_at')}})
    rows.sort(key=lambda r: -r['saved_at'])
    return jsonify({'status': 'success', 'results': rows,
                    'other_motors': other, 'unreadable': broken})


@api_gerilme.route(SAVED + '/<name>/open', methods=['POST'])
def open_saved(name):
    """Gövde ``{'source_identity'}``; başka ya da eskimiş motorsa 409."""
    source = _claimed_identity()
    try:
        found = load_result(name)
    except SavedResultBroken as exc:
        return _error('saved_result_broken', str(exc), 422)
    if found is None:
        return _error('saved_result_not_found', 'No such saved result.', 404)
    problems = stale_gate.check_result(found['result'],
                                       {'identity': source})
    if problems:
        answer, http = stale_gate.refusal(problems)
        return jsonify(answer), http
    return jsonify(dict(found['result'], saved_id=name,
                        saved_at=found['manifest']['saved_at'],
                        field_url=f'{SAVED}/{name}/field'))


@api_gerilme.route(SAVED + '/<name>/field', methods=['GET'])
def saved_field(name):
    try:
        found = load_result(name, with_field=True)
    except SavedResultBroken as exc:
        return _error('saved_result_broken', str(exc), 422)
    if found is None:
        return _error('saved_result_not_found', 'No such saved result.', 404)
    return Response(found['field'], mimetype='application/octet-stream',
                    headers={'Cache-Control': 'no-store'})
