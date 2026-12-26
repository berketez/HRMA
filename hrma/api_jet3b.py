# -*- coding: utf-8 -*-
"""3B jet ve nozul demeti işleri (Flask Blueprint). Uç öneki: ``/api/plume-jobs``.

Uçlar:
  GET  /api/plume-jobs/capabilities   → çekirdek var mı, düzeyler, sınırlar
  POST /api/plume-jobs/estimate       → hücre, bellek, süre (iş sürecinde ölçülür)
  POST /api/plume-jobs                → 202 {job_id, poll_url, …}
  GET  /api/plume-jobs/<id>           → durum, gerçek sayaç, geçen süre
  POST /api/plume-jobs/<id>/cancel    → süreç öldürülür
  GET  /api/plume-jobs/<id>/result    → sonuç gövdesi
  GET  /api/plume-jobs/<id>/field     → 3B düğüm alanı (ham float32)

MODEL. Nozul + dudak + dış ortam, sürtünmesiz 3B Euler, tek gaz (yerel çekirdek
``hrma_cfd_native.e3``). Tek jet: 60° periyodik dilim (``plume3d.
jet_sector_mesh``). Demet: bu motorun N kopyası bir çember üstünde, 2π/N'lik
periyodik dilim (``plume_mesh.cluster_mesh``), nozulların arasında taban levhası.

YÜRÜYÜŞ. (1) Başlangıç alanı: birinci mertebe kısa yürüyüş ve Newton–Krylov
(çağrısı sınırlı). (2) ZAMAN DOĞRU koşu, minmod (BDF2 + ikili zaman adımı,
çekirdek ``urans3``, A17). Karışım tabakası salınır; yayımlanan alan son
iki pencerenin zaman ortalamasıdır. İki pencere arasında değişen büyüklük
"oturmadı" sayılır ve sayısı verilmez. Zaman adımı sayısı baştan bellidir:
sayaç ve kesir gerçektir.

SÜRE. ``duration`` 'standard' ya da 'long': aynı ağ, adım ve oturma kapısı, 3–4 kat
akış süresi. Verilmezse tek jette 'standard', demette 'long' (:func:`default_duration`). Oturmayan alan iki seçenekte de "ara durum"dur, sayısı verilmez.

KIYAS (24 Ara 2026, G8). Sıvı örnek, deniz seviyesi: hücre boyu burada 2,64; 2B açık
çözücü oturduktan sonra (160–280 D_e/u_e, altı pencere) 2,52–2,59 D_e. A16'nın 3,65'i
(ikinci kapanış) 60–80 penceresindendi: 2B çözüm de o pencerede 3,67 verip sonra 4,0'a
yükseliyor. Adım boyunun yarısı ve kalın dudak sonucu %0,2 oynatmıyor
(SONUC_G8.md §5).

Neden BDF2: CAD'deki ince dudak hücreyi çıkış çapının ~%1'ine indiriyor, açık
şemada tek Δt ona bağlı (A16'nın 31 bin adımı ~5 katına çıkıyordu). Yerel Δt'li
yürüyüş denendi, ilk hücrenin boyu pencereden pencereye %5–20 oynuyordu
(``SONUC_B20.md``).

YAYIMLANMAYANLAR. Taban basıncı (A32: demet 5'te %7,7 salınıyor; yalnız
görüntü) ve yan yük (deneyle karşılaştırılmadı) sayı olarak hiçbir alanda yoktur.

DUDAK KALINLIĞI istemciden alınmaz: motorun CAD planının çıkış düzlemindeki
etten ölçülür (:func:`cad_exit_wall`, karar 23 Ara 2026).
"""

import math
import os
import secrets
import shutil
import tempfile
import threading
import time

from flask import Blueprint, Response, jsonify, request

from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_jet3b = Blueprint('api_jet3b', __name__)

PREFIX = '/api/plume-jobs'
SCHEMA = 'hrma-plume-run/1'

MAX_NOZZLES = 8
#: Komşu nozul eksenleri arası [D_e]. Alt sınır A32'nin kapıdan geçen en sık
#: dizilimi (1,3 D_e); üstü jetlerin ilk hücrede buluşmadığı aralık.
SPACING_RANGE = (1.3, 3.0)
#: Düzey → dilimdeki hücre sayısı (n_core): tek jette 60°'lik, demette 90°'lik
#: yayda. Tek jet kaba düzey A16'nın motor kıyasının düzeyidir.
LEVELS = {'coarse': {'single': 8, 'cluster': 12},
          'medium': {'single': 12, 'cluster': 16}}
SINGLE_SECTOR = 6
#: Çıkış/ortam basıncı üst sınırı. A16'nın yayımlanmış veriyle kıyaslanan en
#: yüksek genleşmesi 10'dur (Love, Mach diski %5,5 farkla).
MAX_EXPANSION = 10.0
#: Adlı ret: ISA işlevlerinin üst sınırı [m].
MAX_ALTITUDE_M = 80000.0
UPSTREAM_DE = 0.4                      # nozul gövdesinin yanındaki hava boyu

#: Başlangıç: birinci mertebe açık adım ve Newton–Krylov kalıntı çağrısı.
FIRST_STEPS = 150
NEWTON_CALLS = 400
CFL = 0.8
#: Şok bandındaki akı, sırayla: iç yineleme takılınca ötekine geçilir. Bandın
#: açılıp kapanması ('hll') hibrit örnekte BDF2'yi durduruyor, 'hllc' durmuyor;
#: sıvı örnekte 26 birimden sonra tersi (23 Ara 2026, SONUC_B20.md).
SHOCK_FLUXES = ('hllc', 'hll')
#: Zaman, D_e/u_e biriminde (çıkış hızıyla bir çapı geçme süresi): (oturma,
#: pencere). Demet dilimi 3–7 kat hücre ister, süresi kısa tutulur.
TIME_STEP = 0.15
#: ``duration``: 'standard' tek jetin, 'long' demetin varsayılanı; 'long' aynı ağ ve
#: adımla 3,3–3,8 kat süre. Oturma kapısı (SETTLED, UNSETTLED_FIELD) ikisinde de aynıdır.
TIMES = {'standard': {'single': (39.0, 25.5), 'cluster': (24.0, 15.0)},
         'long': {'single': (120.0, 90.0), 'cluster': (84.0, 60.0)}}
#: Demet ağının büyüme kapısı. Varsayılan 1,2 / 1,5 n_core 24 içindir; A32'nin
#: çözdüğü n_core 12 ağı da onu geçmiyor (denetimsiz koşulmuştu). Ölçülen: üç
#: örnekte en çok 1,29 / 1,68. En-boy sınırı 12 × (çekirdek / dudak hücresi)
#: (A32 ``_lip_limits``in kuralı, 10 yerine 12: katı örnek 11,6). Bu düzeyde sonuç zaten "yön gösterici"dir.
CLUSTER_GATE = {'growth': 1.35, 'growth_cross': 1.75}
CHUNK_STEPS = 10
#: İç ölçüt: her denklemde 5 kat düşüş. Daha sıkısı sınırlayıcının kırık
#: noktasında takılıyor.
INNER = {'drop': 0.7, 'truncation_factor': 0.0, 'max_iterations': 10}
#: Takılınca atılan açık (RK2, tek Δt, CFL 0,7: A16'nın yürüyüşü) adım sayısı.
EXPLICIT_STEPS = 100
MAX_RESTARTS = 60
#: Zaman adımı başına kalıntı çağrısı (süre tahmini; SONUC_B20.md "Süre").
CALLS_PER_STEP = 9.0

#: İki pencere arası değişim; aşan büyüklüğün sayısı yayımlanmaz (KABUL J12).
SETTLED = 0.02
#: Herhangi bir büyüklük bundan çok değiştiyse alan bütünüyle ara durumdur:
#: tek başına durgun görünen büyüklüğün de sayısı verilmez.
UNSETTLED_FIELD = 0.10
MASS_BALANCE_LIMIT = 0.01              # A16 P8
PRESSURE_PROMINENCE = 0.05             # A16 ``shock_cells`` varsayılanı

TIME_LIMIT_S = {'standard': 3600.0, 'long': 14400.0}
ESTIMATE_LIMIT_S = 120.0
MEMORY_LIMIT_BYTES = 6 * 1024 ** 3
MAX_RUNNING = 1
MAX_FINISHED = 4
JOB_THREADS = 2
CANCEL_GRACE_S = 1.0
PROGRESS_INTERVAL_S = 0.3
#: Hücre başına bellek [bayt] ve taban [bayt]; tepe ayak izinden ölçüldü
#: (docs/scofield/raw/OH/V310/bagla-jet3b/SONUC_B20.md, "Bellek").
#: 26 736 hücre 338 MB, 103 374 hücre 1038 MB (hibrit örnek, 1 ve 3 nozul).
BYTES_PER_CELL = 9200.0
BYTES_BASE = 9.0e7


class Refused(ValueError):
    """Girdi ya da ortam nedeniyle koşu yok. ``code`` makine adı."""

    def __init__(self, code, message, field=None):
        super().__init__(message)
        self.code, self.field = code, field


# ---------------------------------------------------------------------------
# Girdi
# ---------------------------------------------------------------------------
def cad_exit_wall(results, motor_type):
    """CAD planının çıkış düzlemindeki et kalınlığı [m] → (değer, parça adı).

    Planın dönel parçaları içinde eksende en ileride biten nozul gövdesinin
    çıkış alnı okunur: dış yarıçap − iç yarıçap. Değer uydurulmaz.
    """
    from hrma.export.motor_assembly import AssemblyPlanError, build_plan
    from hrma.ui_analiz import polygon_parts
    if not isinstance(results, dict):
        raise Refused('missing_input', "'motor.results' is required: the lip "
                      'thickness is read from the CAD plan of this motor.',
                      'motor')
    try:
        parts = polygon_parts(build_plan(results, motor_type)['parts'])
    except AssemblyPlanError as exc:
        raise Refused('cad_plan_rejected', str(exc), 'motor') from exc
    parts = [p for p in parts if 'nozzle' in str(p.get('role'))]
    best = None
    for part in parts:
        profile = part['geometry']['profile_rz_mm']
        end = max(q[0] for q in profile)
        face = [q[1] for q in profile if abs(q[0] - end) < 1.0e-6]
        if len(face) > 1 and (best is None or end > best[0]):
            best = (end, min(face), max(face), part['name'])
    if best is None or not best[2] > best[1] > 0.0:
        raise Refused('cad_exit_wall_missing', 'The CAD plan of this motor has '
                      'no nozzle exit face, so the lip thickness is unknown.',
                      'motor')
    return {'thickness_m': (best[2] - best[1]) * 1e-3,
            'inner_radius_m': best[1] * 1e-3, 'part': best[3]}


def _number(body, key, low, high, *, required=True, integer=False):
    raw = body.get(key)
    if raw is None or raw == '':
        if required:
            raise Refused('missing_input', f"'{key}' is required.", key)
        return None
    try:
        if isinstance(raw, bool):
            raise ValueError
        value = float(raw)
    except (TypeError, ValueError):
        raise Refused('invalid_input', f"'{key}' must be a number.",
                      key) from None
    if not (math.isfinite(value) and low <= value <= high):
        raise Refused('invalid_input', f"'{key}' = {value:g} is outside "
                      f'[{low:g}, {high:g}].', key)
    if integer:
        if value != int(value):
            raise Refused('invalid_input', f"'{key}' must be a whole number.",
                          key)
        return int(value)
    return value


def altitude_of_pressure(pressure):
    """ISA'da bu basıncın irtifası [m]; deniz seviyesinin üstünde basınçta 0."""
    from hrma.constants import isa_pressure_geometric
    low, high = 0.0, MAX_ALTITUDE_M
    if pressure >= isa_pressure_geometric(low):
        return low
    for _ in range(60):
        mid = 0.5 * (low + high)
        low, high = ((mid, high) if isa_pressure_geometric(mid) > pressure
                     else (low, mid))
    return 0.5 * (low + high)


def default_duration(n_nozzle):
    """Süre verilmediyse: tek jet 'standard', demet 'long' (karar 24 Ara 2026).

    Ölçü (G8, U3): üç nozullu demet denenen iki motorda da olağan sürede oturmadı.
    """
    return 'long' if n_nozzle > 1 else 'standard'


def read_request(body, lip):
    """Gövde + CAD dudağı → koşunun tek girdisi.

    ``body``: ``/api/cfd/nozzle`` gövdesinin gaz ve kontur alanları (aynı adlar)
    + ``n_nozzle``, ``spacing_over_de``, ``level``, ``altitude_m`` ya da
    ``ambient_pressure_pa``.
    """
    from hrma import constants as hc
    from hrma.cfd3d import plume3d, run3d
    from hrma.flow.separation import schmucker_pressure_ratio
    if not isinstance(body, dict):
        raise Refused('invalid_input', "'request' must be an object.", 'request')
    try:
        base = run3d.read_request({k: body.get(k) for k in (
            'nozzle_contour', 'P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK')})
    except run3d.RunRefused as exc:
        raise Refused(exc.code, str(exc), exc.field) from exc
    gas, contour = base['gas'], base['contour']
    level = body.get('level', 'coarse')
    if level not in LEVELS:
        raise Refused('invalid_input', f"'level' must be one of {list(LEVELS)}.",
                      'level')
    count = _number(body, 'n_nozzle', 1, MAX_NOZZLES, integer=True)
    duration = body.get('duration', default_duration(count))
    if duration not in TIMES:
        raise Refused('invalid_input', "'duration' must be one of "
                      f'{list(TIMES)}.', 'duration')
    exit_radius = float(contour[-1, 1])
    thickness = float(lip['thickness_m'])
    if abs(lip['inner_radius_m'] / exit_radius - 1.0) > 0.01:
        raise Refused('cad_exit_mismatch', 'The exit radius of the CAD nozzle '
                      f"({lip['inner_radius_m'] * 1e3:.2f} mm) and of the flow "
                      f'contour ({exit_radius * 1e3:.2f} mm) differ.', 'motor')
    spacing = None
    if count > 1:
        spacing = _number(body, 'spacing_over_de', *SPACING_RANGE)
        need = 1.0 + thickness / exit_radius
        if spacing <= need:
            raise Refused('nozzles_overlap', f'At {spacing:g} exit diameters '
                          'the nozzle walls touch; this motor needs more than '
                          f'{need:.3f}.', 'spacing_over_de')
    altitude = _number(body, 'altitude_m', 0.0, MAX_ALTITUDE_M, required=False)
    given = _number(body, 'ambient_pressure_pa', 1.0, 1.0e8, required=False)
    if (altitude is None) == (given is None):
        raise Refused('missing_input', "Give either 'altitude_m' or "
                      "'ambient_pressure_pa', not both.", 'altitude_m')
    pressure = (hc.isa_pressure_geometric(altitude) if given is None else given)
    place = altitude if given is None else altitude_of_pressure(given)
    air = hc.isa_temperature_geometric(place)
    density = pressure / (hc.R_STAR_ICAO / hc.M_AIR * air)
    p_exit = run3d.exit_pressure(contour, gas)
    mach_exit = float(run3d._station_mach(contour, gas['gamma'])[-1])
    ratio = p_exit / pressure
    if ratio > MAX_EXPANSION:
        raise Refused('expansion_beyond_checked', f'The exit pressure is '
                      f'{ratio:.1f} times the ambient pressure. The jet solver '
                      f'was compared with measurements up to {MAX_EXPANSION:g}.',
                      'altitude_m' if given is None else 'ambient_pressure_pa')
    try:
        mach_j, d_j = plume3d.fully_expanded(gas['P0'] / pressure, mach_exit,
                                             gas['gamma'])
    except plume3d.PlumeError as exc:
        raise Refused('subsonic_jet', 'At this ambient pressure the jet is not '
                      'supersonic; there is no shock cell.',
                      'altitude_m' if given is None
                      else 'ambient_pressure_pa') from exc
    return {
        'contour': contour, 'gas': gas, 'level': level, 'duration': duration,
        'n_nozzle': count,
        'spacing_over_de': spacing, 'lip_thickness_m': thickness,
        'lip_part': lip['part'], 'exit_diameter_m': 2.0 * exit_radius,
        'altitude_m': altitude, 'ambient_pressure_pa': float(pressure),
        'air_temperature_k': float(air),
        # Tek gaz: hava, basıncı ve yoğunluğu doğru olacak sıcaklıkla verilir.
        'ambient_model_temperature_k': float(pressure / (density * gas['R'])),
        'exit_pressure_pa': float(p_exit), 'exit_mach': mach_exit,
        'expansion_ratio': float(ratio), 'jet_mach': float(mach_j),
        'jet_diameter_over_de': float(d_j),
        'prandtl_pack_cell_over_de': float(
            plume3d.PRANDTL_PACK * d_j * math.sqrt(mach_j ** 2 - 1.0)),
        'separation_ratio': float(schmucker_pressure_ratio(mach_exit)),
    }


# ---------------------------------------------------------------------------
# Ağ ve başlangıç
# ---------------------------------------------------------------------------
def domain(case):
    """Kutunun boyları [D_e]: jet boyu ilk hücreyi, yarıçap jet sınırını alır."""
    cell, width = case['prandtl_pack_cell_over_de'], case['jet_diameter_over_de']
    single = case['n_nozzle'] == 1
    length = min(max(1.8 * cell, 3.5 if single else 3.0), 9.0)
    return {'jet_length': length, 'far': max(3.5, 2.0 * width + 1.5)}


def build_mesh(case):
    from hrma.cfd3d import plume3d, plume_mesh
    from hrma.cfd3d.mesh3d import MeshError
    size, n = domain(case), LEVELS[case['level']]
    common = {'lip_thickness': case['lip_thickness_m'],
              'jet_length': size['jet_length'], 'upstream': UPSTREAM_DE}
    try:
        if case['n_nozzle'] == 1:
            mesh = plume3d.jet_sector_mesh(
                case['contour'], sector=SINGLE_SECTOR, n_core=n['single'],
                far_radius=size['far'], **common)
        else:
            ring = 0.5 * case['spacing_over_de'] / math.sin(
                math.pi / case['n_nozzle'])
            mesh = plume_mesh.cluster_mesh(
                case['contour'], case['n_nozzle'],
                spacing=case['spacing_over_de'], n_core=n['cluster'],
                far_radius=ring + size['far'], periodic=True, base_plate=True,
                # ince dudak eksen hücresini de inceltmesin (hücre ~1,6 kat)
                h_jet=0.5 * math.pi * case['exit_diameter_m'] / n['cluster'],
                limits=dict(CLUSTER_GATE, aspect=12.0 * max(1.0, (
                    0.5 * math.pi * case['exit_diameter_m'] / n['cluster'])
                    / case['lip_thickness_m'])), **common)
    except (MeshError, plume3d.PlumeError) as exc:
        raise Refused('mesh_refused', str(exc)) from exc
    gas = case['gas']
    return plume3d.set_conditions(
        mesh, gamma=gas['gamma'], R=gas['R'], p0=gas['P0'], T0=gas['T0'],
        p_ambient=case['ambient_pressure_pa'],
        T_ambient=case['ambient_model_temperature_k'])


def _sectors(case):
    return SINGLE_SECTOR if case['n_nozzle'] == 1 else case['n_nozzle']


def initial_state(mesh, case):
    """Nozulda 1B izantropik akış, dışarıda durgun hava (yalnız başlangıç)."""
    import numpy as np
    from hrma.cfd3d import plume3d, run3d
    gas, out = case['gas'], []
    shift = float(mesh['meta'].get('ring_radius_m', 0.0))
    rho = case['ambient_pressure_pa'] / (
        gas['R'] * case['ambient_model_temperature_k'])
    for block in mesh['blocks']:
        nodes = block['nodes']
        if block['name'].startswith('nozzle'):
            nodes = nodes - np.array([0.0, shift, 0.0])
            out.append(run3d.initial_state({'blocks': [{'nodes': nodes}]},
                                           case['contour'], gas)[0])
        else:
            one = np.ones(tuple(k - 1 for k in nodes.shape[:3]))
            out.append(plume3d.conserved(
                rho * one, 0.0 * one, 0.0 * one, 0.0 * one,
                case['ambient_pressure_pa'] * one, gas['gamma']))
    return out


def _core(native, mesh, gas, limiter):
    # Açık adımlarda 'hll' şok bandı (A32 ``euler_demet.py``nin ayarı).
    return native.e3.Euler3D(mesh, gamma=gas['gamma'], R=gas['R'],
                             limiter=limiter, shock_band_flux='hll')


def fastest_threads(native, core, state):
    """İş parçacığı sayısı ölçülerek seçilir → (sayı, çağrı başına saniye).

    Sonuç iş parçacığından bit düzeyinde bağımsızdır; dolu makinede iki
    parçacık tek parçacıktan yavaş kalabiliyor (23 Ara 2026: 0,43 ⟷ 0,86
    µs/hücre·çağrı, yük 80).
    """
    from hrma.cfd3d import run3d
    top = run3d.set_threads(native)
    best = None
    for count in sorted({1, top}):
        if hasattr(native, 'set_cfd_threads'):
            native.set_cfd_threads(count)
        steps, started = 4, time.perf_counter()
        core.advance(state, steps, cfl=0.05)
        cost = (time.perf_counter() - started) / (2 * steps)
        if best is None or cost < best[1]:
            best = (count, cost)
    if hasattr(native, 'set_cfd_threads'):
        native.set_cfd_threads(best[0])
    return best


def _kind(case):
    return 'single' if case['n_nozzle'] == 1 else 'cluster'


def times(case):
    """(oturma, pencere) süresi, D_e/u_e."""
    return TIMES[case.get('duration', 'standard')][_kind(case)]


def step_counts(case):
    """(oturma, pencere) zaman adımı sayısı."""
    return tuple(int(round(t / TIME_STEP / CHUNK_STEPS)) * CHUNK_STEPS
                 for t in times(case))


def total_steps(case):
    settle, window = step_counts(case)
    return settle + 2 * window


def expected_calls(case):
    """Süre tahmininin çağrı sayısı."""
    return 2 * FIRST_STEPS + NEWTON_CALLS + CALLS_PER_STEP * total_steps(case)


def exit_time(case):
    """D_e/u_e [s]; u_e 1B çıkış hızı."""
    gas = case['gas']
    t = gas['T0'] / (1.0 + 0.5 * (gas['gamma'] - 1.0) * case['exit_mach'] ** 2)
    return case['exit_diameter_m'] / (
        case['exit_mach'] * math.sqrt(gas['gamma'] * gas['R'] * t))


def _load_native():
    from hrma.cfd3d import run3d
    try:
        return run3d.load_native()
    except run3d.RunRefused as exc:
        raise Refused(exc.code, str(exc), exc.field) from exc


# ---------------------------------------------------------------------------
# Ölçüler
# ---------------------------------------------------------------------------
def axis_line(mesh, prims, gamma):
    """Bir nozulun ekseni: x/D_e (çıkıştan), p [Pa], Mach."""
    import numpy as np
    from hrma.cfd3d import plume3d
    if 'n_nozzle' not in mesh['meta']:
        return plume3d.axis_line(mesh, prims, gamma)
    rows = []
    for block, q in zip(mesh['blocks'], prims):
        if block['name'] in ('nozzle_core_0', 'jet_core_0'):
            n = q.shape[2] // 2
            c = plume3d.cell_centres(block['nodes'])[:, n, n, 0]
            w = q[:, :, n, n]
            rows.append(np.stack([
                (c - mesh['meta']['x_exit_m']) / mesh['meta']['exit_diameter_m'],
                w[4], np.sqrt((w[1:4] ** 2).sum(0) * w[0] / (gamma * w[4]))]))
    a = np.concatenate(rows, axis=1)
    return a[:, np.argsort(a[0])]


def lip_wave_position(case):
    """Dudaktan çıkan ilk dalganın eksene vardığı yer [D_e] (düzgün çıkış akışı).

    Az genleşmişte Mach çizgisi: sin β = 1/M_e. Fazla genleşmişte (p_e < p_a) eğik
    şok: M_e² sin²β = 1 + (γ+1)/(2γ)·(p_a/p_e − 1) (NACA 1135, eğik şok bağıntısı).
    x = ½·cot β. Eksende bundan önceki basınç tepesi nozulun kendi iç dalgasıdır:
    dış havayı görmemiştir.
    """
    g = case['gas']['gamma']
    rise = max(1.0 / case['expansion_ratio'], 1.0)
    sine2 = (1.0 + 0.5 * (g + 1.0) / g * (rise - 1.0)) / case['exit_mach'] ** 2
    return 0.5 * math.sqrt(1.0 / sine2 - 1.0) if sine2 < 1.0 else 0.0


def first_cell(mesh, prims, case):
    """İlk şok ve ilk şok hücresinin boyu, nozul ekseninde [D_e].

    ``shock``: dudak dalgasının eksene vardığı yerden sonraki ilk basınç tepesi,
    ilk şokun eksende kapandığı yer. ``length``: şok hücresinin boyu, ardışık iki
    kapanış arası (``basis`` 'peaks'); ikinci kapanış alanın dışındaysa iki yanındaki
    basınç diplerinin arası ('dips'); ikisi de yoksa ``None``. Tekrar boyudur, bu
    yüzden Prandtl–Pack boyuyla kıyaslanabilir.

    24 Ara 2026'ya dek "boy" diye çıkıştan bir tepeye uzaklık yayımlanıyordu ve tepe
    x > 0,4·L ile seçiliyordu: sıvı örnekte İKİNCİ kapanış (4,09 D_e; boy 2,6),
    uzun koşudaki hibrit demette hiçbir şey seçiliyordu (SONUC_G8.md §5).
    """
    from hrma.cfd3d import plume3d
    x, p, m = axis_line(mesh, prims, case['gas']['gamma'])
    dips, peaks = plume3d.extrema(
        x, p / case['ambient_pressure_pa'], prominence=PRESSURE_PROMINENCE,
        x_max=domain(case)['jet_length'] - 0.4)
    reach = lip_wave_position(case)
    shocks = [q[0] for q in peaks if q[0] > reach]
    out = {'shock': shocks[0] if shocks else None, 'length': None,
           'by_peaks': None, 'by_dips': None, 'dip': None, 'dip_pressure': None,
           'disk': plume3d.mach_disk(x, m)}
    before = [q for q in dips if not shocks or q[0] < shocks[0]]
    if before:
        out['dip'], out['dip_pressure'] = before[-1]
    if shocks:
        after = [q[0] for q in dips if q[0] > shocks[0]]
        if len(shocks) > 1:
            out['by_peaks'] = shocks[1] - shocks[0]
        if before and after:
            out['by_dips'] = after[0] - before[-1][0]
    out['length'] = out['by_peaks'] or out['by_dips']
    return out


def same_basis(measures):
    """Pencereler ve ortalama aynı tanımla okunur: hepsinde tepe varsa tepeden,
    yoksa hepsinde dipten; karışık okuma yayımlanmaz (boş)."""
    for key in ('cell_by_peaks', 'cell_by_dips'):
        if all(q[key] is not None for q in measures):
            for q in measures:
                q['first_cell_length_over_de'] = q[key]
            return key
    for q in measures:
        q['first_cell_length_over_de'] = None
    return None


def lip_pressure(mesh, prims):
    """Dudak alnına komşu hücrelerin alan ağırlıklı ortalama basıncı [Pa]."""
    import numpy as np
    from hrma.cfd3d import mesh3d
    total = area = 0.0
    for patch in mesh['patches']:
        if patch['name'] != 'lip':
            continue
        axis, side = mesh3d.split_face(patch['face'])
        (a0, a1), (b0, b1) = patch['range']
        at = -1 if side > 0 else 0
        nodes = mesh['blocks'][patch['block']]['nodes']
        near = nodes[-2:] if side > 0 else nodes[:2]
        if axis != 0:
            near = nodes
        s = np.linalg.norm(np.take(mesh3d.face_vectors(near)[axis], at,
                                   axis=axis), axis=-1)[a0:a1, b0:b1]
        p = np.take(prims[patch['block']][4], at, axis=axis)[a0:a1, b0:b1]
        total += float((s * p).sum())
        area += float(s.sum())
    return total / area


def _mixture(q, case):
    """Jet payı: toplam entalpi, havada 0, oda gazında 1."""
    gas = case['gas']
    cp = gas['gamma'] * gas['R'] / (gas['gamma'] - 1.0)
    h = (gas['gamma'] / (gas['gamma'] - 1.0) * q[4] / q[0]
         + 0.5 * (q[1:4] ** 2).sum(0))
    cold = cp * case['ambient_model_temperature_k']
    return (h - cold) / (cp * gas['T0'] - cold)


def jet_boundary(mesh, prims, case):
    """Jet sınırı: jet payının 0,5 olduğu en dış yarıçap.

    → [[x/D_e, r/D_e], …], çıkıştan. Tek jette jet ekseninden, demette DEMET
    ekseninden ölçülür (en dıştaki nozulun dışa bakan kenarı).
    """
    import numpy as np
    from hrma.cfd3d.plume3d import cell_centres
    de, x_e = mesh['meta']['exit_diameter_m'], mesh['meta']['x_exit_m']
    single = 'n_nozzle' not in mesh['meta']
    use = (('jet', 'outer') if single else ('jet', 'down'))
    rows = {}
    for block, q in zip(mesh['blocks'], prims):
        if block['name'].split('_')[0] not in use:
            continue
        c, z = cell_centres(block['nodes']), _mixture(q, case)
        radius = np.hypot(c[..., 1], c[..., 2])
        for i in range(c.shape[0]):
            rows.setdefault(i, []).append(np.stack(
                [c[i, ..., 0].ravel(), radius[i].ravel(), z[i].ravel()]))
    out = []
    for i in sorted(rows):
        x, r, z = np.concatenate(rows[i], axis=1)
        hot = z >= 0.5
        if not hot.any():
            continue
        k = int(np.argmax(np.where(hot, r, -1.0)))
        # Aynı ışına en yakın dış komşu: yarıçapı büyük, payı 0,5'in altında.
        beyond = np.flatnonzero((r > r[k]) & ~hot)
        edge, at = float(r[k]), float(x[k])
        if beyond.size:
            j = beyond[int(np.argmin(r[beyond]))]
            f = (z[k] - 0.5) / max(z[k] - z[j], 1e-12)
            edge += float(f * (r[j] - r[k]))
        out.append([(at - x_e) / de, edge / de])
    return out


def merge_position(mesh, prims, case):
    """Komşu jetlerin sınırının buluştuğu yer [D_e] ya da None.

    İki nozul ekseninin tam ortasındaki hücrelerde jet payı 0,5'i geçince.
    """
    import numpy as np
    from hrma.cfd3d.plume3d import cell_centres
    n, meta = case['n_nozzle'], mesh['meta']
    half, ring = math.pi / n, meta['ring_radius_m']
    target = ring * math.cos(half) * np.array([math.cos(half), math.sin(half)])
    near = None
    for block, q in zip(mesh['blocks'], prims):
        if block['name'].split('_')[0] not in ('down', 'jet'):
            continue
        c = cell_centres(block['nodes'])
        for sign in (1.0, -1.0):
            d = np.hypot(c[0, ..., 1] - target[0], c[0, ..., 2]
                         - sign * target[1])
            at = np.unravel_index(int(np.argmin(d)), d.shape)
            if near is None or d[at] < near[0]:
                near = (float(d[at]), c[(slice(None),) + at][:, 0],
                        _mixture(q, case)[(slice(None),) + at])
    _, x, z = near
    hot = np.flatnonzero(z >= 0.5)
    if hot.size == 0:
        return None
    k = int(hot[0])
    at = float(x[k])
    if k:
        f = (0.5 - z[k - 1]) / (z[k] - z[k - 1])
        at = float(x[k - 1] + f * (x[k] - x[k - 1]))
    return (at - meta['x_exit_m']) / meta['exit_diameter_m']


def mass_flows(mesh, core, state):
    """(giriş, çıkış) debisi, bir dilim [kg/s]: şemanın kendi akıları.

    Çıkış düzleminin debisi korunumdan: nozul bloklarındaki birikim girişten
    çıkarılır (A32 ``debiler``).
    """
    from hrma.cfd3d import mesh3d
    rate = core.residual(state)
    rate = rate[0] if isinstance(rate, tuple) else rate
    gain = sum(float((r[0] * mesh3d.cell_volumes(b['nodes'])).sum())
               for b, r in zip(mesh['blocks'], rate)
               if b['name'].startswith('nozzle'))
    inflow = -sum(v['mass'] for k, v in core.patch_fluxes().items()
                  if k.startswith('inlet'))
    return inflow, inflow - gain


def choked_flow(case):
    """1B boğulmuş debi [kg/s] (aynı gaz ve boğaz)."""
    g, R = case['gas']['gamma'], case['gas']['R']
    area = math.pi * float(case['contour'][:, 1].min()) ** 2
    return (case['gas']['P0'] * area / math.sqrt(case['gas']['T0'])
            * math.sqrt(g / R)
            * (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))))


def measure(mesh, prims, case):
    """Bir pencerenin ortalama alanından okunan büyüklükler."""
    cell = first_cell(mesh, prims, case)
    edge = jet_boundary(mesh, prims, case)
    limit = domain(case)['jet_length'] - 0.4
    end = min(max(cell['length'] or 0.0, cell['shock'] or 0.0) or limit, limit)
    inside = [q for q in edge if 0.0 <= q[0] <= end]
    widest = max(inside, key=lambda q: q[1]) if inside else (None, None)
    return {'first_cell_length_over_de': cell['length'],
            'cell_by_peaks': cell['by_peaks'], 'cell_by_dips': cell['by_dips'],
            'first_shock_over_de': cell['shock'],
            'axis_minimum_over_de': cell['dip'],
            'axis_minimum_over_ambient': cell['dip_pressure'],
            'mach_disk_over_de': cell['disk'],
            'jet_boundary_radius_over_de': widest[1],
            'jet_boundary_at_over_de': widest[0],
            'lip_pressure_pa': lip_pressure(mesh, prims),
            'jets_merge_over_de': (merge_position(mesh, prims, case)
                                   if case['n_nozzle'] > 1 else None),
            }, edge


#: Sayısı ekrana çıkan büyüklükler: iki pencere arası değişimi denetlenir.
#: Konumlar için ölçek ilk hücrenin boyudur (sıfıra yakın konum şişmesin).
QUANTITIES = ('first_cell_length_over_de', 'first_shock_over_de',
              'jet_boundary_radius_over_de',
              'lip_pressure_pa', 'jets_merge_over_de')


def judge(windows, mean, case):
    """Her büyüklük: değer ya da boş + neden, ve iki pencere arası değişim."""
    separated = case['expansion_ratio'] < case['separation_ratio']
    out = {}
    for name in QUANTITIES:
        if name == 'jets_merge_over_de' and case['n_nozzle'] == 1:
            continue
        a, b, value = windows[0][name], windows[1][name], mean[name]
        change = None
        if a is not None and b is not None:
            scale = (abs(value or b) if name != 'jets_merge_over_de'
                     else case['prandtl_pack_cell_over_de'])
            change = abs(a - b) / scale
        reason = None
        if separated:
            reason = 'separation_expected'
        elif value is None or change is None:
            reason = 'not_in_domain'
        elif change > SETTLED:
            reason = 'not_settled'
        out[name] = {'value': None if reason else float(value),
                     'reason': reason, 'window_change_rel': change}
    if any((q['window_change_rel'] or 0.0) > UNSETTLED_FIELD
           for q in out.values()):
        for q in out.values():
            q.update(value=None, reason=q['reason'] or 'not_settled')
    return out


# ---------------------------------------------------------------------------
# İş sürecinin içi
# ---------------------------------------------------------------------------
class _Counter:
    """Çözücünün kendi sayacını iş ilerlemesine çevirir (seyrek yazar)."""

    def __init__(self, progress):
        self._progress, self._last = progress, 0.0

    def __call__(self, stage, done, total, detail=None):
        now = time.monotonic()
        if self._progress is None or (
                done != total and now - self._last < PROGRESS_INTERVAL_S):
            return
        self._last = now
        self._progress(stage, int(done), total, detail)


class _TimeMarch:
    """BDF2 adımı + takılınca ucuz yeniden başlatma.

    İç yineleme bir adımı kapatamazsa zaman geçmişi bırakılır: açık, tek
    Δt'li RK2 adımlarıyla geçilir ve Δt 2'şer katla ``dt``'ye çıkarılır (BDF2'nin izin
    verdiği büyüme 1+√2), şok bandı akısı değişir. Alan korunumlu kalır; o adımların zaman mertebesi
    1'dir. Sayısı sonuçta yazılır. ``unsteady.run``ın 16'ya kadar bölmesi burada
    pahalıydı: tek takılma ~50 s tuttu.
    """

    def __init__(self, native, mesh, gas, explicit, state, dt):
        self.explicit, self.dt = explicit, dt
        self.cores = [native.urans3.Urans3D(
            mesh, gamma=gas['gamma'], R=gas['R'], limiter='minmod',
            shock_band_flux=flux) for flux in SHOCK_FLUXES]
        self.core = self.cores[0]
        self.core.start(state)
        self.restarts, self.calls = 0, 0
        self.level = 3                         # Δt = dt / 2**level

    def _restart(self, reason):
        self.restarts += 1
        if self.restarts > MAX_RESTARTS:
            raise Refused('solver_diverged', 'The time-accurate solution kept '
                          f'stopping ({reason}); no result is published.')
        now = self.core.time
        e = self.explicit.advance(self.core.state()['U'], EXPLICIT_STEPS,
                                  cfl=0.7, global_dt=True)
        if not e['steps']:
            raise Refused('solver_diverged', f"The march stopped: {e['reason']}.")
        self.calls += 2 * int(e['steps'])
        self.core = self.cores[self.restarts % len(self.cores)]
        self.core.start(e['U'], time=now + float(e['time']))
        self.level = 3

    def step(self):
        """``dt`` kadar ilerler; dönen, ulaşılan alan."""
        goal = self.core.time + self.dt * (1.0 - 1.0e-9)
        while self.core.time < goal:
            r = self.core.step(self.dt / 2 ** self.level, INNER)
            self.calls += int(r['residual_calls'])
            if r['converged']:
                self.level = max(0, self.level - 1)
            else:
                self._restart(r['reason'])
        return self.core.state()['U']


def solve(native, mesh, case, state, tell):
    """Başlangıç + zaman doğru koşu; dönen: pencere ortalamaları, son alan, iz."""
    import numpy as np
    from hrma.cfd3d.plume3d import primitive
    gas = case['gas']
    first = _core(native, mesh, gas, 'first_order')
    core = _core(native, mesh, gas, 'minmod')
    at = 0
    while at < FIRST_STEPS:
        r = first.advance(state, min(25, FIRST_STEPS - at), cfl=CFL,
                          cfl_start=0.1, ramp_steps=100, step_offset=at)
        if not r['steps'] or not np.isfinite(r['residual']).all():
            raise Refused('solver_diverged', f"The march stopped: {r['reason']}.")
        state, at = r['U'], at + int(r['steps'])
        tell('first_order', at, None, {'residual': float(np.max(r['residual']))})

    def newton(p):
        tell('newton', p['evaluations'], None,
             {'residual': float(p['residual'])})
        return True
    r = first.solve_steady(state, options={
        'tol_residual': 1e-4, 'settle_tol': 1e-4, 'max_steps': 1500,
        'max_residual_calls': NEWTON_CALLS}, progress=newton)
    state = r['U']
    unit = exit_time(case)
    settle, window = step_counts(case)
    march = _TimeMarch(native, mesh, gas, core, state, TIME_STEP * unit)
    sums = [[np.zeros_like(u) for u in state] for _ in range(2)]
    trace, before, change = [], state, None
    for k in range(1, settle + 2 * window + 1):
        state = march.step()
        q = [primitive(u, gas['gamma']) for u in state]
        if k > settle:
            for total, u in zip(sums[0 if k <= settle + window else 1], q):
                total += u
        if k % CHUNK_STEPS == 0:
            change = max(float(np.sqrt(np.mean((a[0] - b[0]) ** 2))
                               / np.sqrt(np.mean(b[0] ** 2)))
                         for a, b in zip(state, before))
            before = state
            if not math.isfinite(change):
                raise Refused('solver_diverged', 'The flow solution became '
                              'non-physical; no result is published.')
            x = first_cell(mesh, q, case)
            trace.append([march.core.time / unit, x['shock'],
                          lip_pressure(mesh, q), change])
        tell('march', k, settle + 2 * window, {'residual': change})
    means = [[t / window for t in total] for total in sums]
    return {'state': state, 'core': core, 'windows': means,
            'mean': [0.5 * (a + b) for a, b in zip(*means)],
            'trace': trace, 'steps': settle + 2 * window,
            'restarts': march.restarts, 'calls_per_step':
                march.calls / (settle + 2 * window), 'time_unit_s': unit}


def case_report(case):
    """Koşunun girdisi, SI birimlerinde (ekran ve rapor için)."""
    keys = ('n_nozzle', 'spacing_over_de', 'level', 'duration', 'altitude_m',
            'ambient_pressure_pa', 'air_temperature_k',
            'ambient_model_temperature_k', 'lip_thickness_m', 'lip_part',
            'exit_diameter_m', 'exit_pressure_pa', 'exit_mach',
            'expansion_ratio', 'separation_ratio', 'jet_mach',
            'jet_diameter_over_de', 'prandtl_pack_cell_over_de')
    out = {k: case[k] for k in keys}
    out.update(chamber_pressure_pa=case['gas']['P0'],
               chamber_temperature_k=case['gas']['T0'],
               gamma=case['gas']['gamma'], gas_constant_j_kgk=case['gas']['R'])
    return out


def run_estimate(request_body, lip, progress=None):
    """İŞ SÜRECİNDE: ağı kurar, birkaç adım koşup çağrı süresini ölçer."""
    from hrma.cfd3d.mesh3d import cell_count
    try:
        case = read_request(request_body, lip)
        native = _load_native()
        started = time.perf_counter()
        mesh = build_mesh(case)
        built = time.perf_counter() - started
        cells = int(cell_count(mesh))
        core = _core(native, mesh, case['gas'], 'minmod')
        threads, cost = fastest_threads(native, core, initial_state(mesh, case))
    except Refused as exc:
        return _refusal(exc)
    calls = expected_calls(case)
    return {'http_status': 200, 'result': {
        'schema': SCHEMA, 'status': 'ok', 'case': case_report(case),
        'cells': cells, 'sectors': _sectors(case), 'steps': total_steps(case),
        'seconds': built + calls * cost, 'seconds_per_evaluation': cost,
        'threads': threads,
        'memory_bytes': BYTES_BASE + BYTES_PER_CELL * cells,
        'basis': ('Cells: the mesh was built. Time: a few steps were run on '
                  'this computer just now and scaled to the full run. Memory: '
                  'measured bytes per cell.')}}


def _refusal(exc):
    missing = exc.code.startswith('native_core')
    return {'http_status': 501 if missing else
            400 if exc.code in ('invalid_input', 'missing_input') else 422,
            'result': {'schema': SCHEMA, 'status': 'rejected',
                       'refused': {'code': exc.code, 'message': str(exc),
                                   'field': exc.field}}}


def run_jet(request_body, lip, field_path=None, source_identity=None,
            progress=None):
    """İŞ SÜRECİNDE: ağ → yürüyüş → ölçüler → alan + kimlik."""
    from hrma.utils import result_identity
    if progress is not None:
        progress('load')
    try:
        result = _run(request_body, lip, field_path, progress)
    except Refused as exc:
        return _refusal(exc)
    result['source_identity'] = source_identity
    result_identity.attach_identity(
        result, 'plume3d', dict(request_body, lip_thickness_m=lip['thickness_m']),
        **({'parent': source_identity} if source_identity else {}))
    return {'http_status': 200, 'result': result}


def _run(request_body, lip, field_path, progress):
    from hrma.cfd3d import run3d
    from hrma.cfd3d.mesh3d import cell_count
    from hrma.cfd3d.plume3d import conserved
    case = read_request(request_body, lip)
    native = _load_native()
    started = time.perf_counter()
    if progress is not None:
        progress('mesh')
    mesh = build_mesh(case)
    state = initial_state(mesh, case)
    built = time.perf_counter()
    threads, _ = fastest_threads(
        native, _core(native, mesh, case['gas'], 'minmod'), state)
    flow = solve(native, mesh, case, state, _Counter(progress))
    solved = time.perf_counter()
    if progress is not None:
        progress('measure')
    windows = [measure(mesh, w, case)[0] for w in flow['windows']]
    mean, edge = measure(mesh, flow['mean'], case)
    basis = same_basis([*windows, mean])
    inflow, outflow = mass_flows(mesh, flow['core'], flow['state'])
    copies = _sectors(case)
    per_nozzle = copies / case['n_nozzle']
    balance = outflow / inflow - 1.0
    balanced = abs(balance) <= MASS_BALANCE_LIMIT
    axis = axis_line(mesh, flow['mean'], case['gas']['gamma'])
    quantities = judge(windows, mean, case)
    if not balanced:
        for q in quantities.values():
            q.update(value=None, reason=q['reason'] or 'mass_not_balanced')
    de = case['exit_diameter_m']
    result = {
        'schema': SCHEMA, 'status': 'ok' if balanced else 'not_balanced',
        'case': case_report(case), 'sectors': copies,
        'quantities': quantities, 'first_cell_basis': basis,
        'positions': {
            k: (mean[k] if quantities['first_cell_length_over_de']['value']
                is not None else None)
            for k in ('axis_minimum_over_de', 'axis_minimum_over_ambient',
                      'mach_disk_over_de')},
        'jet_boundary_at_over_de': mean['jet_boundary_at_over_de'],
        'jet_boundary_over_de': edge if balanced else None,
        'axis': {'x_over_de': list(map(float, axis[0])),
                 'pressure_over_ambient': [
                     float(v) / case['ambient_pressure_pa'] for v in axis[1]],
                 'mach': list(map(float, axis[2]))},
        # Yalnız denetim: taban basıncı ve yan yük SAYI OLARAK YAYIMLANMAZ.
        'withheld': {'base_pressure': 'qualitative_image_only',
                     'side_load': 'not_validated'},
        'mass': {'inlet_kg_s': inflow * per_nozzle,
                 'exit_kg_s': outflow * per_nozzle,
                 'exit_to_inlet_rel': balance, 'limit': MASS_BALANCE_LIMIT,
                 'choked_1d_kg_s': choked_flow(case),
                 'to_choked_1d_rel': inflow * per_nozzle / choked_flow(case)
                 - 1.0},
        'mesh': {'cells': int(cell_count(mesh)), 'blocks': len(mesh['blocks']),
                 'x_exit_m': float(mesh['meta']['x_exit_m']),
                 'ring_radius_m': float(mesh['meta'].get('ring_radius_m', 0.0)),
                 'jet_length_over_de': domain(case)['jet_length'],
                 'wall_contour_m': case['contour'][::3].tolist(),
                 'exit_diameter_m': de},
        # Zaman D_e/u_e biriminde; iz: [zaman, ilk hücre boyu, dudak basıncı,
        # yoğunluğun CHUNK_STEPS adımdaki değişimi].
        'time': {'unit_s': flow['time_unit_s'], 'settle': times(case)[0],
                 'window': times(case)[1], 'steps': flow['steps'],
                 'restarts': flow['restarts'],
                 'calls_per_step': flow['calls_per_step'],
                 'window_limit': SETTLED, 'trace': flow['trace']},
        'confidence': {'level': 'indicative', 'validated_for_hot_gas': False,
                       'base': 'qualitative', 'side_load': 'not_validated'},
        'not_modelled': ['viscosity', 'mixing', 'chemistry', 'condensed_phase',
                         'separation', 'air_as_second_gas'],
        'threads': threads, 'field': None, 'field_reason': None,
        'frame': {'axis': '+x toward nozzle exit', 'origin':
                  'nozzle contour inlet', 'length_unit': 'm'},
    }
    if not balanced:
        result['field_reason'] = 'mass_not_balanced'
    elif field_path:
        state = [conserved(q[0], q[1], q[2], q[3], q[4], case['gas']['gamma'])
                 for q in flow['mean']]
        fields = run3d.node_fields(mesh, state, case['gas'], 360.0 / copies)
        partial = f'{field_path}.part'
        result['field'] = run3d.write_field(partial, mesh, fields)
        os.replace(partial, field_path)
        result['field']['block_names'] = [b['name'] for b in mesh['blocks']]
    result['timing_s'] = {'mesh': built - started, 'solve': solved - built,
                          'measure': time.perf_counter() - solved,
                          'total': time.perf_counter() - started}
    return result


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, process, folder, source_identity):
        self.id = secrets.token_hex(12)
        self.process, self.folder = process, folder
        self.source_identity = source_identity
        self.created = time.monotonic()
        self._field, self._collected = None, False
        self._lock = threading.Lock()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING

    def field(self):
        """Biten işin alanı belleğe alınır, iş dizini silinir."""
        with self._lock:
            if not self._collected and self.finished():
                self._collected = True
                try:
                    with open(os.path.join(self.folder, 'field.bin'),
                              'rb') as handle:
                        self._field = handle.read()
                except OSError:
                    self._field = None
                shutil.rmtree(self.folder, ignore_errors=True)
            return self._field

    def drop(self):
        self.process.cancel()
        shutil.rmtree(self.folder, ignore_errors=True)


_jobs = {}
_jobs_lock = threading.Lock()


class _Busy(RuntimeError):
    pass


def _start(body, lip, source_identity):
    with _jobs_lock:
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[old.id]
            old.drop()
        running = sum(1 for j in _jobs.values() if not j.finished())
        if running >= MAX_RUNNING:
            raise _Busy(running)
        folder = tempfile.mkdtemp(prefix='hrma-jet3b-')
        try:
            process = ProcessJob(
                'hrma.api_jet3b:run_jet',
                {'request_body': body, 'lip': lip,
                 'field_path': os.path.join(folder, 'field.bin'),
                 'source_identity': source_identity},
                timeout_s=TIME_LIMIT_S[body['duration']],
                memory_limit_bytes=MEMORY_LIMIT_BYTES,
                threads=JOB_THREADS, grace_s=CANCEL_GRACE_S)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        job = _Job(process, folder, source_identity)
        _jobs[job.id] = job
    return job


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_plume_job',
                    'message': 'Unknown or expired jet job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    report = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'state': report['state'],
            'elapsed_s': report['elapsed_s'],
            'time_limit_s': report['timeout_s'],
            'progress': report['progress'],
            'peak_memory_bytes': report['peak_memory_bytes'],
            'message': report['message'],
            'source_identity': job.source_identity}


def _error(exc):
    answer = _refusal(exc)
    return jsonify({'status': 'error', 'error': exc.code, 'field': exc.field,
                    'message': str(exc)}), answer['http_status']


def _inputs():
    """Ortak giriş kapısı: süreç açmadan (gövde, dudak, kaynak kimliği)."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise Refused('invalid_input', 'The request body must be an object.')
    inner, motor = body.get('request'), body.get('motor')
    if not isinstance(inner, dict):
        raise Refused('invalid_input', "'request' must be an object.", 'request')
    if not isinstance(motor, dict):
        raise Refused('missing_input', "'motor' is required: the lip thickness "
                      'is read from its CAD plan.', 'motor')
    source = None
    if body.get('source_identity') is not None:
        from hrma.utils import result_identity
        source = result_identity.identity_of(body['source_identity'])
        if source is None:
            raise Refused('invalid_input', 'The motor identity block is '
                          'incomplete or was altered; recalculate the motor.',
                          'source_identity')
    lip = cad_exit_wall(motor.get('results'), motor.get('motor_type'))
    # verilmeyen süre burada yazılır: süre sınırı ve iş aynı değeri okur
    inner = dict(inner, duration=read_request(inner, lip)['duration'])
    return inner, lip, source


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_jet3b.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    """Çekirdek var mı, düzeyler ve girdi sınırları."""
    from hrma import cfd_native
    present = cfd_native.available('cfd')
    return jsonify({
        'status': 'success', 'available': present,
        'code': None if present else 'native_core_missing',
        'levels': LEVELS, 'max_nozzles': MAX_NOZZLES,
        'spacing_range': list(SPACING_RANGE), 'max_expansion': MAX_EXPANSION,
        'max_running': MAX_RUNNING,
        'time_limit_s': TIME_LIMIT_S['standard'],
        'durations': {k: {'time_limit_s': TIME_LIMIT_S[k], 'steps': {
            kind: total_steps({'duration': k, 'n_nozzle': 1 + (kind != 'single')})
            for kind in v}} for k, v in TIMES.items()},
        'memory_limit_bytes': MEMORY_LIMIT_BYTES})


#: Koşan tahmin (en çok bir). Form her değiştiğinde ekran yenisini ister ve
#: eskisinin isteğini bırakır; sunucu eskisini durdurmazsa her biri iki
#: dakikaya kadar bir sunucu iş parçacığı ile bir süreç tutar (sekiz istek
#: bütün uygulamayı yanıtsız bırakır).
_estimate = [None]
_estimate_lock = threading.Lock()


def _take_estimate_slot(process):
    with _estimate_lock:
        older, _estimate[0] = _estimate[0], process
    if older is not None:
        older.cancel()


@api_jet3b.route(PREFIX + '/estimate', methods=['POST'])
def estimate():
    """Gövde ``POST /api/plume-jobs`` ile aynıdır; iş başlatmaz. Yeni istek
    süren tahmini durdurur (o istek 409 alır)."""
    try:
        inner, lip, _ = _inputs()
    except Refused as exc:
        return _error(exc)
    try:
        process = ProcessJob('hrma.api_jet3b:run_estimate',
                             {'request_body': inner, 'lip': lip},
                             timeout_s=ESTIMATE_LIMIT_S,
                             memory_limit_bytes=MEMORY_LIMIT_BYTES,
                             threads=JOB_THREADS)
        _take_estimate_slot(process)
        process.wait(ESTIMATE_LIMIT_S + 10.0)
        answer = process.result()
    except JobProcessError as exc:
        if exc.code == job_process.STATE_CANCELLED:
            return jsonify({'status': 'error', 'error': 'estimate_replaced',
                            'message': ('A newer estimate request replaced '
                                        'this one.')}), 409
        return jsonify({'status': 'error', 'error': exc.code,
                        'message': str(exc)}), 500
    result = answer['result']
    if result['status'] == 'rejected':
        refused = result['refused']
        return jsonify({'status': 'error', 'error': refused['code'],
                        'field': refused['field'],
                        'message': refused['message']}), answer['http_status']
    return jsonify(result)


@api_jet3b.route(PREFIX, methods=['POST'])
def start_job():
    """Gövde: ``{'request': {…}, 'motor': {'motor_type', 'results'},
    'source_identity'}``."""
    try:
        inner, lip, source = _inputs()
    except Refused as exc:
        return _error(exc)
    try:
        job = _start(inner, lip, source)
    except _Busy:
        return jsonify({
            'status': 'error', 'error': 'plume_jobs_busy',
            'max_running': MAX_RUNNING,
            'message': ('A jet run is already in progress. Stop it or wait '
                        'for it.')}), 503
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': exc.code,
                        'message': str(exc)}), 500
    url = f'{PREFIX}/{job.id}'
    return jsonify({'status': 'queued', 'job_id': job.id, 'poll_url': url,
                    'cancel_url': url + '/cancel', 'result_url': url + '/result',
                    'field_url': url + '/field',
                    'time_limit_s': TIME_LIMIT_S[inner['duration']]}), 202


@api_jet3b.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_jet3b.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


@api_jet3b.route(PREFIX + '/<job_id>/result', methods=['GET'])
def job_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='plume_job_running')), 409
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': 'plume_job_' + exc.code,
                        'state': exc.code, 'message': str(exc)}), (
                            409 if exc.code == job_process.STATE_CANCELLED
                            else 500)
    job.field()
    return jsonify(answer['result']), answer['http_status']


@api_jet3b.route(PREFIX + '/<job_id>/field', methods=['GET'])
def job_field(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    data = job.field()
    if not data:
        return jsonify({'status': 'error', 'error': 'field_not_published',
                        'message': ('This run published no field: it is still '
                                    'running, was stopped or did not conserve '
                                    'mass.')}), 404
    return Response(data, mimetype='application/octet-stream',
                    headers={'Cache-Control': 'no-store'})
