# native/liquid/tools/engine_tanks.py — HRMA motorunun itici tanklarında sıvı CFD'si
"""HRMA koşusunun (motor JSON'u) tankları için çalkantı ve boşalma koşuları.

    python engine_tanks.py <motor.json> <çıktı dizini> [<tank>:]<iş> ...

tank: ``ox`` (varsayılan) | ``fuel`` (yalnız sıvı motor).
iş: ``slosh`` | ``slosh_coarse`` | ``slosh_hrma_f1`` | ``drain`` | ``drain_dome`` |
``drain_flight``.

GİRDİLER HRMA'DAN: tank yarıçapı/boyu, doluluk, sıvı yoğunluğu, ṁ(t), sıvı
envanteri; sıvı motorda çıkış çapı da. HRMA'NIN VERMEDİĞİ, BURADA BEYAN EDİLEN:
hibritte çıkış borusu çapı (``DRAIN_DIAMETER``), yanal uyarı, kubbeli seçenekte
2:1 elips dip, sıvı motorda iki besleme hattı yerine tek merkezî çıkış.
"""

from __future__ import annotations

import json
import math
import pathlib
import sys

import numpy as np

import native_path
import tank_geometry as tg
from verification import critical_height, fitted_frequency, two_layer_omega

G0 = 9.80665
#: Çıkış borusu iç çapı [m]. HRMA besleme hattını boyutlandırmıyor
#: (motor.not_modelled.feed_system); 25 mm TASARIM VARSAYIMIDIR.
DRAIN_DIAMETER = 0.025
#: Universal gaz sabiti [J/(mol·K)] ve helyum mol kütlesi [kg/mol] (CODATA/IUPAC).
R_UNIVERSAL, M_HELIUM = 8.314462618, 4.002602e-3
#: N₂O sıvı viskozitesi 20 °C: hrma/data/external_data_fetcher.py
#: _N2O_VISCOSITY_TABLE (NIST). Buhar: kaynak doğrulanmadı (kayan duvarda etkisiz).
MU_L, MU_G = 6.817e-5, 1.5e-5
#: Uçuşta yanma sonundaki eksenel özgül ivme [g]: HRMA uçuş çıktısının
#: (veri/ucus.json) hız serisinden dv/dt/g₀ + 1, t = 7,3–10,3 s aralığında
#: 2,07 → 1,72; ortalaması sabit alınır.
FLIGHT_G = 1.85
#: Yanal uyarı: tank ivmesi genliği [g] ve süresi [f₁ periyodu].
LATERAL_G, LATERAL_PERIODS = 0.05, 3


def _n2o(temp):
    import CoolProp.CoolProp as cp
    f = 'NitrousOxide'
    return {'rho_l': cp.PropsSI('D', 'T', temp, 'Q', 0, f),
            'rho_g': cp.PropsSI('D', 'T', temp, 'Q', 1, f), 'mu_l': MU_L, 'mu_g': MU_G,
            'sigma': cp.PropsSI('I', 'T', temp, 'Q', 0, f)}


def _with_helium(name, temp, pressure, rho_l):
    """Sıvı yoğunluğu HRMA'dan; μ, σ CoolProp (RP-1 için n-dodekan VEKİLİ);
    ullage gazı helyum (HRMA basınçlandırıcısı), sıvı sıcaklığında ideal gaz."""
    import CoolProp.CoolProp as cp
    f = {'lox': 'Oxygen', 'rp1': 'n-Dodecane'}[name]
    return {'rho_l': rho_l, 'rho_g': pressure * M_HELIUM / (R_UNIVERSAL * temp),
            'mu_l': cp.PropsSI('V', 'T', temp, 'Q', 0, f),
            'mu_g': cp.PropsSI('V', 'T', temp, 'P', pressure, 'Helium'),
            'sigma': cp.PropsSI('I', 'T', temp, 'Q', 0, f)}


def tank_data(path, which='ox'):
    doc = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    if 'propellant_tanks' in doc:
        return _liquid_engine_tank(doc, which)
    if which != 'ox':
        raise SystemExit('hibrit motorda yalnız oksitleyici tankı var')
    m = doc['motor']
    s, b = m['oxidizer_tank_slosh'], m['tank_blowdown']
    inv = b['oxidizer_inventory']
    rho = np.array(inv['liquid_density_kg_m3'])
    mass = np.array(inv['liquid_mass_kg'])
    tb, temp = np.array(b['time_s']), np.array(b['tank_temperature_K'])
    return {'label': 'N₂O', 'R': s['tank_diameter_m'] / 2, 'L': s['tank_length_m'],
            'fill': s['fill_height_m'], 'f1': s['slosh']['f1_hz'],
            'm1': s['slosh']['slosh_mass_kg'], 'mass': s['liquid_mass_kg'],
            't': np.array(inv['liquid_mass_time_s']), 'liquid_volume': mass / rho,
            'liquid_mass': mass, 'rho_t': rho, 'tb': tb,
            'mdot': np.array(b['mdot_ox_kg_s']), 'drain_diameter': DRAIN_DIAMETER,
            'fluids': lambda t: _n2o(float(np.interp(t, tb, temp)))}


def _liquid_engine_tank(doc, which):
    tank = doc['propellant_tanks']['oxidizer_tank' if which == 'ox' else 'fuel_tank']
    line = doc['detailed_feed_system']['valve_feedline'][
        'oxidizer_line' if which == 'ox' else 'fuel_line']['line']['inputs']
    s, dim, burn = tank['slosh'], tank['dimensions'], float(doc['burn_time'])
    rho = float(tank['propellant_data']['density'])
    t = np.linspace(0.0, burn, 301)
    mdot = float(line['mass_flow_kg_s'])
    mass = s['liquid_mass_kg'] - mdot * t
    p = float(doc['feed_system']['tank_pressure_bar']) * 1e5
    name, temp = ('lox', 90.19) if which == 'ox' else ('rp1', 293.15)
    return {'label': 'LOX' if which == 'ox' else 'RP-1', 'R': dim['diameter'] / 2000.0,
            'L': dim['length'] / 1000.0, 'fill': s['fill_height'], 'f1': s['f1_hz'],
            'm1': s['slosh_mass_kg'], 'mass': s['liquid_mass_kg'], 't': t,
            'liquid_volume': mass / rho, 'liquid_mass': mass, 'rho_t': np.full_like(t, rho),
            'tb': t, 'mdot': np.full_like(t, mdot),
            'drain_diameter': tank['internal_structures']['outlet_configuration'][
                'diameter'] / 1000.0,
            'fluids': lambda _t: _with_helium(name, temp, p, rho)}


def slosh(native, d, out, nr=24, free_periods=6, name='slosh', drive='two_phase'):
    r, length = d['R'], d['L']
    dx = r / nr
    ny = int(round(length / dx))
    inside = tg.domed_cylinder(r, ny * dx, 0.0)
    grid = tg.build(lambda x, y, z: inside(x - r, y, z), (2 * r, ny * dx, r),
                    (2 * nr, ny, nr), depth=2.0)  # yarım tank, simetri z = 0
    level = grid.level_for_volume(math.pi * r * r * d['fill'])
    fluids = d['fluids'](0.0)
    rho_g, sigma = fluids['rho_g'], fluids['sigma']
    k = 1.8411837813406593 / r
    w_single = math.sqrt(G0 * k * math.tanh(k * level))
    w_two = two_layer_omega(k, level, ny * dx - level, fluids['rho_l'], rho_g)
    period = 1.0 / d['f1']
    t_on = LATERAL_PERIODS * period
    t = np.linspace(0, t_on, 601)
    f_drive = w_two / 2 / math.pi if drive == 'two_phase' else d['f1']
    t = t * d['f1'] / f_drive
    ax = LATERAL_G * G0 * np.sin(2 * math.pi * f_drive * t)
    period = 1.0 / f_drive
    t_on = LATERAL_PERIODS * period
    acc = np.stack([t, -ax, np.full_like(t, -G0), np.zeros_like(t)], 1)  # tank +x ivmesi
    s = tg.make_solver(native, grid, grid.fill_level(level), fluids, acc,
                       {'dt_max': 0.004})
    t_end = (LATERAL_PERIODS + free_periods) * period
    frames, tw, left, right, peak = [], [], [], [], []
    n = int(round(t_end / period * 24))
    for q in range(n + 1):
        s.advance(q * period / 24)
        c = s.c
        lev = (c * (grid.theta > 0)).sum(1) * grid.spacing[1]
        tw.append(s.t)
        left.append(float(lev[0, 0]))
        right.append(float(lev[0, -1]))
        peak.append(float(lev.max()))
        if q % 6 == 0:
            frames.append((s.t, c[0].copy()))
    h = s.history()
    sel = h['t'] > t_on + 0.25 * period
    wm, damp, _ = fitted_frequency(h['t'][sel], h['cg_x'][sel], w_two)
    # HRMA'nın eşdeğer kütle modeli, aynı uyarı: x'' + ω₁² x = −a; F = M(−a) − m₁ x''.
    w1 = 2 * math.pi * d['f1']
    tt = h['t']
    a = -np.interp(tt, t, ax, right=0.0)
    x = v = 0.0
    fm = []
    for i in range(len(tt)):
        dt = h['dt'][i]
        for _ in range(8):
            v += (a[i] - w1 * w1 * x) * dt / 8
            x += v * dt / 8
        fm.append(d['mass'] * a[i] - d['m1'] * (a[i] - w1 * w1 * x))
    fm = np.array(fm)
    np.savez_compressed(out / f'{name}.npz', t=tw, left=left, right=right, ht=tt,
                        fx=h['force_x'], fx_model=fm, cgx=h['cg_x'], cgy=h['cg_y'],
                        ft=[f[0] for f in frames], fc=np.array([f[1] for f in frames]),
                        spacing=grid.spacing, theta=grid.theta[0], level=level)
    free = tt > t_on
    return {'propellant': d['label'], 'cells': grid.shape, 'steps': int(s.steps), 'drive_hz': f_drive, 'rho_g': rho_g, 'sigma': sigma,
            'fill_level': level, 'f_cfd_hz': wm / 2 / math.pi, 'f1_hrma_hz': d['f1'],
            'f_two_phase_hz': w_two / 2 / math.pi, 'f_single_phase_hz': w_single / 2 / math.pi,
            'error_vs_hrma': wm / w1 - 1, 'error_vs_two_phase': wm / w_two - 1,
            'numerical_damping_ratio': damp / w_two,
            'wave_max_m': max(peak) - level, 'headspace_m': ny * dx - level,
            'force_peak_N': float(np.abs(h['force_x']).max()),
            'force_peak_hrma_N': float(np.abs(fm).max()),
            'force_free_peak_N': float(np.abs(h['force_x'][free]).max()),
            'force_free_peak_hrma_N': float(np.abs(fm[free]).max()),
            'cg_shift_max_m': float(np.abs(h['cg_x'] - r).max()),
            'volume_drift': float(np.ptp(h['liquid_volume']) / h['liquid_volume'][0])}


def drain(native, d, out, name='drain', dome=0.0, drain_cells=9, g=G0, after=0.06):
    r, dia = d['R'], d['drain_diameter']
    rd = dia / 2
    nr = int(math.ceil(r / (rd / drain_cells)))
    dx = r / nr
    pipe = int(round(1.5 * dia / dx))
    # Koşu, kritik yüksekliğin 3,5 katından başlar (öncesi durgun boşalmadır).
    q_end = d['mdot'][-1] / d['rho_t'][-1]
    start_level = 3.5 * critical_height(q_end, g)
    # Kubbeli seçenekte toplam hacim korunur: silindir + iki kubbe = π R² L.
    length = d['L'] + 2.0 / 3.0 * dome
    y0 = pipe * dx
    body = tg.domed_cylinder(r, length, dome)
    ny = pipe + int(round(1.75 * start_level / dx)) + int(round(dome / dx))
    grid = tg.build(lambda x, y, z: body(x, y - y0, z) | ((x < rd) & (y < y0 + dome)),
                    (nr * dx, ny * dx, 1.0), (nr, ny, 1), geometry='axisymmetric')
    vol0 = math.pi * r * r * start_level
    pipe_vol = math.pi * rd * rd * y0
    level = grid.level_for_volume(vol0 + pipe_vol)
    # HRMA envanterinde sıvı hacminin vol0'a indiği an → koşunun t = 0'ı. Sıvı
    # motorda yanma bundan önce bitebilir (yedek itici): koşu yine yapılır, son
    # debi sürdürülür ve gaz emmenin yanmadan SONRA olduğu yayımlanır.
    v = d['liquid_volume']
    if v[-1] > vol0:
        t0 = float(d['t'][-1] + (v[-1] - vol0) / q_end)
    else:
        t0 = float(np.interp(-vol0, -v, d['t']))
    fluids = d['fluids'](t0)
    rho_l, rho_g = fluids['rho_l'], fluids['rho_g']
    tq = np.linspace(t0, max(d['tb'][-1], t0 + 1.0), 40)
    rho_t = np.interp(tq, d['t'], d['rho_t'])
    flow = np.interp(tq, d['tb'], d['mdot']) / rho_t
    rr = (np.arange(nr) + 0.5) * dx
    ramp = 0.3  # debi 0'dan bu sürede açılır (başlangıç darbesi dalga üretmesin)
    times = np.concatenate([[0.0], np.maximum(tq - t0, ramp)[0:1], (tq - t0)[1:]])
    vals = np.concatenate([[0.0], flow])
    keep = np.concatenate([[True], np.diff(times) > 0])
    grid.add_opening(1, 0, 'flow', (rr < rd).astype(float)[None, None],
                     vals[keep], times[keep])
    grid.add_opening(1, 1, 'pressure', np.ones((1, 1, nr)), [0.0])
    s = tg.make_solver(native, grid, grid.fill_level(level),
                       fluids, [[0, 0, -g, 0]], {'dt_max': 1e-3})
    # Uzak düzey: düz dipte duvar yakını; kubbede duvar yanı erken kurur, bu
    # yüzden çıkıştan uzak ama ıslak kalan halka.
    wall = slice(int(0.55 * nr), int(0.65 * nr)) if dome else slice(
        int(0.88 * nr), int(0.97 * nr))
    fluid = grid.theta[0] > 0
    rec, frames = [], []
    hit = None
    stop = 1.5 * vol0 / flow.mean()
    q = 0
    while s.t < stop:
        q += 1
        s.advance(q * 0.01)
        c = s.c[0]
        lev = (c * fluid)[pipe:].sum(0) * dx
        h = s.history()
        rate = h['liquid_out_rate'] + h['gas_out_rate']
        gf = h['gas_out_rate'] / np.where(rate > 0, rate, 1.0)
        if hit is None and (gf > 0.01).any():
            i = int(np.argmax(gf > 0.01))
            hit = (float(h['t'][i]), float(h['liquid_volume'][i]))
            stop = min(stop, s.t + after)
        base = float((1 - grid.theta[0])[pipe:, wall].sum(0).mean() * dx) if dome else 0.0
        rec.append((s.t, float(lev[wall].mean()) + base, float(lev[0]), float(gf[-1]),
                    float(h['liquid_volume'][-1])))
        frames.append((s.t, c.copy()))
    rec = np.array(rec)
    res = {'name': name, 'propellant': d['label'], 'cells': grid.shape, 'steps': int(s.steps), 'g_m_s2': g,
           'hrma_time_at_start_s': t0, 'rho_l': rho_l, 'rho_g': rho_g,
           'flow_start_m3_s': float(flow[0]), 'flow_end_m3_s': float(flow[-1]),
           'drain_diameter_m': dia, 'start_level_m': start_level, 'dome_height_m': dome,
           'clip': float(s.clip_total / vol0)}
    if hit:
        v_liq = hit[1] - pipe_vol                 # tankın içinde kalan (boru hariç)
        burnout = float(d['tb'][-1])
        early = v_liq > v[-1]                     # gaz, yanma bitmeden mi emiliyor
        t_i = (float(np.interp(-v_liq, -v, d['t'])) if early  # aynı hacim, aynı an
               else burnout + (v[-1] - v_liq) / q_end)
        qh = float(np.interp(t_i, tq, flow))
        mass_left = (float(np.interp(t_i, d['t'], d['liquid_mass'])) if early
                     else v_liq * rho_l)
        lub = critical_height(qh, g * (1 - rho_g / rho_l))
        res.update(ingestion_cfd_time_s=hit[0], residual_volume_m3=v_liq,
                   level_at_ingestion_m=float(np.interp(hit[0], rec[:, 0], rec[:, 1])),
                   lubin_springer_m=lub, hrma_time_at_ingestion_s=t_i,
                   residual_mass_kg=mass_left,
                   residual_fraction_of_load=mass_left / d['mass'],
                   hrma_burnout_s=burnout, before_burnout=bool(early),
                   hrma_liquid_at_burnout_kg=float(d['liquid_mass'][-1]))
    np.savez_compressed(out / f'{name}.npz', rec=rec, ft=[f[0] for f in frames],
                        fc=np.array([f[1] for f in frames]).astype(np.float32),
                        theta=grid.theta[0], dx=dx, y0=y0, r=r,
                        hit=hit[0] if hit else np.nan)
    return res


def main(argv):
    out = pathlib.Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    native = native_path.load()
    kinds = {'slosh': (slosh, lambda d: {}),
             'slosh_coarse': (slosh, lambda d: {'nr': 16}),
             'slosh_hrma_f1': (slosh, lambda d: {'drive': 'hrma'}),
             'drain': (drain, lambda d: {}),
             'drain_dome': (drain, lambda d: {'dome': d['R'] / 2}),
             'drain_flight': (drain, lambda d: {'g': FLIGHT_G * G0})}
    for job in argv[2:] or ['slosh', 'drain', 'drain_dome']:
        which, _, kind = job.rpartition(':')
        if kind not in kinds:
            raise SystemExit(f'bilinmeyen iş: {job}')
        d = tank_data(argv[0], which or 'ox')
        run, options = kinds[kind]
        name = f'{which or "ox"}_{kind}'
        res = run(native, d, out, name=name, **options(d))
        (out / f'{name}.json').write_text(json.dumps(res, ensure_ascii=False, indent=1,
                                                     default=float), encoding='utf-8')
        print(json.dumps(res, ensure_ascii=False, default=float), flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
