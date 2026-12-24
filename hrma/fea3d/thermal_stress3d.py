"""Isıl gerilme bağı: sıcaklık alanı → termostatik çözüm (tet10; V35).

    ε = ε_mek + ε_ısıl,   ε_ısıl = α (T − T_ref) [1, 1, 1, 0, 0, 0]
    K u = F_mek + F_ısıl,  F_ısıl,a = ∫ B_aᵀ D ε_ısıl dV
    σ = D (B u − ε_ısıl)

K, basınç/kuvvet yükleri, kısıtlar ve MPC eleme statik yolun AYNISIDIR
(``solve3d`` / ``constraints3d``); bu modül yalnız ısıl terimi ekler. T
eleman içinde tet10 şekil fonksiyonlarıyla (tam ikinci derece) yorumlanır ve
rijitlikle aynı 4 Gauss noktasında örneklenir. Kaynak: O. C. Zienkiewicz, R.
L. Taylor, *The Finite Element Method*, 5. bs. Cilt 1 (2000), başlangıç
gerinimi terimi (sayfa doğrulanmadı; kesin çapalar ``tests/fea3d/
test_thermal_stress3d.py``: serbest cisimde düzgün ve DOĞRUSAL sıcaklık
gerilme üretmez, tam tutulu cisimde σ = −EαΔT/(1 − 2ν), Lamé silindiri).

SICAKLIĞIN KAYNAĞI (sırayla, hiçbiri yoksa adlı hata)
------------------------------------------------------
1. ``temperature`` argümanı: ``TemperatureField`` ya da bir ısıl çözüm
   sonucu (``thermal3d``; geçici sonuçta SON an) + ``reference``;
2. ``model.temperature`` (alan + başvuru);
3. modeldeki önceki ``thermal`` adımının kararlı çözümü + ``reference``.
Gerilmesiz başvuru sıcaklığı T_ref UYDURULMAZ: 1 ve 3'te açıkça verilmelidir.
Isıl sonucun ağ imzası modelinkiyle aynı olmalıdır.

KAPSAM (fail-closed)
--------------------
``thermo_static`` adımı; α her kesit malzemesinde olmalı. E, ν, α sıcaklıktan
bağımsızdır (``Material3D`` sözleşmesi) — ``info['declared']``'da yazılır.
Ön yük kesiti ve aralık teması ısıl adımda YOK → ``UnsupportedFeatureError``.
Çok malzemeli arayüzde düğüm gerilmesi iki yanı ortalar (geri kazanımın
bilinen sınırı); hüküm eleman içi gerilmeyle verilmelidir (``verdict3d``).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from hrma.fea3d.constraints3d import (MPC_RESIDUAL_TOL, MPCError,
                                      constraint_rows, eliminate,
                                      rigid_mode_check)
from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       b_matrices, element_dof_map,
                                       shape_functions)
from hrma.fea3d.model import (BodyForceLoad, Model3D, NodalForceLoad,
                              Pretension, PressureLoad, TemperatureField)
from hrma.fea3d.recovery3d import (RECOVERY_METHODS, StressField3D,
                                   element_node_stresses, gauss_stresses,
                                   nodal_average, nodal_ccx, nodal_patch2,
                                   nodal_spr)
from hrma.fea3d.solve3d import (AUTO_METHOD, SOLVER_MAX_DOF, SOLVER_METHODS,
                                SolverError, SolverLimitError,
                                UnsupportedFeatureError, _kisitlar,
                                _rijit_mod_denetimi, assemble_model,
                                load_vector, select_method,
                                solve_linear_system)
from hrma.fea3d.thermal3d import (ThermalResult3D, TransientThermalResult3D,
                                  solve_steady_thermal)

__all__ = ['ThermalStressError', 'ThermoStaticResult3D',
           'thermal_strain_load', 'resolve_temperature',
           'solve_thermo_static', 'recover_thermo_stresses']


class ThermalStressError(SolverError):
    """Isıl gerilme girdisi eksik ya da tutarsız."""


@dataclass
class ThermoStaticResult3D:
    """``displacement`` (N, 3) [m] · ``reaction`` (N, 3) [N] ·
    ``temperature`` (N,) [K] · ``reference`` [K] · ``stress_gauss``
    (E, 4, 6) [Pa] (ısıl gerinim ÇIKARILMIŞ gerçek gerilme) · ``info``."""
    displacement: np.ndarray
    reaction: np.ndarray
    temperature: np.ndarray
    reference: float
    stress_gauss: np.ndarray
    info: dict = field(default_factory=dict)


def _alfa(model):
    anahtar, idx = model.element_materials()
    eksik = [k for k in anahtar if model.materials[k].alpha is None]
    if eksik:
        raise ThermalStressError(f'genleşme katsayısı (alpha) yok: {eksik}')
    return np.array([model.materials[k].alpha for k in anahtar])[idx]


def _isil_gerilme(D_e, alfa, dT):
    """D α ΔT [1,1,1,0,0,0] (E, 6); ``dT`` (E,)."""
    return D_e[:, :, :3].sum(axis=2) * (alfa * dT)[:, None]


def thermal_strain_load(nodes, elems, D_list, mat_idx, alpha, dT) -> np.ndarray:
    """F_a = ∫ B_aᵀ D ε_ısıl dV (3N,). ``alpha`` (E,), ``dT`` (N,) = T − T_ref."""
    nodes = np.asarray(nodes, dtype=float)
    elems = np.asarray(elems, dtype=np.int64)
    X = nodes[elems]
    N, dN = shape_functions(GAUSS4_POINTS)
    D_e = np.asarray(D_list)[mat_idx]
    dTe = np.asarray(dT, dtype=float)[elems]
    fe = np.zeros((elems.shape[0], 30))
    for g in range(4):
        B, detJ, _ = b_matrices(X, dN[g])
        s = _isil_gerilme(D_e, alpha, dTe @ N[g])
        fe += (GAUSS4_WEIGHTS[g] * detJ)[:, None] * np.einsum(
            'eji,ej->ei', B, s)
    return np.bincount(element_dof_map(elems).reshape(-1),
                       weights=fe.reshape(-1), minlength=3 * nodes.shape[0])


def resolve_temperature(model: Model3D, step, temperature=None,
                        reference=None):
    """(``TemperatureField``, künye) — modül belgesindeki sıra."""
    kunye = None
    if temperature is None and model.temperature is not None:
        if reference is not None and float(reference) != \
                model.temperature.reference:
            raise ThermalStressError(
                f'başvuru sıcaklığı çelişkisi: argüman {reference!r} K, model '
                f'{model.temperature.reference!r} K')
        return model.temperature, 'model.temperature'
    if temperature is None:
        onceki = None
        for st in model.steps:
            if st.name == step.name:
                break
            if st.kind == 'thermal':
                onceki = st
        if onceki is None:
            raise ThermalStressError(f'{step.name}: sıcaklık alanı yok (ne '
                                     'argüman ne model ne önceki ısıl adım)')
        temperature = solve_steady_thermal(model, onceki.name)
        kunye = f'kararlı ısıl adım {onceki.name!r}'
    if isinstance(temperature, TemperatureField):
        if reference is not None and float(reference) != temperature.reference:
            raise ThermalStressError('başvuru sıcaklığı hem alanda hem '
                                     'argümanda ve farklı')
        alan = temperature
        kunye = kunye or 'TemperatureField (çağıran)'
    elif isinstance(temperature, (ThermalResult3D, TransientThermalResult3D)):
        imza = temperature.info.get('mesh_signature')
        if imza != model.mesh_signature_computed:
            raise ThermalStressError(
                f'ısıl sonuç başka bir ağın imzasını taşıyor ({imza} ≠ '
                f'{model.mesh_signature_computed})')
        if reference is None:
            raise ThermalStressError(
                'gerilmesiz başvuru sıcaklığı (reference) verilmedi; '
                'varsayılan değer yok')
        if isinstance(temperature, TransientThermalResult3D):
            T = temperature.final
            kunye = (f"geçici ısıl adım {temperature.info.get('step')!r}, "
                     f't = {float(temperature.times[-1]):g} s')
        else:
            T = temperature.temperature
            kunye = kunye or f"ısıl sonuç {temperature.info.get('step')!r}"
        alan = TemperatureField(T, reference)
    else:
        raise ThermalStressError('temperature bir TemperatureField ya da ısıl '
                                 'çözüm sonucu olmalı')
    if alan.values.shape != (model.n_nodes,):
        raise ThermalStressError('sıcaklık alanı düğüm sayısı uzunluğunda '
                                 'olmalı')
    return alan, kunye


def _kapsam(model, step):
    if step.kind != 'thermo_static':
        raise UnsupportedFeatureError(
            f"{step.name}: {step.kind!r} adımı; bu çözücü 'thermo_static' "
            'ister')
    if step.active_gaps:
        raise UnsupportedFeatureError(f'{step.name}: aralık teması + ısıl '
                                      'gerilme bu sürümde yok')
    for m in model.mpcs:
        if isinstance(m, Pretension):
            raise UnsupportedFeatureError(
                f'{step.name}: {m.name!r} ön yük kesiti + ısıl gerilme bu '
                'sürümde yok')
    for ad in step.active_loads:
        y = model.load(ad)
        if not isinstance(y, (PressureLoad, NodalForceLoad, BodyForceLoad)):
            raise UnsupportedFeatureError(f'{ad}: {type(y).__name__} '
                                          'termostatik adımda yok')


def solve_thermo_static(model: Model3D, step_name=None, temperature=None,
                        reference=None, method=AUTO_METHOD,
                        max_dof=None) -> ThermoStaticResult3D:
    """``thermo_static`` adımı: mekanik yükler + ısıl gerinim.

    ``step_name`` yoksa modeldeki ilk ``thermo_static`` adımı."""
    if not isinstance(model, Model3D):
        raise ThermalStressError('model bir Model3D olmalı')
    if step_name is None:
        aday = [s for s in model.steps if s.kind == 'thermo_static']
        if not aday:
            raise ThermalStressError("modelde 'thermo_static' adımı yok")
        step = aday[0]
    else:
        step = model.step(step_name)
    _kapsam(model, step)
    alfa = _alfa(model)
    istenen, secim = method, None
    if method == AUTO_METHOD:
        method, secim = select_method(model.n_dof, max_dof)
    elif method not in SOLVER_METHODS:
        raise SolverError(f'bilinmeyen yöntem {method!r}')
    tavan = SOLVER_MAX_DOF[method] if max_dof is None else int(max_dof)
    if model.n_dof > tavan:
        raise SolverLimitError(f'model {model.n_dof} DOF — {method} için '
                               f'ölçülmüş tavan {tavan} DOF; ağ sınırı')
    alan, kunye = resolve_temperature(model, step, temperature, reference)
    dT = alan.values - alan.reference
    t0 = time.perf_counter()
    K, D_list, idx = assemble_model(model)
    F_isil = thermal_strain_load(model.nodes, model.elements, D_list, idx,
                                 alfa, dT)
    F = load_vector(model, step) + F_isil
    rows = constraint_rows(model, bos_izin=True)
    sabit, deger = _kisitlar(model, bos_izin=bool(rows.n_rows))
    if rows.n_rows:
        rigid_mode_check(model, sabit, rows)
        T, g, bag, mbilgi = eliminate(model.n_dof, sabit, deger, rows)
        x, bilgi = solve_linear_system((T.T @ K @ T).tocsr(),
                                       T.T @ (F - K @ g), method=method)
        u = T @ x + g
        kal = float(np.max(np.abs(rows.C @ u - rows.b)))
        if not kal <= MPC_RESIDUAL_TOL * max(float(np.max(np.abs(u))), 1e-300):
            raise MPCError(f'kısıt kalıntısı {kal:.3e}')
        mbilgi['constraint_residual_max'] = kal
    else:
        _rijit_mod_denetimi(model, sabit)
        bag = np.setdiff1d(np.arange(model.n_dof), sabit, assume_unique=True)
        u = np.zeros(model.n_dof)
        u[sabit] = deger
        mbilgi = None
        if bag.size:
            Kb = K[bag]
            u[bag], bilgi = solve_linear_system(
                Kb[:, bag], F[bag] - Kb[:, sabit] @ deger, method=method)
        else:
            bilgi = {'method': method, 'residual_rel': 0.0}
    R = np.zeros(model.n_dof)
    R[sabit] = (K @ u - F)[sabit]
    s, _ = gauss_stresses(model.nodes, model.elements, u, D_list, idx)
    s = s - _gauss_isil(model, D_list[idx], alfa, dT, GAUSS4_POINTS)
    bilgi.update({
        'step': step.name, 'method_requested': istenen,
        'method_selection': secim, 'n_dof': model.n_dof,
        'n_free': int(bag.size), 'n_fixed': int(sabit.size), 'mpc': mbilgi,
        'temperature_source': kunye, 'reference_K': alan.reference,
        'temperature_range_K': [float(alan.values.min()),
                                float(alan.values.max())],
        'mesh_signature': model.mesh_signature_computed,
        'declared': ['E, ν, α sıcaklıktan bağımsız (Material3D sözleşmesi)',
                     'küçük şekil değiştirme, doğrusal elastik'],
        'time_total_s': time.perf_counter() - t0})
    return ThermoStaticResult3D(
        displacement=u.reshape(-1, 3), reaction=R.reshape(-1, 3),
        temperature=np.array(alan.values), reference=alan.reference,
        stress_gauss=s, info=bilgi)


def _gauss_isil(model, D_e, alfa, dT, noktalar):
    """D ε_ısıl verilen doğal noktalarda (E, P, 6)."""
    N, _ = shape_functions(noktalar)
    dTe = dT[model.elements]
    return np.stack([_isil_gerilme(D_e, alfa, dTe @ N[p])
                     for p in range(N.shape[0])], axis=1)


def recover_thermo_stresses(model: Model3D, result: ThermoStaticResult3D,
                            method='average', only=None) -> StressField3D:
    """Gauss + düğüm gerilmesi (``recovery3d`` yöntemleri, ısıl gerinim
    çıkarılmış).

    Varsayılan hacim ağırlıklı ORTALAMADIR, mekanik yolun SPR'si değil:
    SPR'nin tek hücreye sıkışan köşe yaması (F2A §A.2b) ısıl gerilmede de
    ölçüldü — Lamé vakasında köşe düğümünde %15, LE11 A noktasında %68 hata;
    ortalama aynı ağlarda %0,5 ve %4,7 (OLCUT.md S4, S6)."""
    from hrma.fea3d.elements_tet10 import NODE_NATURAL_COORDS
    if method not in RECOVERY_METHODS:
        raise ValueError(f'bilinmeyen geri kazanım yöntemi {method!r}')
    if result.info.get('mesh_signature') != model.mesh_signature_computed:
        raise ThermalStressError('sonuç bu modelin ağına ait değil')
    _, D_list, idx = _malzeme(model)
    alfa = _alfa(model)
    dT = result.temperature - result.reference
    X, E = model.nodes, model.elements
    _, xg = gauss_stresses(X, E, result.displacement, D_list, idx)
    s_en = element_node_stresses(X, E, result.displacement, D_list, idx) - \
        _gauss_isil(model, D_list[idx], alfa, dT, NODE_NATURAL_COORDS)
    s_ort = nodal_average(X, E, s_en)
    if method == 'average':
        return StressField3D(result.stress_gauss, xg, s_ort,
                             {'method': 'average', 'weights': 'volume',
                              'thermal_strain_removed': True})
    if method == 'ccx':
        return StressField3D(
            result.stress_gauss, xg, nodal_ccx(X.shape[0], E,
                                               result.stress_gauss),
            {'method': 'ccx', 'weights': 'none',
             'thermal_strain_removed': True})
    if method == 'patch2':
        s2, meta = nodal_patch2(X, E, result.stress_gauss, xg, s_ort, only)
        meta['thermal_strain_removed'] = True
        return StressField3D(result.stress_gauss, xg, s2, meta)
    s_spr, meta = nodal_spr(X, E, result.stress_gauss, xg, s_ort)
    meta['thermal_strain_removed'] = True
    return StressField3D(result.stress_gauss, xg, s_spr, meta)


def _malzeme(model):
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    anahtar, idx = model.element_materials()
    return anahtar, np.stack([elasticity_matrix(
        model.materials[k].E, model.materials[k].nu) for k in anahtar]), idx
