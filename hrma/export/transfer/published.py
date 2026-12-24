# -*- coding: utf-8 -*-
"""Uç yanıtının model DIŞI parçaları: sonuç alanları, tablolar, beyanlar.

``sources`` ile birlikte yanıtı okuyan katmandır; yazıcılar burayı görmez.
Yayımlanmayan hiçbir şey sayı olarak çıkmaz: ``None`` döner ve paket onu
``not_published`` satırına çevirir.
"""
import numpy as np

from hrma.export.transfer import texts, units
from hrma.export.transfer.materials import resolve
from hrma.export.transfer.model import TransferInputError
from hrma.export.transfer.sources import (Reader, as_dict, fea_block,
                                          is_number)
from hrma.export.transfer.textsafe import note_text

#: Gaz tarafı tablosu: yanıt sütunu → (beklenen birim, SI/tablo adı, çevrim).
GAS_COLUMNS = {
    'r_mm': ('mm', 'r_mm', None),
    'h_g': ('W/(m^2 K)', 'h_g_W_m2K', 'W/(m^2 K)'),
    'T_recovery': ('K', 'T_recovery_K', 'K'),
    'q_MW': ('MW/m^2', 'q_design_W_m2', 'MW/m^2'),
    'mach': ('-', 'mach', None),
    'area_ratio': ('-', 'area_ratio', None),
}


def structural_fields(response, n_nodes):
    """Düğüm alanları → ``[(ad, dizi)]``, okunan yollar, eksik satırları."""
    rd = Reader(fea_block(response), 'fea')
    fields, missing = [], []
    stress = _series(rd, 'fields.von_mises_pa', n_nodes)
    if stress is None:
        missing.append(('von_mises', texts.FIELD_MISSING))
    else:
        fields.append(('von_mises_Pa', stress))
    raw = rd.get('fields.safety_factor', required=False)
    if isinstance(raw, list) and len(raw) == n_nodes:
        defined = [is_number(v) for v in raw]
        if all(defined):
            fields.append(('safety_factor', np.asarray(raw, dtype=float)))
        elif any(defined):
            # Tanımsız düğüm CSV'de boş hücredir; VTU boş değer taşıyamaz,
            # bu yüzden kısmen tanımsız alan VTU'ya HİÇ girmez (doldurma yok).
            fields.append(('safety_factor', [
                float(v) if ok else None for v, ok in zip(raw, defined)]))
            missing.append(('safety_factor_vtu',
                            texts.partly_defined(defined.count(False))))
    if not any(name == 'safety_factor' for name, _ in fields):
        missing.append(('safety_factor', texts.NO_YIELD))
    missing.append(('displacement', texts.FIELD_MISSING))
    return fields, rd.fields, missing


def thermal_fields(response, n_nodes):
    rd = Reader(fea_block(response), 'fea')
    temperature = _series(rd, 'fields.temperature_final_K', n_nodes)
    missing = [('heat_flux', texts.FIELD_MISSING),
               ('temperature_history', texts.FIELD_MISSING)]
    if temperature is None:
        missing.append(('temperature', texts.FIELD_MISSING))
        return [], rd.fields, missing
    return [('temperature_final_K', temperature)], rd.fields, missing


def peak_history_columns(response):
    rd = Reader(fea_block(response), 'fea')
    t = _series(rd, 'history.times_s')
    peak = None if t is None else _series(rd, 'history.peak_wall_T_history_K', t.size)
    if peak is None:
        return None, rd.fields
    return [('t_s', t), ('peak_wall_T_K', peak)], rd.fields


def gas_side_columns(response, offset_m):
    """Gaz tarafı ısıl yük tablosu; yayımlanan birimler beklenenle eşleşmeli."""
    block = response.get('wall_profile') if isinstance(response, dict) else None
    rd = Reader(block if isinstance(block, dict) else response, 'wall_profile')
    if rd.get('units.x_mm') != 'mm':
        raise TransferInputError('unexpected_unit', 'wall_profile.units.x_mm', 'mm expected')
    x_mm = _series(rd, 'x_mm')
    if x_mm is None:
        raise TransferInputError('invalid_field', 'wall_profile.x_mm', 'not a series')
    z = [units.to_si(v, 'mm') for v in x_mm]
    out = [('z_hrma_m', z), ('x_cad_mm', [None] * len(z) if offset_m is None else
                             [units.m_to_mm(v + offset_m) for v in z])]
    for name, (unit, label, conversion) in GAS_COLUMNS.items():
        published = rd.get(f'units.{name}')
        if published != unit:
            raise TransferInputError('unexpected_unit', f'wall_profile.units.{name}',
                                     f'{unit} expected, got {published!r}')
        values = _series(rd, name, len(z))
        if values is None:
            raise TransferInputError('invalid_field', f'wall_profile.{name}',
                                     'not a finite series')
        out.append((label, values if conversion is None else
                    [units.to_si(v, conversion) for v in values]))
    return out, rd.fields


def scalars(response, names, verdict_path=None):
    """Tepe değerler; emniyet hükmü yalnız çözücü hüküm verdiyse (B1 F6)."""
    rd = Reader(fea_block(response), 'fea')
    out = {}
    for name in names:
        value = rd.get(f'scalars.{name}', required=False)
        out[name] = value if is_number(value) else None
    if verdict_path:
        given = rd.get(verdict_path, required=False)
        out['verdict_given'] = given is True
        if given is not True:
            out['min_safety_factor'] = None
            out['verdict_withheld_reason'] = 'the solver withheld its verdict'
    converged = rd.get('convergence.converged', required=False)
    if converged is not None:
        out['converged'] = converged is True
    return out, rd.fields


def model_limits(response, label):
    """``meta.not_modelled`` satırları AYNEN (tek satıra indirgenmiş)."""
    fea = fea_block(response)
    rows = as_dict(fea.get('meta')).get('not_modelled')
    return [{'text': note_text(text), 'source': f'{label}: fea.meta.not_modelled[{k}]'}
            for k, text in enumerate(rows if isinstance(rows, list) else [])
            if isinstance(text, str)]


def solver_warnings(response):
    rows = fea_block(response).get('warnings')
    return rows if isinstance(rows, list) else []


def material_names(response):
    """Yanıtın adını verdiği malzemeler (yapısal, termal, katmanlar)."""
    fea = fea_block(response)
    layers = as_dict(fea.get('two_layer')).get('layers')
    names = [as_dict(layer).get('material')
             for layer in (layers if isinstance(layers, list) else [])]
    if not names:
        names = [as_dict(fea.get('scalars')).get('material_key')]
    return [str(n) for n in names if n]


def consistency_rows(response):
    """Paketin içindeki bilinen uyuşmazlıklar (engellemez, beyan edilir)."""
    fea = fea_block(response)
    rows = []
    wall = as_dict(fea.get('nozzle_wall'))
    if is_number(wall.get('fea_thickness_m')) and is_number(wall.get('cad_thickness_m')):
        rows.append({
            'check': texts.bi('FEA nozul cidarı ile CAD nozul eti',
                              'FEA nozzle wall and CAD nozzle thickness'),
            'fea_mm': units.m_to_mm(wall['fea_thickness_m']),
            'cad_mm': units.m_to_mm(wall['cad_thickness_m']),
            'status': 'match' if wall.get('same') is True else 'declared_mismatch',
            'source': 'fea.nozzle_wall'})
    solver = as_dict(as_dict(as_dict(fea.get('meta')).get('cozucu')).get('malzeme'))
    found = resolve(solver.get('ad'))
    if found and not fea.get('two_layer'):
        canonical, rec = found
        same = (solver.get('E_Pa') == rec['elastic_modulus']
                and solver.get('nu') == rec['poisson_ratio'])
        rows.append({'check': texts.bi('çözücünün E ve nu değerleri ile malzeme kaydı',
                                       'solver E and nu and the material record'),
                     'material': canonical,
                     'status': 'match' if same else 'declared_mismatch',
                     'source': 'fea.meta.cozucu.malzeme'})
    return rows


def _series(rd, path, length=None):
    """Sonlu sayı dizisi ya da ``None`` (kısmen tanımsız dizi de ``None``)."""
    raw = rd.get(path, required=False)
    if not isinstance(raw, list) or not raw or not all(map(is_number, raw)):
        return None
    if length is not None and len(raw) != length:
        return None
    return np.asarray(raw, dtype=float)
