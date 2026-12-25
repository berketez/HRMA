# -*- coding: utf-8 -*-
"""Aktarım paketini kurar: uç yanıtları → dosyalar → manifest → ZIP.

HTTP ucu ``hrma/api_aktarim.py``dir; burada motor çağrısı yoktur. Çağıran,
analizlerin yanıtlarını verir; burada yeniden hesap yapılmaz.
Yazılamayan her parça ``not_published`` satırıdır (kısmi paket dürüsttür);
hiç analiz ya da geometri dosyası çıkmazsa ``no_exportable_artifacts``.
"""
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from hrma.constants import MOTOR_TYPE_SET
from hrma.export.transfer import (abaqus_inp, manifest, mapdl_cdb, materials,
                                  nastran_bdf, published, readback, readme,
                                  solid_package, solid_units, sources,
                                  tables, texts, vtu)
from hrma.export.transfer.model import AxisymModel, TransferInputError
from hrma.export.transfer.solid_model import SolidResult
from hrma.export.transfer.textsafe import note_text, to_ascii
from hrma.utils.input_guard import is_safe_arcname, safe_name

INP_TOOLS = ['Abaqus/Standard', 'Abaqus/CAE', 'CalculiX', 'ANSYS Workbench External Model']
#: Seçilebilen biçimler; tablolar, malzeme CSV'si ve OKU_BENI her pakettedir.
FORMATS = ('abaqus', 'ansys', 'nastran', 'vtu')
CDB_TOOLS = ['ANSYS Mechanical APDL', 'ANSYS Workbench External Model']
STRUCTURAL_SCALARS = ('min_safety_factor', 'von_mises_nodal_max_pa',
                      'von_mises_gauss_max_pa', 'yield_strength_pa',
                      'inner_pressure_pa', 'wall_thickness_m')
THERMAL_SCALARS = ('peak_wall_T_K', 'peak_time_s', 'burn_time_s',
                   'ambient_temperature_K')
_ISO_TIME = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d')


@dataclass
class GeometryFile:
    """Çağıranın ürettiği CAD dosyası (STEP/DXF); paket geometri TÜRETMEZ."""
    path: str                       # 'geometry/step/....stp'
    data: bytes
    format: str
    source_fields: List[str]


@dataclass
class PackageRequest:
    motor_type: str
    motor_name: str
    generated_at: str               # ISO 8601; ZIP damgaları da buradan
    structural: Optional[dict] = None
    thermal: Optional[dict] = None
    wall_profile: Optional[dict] = None
    #: Motorun yayımladığı kamara/kasa boyu [m] (CAD ötelemesi L_k).
    chamber_length_m: Optional[float] = None
    geometry: List[GeometryFile] = field(default_factory=list)
    #: Ekrandaki ağ imzaları: {'structural_mesh': ..., 'thermal_mesh': ...}
    expected_signatures: Dict[str, str] = field(default_factory=dict)
    #: Bitmiş 3B gerilme sonuçları (``solid_model.rebuild``).
    solids: List[SolidResult] = field(default_factory=list)
    formats: Tuple[str, ...] = FORMATS
    unit: str = 'm'
    #: İstenmeyen analizler "koşulmadı" satırı üretmez (None: hepsi istenir).
    wanted: Optional[Tuple[str, ...]] = None
    #: Çağıranın kuramadığı parçalar: [(ITEMS anahtarı, TransferInputError)].
    rejected: List[Tuple[str, TransferInputError]] = field(default_factory=list)


@dataclass
class PackageResult:
    zip_bytes: bytes
    manifest: dict
    files: Dict[str, bytes]
    filename: str


class _Package:
    """Dosya, manifest satırı ve yayımlanmadı listesini birlikte tutar."""

    def __init__(self, request, stem):
        self.request, self.stem = request, stem
        self.files, self.rows, self.missing = {}, [], []
        self.limits, self.consistency, self.warnings, self.checks = [], [], [], []
        self.offset, self.offset_record = None, {}
        self.formats = tuple(request.formats)
        self.unit = solid_units.system(request.unit)
        self.failed = []

    def wants(self, name):
        return self.request.wanted is None or name in self.request.wanted

    def add(self, path, data, role, fmt, source, *, model=None, tools=(),
            untested=None, verified=None, derived=None, unit='SI', counts=None,
            signature=None, frame=None):
        endpoint, fields = source
        if not is_safe_arcname(path) or path in self.files:
            raise TransferInputError('invalid_path', 'path', repr(path))
        blob = data.encode('utf-8') if isinstance(data, str) else bytes(data)
        row = {'path': path, 'role': role, 'format': fmt, 'units': unit,
               'frame': model.frame if model else frame, 'target_tools': list(tools),
               'source': {'endpoint': endpoint, 'fields': list(dict.fromkeys(fields))},
               'status': 'experimental' if untested else 'published',
               'bytes': len(blob), 'sha256': manifest.sha256(blob)}
        if untested:
            row['experimental_reason'] = untested
        if verified:
            row['verified'] = verified
        if derived:
            row['derived'] = derived
        if model:
            row['mesh_signature'] = model.signature()
        elif signature:
            row['mesh_signature'] = signature
        if counts is not None:
            row['counts'] = counts
        elif isinstance(data, str) and path.rsplit('.', 1)[-1] in (
                'inp', 'cdb', 'bdf', 'vtu', 'csv', 'txt') and role != 'material_cards':
            row['counts'] = readback.deck_counts(path, data)
            if model:
                self._check_counts(path, row['counts'], model)
        self.files[path] = blob
        self.rows.append(row)

    def skip(self, item, reason):
        """``item``: ``texts.ITEMS`` anahtarı; ``reason``: ``{'tr', 'en'}``."""
        row = {'code': item, 'item': texts.ITEMS[item],
               'reason': {lang: note_text(text) for lang, text in reason.items()}}
        if row not in self.missing:
            self.missing.append(row)

    def _check_counts(self, path, counts, model):
        """Dosyadan sayılan ⟷ modelin sayıları; farklıysa paket ÇIKMAZ."""
        expected = {'nodes': len(model.nodes_zr_m), 'elements': len(model.elems),
                    'loaded_faces': len(model.pressures) + len(model.films)}
        for key, value in counts.items():
            if key not in expected:
                continue
            self.checks.append({'file': path, 'check': f'{key} read back',
                                'file_count': value, 'model_count': expected[key]})
            if value != expected[key]:
                raise TransferInputError('readback_mismatch', path,
                                         f'{key}: {value} != {expected[key]}')


def build_package(request):
    """``PackageRequest`` → ``PackageResult``. Bkz. modül künyesi."""
    unknown = sorted(set(request.formats) - set(FORMATS))
    if unknown or not request.formats:
        raise TransferInputError('invalid_format', 'formats', repr(unknown))
    if request.motor_type not in MOTOR_TYPE_SET:
        raise TransferInputError('invalid_motor_type', 'motor_type',
                                 repr(request.motor_type))
    stamp = _zip_time(request.generated_at)
    stem = safe_name(to_ascii(request.motor_name), default=f'HRMA_{request.motor_type.upper()}')
    pkg = _Package(request, stem)
    pkg.offset, pkg.offset_record = sources.frame_offset(
        sources.as_dict(sources.as_dict(request.structural).get('fea')),
        request.chamber_length_m)
    _geometry(pkg)
    _structural(pkg)
    _thermal(pkg)
    for item, error in request.rejected:
        pkg.failed.append(error)
        pkg.skip(item, texts.rejection(error))
    for solid in request.solids:
        solid_package.add_solid(pkg, solid)
    if not pkg.rows and request.wanted is not None and len(pkg.failed) == 1:
        raise pkg.failed[0]                     # tek parça: kendi nedeni
    if not pkg.rows:
        raise TransferInputError('no_exportable_artifacts', 'package',
                                 '; '.join(r['reason']['en'] for r in pkg.missing))
    _materials(pkg)
    pkg.files['provenance/solver_warnings.json'] = manifest.to_json(
        pkg.warnings).encode('utf-8')
    pkg.files['provenance/package_checks.json'] = manifest.to_json(
        pkg.checks).encode('utf-8')
    pkg.files['manifest.schema.json'] = manifest.to_json(
        manifest.MANIFEST_SCHEMA).encode('utf-8')

    def make(sums):
        return manifest.build(request.motor_type, stem, request.generated_at,
                              pkg.offset_record, pkg.rows, pkg.missing, pkg.limits,
                              pkg.consistency, sums, unit=pkg.unit)
    draft = make('')
    pkg.files['OKU_BENI.md'] = readme.render(draft, 'tr').encode('utf-8')
    pkg.files['README.md'] = readme.render(draft, 'en').encode('utf-8')
    # Toplam listesi manifesti ve kendini içermez: manifest listenin
    # toplamını (package_sha256) taşır, manifestin toplamı ZIP yorumundadır.
    sums = manifest.sums_text(pkg.files)
    final = make(sums)
    pkg.files['SHA256SUMS.txt'] = sums.encode('utf-8')
    pkg.files['manifest.json'] = manifest.to_json(final).encode('utf-8')
    return PackageResult(
        _zip(pkg.files, stamp), final, pkg.files,
        f'{stem}_HRMA_engineering_package_{stamp:%Y%m%d-%H%M}.zip')


# ---------------------------------------------------------------------------
def _geometry(pkg):
    for item in pkg.request.geometry:
        if not item.path.startswith('geometry/'):
            raise TransferInputError('invalid_path', 'geometry.path', repr(item.path))
        pkg.add(item.path, item.data, 'geometry', item.format,
                ('cad_assembly', item.source_fields), unit='mm',
                tools=['CAD'])
    if not pkg.request.geometry:
        pkg.skip('geometry', texts.GEOMETRY_NOT_GIVEN)


def _attempt(pkg, item, build):
    """Yazılamayan parça paketi durdurmaz; nedeni ``not_published``e geçer."""
    try:
        return build()
    except TransferInputError as exc:
        if exc.code in ('stale_result', 'readback_mismatch', 'invalid_path'):
            raise
        pkg.failed.append(exc)
        pkg.skip(item, texts.rejection(exc))
        return None


def _check_signature(pkg, key, model):
    expected = pkg.request.expected_signatures.get(key)
    if expected is not None and expected != model.signature():
        raise TransferInputError(
            'stale_result', key, f'expected {expected}, got {model.signature()}')


def _decks(pkg, src, folder, role, bdf=False):
    """Aynı modelin .inp / .cdb (/.bdf) desteleri."""
    model: AxisymModel = solid_units.axisym(src.model, pkg.unit)
    base = f'mesh/{folder}/{pkg.stem}_{folder}'
    origin = (src.endpoint, src.fields)
    has_step = model.kind != 'mesh_only'
    unit = pkg.unit.text
    if 'abaqus' in pkg.formats:
        pkg.add(f'{base}.inp', abaqus_inp.write_inp(model), role,
                'Abaqus input (keyword)', origin, model=model, tools=INP_TOOLS,
                derived=src.derived, unit=unit,
                verified=texts.SOLVED_WITH_CCX if has_step else None)
    if 'ansys' in pkg.formats:
        pkg.add(f'{base}.cdb', mapdl_cdb.write_cdb(model), role,
                'ANSYS MAPDL blocked archive', origin, model=model, tools=CDB_TOOLS,
                derived=src.derived, untested=texts.ANSYS_UNTESTED, unit=unit)
    if bdf and 'nastran' in pkg.formats:
        gate_open, reason = nastran_bdf.card_gate()
        if gate_open:
            pkg.add(f'{base}.bdf', nastran_bdf.write_bdf(model), role,
                    'Simcenter Nastran bulk data', origin, model=model, unit=unit,
                    tools=['Simcenter Nastran'], derived=src.derived,
                    untested=texts.NASTRAN_UNTESTED)
        else:
            pkg.skip('nastran_deck', reason)


def _structural(pkg):
    response = pkg.request.structural
    if response is None:
        if pkg.wants('structural'):
            pkg.skip('structural', texts.NOT_RUN)
        return
    title = f'{pkg.stem} structural'
    mesh = _attempt(pkg, 'structural_mesh', lambda: sources.mesh_only_model(
        response, title, pkg.offset))
    if mesh is None:
        return
    _check_signature(pkg, 'structural_mesh', mesh.model)
    src = _attempt(pkg, 'structural_deck', lambda: sources.structural_model(
        response, title, pkg.offset))
    _decks(pkg, src or mesh, 'structural',
           'structural_model' if src else 'structural_mesh', bdf=src is not None)
    endpoint = mesh.endpoint
    if src:
        pkg.add('loads/structural_face_pressure.csv',
                tables.write_csv(tables.face_load_columns(src.model)),
                'structural_load', 'CSV', (endpoint, src.fields), derived=src.derived)
        pkg.add('loads/structural_boundary_conditions.json', manifest.to_json({
            'axial_support': {'sets': list(src.model.fixed_axial_sets), 'u_axial_m': 0.0,
                              'radial': 'free',
                              'note': 'thrust attachment idealisation of the HRMA model'},
            'outer_surface': 'unloaded', 'thermal_load': 'none'}),
            'boundary_conditions', 'JSON', (endpoint, src.fields))
    pkg.add('geometry/contour/wall.csv', tables.write_csv(tables.wall_columns(mesh.model)),
            'analysis_wall', 'CSV', (endpoint, mesh.fields), unit='column name')
    _results(pkg, response, mesh.model, 'structural', endpoint,
             published.structural_fields, STRUCTURAL_SCALARS, 'meta.hukum.verildi')
    pkg.consistency += published.consistency_rows(response)


def _thermal(pkg):
    request = pkg.request
    if request.wall_profile is not None:
        table = _attempt(pkg, 'gas_side',
                         lambda: published.gas_side_columns(request.wall_profile, pkg.offset))
        if table:
            columns, fields = table
            origin = ('/api/analysis/wall-profile', fields)
            for ext, delimiter in (('csv', ','), ('txt', ' ')):
                # Boşluk ayraçlı dosyada boş sütun hizayı bozar: yazılmaz.
                usable = [c for c in columns if ext == 'csv' or c[1][0] is not None]
                pkg.add(f'loads/gas_side_thermal.{ext}',
                        tables.write_csv(usable, delimiter), 'thermal_load',
                        'CSV' if ext == 'csv' else 'space-delimited text', origin,
                        unit='column name', tools=['ANSYS External Data'] if ext == 'txt'
                        else ())
    elif pkg.wants('thermal'):
        pkg.skip('gas_side', texts.NOT_RUN)
    if request.thermal is None:
        if pkg.wants('thermal'):
            pkg.skip('thermal', texts.NOT_RUN)
        return
    title = f'{pkg.stem} thermal'
    mesh = _attempt(pkg, 'thermal_mesh', lambda: sources.mesh_only_model(
        request.thermal, title, pkg.offset))
    if mesh is None:
        return
    endpoint = '/api/fea/thermal'
    _check_signature(pkg, 'thermal_mesh', mesh.model)
    src = _attempt(pkg, 'thermal_deck', lambda: sources.thermal_model(
        request.thermal, request.wall_profile, title, pkg.offset))
    if src:
        _decks(pkg, src, 'thermal', 'thermal_model')
        name = f'{pkg.stem}_thermal'
        if 'ansys' in pkg.formats:
            pkg.add('mesh/thermal/solve_thermal.mac',
                    mapdl_cdb.write_thermal_macro(src.model, name),
                    'thermal_run_settings', 'ANSYS MAPDL macro',
                    (endpoint, src.fields), tools=CDB_TOOLS[:1],
                    untested=texts.ANSYS_UNTESTED)
        pkg.add('loads/thermal_face_film.csv',
                tables.write_csv(tables.face_load_columns(src.model)), 'thermal_load',
                'CSV', (endpoint, src.fields))
        step = src.model.thermal_step
        pkg.add('loads/thermal_boundary_conditions.json', manifest.to_json({
            'initial_temperature_K': step.T_initial_K, 'time_step_s': step.dt_s,
            'n_steps': step.n_steps, 't_end_s': step.t_end_s,
            'outer_surface': 'adiabatic', 'end_sections': 'adiabatic'}),
            'boundary_conditions', 'JSON', (endpoint, src.fields))
    columns, fields = published.peak_history_columns(request.thermal)
    if columns:
        pkg.add('results/thermal_peak_history.csv', tables.write_csv(columns), 'result',
                'CSV', (endpoint, fields), unit='column name')
    _results(pkg, request.thermal, mesh.model, 'thermal', endpoint,
             published.thermal_fields, THERMAL_SCALARS, None)


def _results(pkg, response, model, name, endpoint, reader, scalar_names, verdict):
    fields, paths, missing = reader(response, len(model.nodes_zr_m))
    for item, reason in missing:
        pkg.skip(item, reason)
    complete = [(n, v) for n, v in fields if not any(x is None for x in v)]
    if complete and 'vtu' in pkg.formats:
        layer = [0] * len(model.elems)
        for number, ids in enumerate(model.groups.values(), start=1):
            for elem in ids:
                layer[int(elem)] = number
        pkg.add(f'results/{name}_result.vtu', vtu.write_vtu(
            model, complete, [('layer', layer)] if model.groups else ()),
            'result', 'VTK XML UnstructuredGrid (ASCII)', (endpoint, paths), model=model,
            tools=['ParaView'], verified=texts.VTU_READ_BACK)
    if fields:
        pkg.add(f'results/{name}_nodal.csv',
                tables.write_csv(tables.nodal_columns(model, fields)), 'result', 'CSV',
                (endpoint, paths), unit='column name')
    values, paths = published.scalars(response, scalar_names, verdict)
    pkg.add(f'results/{name}_scalars.json', manifest.to_json(values), 'result', 'JSON',
            (endpoint, paths), unit='key name')
    pkg.limits += published.model_limits(response, name)
    pkg.warnings += [{'analysis': name, 'warning': w}
                     for w in published.solver_warnings(response)]


def _materials(pkg):
    keys: List[str] = []
    names = [published.material_names(r) for r in (pkg.request.structural,
                                                   pkg.request.thermal) if r is not None]
    names += [solid_package.material_names(s) for s in pkg.request.solids]
    for group in names:
        for name in group:
            found = materials.resolve(name)
            if found is None:
                pkg.skip('material', texts.unknown_material(name))
            elif found[0] not in keys:
                keys.append(found[0])
    if not keys:
        return
    origin = ('hrma.data.materials_db', [f'MATERIALS[{k!r}]' for k in keys])
    pkg.add('materials/materials.csv', tables.write_csv(materials.table_columns(keys)),
            'materials', 'CSV', origin, unit='unit column')
    for key in keys:
        pkg.add(f'materials/{key}_yield_derating.csv',
                tables.write_csv(materials.derating_columns(key)), 'materials', 'CSV',
                (origin[0], [f'MATERIALS[{key!r}].derating_curve']), unit='column name')
    if 'abaqus' in pkg.formats:
        pkg.add('materials/abaqus_materials.inp',
                materials.abaqus_include(keys, pkg.unit), 'material_cards',
                'Abaqus input (keyword)', origin, tools=INP_TOOLS[:3],
                unit=pkg.unit.text)
    if 'ansys' in pkg.formats:
        pkg.add('materials/ansys_engineering_data.xml', materials.matml(keys),
                'material_cards', 'MatML 3.1', origin,
                tools=['ANSYS Engineering Data'], untested=texts.MATML_UNTESTED,
                unit='in the file')


def _zip_time(text) -> datetime:
    if not isinstance(text, str) or not _ISO_TIME.match(text):
        raise TransferInputError('invalid_time', 'generated_at', 'ISO 8601 expected')
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        raise TransferInputError('invalid_time', 'generated_at',
                                 'ISO 8601 expected') from None
    if stamp.year < 1980:                       # ZIP biçiminin başlangıç yılı
        raise TransferInputError('invalid_time', 'generated_at', 'year < 1980')
    return stamp


def _zip(files: Dict[str, bytes], stamp: datetime) -> bytes:
    """Belirlenimci ZIP: sabit sıra, damga ve izin."""
    when: Tuple[int, ...] = stamp.timetuple()[:6]
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.comment = ('manifest_sha256='
                           + manifest.sha256(files['manifest.json'])).encode('ascii')
        for path in sorted(files):
            info = zipfile.ZipInfo(path, when)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[path])
    return out.getvalue()
