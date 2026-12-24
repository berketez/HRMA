# -*- coding: utf-8 -*-
"""Uç yanıtı → ``AxisymModel`` (yanıtı okuyan TEK katman; B1 F1/F2).

Girdi, ürünün yayımladığı JSON sözlükleridir (``/api/fea/structural``,
``/api/fea/thermal``, ``/api/analysis/wall-profile``). Bu modül motor ya da
FEA çözücüsü ÇAĞIRMAZ. Okunan her alanın yolu ``fields`` listesine yazılır
ve manifeste geçer. Eksik alan → ``TransferInputError`` (adlı ret).

Yük modeli: uç yanıtı p(z)'yi dizi olarak değil, parametreleriyle
(``load_model``: P_c, γ, r_t, z_t, z_giriş) yayımlar. Kenar başına basınç
aynı kapalı formdan (``hrma.flow.quasi1d``) ve çözücünün kendi kenar Gauss
kuralıyla kurulur; sonuç, yayımlanan ``ic_basinc_eksenel_n`` ile
karşılaştırılır — tutmazsa deste yazılmaz.
"""
import math
from dataclasses import dataclass, field, replace
from typing import Dict, List

import numpy as np

from hrma.export.transfer import limits, units
from hrma.export.transfer.materials import resolve
from hrma.export.transfer.model import (END_ZMAX, END_ZMIN, INNER, MESH_ONLY,
                                        STRUCTURAL, THERMAL, AxisymModel,
                                        Material, ThermalStep,
                                        TransferInputError,
                                        end_traction_pressure)
from hrma.export.transfer.textsafe import card_name

#: Yayımlanan mesnet kipi → u_z = 0 uygulanan uç kesit
#: (``structural_axisym._mesnet_dugum_kumeleri``). ``arka_govde`` hiçbir
#: motorda yayımlanan kip değildir → bilinmeyen kip gibi reddedilir.
SUPPORT_SETS = {
    'on_govde': (END_ZMIN,), 'z_min': (END_ZMIN,), 'z_max': (END_ZMAX,),
    'both_ends': (END_ZMIN, END_ZMAX),
}

#: Çözücünün beyan metinlerinin ilk sözcüğü. FEA uçları 3.1.0'da İngilizce yanıt
#: verir; kayıtlı eski yanıtlar Türkçedir. İkisi de tanınır.
ADIABATIC_PREFIXES = ('adiabatic', 'adyabatik')
CONSTANT_PREFIXES = ('constant', 'sabit')


@dataclass
class SourceModel:
    """Model + nereden geldiği."""
    model: AxisymModel
    endpoint: str
    fields: List[str]
    derived: List[Dict] = field(default_factory=list)


class Reader:
    """Nokta ayraçlı yol okuyucu; okuduğu yolları biriktirir."""

    def __init__(self, payload, root):
        if not isinstance(payload, dict):
            raise TransferInputError('missing_response', root, 'not a JSON object')
        self.payload, self.root, self.fields = payload, root, []

    def get(self, path, required=True):
        node = self.payload
        for key in path.split('.'):
            node = node.get(key) if isinstance(node, dict) else None
        if node is None:
            if required:
                raise TransferInputError('missing_field', f'{self.root}.{path}',
                                         'not published by the endpoint')
            return None
        full = f'{self.root}.{path}'
        if full not in self.fields:
            self.fields.append(full)
        return node

    def text(self, path, required=True):
        value = self.get(path, required)
        if value is not None and not isinstance(value, str):
            raise TransferInputError('invalid_field', f'{self.root}.{path}',
                                     'expected text')
        return value

    def series(self, path):
        """Boş olmayan, tamamı sonlu sayı dizisi."""
        value = self.get(path)
        if not isinstance(value, list) or not value or not all(map(is_number, value)):
            raise TransferInputError('invalid_field', f'{self.root}.{path}',
                                     'expected a list of finite numbers')
        return np.asarray(value, dtype=float)

    def number(self, path, required=True, positive=False):
        value = self.get(path, required)
        if value is None:
            return None
        if not is_number(value) or (positive and value <= 0):
            raise TransferInputError(
                'invalid_field', f'{self.root}.{path}',
                f"expected a {'positive ' if positive else ''}finite number")
        return float(value)


def as_dict(value):
    """Beklenmeyen türdeki ara düğüm boş sözlük sayılır (alan "yok" olur)."""
    return value if isinstance(value, dict) else {}


def is_number(value):
    """Sonlu JSON sayısı mı (``true`` ve float64'e sığmayan tamsayı değil)?"""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def fea_block(response, root='fea'):
    """``{'status': 'success', 'fea': {...}}`` zarfını açar; ret → adlı ret."""
    if isinstance(response, dict) and isinstance(response.get('fea'), dict):
        response = response['fea']
    if not isinstance(response, dict) or not isinstance(response.get('mesh'), dict):
        reason = as_dict(response).get('reason')
        raise TransferInputError('not_modelled', root,
                                 str(reason or 'no solved mesh in the response'))
    return response


def frame_offset(structural_fea=None, chamber_length_m=None):
    """CAD x = 0 (enjektör yüzü) ⟷ analiz z = 0 ötelemesi ``L_k`` [m].

    Öncelik motorun yayımladığı kamara/kasa boyudur (``chamber_length``).
    Katıda FEA silindiri kasadan KISADIR (Saint-Venant bandıyla sınırlı),
    bu yüzden FEA uzantısı orada L_k yerine geçmez. Hibrit/sıvıda ikisi de
    varsa ≤ 1e-6 mm uyuşmalıdır; uyuşmazsa çerçeve ispatsız kalır.

    Döner: (L_k | None, künye sözlüğü).
    """
    extension = layout = None
    if structural_fea:
        meta = as_dict(as_dict(structural_fea.get('meta')).get('girdiler'))
        extension = as_dict(meta.get('kamara_uzantisi')).get('uzunluk_m')
        extension = extension if is_number(extension) else None
        layout = structural_fea.get('engine_layout')
    if chamber_length_m is not None:
        if not is_number(chamber_length_m) or chamber_length_m <= 0:
            raise TransferInputError('invalid_field', 'chamber_length_m',
                                     'expected a positive finite number')
        length = float(chamber_length_m)
        record = {'L_k_m': length, 'L_k_source': 'motor.chamber_length'}
        if extension is not None and layout != 'solid':
            gap = abs(float(extension) - length)
            record['check'] = {
                'name': 'motor.chamber_length <-> fea kamara_uzantisi.uzunluk_m',
                'difference_m': gap, 'tolerance_m': limits.FRAME_OFFSET_TOL_M,
                'status': 'pass' if gap <= limits.FRAME_OFFSET_TOL_M else 'fail'}
            if gap > limits.FRAME_OFFSET_TOL_M:
                return None, dict(record, L_k_m=None, reason=(
                    'the two published chamber lengths disagree'))
        return length, record
    if extension is not None and layout in ('hybrid', 'liquid'):
        return float(extension), {
            'L_k_m': float(extension),
            'L_k_source': 'fea.meta.girdiler.kamara_uzantisi.uzunluk_m'}
    return None, {'L_k_m': None, 'L_k_source': None, 'reason': (
        'no published chamber length proves the CAD offset; files stay in '
        'the HRMA analysis frame')}


def structural_model(response, title, offset_m=None):
    """Yapısal uç yanıtı → tam deste modeli (tek katmanlı cidar)."""
    fea = fea_block(response)
    if fea.get('two_layer'):
        raise TransferInputError(
            'two_layer_not_supported', 'fea.two_layer',
            'the published model is a two-layer thermo-elastic wall with a '
            'smeared-rib channel layer; its element-wise orthotropic stiffness '
            'and temperatures are not published, so the solved model cannot be '
            'written as a deck (the mesh and the result fields are exported)')
    rd = Reader(fea, 'fea')
    nodes, elems, grid = _mesh(rd)

    support = rd.text('meta.cozucu.kuvvet_dengesi.mesnet')
    if support not in SUPPORT_SETS:
        raise TransferInputError('unknown_support', 'fea.meta.cozucu.'
                                 'kuvvet_dengesi.mesnet', repr(support))
    published_mode = rd.text('meta.kisit_duyarliligi.yayimlanan_kip', required=False)
    if published_mode is not None and published_mode != support:
        raise TransferInputError(
            'support_mismatch', 'fea.meta.kisit_duyarliligi.yayimlanan_kip',
            f'{published_mode!r} but the solver reports {support!r}')
    if rd.number('meta.cozucu.yukler.outer_pressure_Pa') != 0.0:
        raise TransferInputError('unsupported_load', 'outer_pressure_Pa',
                                 'an external pressure is not written in v1')

    key, record = resolve(rd.text('scalars.material_key')) or ('HRMA_MATERIAL', None)
    material = Material(
        name=card_name(key, 'HRMA_MATERIAL'),
        E_Pa=rd.number('meta.cozucu.malzeme.E_Pa', positive=True),
        nu=rd.number('meta.cozucu.malzeme.nu', positive=True),
        density_kg_m3=None if record is None else record['density'],
        expansion_1_K=None if record is None else record['thermal_expansion'])

    mesh = _mesh_model(title, nodes, elems, grid, offset_m)
    means, derived = _inner_face_pressures(rd, nodes, grid)
    pressures = [(e, f, float(p)) for (e, f), p in zip(mesh.surfaces[INNER], means)]
    axial, _ = replace(mesh, pressures=pressures).pressure_resultant()
    published = rd.number('meta.cozucu.kuvvet_dengesi.ic_basinc_eksenel_n')
    scale = max(abs(published), abs(axial))
    if abs(axial - published) > limits.PRESSURE_RESULTANT_REL_TOL * scale:
        raise TransferInputError(
            'pressure_resultant_mismatch', 'fea.load_model',
            f'face pressures give {axial:.10g} N axially, the solver applied '
            f'{published:.10g} N; the published load model does not reproduce '
            'the solved load')
    derived.append({'item': 'inner pressure axial resultant', 'unit': 'N',
                    'deck': axial, 'published': published})
    end_force = rd.number('meta.cozucu.kuvvet_dengesi.uc_kuvveti_eksenel_n')
    if end_force > 0.0:
        raise TransferInputError('unsupported_load', 'uc_kuvveti_eksenel_n',
                                 'the end force must point towards -z')
    if end_force < 0.0:
        p_end = end_traction_pressure(nodes, grid[0], -end_force)
        pressures += [(e, f, p_end) for e, f in mesh.surfaces[END_ZMIN]]
        derived.append({'item': 'end force as uniform face traction',
                        'unit': 'Pa', 'deck': p_end, 'published_force_N': end_force})
    model = replace(mesh, kind=STRUCTURAL, material=material,
                    fixed_axial_sets=SUPPORT_SETS[support], pressures=pressures)
    return SourceModel(model, '/api/fea/structural', rd.fields, derived)


def mesh_only_model(response, title, offset_m=None):
    """Yayımlanan ağ, katman kümeleriyle; yük/malzeme/adım YOK."""
    fea = fea_block(response)
    rd = Reader(fea, 'fea')
    nodes, elems, grid = _mesh(rd)
    groups = {}
    row_of_node = np.empty(len(nodes), dtype=np.int64)
    mesh = _mesh_model(title, nodes, elems, grid, offset_m)
    row_of_node[mesh.node_grid] = np.arange(grid.shape[1])[None, :]
    elem_row = row_of_node[mesh.elems].min(axis=1)
    try:
        for layer in rd.get('mesh.layers', required=False) or []:
            name = 'LAYER_' + card_name(layer['role'], 'WALL')
            groups[name] = np.nonzero((elem_row >= int(layer['j0']))
                                      & (elem_row < int(layer['j1'])))[0]
    except (KeyError, TypeError, ValueError):
        raise TransferInputError('invalid_mesh', 'fea.mesh.layers',
                                 'expected {role, j0, j1} records') from None
    if groups and sum(map(len, groups.values())) != len(elems):
        raise TransferInputError('invalid_mesh', 'fea.mesh.layers',
                                 'the layers do not cover every element once')
    return SourceModel(replace(mesh, groups=groups), '/api/fea/structural', rd.fields)


def thermal_model(response, wall_profile, title, offset_m=None):
    """Termal uç yanıtı + gaz profili → geçici ısı iletimi destesi."""
    fea = fea_block(response)
    rd = Reader(fea, 'fea')
    nodes, elems, grid = _mesh(rd)
    outer = rd.text('meta.cozucu.sinir_kosullari.dis_yuzey')
    if not outer.lower().startswith(ADIABATIC_PREFIXES):
        raise TransferInputError(
            'outer_ambient_not_supported', 'fea.meta.cozucu.sinir_kosullari.'
            'dis_yuzey', 'only an adiabatic outer surface is written in v1')
    if not rd.text('meta.cozucu.sicakliga_bagli_ozellikler').startswith(
            CONSTANT_PREFIXES):
        raise TransferInputError(
            'temperature_dependent_not_supported', 'fea.meta.cozucu.'
            'sicakliga_bagli_ozellikler', 'v1 writes constant properties only')
    x, h_g, t_rec, wp_fields = _wall_profile(wall_profile)
    peak = rd.number('meta.girdiler.h_profili.tepe_h_g_W_m2K', positive=True)
    count = rd.number('meta.girdiler.h_profili.nokta_sayisi', positive=True)
    if count != h_g.size or peak != float(np.max(h_g)):
        raise TransferInputError(
            'wall_profile_mismatch', 'wall_profile',
            'this gas-side profile is not the one the thermal run consumed')

    times = rd.series('history.times_s')
    steps = np.diff(times)
    if times.size < 2 or times[0] != 0.0 or times[-1] <= 0.0:
        raise TransferInputError('invalid_field', 'fea.history.times_s',
                                 'expected a series starting at 0')
    dt = float(times[-1] / steps.size)
    if np.max(np.abs(steps - dt)) > limits.TIME_STEP_UNIFORMITY_REL_TOL * times[-1]:
        raise TransferInputError('non_uniform_time_step', 'fea.history.times_s',
                                 'the solver step is not constant')
    key, _ = resolve(rd.text('scalars.material_key')) or ('HRMA_THERMAL_MATERIAL', None)
    material = Material(
        name=card_name(key, 'HRMA_THERMAL_MATERIAL'),
        density_kg_m3=rd.number('scalars.density_kg_m3', positive=True),
        conductivity_W_mK=rd.number('scalars.thermal_conductivity_W_mK', positive=True),
        specific_heat_J_kgK=rd.number('scalars.specific_heat_J_kgK', positive=True))
    step = ThermalStep(dt, int(steps.size),
                       rd.number('scalars.ambient_temperature_K', positive=True))
    # HRMA ayrıklaştırması: h ve T_gaz kenar ORTA noktasında, istasyonlar
    # arası doğrusal (thermal_axisym.ConvectionBC / bridge np.interp).
    mesh = _mesh_model(title, nodes, elems, grid, offset_m)
    films = []
    for elem, face in mesh.surfaces[INNER]:
        a, b = mesh.face_nodes(elem, face)
        z_mid = 0.5 * (nodes[a, 0] + nodes[b, 0])
        films.append((elem, face, float(np.interp(z_mid, x, t_rec)),
                      float(np.interp(z_mid, x, h_g))))
    model = replace(mesh, kind=THERMAL, material=material, thermal_step=step,
                    films=films)
    return SourceModel(model, '/api/fea/thermal', rd.fields + wp_fields)


# ---------------------------------------------------------------------------
def _mesh_model(title, nodes, elems, grid, offset_m):
    """Yalnız ağ taşıyan model; yük ve adım ``replace`` ile eklenir."""
    return AxisymModel(
        kind=MESH_ONLY, title=title, nodes_zr_m=nodes, elems=elems,
        node_grid=grid, z_offset_m=0.0 if offset_m is None else float(offset_m),
        frame='hrma_analysis' if offset_m is None else 'cad')


def _mesh(rd):
    if rd.get('mesh.coordinate_units') != 'm':
        raise TransferInputError('unexpected_unit', 'fea.mesh.coordinate_units',
                                 'metres expected')
    try:
        nodes = np.asarray(rd.get('mesh.nodes'), dtype=float)
        elems = np.asarray(rd.get('mesh.elems'), dtype=np.int64)
        grid = np.asarray(rd.get('mesh.node_index_grid'), dtype=np.int64)
    except (TypeError, ValueError, OverflowError):
        raise TransferInputError('invalid_mesh', 'fea.mesh',
                                 'not a rectangular numeric table') from None
    if nodes.ndim != 2 or elems.ndim != 2 or grid.ndim != 2:
        raise TransferInputError('invalid_mesh', 'fea.mesh', 'wrong table shape')
    return nodes, elems, grid


def _wall_profile(response):
    block = response.get('wall_profile') if isinstance(response, dict) else None
    rd = Reader(block if isinstance(block, dict) else response, 'wall_profile')
    x = np.array([units.to_si(v, 'mm') for v in rd.series('x_mm')])
    h_g, t_rec = rd.series('h_g'), rd.series('T_recovery')
    if x.size < 2 or np.any(np.diff(x) <= 0) or not x.size == h_g.size == t_rec.size:
        raise TransferInputError('invalid_field', 'wall_profile',
                                 'x_mm must increase and match h_g / T_recovery')
    return x, h_g, t_rec, rd.fields


def _edge_means(nodes, ids, z_cuts, pressure):
    """Kenar başına ∫ p r ds / ∫ r ds (çözücünün Gauss kuralı)."""
    from hrma.fea.structural_axisym import KENAR_GAUSS_W, KENAR_GAUSS_XI
    means = []
    for a, b in zip(ids[:-1], ids[1:]):
        (z1, r1), (z2, r2) = nodes[a], nodes[b]
        cuts = sorted({0.0, 1.0} | {
            (zc - z1) / (z2 - z1) for zc in z_cuts
            if z2 != z1 and 0.0 < (zc - z1) / (z2 - z1) < 1.0})
        num = 0.0
        for lo, hi in zip(cuts[:-1], cuts[1:]):
            for xi0, w in zip(KENAR_GAUSS_XI, KENAR_GAUSS_W):
                xi = lo + (hi - lo) * xi0
                r = r1 + xi * (r2 - r1)
                num += (hi - lo) * w * pressure(z1 + xi * (z2 - z1), r) * r
        means.append(num / (0.5 * (r1 + r2)))
    return np.asarray(means)


def _inner_face_pressures(rd, nodes, grid):
    """İç yüzey kenarlarının alan ağırlıklı ortalama basıncı [Pa].

    p̄ = ∫ p r ds / ∫ r ds. Düz kenarda normal sabit olduğundan p̄, kenarın
    HEM eksenel HEM radyal bileşkesini çözücünün integraliyle aynı tutar
    (yalnız iki düğüme dağılımı O(Δs) değişir).
    """
    # Yükün tek kaynağı çözücüdür: kural ve dağılım adları oradan ithal edilir.
    from hrma.fea.bridge import (YUK_DAGILIMI_IZANTROPIK,
                                 YUK_DAGILIMI_SABIT_GERI_DONUS)
    from hrma.flow.quasi1d import isentropic_ratios, mach_from_area_ratio

    distribution = rd.text('load_model.distribution')
    p_c = rd.number('load_model.p_c_pa', positive=True)
    ids = grid[:, 0]
    # V310/H6: ağ çizilen nozul gövdesiyse p(z) gaz konturundan okunur ve
    # oturma konisinde kat sayılıdır; işlev köprünün kendisidir.
    housing = rd.get('load_model.housing_load', required=False)
    if housing is not None:
        from hrma.fea.bridge import load_function
        if distribution not in (YUK_DAGILIMI_IZANTROPIK,
                                YUK_DAGILIMI_SABIT_GERI_DONUS):
            raise TransferInputError('unsupported_load', 'fea.load_model.distribution',
                                     repr(distribution))
        cut_list = rd.series('load_model.housing_load.cuts_m')
        for name in ('gas_z_m', 'gas_r_m'):
            rd.series(f'load_model.housing_load.{name}')
        for name in ('blend_m', 'seat_end_m', 'seat_factor'):
            rd.number(f'load_model.housing_load.{name}')
        load = load_function(rd.get('load_model'))
        return _edge_means(nodes, ids, cut_list,
                           lambda z, r: float(load(np.array([z]), np.array([r]))[0])), [{
            'item': 'inner pressure per element face', 'unit': 'Pa',
            'rule': 'edge mean of p(z) read at the gas radius; seat cone times '
                    'load_model.housing_load.seat_factor, no pressure on the '
                    'joint taper (solver Gauss rule, split at cuts_m)'}]
    if distribution == YUK_DAGILIMI_SABIT_GERI_DONUS:
        return np.full(len(ids) - 1, p_c), [
            {'item': 'inner pressure', 'rule': 'uniform P_c (published fallback)'}]
    if distribution != YUK_DAGILIMI_IZANTROPIK:
        raise TransferInputError('unsupported_load', 'fea.load_model.distribution',
                                 repr(distribution))
    gamma = rd.number('load_model.gamma', positive=True)
    r_t = rd.number('load_model.throat_radius_m', positive=True)
    z_t = rd.number('load_model.throat_z_m')
    z_in = rd.number('load_model.inlet_z_m')

    def pressure(z, r):
        if z < z_in:
            return p_c
        try:
            mach = mach_from_area_ratio(max((r / r_t) ** 2, 1.0), gamma,
                                        supersonic=z > z_t)
            return p_c * isentropic_ratios(mach, gamma)[1]
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            raise TransferInputError('invalid_field', 'fea.load_model',
                                     f'isentropic pressure: {exc}') from None

    return _edge_means(nodes, ids, (z_in, z_t), pressure), [{
        'item': 'inner pressure per element face', 'unit': 'Pa',
        'rule': 'edge mean of the published isentropic p(z): integral(p r ds) / '
                'integral(r ds), solver Gauss rule, split at inlet and throat'}]
