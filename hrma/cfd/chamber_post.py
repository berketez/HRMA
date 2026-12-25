# hrma/cfd — oda içi akış: ölçüler ve ekranın çağıracağı ``solve_chamber`` (CFD-R1)
"""``solve_chamber(yanıt, level) -> alanlar + özet``.

KARIŞIM VERİMİ (istasyon başına, ileri akan kütleyle):
    η = 1 − Σ ṁ_i |Z_i − Z̄| / [2 Z̄ (1 − Z̄) Σ ṁ_i],   Z̄ = Σ ṁ_i Z_i / Σ ṁ_i.
Hiç karışmamış iki akımda (Z = 0 ya da 1; yakıt payı Z̄) toplam 2Z̄(1 − Z̄) olur:
η = 0. Tam karışımda Z_i = Z̄: η = 1. Enjektör soğuk akış deneylerinde kullanılan
Rupe veriminin kendisidir (kütle dengesinden Σṁ(Z̄−Z)₊ = Σṁ(Z−Z̄)₊ eşitliğiyle):
E_m = 1 − Σ(ṁ_i/ṁ)|R − r_i|/{R ya da 1 − R} (Rupe, JPL Prog. Rep. 20-195, 1953 —
metni okunmadı; NASA SP-8089 bu raporu kaynak gösterir).

KARIŞMA BOYU: η'nın hedefe (``MIXING_TARGET``) çıkıp altına bir daha inmediği ilk
istasyon; odada erişilmezse ``None`` ve nedeni.

ENJEKTÖR İÇİ KARIŞMA: 2B halka modeli tek tek delikleri görmez; çarpışan bir çiftin
kendi içindeki karışması çözülmez. Bu yüzden iki uç birlikte verilir: ``separate``
(her halka saf akım; en kötü) ve ``element`` (yüzde motor yanıtının yayımladığı
eleman karışım verimiyle; aynı akış, yalnız giriş Z'si farklı).
"""

from __future__ import annotations

import time

import numpy as np

from hrma.cfd import chamber_core as cc
from hrma.cfd import chamber_grid as cg
from hrma.cfd.cea_table import CeaTableError, of_ratio, table_for
from hrma.cfd.chamber_grid import ChamberInputError
from hrma.cfd.mixture_fraction import solve_mixture_fraction

#: Karışma boyunun hedefi (HRMA seçimi).
MIXING_TARGET = 0.95
#: Isı bölgesi: jet bu kadar delik çapı yol alınca gaz oda sıcaklığına yaklaşır.
#: Çarpışan desende motor yanıtının serbest jet boyu kullanılır; desen vermiyorsa
#: aynı kural (6 d_j) — HRMA seçimi, duyarlılığı raporda ölçüldü.
FREE_JET_DIAMETERS = 6.0
#: "Durgun" hücre: hızı oda ortalama hızının bu payından küçük.
STAGNANT_SHARE = 0.1


def motor_of(response):
    """(motor sözlüğü, tür): ``/calculate`` gövdesi ``motor`` altında taşır."""
    if isinstance(response, dict) and isinstance(response.get('motor'), dict):
        return response['motor'], 'hybrid'
    if isinstance(response, dict) and 'injection_system' in response:
        return response, 'liquid'
    if isinstance(response, dict) and 'port_history' in response:
        return response, 'hybrid'
    raise ChamberInputError('unsupported_motor', 'oda akışı yalnız sıvı ve hibrit motorda çözülür',
                            'chamber flow is solved for liquid and hybrid motors only')


def stations(flow, Z):
    """Yüzden çıkışa her hücre kolonunda ileri kütle, Z̄ ve η."""
    g, w = flow.g, flow.primitives()
    area = 0.5 * (g.face_i[1:] + g.face_i[:-1])
    m = w['rho'] * (w['uz'] * area[..., 0] + w['ur'] * area[..., 1])
    forward, back = np.maximum(m, 0.0), np.maximum(-m, 0.0)
    total = forward.sum(axis=1)
    # Z̄(z): yüzden ve duvardan o istasyona kadar giren kütleden (kesin denge)
    enter, fuel = flow.entering()
    return dict(z=g.z_centers[:, 0], mass=total, back=back.sum(axis=1), mean_Z=fuel / enter,
                efficiency=mixing_efficiency(forward, Z), forward=forward)


def mixing_efficiency(mass, Z):
    """η, son eksen boyunca (yukarıdaki tanım). Tek akım (Z̄ = 0 ya da 1): tanımsız, NaN."""
    mass, Z = np.asarray(mass, float), np.asarray(Z, float)
    total = mass.sum(axis=-1)
    mean = (mass * Z).sum(axis=-1) / total
    worst = 2.0 * mean * (1.0 - mean) * total
    spread = (mass * np.abs(Z - mean[..., None])).sum(axis=-1)
    with np.errstate(divide='ignore', invalid='ignore'):
        return np.where(worst > 1e-9 * total, 1.0 - spread / worst, np.nan)


def mixing_length(z, efficiency, limit, target=MIXING_TARGET):
    """η ≥ hedef olup orada kalan ilk istasyon [m]; ``limit``'e kadar erişilmezse None."""
    ok = np.asarray(efficiency) >= target
    inside = np.asarray(z) <= limit
    ok = ok[inside]
    if not ok.size or not ok[-1]:
        return None
    last_bad = np.flatnonzero(~ok)
    return float(np.asarray(z)[0 if last_bad.size == 0 else last_bad[-1] + 1])


def element_inlet(flow, share):
    """Bantların giriş Z'si: çift içinde ``share`` verimle karışmış, kütlesi korunmuş.

    Z = Z̄_ç + (1 − E)(Z_saf − Z̄_ç); Z̄_ç çift halkalarının ortalamasıdır (çiftlerin O/F'si
    eşit). Film bandı çift değildir: saf yakıt kalır, ortalamaya girmez.
    """
    film = getattr(flow, 'film', np.zeros(np.shape(flow.G), bool))
    m = np.where(film, 0.0, flow.G * flow.area)
    mean = float((m * flow.Zin).sum() / m.sum())
    paired = mean + (1.0 - share) * (flow.Zin - mean)
    return np.where(film, flow.Zin, np.where(flow.G > 0.0, paired, 0.0))


def _fuel_surface_temperature(fuel):
    from hrma.analysis.hybrid_regression_models import FUEL_SURFACE
    s = FUEL_SURFACE.get(str(fuel).lower())
    if s is None:
        raise ChamberInputError('no_surface_temperature',
                                f'{fuel} için kaynaklı yüzey sıcaklığı yok; duvar üflemesi kurulamaz',
                                f'no sourced surface temperature for {fuel}; wall blowing cannot be set')
    return s.surface_temperature_k, s.source


def build(response, level='coarse', *, time_point='start', heat_release='zone', heat_time_factor=1.0,
          schmidt=cc.SCHMIDT_TURBULENT, threads=2):
    """(ChamberFlow, geometri, künye). Motor yanıtından ağ, bantlar ve gaz."""
    motor, kind = motor_of(response)
    gas = cc.ChamberGas.from_motor(motor, kind)
    kw, note = {}, {}
    if kind == 'liquid':
        geo, bands = cg.liquid_geometry(motor), cg.liquid_bands(motor)
        pattern = (((motor.get('injection_system') or {}).get('injector_design_detail') or {})
                   .get('pattern') or {}).get('impingement') or {}
        jet = pattern.get('free_jet_length_mm')
    else:
        if time_point not in ('start', 'end'):
            raise ChamberInputError('bad_time', "time_point 'start' ya da 'end' olmalı",
                                    "time_point must be 'start' or 'end'")
        end = time_point == 'end'
        geo, bands, jet = cg.hybrid_geometry(motor, float(end)), cg.hybrid_bands(motor), None
        mdot_f = cg._need(motor.get('fuel_mass_flow_final' if end else 'mdot_f'), 'mdot_f')
    v = sum(b.mdot_kg_s * b.v_axial_m_s for b in bands) / sum(b.mdot_kg_s for b in bands)
    length = jet * 1e-3 if jet else FREE_JET_DIAMETERS * max(b.d_orifice_m for b in bands)
    grid, bands = cg.grid_for(geo, bands, level)
    if kind == 'hybrid':
        zc = 0.5 * (grid.Z[1:, -1] + grid.Z[:-1, -1])
        on = (zc > geo.zones['grain'][0]) & (zc < geo.zones['grain'][1])
        area = np.hypot(grid.face_j[:, -1, 0], grid.face_j[:, -1, 1])
        T_s, source = _fuel_surface_temperature(motor.get('fuel_type'))
        kw = dict(wall_mdot=np.where(on, mdot_f / area[on].sum(), 0.0), wall_Z=1.0, wall_T=T_s)
        note = dict(fuel_surface_temperature_k=T_s, fuel_surface_temperature_source=source,
                    time_point=time_point)
    if heat_release == 'zone':
        kw['heat_time'] = heat_time_factor * length / v
        note.update(heat_zone_length_m=length, heat_time_s=kw['heat_time'])
    flow = cc.ChamberFlow(grid, gas, bands, heat_release=heat_release, schmidt=schmidt,
                          threads=threads, **kw)
    return flow, geo, dict(note, motor_type=kind, of_design=(1.0 - gas.Z_t) / gas.Z_t,
                          flow_c_star_m_s=float(gas.c_star))


def _summary(flow, geo, Z, st, table, p_c):
    g, w = flow.g, flow.primitives()
    t = int(np.argmin(np.abs(st['z'] - geo.throat_z)))
    R = geo.face_radius
    m, k = st['forward'][t], flow.gas
    chamber = g.z_centers < geo.throat_z
    vol = np.where(chamber, g.volume, 0.0)
    speed = np.hypot(w['uz'], w['ur'])
    face = flow.G <= 0.0
    near = st['z'] < R
    reverse = np.where(w['uz'] < 0.0, vol, 0.0)
    rows = np.flatnonzero((w['uz'] < 0.0).any(axis=1) & (st['z'] < geo.throat_z))
    gas_T = w['T'][0]
    out = dict(
        throat_mixing_efficiency=float(st['efficiency'][t]),
        mixing_length_mm=_mm(mixing_length(st['z'], st['efficiency'], geo.throat_z)),
        mixing_target=MIXING_TARGET,
        recirculation_volume_share=float(reverse.sum() / vol.sum()),
        recirculation_end_mm=_mm(float(g.Z[rows[-1] + 1, 0]) if rows.size else None),
        stagnant_volume_share=float(vol[speed < STAGNANT_SHARE * flow.u_ref].sum() / vol.sum()),
        face_return_flow_share=float((st['back'][near] / flow.mdot).max()),
        face_open_area_share=float(flow.area[face].sum() / flow.area.sum()),
        face_gas_temperature_k=(float(np.average(gas_T[face], weights=flow.area[face]))
                                if face.any() else None),
        face_gas_temperature_max_k=float(gas_T[face].max()) if face.any() else None,
        face_pressure_bar=float(np.average(w['p'][0], weights=flow.area) / 1e5),
        design_pressure_bar=p_c / 1e5,
        throat_mean_of=float(of_ratio(np.array(st['mean_Z'][t]))),
    )
    z, p_w = g.z_centers[:, 0], flow.last['wall']['p_Pa']
    out['wall'] = dict(z_m=z, pressure_bar=p_w / 1e5, mixture_fraction=Z[:, -1],
                       of_ratio=of_ratio(np.clip(Z[:, -1], 0.0, 1.0)))
    if table is not None:
        out['wall']['temperature_eq_k'] = table.temperature(np.clip(Z[:, -1], 0, 1))
        ideal = float(table.c_star(np.array(st['mean_Z'][t])))
        out['mixing_c_star_efficiency'] = float((m * table.c_star(Z[t])).sum() / m.sum() / ideal)
        lo, hi = table.valid
        outside = (Z[t] < lo) | (Z[t] > hi)
        out['c_star_outside_table_share'] = float(m[outside].sum() / m.sum())
    return out


def _mm(x):
    return None if x is None else 1e3 * x


def solve_chamber(response, level='coarse', *, seconds=55.0, element_mixing='auto',
                  mixing_limited=False, coupling_seconds=300.0, progress=None, **options):
    """Oda içi akış bloğu: ``status``, ``summary``, ``fields``, ``convergence``, ``basis``…

    Args:
        response: ``/calculate_liquid`` ya da ``/calculate`` yanıtı.
        level: 'coarse' | 'medium' | 'fine'.
        seconds: Newton'un süre sınırı (aşılırsa ``not_converged``).
        element_mixing: 0–1 eleman içi karışım verimi; 'auto' → motor yanıtının
            ``mixing_efficiency``'si (yalnız sıvı); None → yalnız ayrı akımlar.
        mixing_limited: True → ısı, karışmadan hesaplanıp akışa geri beslenir
            (``couple_mixing``; dakikalar sürer, ``coupling_seconds`` ile sınırlı).
        progress: ``progress(aşama, done, total, ayrıntı)``; ``done`` Newton'un kendi
            adımıdır, toplam bilinmez (``None``).
    Hata: eksik girdi ``ChamberInputError`` (kod + TR/EN metin); çekirdek yoksa
    ``hrma.cfd_native.NotAvailable``.
    """
    t0 = time.perf_counter()
    tell = progress or (lambda *a, **k: None)
    flow, geo, note = build(response, level, **options)
    motor, kind = motor_of(response)
    flow.on_step = lambda e: tell('chamber_solve', e['step'], None, dict(
        residual=e['residual'], target=cc.RESIDUAL_TOL,
        mass_balance=e['mass'], mass_balance_target=cc.BALANCE_TOL))
    try:
        flow.run(seconds=seconds)
    except FloatingPointError as exc:
        return dict(status='not_converged', basis=str(exc), summary=None, fields=None,
                    convergence=dict(log=flow.log), notes=note)
    coupling = None
    if mixing_limited and flow.converged:
        coupling = cc.couple_mixing(flow, coupling_seconds)
    warnings, table = [], None
    tell('chamber_table')
    try:
        table = table_for(motor, kind, flow.gas.p_c / 1e5, flow.gas.Z_t)
    except CeaTableError as exc:
        warnings.append(dict(code='warn.chamber.no_cea_table', severity='warning',
                             params=dict(reason=exc.code), fallback=exc.text_en))
    tell('chamber_mixture')
    Z, info = solve_mixture_fraction(flow)
    st = stations(flow, Z)
    summary = _summary(flow, geo, Z, st, table, flow.gas.p_c)
    cases = dict(separate=dict(efficiency=st['efficiency'], element_mixing=0.0,
                               **{k: summary.get(k) for k in CASE_KEYS}))
    share, source = _element_share(motor, kind, element_mixing)
    if share is not None and coupling is None:   # eleman uç durumu aynı akışın Z'sidir
        tell('chamber_element')
        Ze, _ = solve_mixture_fraction(flow, inlet_Z=element_inlet(flow, share))
        se = stations(flow, Ze)
        s2 = _summary(flow, geo, Ze, se, table, flow.gas.p_c)
        cases['element'] = dict(efficiency=se['efficiency'], element_mixing=share,
                                element_mixing_source=source, **{k: s2.get(k) for k in CASE_KEYS})
        solve_mixture_fraction(flow)            # yayımlanan alan ayrı akımlarınkidir
    w, last = flow.primitives(), flow.log[-1]
    clean = np.clip(Z, 0.0, 1.0)
    fields = dict(z_nodes_m=flow.g.Z, r_nodes_m=flow.g.R, velocity_z_m_s=w['uz'], velocity_r_m_s=w['ur'],
                  pressure_pa=w['p'], temperature_flow_k=w['T'], density_kg_m3=w['rho'],
                  mixture_fraction=Z, of_ratio=of_ratio(clean),
                  temperature_eq_k=table.temperature(clean) if table else None,
                  mu_t_pa_s=flow.sst.k / flow.sst.w * w['rho'] if flow.sst else None,
                  k_turb_m2_s2=flow.sst.k if flow.sst else None,
                  omega_turb_1_s=flow.sst.w if flow.sst else None)
    warnings.append(dict(code='warn.chamber.gas_jet_equivalent', severity='info', params={},
                         fallback='Liquid jets are replaced by gas jets with the same mass flow and '
                                  'axial momentum; spray and evaporation are not solved.'))
    return dict(
        status='ok' if (flow.converged and info['converged']
                        and (coupling is None or coupling['converged'])) else 'not_converged',
        basis='2D axisymmetric RANS (Menter SST-2003m) of the chamber gas with ring-smeared injection; '
              'mixture fraction transport; equilibrium temperature from NASA CEA as post-processing',
        source='hrma.cfd.chamber_post', warnings=warnings, not_modelled=cc.NOT_MODELLED, notes=note,
        summary=summary, mixing_cases=cases, stations={k: v for k, v in st.items() if k != 'forward'},
        mixing_limited=coupling, fields=fields, equilibrium_table=table.declaration() if table else None,
        rings=[dict(stream=b.stream, r_mm=1e3 * b.r_m, width_mm=1e3 * (b.r_out_m - b.r_in_m),
                    mdot_kg_s=b.mdot_kg_s, v_axial_m_s=b.v_axial_m_s, orifices=b.n_orifices,
                    source=b.source) for b in flow.bands],
        geometry=dict(zones_m=geo.zones, throat_z_m=geo.throat_z, throat_radius_m=geo.throat_radius,
                      basis=geo.basis),
        convergence=dict(iterations=flow.steps, residual=last.get('residual'), mass_balance=last.get('mass'),
                         mixture=info, seconds=time.perf_counter() - t0,
                         flow_seconds=last.get('seconds'), cells=[flow.g.ni, flow.g.nj],
                         level=level, length_limited=last.get('length_limited')))


CASE_KEYS = ('throat_mixing_efficiency', 'mixing_length_mm', 'mixing_c_star_efficiency')


def _element_share(motor, kind, value):
    if value is None or kind != 'liquid':
        return None, None
    if value == 'auto':
        c = ((motor.get('combustion_analysis') or {}).get('combustion_analysis') or {})
        pct = c.get('mixing_efficiency')
        if not isinstance(pct, (int, float)) or not 0.0 < pct <= 100.0:
            return None, None
        return pct / 100.0, 'combustion_analysis.mixing_efficiency: ' + str(c.get('mixing_efficiency_basis'))
    if not 0.0 <= float(value) <= 1.0:
        raise ChamberInputError('bad_element_mixing', 'eleman karışım verimi 0 ile 1 arasında olmalı',
                                'element mixing efficiency must be between 0 and 1')
    return float(value), 'user'
