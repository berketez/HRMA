# -*- coding: utf-8 -*-
"""Hibrit motorda portların içi: tepkimesiz (soğuk) 3B gaz akışı.

Alan: seçili port düzeninin portları (tane boyu), art oda ve nozul. Gaz motorun
oda gazıdır (P0, T0, γ, R sabit), portların başından toplam basınçla girer; yakıt
eklenmez, yanma yoktur. Sorulan iki sayı: debi portlara nasıl bölünüyor,
portlardan geçerken basınç ne kadar düşüyor.

MODEL. Tek portta gaz sürtünmesizdir. Birden çok portta jetler art odada yan yana
karışır; port ağzındaki ani genişlemenin kesme tabakası sürtünmesiz hesapta
kararlı duruma inmiyor (ÖLÇÜLDÜ, 24 Ara 2026, 6 dilim + merkez: kalıntı 3,6e-4'te
kaldı). Orada jetlerin karışması sabit girdap viskozitesiyle hesaplanır; değeri
serbest dairesel jetin ölçülmüş yayılmasından gelir (:func:`eddy_viscosity`).
Duvarlar iki modelde de kaygandır: ağ duvar tabakasını çözmez, duvar sürtünmesi
hesaplanmaz ve sayılara girmez.

KAPI (:func:`judge`): kütle dengesi, yakınsama, port başına debi payı ve basınç
düşümü KAPALI hesapla tartılır. Biri tutmazsa pay ve düşüm yayımlanmaz.

Kapalı hesap (:func:`one_dimensional`): izentropik giriş, port çıkışında ani
genişleme (taban basıncı = port basıncı alınan momentum dengesi, Borda–Carnot),
sonra boğulmuş boğaz. Sürtünmesiz akışta bütün portlar aynı toplam basınçtan aynı
çıkış basıncına açılır; hızları eşittir, pay alanla bölünür.

KESİT. Ağ kutupsaldır (``port_mesh``): vagon dilimi, göbek ve dış yarıçapı ile
ALANI korunan halka dilimiyle temsil edilir (köşe yuvarlaması ve paralel kol yüzü
yoktur). Dairesel portlar tamdır. Ağı olmayan düzen adlı ret alır.
"""

from __future__ import annotations

import itertools
import math
import os
import time

import numpy as np

from hrma.cfd3d import gate
from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import port_mesh as pm
from hrma.cfd3d import run3d

SCHEMA = 'hrma-cfd3d-ports/1'
STAGES = {'start': 0.0, 'half': 0.5}
#: Düzey → kesit türüne göre ``n_core``. Ağ kapısından geçen en küçük değerler
#: (ÖLÇÜLDÜ, 24 Ara 2026, örnek motor: halka 8 büyüme 1,28 ile kalıyor, 12
#: geçiyor; vagon 8 geçiyor; tek port 12 kalıyor, 16 geçiyor). Birden çok aday
#: varsa ağ kapısından geçen ilki kullanılır. Vagonda 12, açı adımı eşitlemesi
#: yüzünden 8 ile AYNI ağı veriyordu (yarı yanmada 41 683 hücre); orta düzey 16'dır.
LEVELS = {'coarse': {'circular': (12,), 'wagon': (8,), 'single': (16,)},
          'medium': {'circular': (16,), 'wagon': (16, 14), 'single': (24,)}}
#: Nozul boğazın hemen ardında kesilir: ses üstü çıkış yukarıyı etkilemez,
#: portların cevabı değişmez, ağ küçülür. Kesim yarıçapı / boğaz yarıçapı.
CUT_RADIUS_RATIO = 1.12
#: Portun içinde akış eksen boyunca neredeyse düzgündür: hücre boyu tane
#: boyunun bu kadar kesri, en-boy oranı sınırı ona göre.
PORT_CELLS = 16
ASPECT_LIMIT = 60.0
#: Nozulda eksen hücresi: soru portlardadır, boğazda debi yeterince tutmalı
#: (kapının ``mass_flow`` satırı ölçer).
#: Ağ kapısından geçmeyen çarpan bırakılır, sıradaki denenir.
NOZZLE_STRETCH = (3.0, 2.0, 1.0)
#: CFL tavanı merdiveni: düşük Mach'ta (port ≈ 0,08) yüksek tavan gerekir.
#: Başlangıç alanı 1B çözümdür, yüksek tavandan başlanır (ÖLÇÜLDÜ, 24 Ara 2026,
#: tek port: 20'de 2177 değerlendirmede 5,9e-6; 300'de 1564'te 8,3e-6).
CFL_START = 300.0
CFL_LADDER = (1.0e5, 1.0e3, 3.0e2)
#: İzlenen debilerin oturma eşiği (sürtünmeli nozul koşusununkiyle aynı);
#: kalıntı hedefi ``run3d.RESIDUAL_TOLERANCE``tır, gevşetilmez.
SETTLE_TOLERANCE = 1.0e-5
#: Çözümün süre sınırı [s]; oturmayan koşu sonsuza kadar sürmesin. Çok portlu
#: koşu düzenli iniyor, yalnız işlemci payı kadar yavaş (ÖLÇÜLDÜ, 24 Ara 2026:
#: 6 dilim + merkez kaba, yaklaşık 200 işlemci saniyesi; 14 çekirdekte yük 40 iken
#: 243 s): dolu ya da yavaş makinede yarıda kesilmesin diye sınırı uzundur.
TIME_BUDGET_S = {'inviscid': 300.0, 'turbulent_mixing': 1200.0}
#: Serbest dairesel jette girdap viskozitesi / (yarı genişlik · eksen hızı):
#: yarı genişliğin 0,1–1,5 katında %15 içinde sabit (Pope, Turbulent Flows, §5.2;
#: okunan kaynak: Stern, Univ. of Iowa, "Free Shear Flows Part 1" ders notu, 2025).
JET_EDDY_COEFFICIENT = 0.028
#: Çözücü ayarları kökü değil yolu belirler; sınırlayıcı pürüzsüz seçildi
#: (ÖLÇÜLDÜ, 24 Ara 2026, aynı vaka: minmod 1131, van Albada 932 değerlendirme).
MIXING_LIMITER = 'van_albada'
MIXING_OPTIONS = {'cfl_start': 3.0e2, 'cfl_max': 1.0e6, 'precond_cycles': 4,
                  'gmres_max_iterations': 80, 'forcing_min': 0.1}
#: Bantlar HRMA kararıdır, literatür değeri değildir; koşudan önce yazıldı
#: (docs/scofield/raw/OH/V310/son-hibrit-port/KABUL.md, A2–A5).
MASS_BALANCE_BAND = 1.0e-3
SHARE_BAND = 0.01
MASS_FLOW_BAND = 0.03
PRESSURE_DROP_BAND = 0.20


def _positive(box, key):
    v = box.get(key) if isinstance(box, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v <= 0.0:
        raise run3d.RunRefused('missing_input' if v is None else
                               'invalid_input', f"'grain.{key}' must be a "
                               'positive number.', f'grain.{key}')
    return float(v)


def section(grain, stage):
    """Tane kaydı → (ağ düzeni, port listesi, not kodları). Uzunluk metre.

    Port: ``name``, ``count``, ``area_m2`` (motorun kendi kesitinden)."""
    from hrma.export.cad_hybrid_ports import port_set_from_layout
    from hrma.export.cad_solids import CadSolidsError
    share = STAGES[stage]
    layout = grain.get('port_layout')
    D = _positive(grain, 'grain_outer_diameter_mm')
    if not (isinstance(layout, dict) and layout.get('dimensions')):
        d0 = _positive(grain, 'port_diameter_initial_mm') / 1e3
        d1 = _positive(grain, 'port_diameter_final_mm') / 1e3
        n = int(_positive(grain, 'port_count'))
        r = 0.5 * (d0 + share * (d1 - d0))
        if n == 1:
            return {'kind': 'single', 'port_radius': r}, [
                dict(name='center', count=1, area_m2=math.pi * r * r)], []
        s = math.sin(math.pi / n)       # CAD planının eşit aralık kuralı
        ring = (0.5e-3 * D + 0.5 * d1) / (1.0 + 2.0 * s)
        return _ring(n, r, ring)
    try:
        ps = port_set_from_layout(layout, D)
    except CadSolidsError as exc:
        raise run3d.RunRefused('invalid_input', str(exc),
                               'grain.port_layout') from None
    burnt = {p.get('name'): p.get('web_mm') for p in layout.get('ports') or ()
             if isinstance(p, dict)}
    webs = {}
    for p in ps.ports:
        w = burnt.get(p.name)
        if share and not isinstance(w, (int, float)):
            raise run3d.RunRefused('missing_input', 'the burnt web of the '
                                   f'port {p.name} is missing.',
                                   'grain.port_layout')
        webs[p.name] = share * 1e-3 * (w or 0.0)
    area = {p.name: p.free_area_m2(webs[p.name]) for p in ps.ports}
    o = {k: v for k, v in ps.parameters.items()}
    if ps.shape == 'circular_ring' and len(ps.ports) == 1:
        return _ring(o['count'], 0.5 * o['port_diameter_m'] + webs['outer'],
                     o['pitch_radius_m'])
    if ps.shape != 'wagon_wheel':
        raise run3d.RunRefused(
            'port_layout_not_meshed', 'No 3D mesh exists for this port '
            'layout. Single port, a ring of 3 to 8 round ports without a '
            'centre port, and the wagon wheel can be computed.',
            'grain.port_layout')
    n, w = o['count'], webs['slice']
    ro, ri = o['outer_radius_m'] + w, o['hub_radius_m'] - w
    beta = math.pi / n - area['slice'] / (ro * ro - ri * ri)
    if beta <= 0.0 or ri <= 0.0:
        raise run3d.RunRefused('port_layout_not_meshed', 'The slice ports of '
                               'this wheel cannot be represented by the '
                               'polar mesh.', 'grain.port_layout')
    lay = {'kind': 'wagon', 'n': n, 'hub_radius': ri, 'port_radius': ro,
           'web': 2.0 * beta * ri}
    ports = [dict(name='slice', count=n, area_m2=area['slice'])]
    if 'center' in area:
        lay['centre_radius'] = math.sqrt(area['center'] / math.pi)
        ports.append(dict(name='center', count=1, area_m2=area['center']))
    return lay, ports, ['slice_as_annular_sector']


def _ring(n, r, ring):
    if not 3 <= n <= 8:
        raise run3d.RunRefused(
            'port_layout_not_meshed', 'No 3D mesh exists for this port '
            'layout. Single port, a ring of 3 to 8 round ports without a '
            'centre port, and the wagon wheel can be computed.',
            'grain.port_layout')
    return {'kind': 'circular', 'n': n, 'port_radius': r,
            'ring_radius': ring}, [
                dict(name='outer', count=n, area_m2=math.pi * r * r)], []


def cut_behind_throat(contour):
    """Kontur, boğazın ``CUT_RADIUS_RATIO`` katı yarıçapa kadar."""
    r = contour[:, 1]
    t = int(np.argmin(r))
    past = np.flatnonzero(r[t:] >= CUT_RADIUS_RATIO * r[t])
    return contour[:t + int(past[0]) + 1] if past.size else contour


def read_case(request):
    base = run3d.read_request({
        **{k: request.get(k) for k in ('nozzle_contour', 'P0_Pa', 'T0_K',
                                       'gamma', 'R_J_per_kgK')},
        'model': 'inviscid'})
    grain = request.get('grain')
    if not isinstance(grain, dict):
        raise run3d.RunRefused('missing_input', "'grain' is required.",
                               'grain')
    level = run3d._choice(request, 'level', LEVELS, 'coarse')
    stage = run3d._choice(request, 'stage', STAGES, 'start')
    layout, ports, notes = section(grain, stage)
    return {'contour': cut_behind_throat(base['contour']), 'gas': base['gas'], 'level': level,
            'model': 'inviscid' if layout['kind'] == 'single' else
            'turbulent_mixing', 'stage': stage, 'layout': layout, 'ports': ports, 'notes': notes,
            'port_length_m': 1e-3 * _positive(grain, 'grain_length_mm'),
            'aft_length_m': 1e-3 * _positive(grain, 'post_chamber_length_mm')}


def refuse_unverified(case):
    """Kapısından geçmediği ÖLÇÜLMÜŞ vaka koşturulmaz: kullanıcı dakikalarca
    bekleyip sayısız ekran görmesin.

    Farklı portlu motor, yarı yanma (24 Ara 2026, 6 dilim + merkez, kaba): koşu
    yakınsadı, merkez portunun payı alan payından +%1,53 ayrıldı (bant %1). Portlar büyüyünce hız düşer, art
    odadaki basınç farkları portun kendi düşümüne göre büyür; 1B hesap bunu
    içermez."""
    if case['stage'] == 'half' and len(case['ports']) > 1:
        raise run3d.RunRefused(
            'unequal_ports_late', 'At mid-burn the shares of ports with '
            'different sections leave the band of the closed-form '
            'calculation, so no number could be given. Choose ignition.',
            'stage')


def build_mesh(case):
    refused = None
    for n_core, stretch in itertools.product(
            LEVELS[case['level']][case['layout']['kind']], NOZZLE_STRETCH):
        try:
            return pm.port_mesh(
                case['contour'], case['layout'],
                port_length=case['port_length_m'],
                aft_length=case['aft_length_m'], n_core=n_core,
                h_port=case['port_length_m'] / PORT_CELLS,
                limits={'aspect': ASPECT_LIMIT}, sector=True,
                nozzle_stretch=stretch)
        except m3.MeshError as exc:
            refused = refused or exc
    raise run3d.RunRefused('mesh_refused', str(refused)) from refused


# --- kapalı hesap -------------------------------------------------------------

def _static(mach, k):
    """(T/T0, p/P0)"""
    t = 1.0 / (1.0 + 0.5 * (k - 1.0) * mach * mach)
    return t, t ** (k / (k - 1.0))


def one_dimensional(port_area, chamber_area, throat_area, gas):
    """Portlar → ani genişleme → boğulmuş boğaz; sürtünmesiz, 1B."""
    from scipy.optimize import brentq
    k, R, P0, T0 = (gas[a] for a in ('gamma', 'R', 'P0', 'T0'))
    choke = math.sqrt(k / R) * (2.0 / (k + 1.0)) ** (
        0.5 * (k + 1.0) / (k - 1.0)) / math.sqrt(T0)

    def after(m1):
        t1, p1 = _static(m1, k)
        u1 = m1 * math.sqrt(k * R * T0 * t1)
        mdot = P0 * p1 / (R * T0 * t1) * u1 * port_area
        itme = P0 * p1 * chamber_area + mdot * u1

        def fark(m2):
            t2, _p = _static(m2, k)
            u2 = m2 * math.sqrt(k * R * T0 * t2)
            return mdot * R * T0 * t2 / u2 + mdot * u2 - itme
        m2 = brentq(fark, 1e-3 * m1 * port_area / chamber_area, 1.0,
                    xtol=1e-14)
        t2, oran = _static(m2, k)
        p2 = mdot * R * T0 * t2 / (m2 * math.sqrt(k * R * T0 * t2)
                                   * chamber_area)
        return mdot, P0 * p1, p2, p2 / oran
    m1 = brentq(lambda m: after(m)[0] - choke * after(m)[3] * throat_area,
                1e-3, 1.0 - 1e-6, xtol=1e-14)
    mdot, p1, p2, P02 = after(m1)
    return {'mass_flow_kg_s': mdot, 'port_mach': m1,
            'port_pressure_drop_pa': P0 - p1, 'mixing_loss_pa': P0 - P02}


# --- alan ----------------------------------------------------------------------

def initial_state(mesh, case, guess):
    """Bölge başına düzgün 1B durum; nozulda izentropik. Yalnız başlangıçtır."""
    gas, aft = case['gas'], case['aft_length_m']
    k, R = gas['gamma'], gas['R']
    contour = np.array(case['contour'])
    contour[:, 0] += aft - contour[0, 0]
    states = run3d.initial_state(mesh, contour, gas)
    for block, U in zip(mesh['blocks'], states):
        if not block['name'].startswith('port_'):
            continue
        t, p = _static(guess['port_mach'], k)
        T, P = gas['T0'] * t, gas['P0'] * p
        rho, u = P / (R * T), guess['port_mach'] * math.sqrt(k * R * T)
        for q, v in enumerate((rho, rho * u, 0.0, 0.0,
                               P / (k - 1.0) + 0.5 * rho * u * u)):
            U[q] = v
    return states


def eddy_viscosity(case, closed):
    """Port ağızlarındaki jetlerin girdap viskozitesi μ_t [Pa·s].

    Benzeşim çözümünde hız U₀/(1 + aξ²)², a = √2 − 1, ξ = r/r½. Jetin kinematik
    momentumu K = 2π∫U²r dr = π(r½U₀)²/(3a) eksen boyunca sabittir; öyleyse
    ν_t = C·r½U₀ = C·√(3a/π)·√K de sabittir. K port çıkışındaki değeridir: U²A.
    Farklı kesitli portlarda ortalama port alanı kullanılır. Bağıntı uzak jetindir;
    port ağzının hemen ardında karışmayı olduğundan güçlü gösterir."""
    gas, k = case['gas'], case['gas']['gamma']
    t, p = _static(closed['port_mach'], k)
    T = gas['T0'] * t
    rho = gas['P0'] * p / (gas['R'] * T)
    speed = closed['port_mach'] * math.sqrt(k * gas['R'] * T)
    area = sum(q['count'] * q['area_m2'] for q in case['ports']) \
        / sum(q['count'] for q in case['ports'])
    a = math.sqrt(2.0) - 1.0
    return rho * JET_EDDY_COEFFICIENT * math.sqrt(3.0 * a / math.pi) \
        * speed * math.sqrt(area)


def solve_mixing(native, mesh, case, closed, progress, time_budget_s):
    """Çok portlu koşu: sabit girdap viskoziteli kararlı akış."""
    from hrma.cfd.gas_transport import resolve_gas_transport
    gas = case['gas']
    tr = resolve_gas_transport(gamma=gas['gamma'], T_ref=gas['T0'],
                               molecular_weight=run3d.R_UNIVERSAL / gas['R'])
    # Akış oda sıcaklığına yakındır; moleküler payın sıcaklık üssü μ_t'nin
    # yanında önemsizdir (μ_t/μ ~ 1e3), birlikte taşınır.
    solver = native.ns3.NavierStokes3D(
        mesh, gamma=gas['gamma'], R=gas['R'], limiter=MIXING_LIMITER,
        viscous=dict(
            law='power', mu_ref=eddy_viscosity(case, closed) + tr.mu_ref,
            T_ref=tr.T_ref, exponent=tr.viscosity_exponent,
            prandtl=tr.prandtl_turbulent, turbulent=False))
    report = solver.solve_steady(
        initial_state(mesh, case, closed), options=dict(
            max_steps=3000, max_residual_calls=100000,
            tol_residual=run3d.RESIDUAL_TOLERANCE,
            settle_tol=SETTLE_TOLERANCE, **MIXING_OPTIONS),
        progress=run3d._tick(progress, 'solve3d', run3d.RESIDUAL_TOLERANCE),
        time_budget_s=time_budget_s)
    return solver, dict(
        report, calls_total=int(report['residual_calls']),
        history_total=[list(gate._step(q)) for q in report['steps']],
        cfl_caps=[MIXING_OPTIONS['cfl_max']])


def solve_inviscid(native, mesh, case, closed, progress, time_budget_s):
    gas = case['gas']
    tell = run3d._tick(progress, 'solve3d', run3d.RESIDUAL_TOLERANCE)
    solver = native.e3.Euler3D(mesh, gamma=gas['gamma'], R=gas['R'])

    def attempt(state, options):
        return solver.solve_steady(state, options=options, progress=tell,
                                   time_budget_s=time_budget_s)
    return solver, gate.climb(attempt, initial_state(mesh, case, closed), dict(
        tol_residual=run3d.RESIDUAL_TOLERANCE,
        settle_tol=SETTLE_TOLERANCE, max_steps=3000,
        max_residual_calls=100000, gmres_max_iterations=40,
        cfl_start=CFL_START), CFL_LADDER)


def measure(solver, mesh, U, case):
    """Port başına debi, port çıkış basıncı, art oda sonundaki toplam basınç."""
    solver.residual(U)
    flux = solver.patch_fluxes()
    copies = mesh['meta']['sector'] or 1
    out = sum(v['mass'] for q, v in flux.items() if q.startswith('outlet'))
    k = case['gas']['gamma']
    inlet = {p['name']: -flux['port_inlet_centre' if p['name'] == 'center'
                             else 'port_inlet']['mass'] for p in case['ports']}
    rows, total = {}, 0.0
    for p in case['ports']:
        # Merkez portu bütün dilimlerde bölünür; halka portu dilim başına bir.
        m = inlet[p['name']] * copies / p['count']
        rows[p['name']] = {'flow_kg_s': m}
        total += m * p['count']
    exit_ = {n: [0.0, 0.0] for n in rows}
    loss = [0.0, 0.0]
    for block, u in zip(mesh['blocks'], U):
        name = block['name']
        last = u[:, -1:]
        _mach, p, _T = run3d.primitives(last, case['gas'])
        S = m3.face_vectors(block['nodes'][-2:])[0][-1][..., 0]
        if name.startswith('port_'):
            tip = 'center' if '_hub' in name or list(rows) == ['center'] \
                else next(n for n in rows if n != 'center')
            exit_[tip][0] += float(np.sum(p[0] * S))
            exit_[tip][1] += float(np.sum(S))
        elif name.startswith('aft_'):
            m = last[1, 0] * S
            p0 = p * (1.0 + 0.5 * (k - 1.0) * _mach ** 2) ** (k / (k - 1.0))
            loss[0] += float(np.sum(p0[0] * m))
            loss[1] += float(np.sum(m))
    P0 = case['gas']['P0']
    for n, (a, s) in exit_.items():
        rows[n]['pressure_drop_pa'] = P0 - a / s
        rows[n]['share'] = rows[n]['flow_kg_s'] / total
    return {'mass_flow_kg_s': float(out * copies),
            'mass_balance_rel': float(total / (out * copies) - 1.0),
            'mixing_loss_pa': P0 - loss[0] / loss[1], 'ports': rows}


def judge(found, closed, case, converged):
    """Kapı satırları; ``within_band`` değilse pay ve düşüm yazılmaz."""
    area = sum(p['count'] * p['area_m2'] for p in case['ports'])
    rows = [
        {'name': 'mass_balance', 'value': found['mass_balance_rel'],
         'closed': 0.0, 'difference': found['mass_balance_rel'],
         'band': MASS_BALANCE_BAND},
        {'name': 'mass_flow', 'value': found['mass_flow_kg_s'],
         'closed': closed['mass_flow_kg_s'],
         'difference': found['mass_flow_kg_s'] / closed['mass_flow_kg_s']
         - 1.0, 'band': MASS_FLOW_BAND}]
    for p in case['ports']:
        r = found['ports'][p['name']]
        pay = p['area_m2'] / area
        rows += [
            {'name': 'share', 'port': p['name'], 'value': r['share'],
             'closed': pay, 'difference': r['share'] / pay - 1.0,
             'band': SHARE_BAND},
            {'name': 'pressure_drop', 'port': p['name'],
             'value': r['pressure_drop_pa'],
             'closed': closed['port_pressure_drop_pa'],
             'difference': r['pressure_drop_pa']
             / closed['port_pressure_drop_pa'] - 1.0,
             'band': PRESSURE_DROP_BAND}]
    for r in rows:
        r['within_band'] = bool(math.isfinite(r['difference'])
                                and abs(r['difference']) <= r['band'])
    ok = converged and all(r['within_band'] for r in rows)
    return {'verdict': 'within_band' if ok else
            'not_converged' if not converged else 'outside_band',
            'rows': rows,
            'basis': 'inviscid one-dimensional closed form: isentropic inlet, '
                     'sudden expansion behind the ports, choked throat; the '
                     'share of a port is its share of the flow area'}


# --- koşu -------------------------------------------------------------------------

def run(request, field_path=None, progress=None, time_budget_s=0.0):
    try:
        return _run(request, field_path, progress, time_budget_s)
    except run3d.RunRefused as exc:
        return {'schema': SCHEMA, 'status': 'rejected',
                'refused': {'code': exc.code, 'message': str(exc),
                            'field': exc.field}}


def _run(request, field_path, progress, time_budget_s):
    started = time.perf_counter()
    case = read_case(request)
    refuse_unverified(case)
    native = run3d.load_native()
    threads = run3d.set_threads(native, run3d._number(
        request, 'cfd_threads', 0, 33, required=False))
    if progress is not None:
        progress('mesh')
    mesh = build_mesh(case)
    gas = case['gas']
    r_throat = mesh['meta']['r_throat_m']
    closed = one_dimensional(
        sum(p['count'] * p['area_m2'] for p in case['ports']),
        math.pi * case['contour'][0, 1] ** 2, math.pi * r_throat ** 2, gas)
    mixing = case['model'] == 'turbulent_mixing'
    params = {'inlet_total': {'p0': gas['P0'], 'T0': gas['T0']},
              'outlet_pressure': {'p': float(run3d.exit_pressure(
                  case['contour'], gas))}, 'slip_wall': {}}
    if mixing:                   # geri akışta giren gazın sıcaklığı
        params['outlet_pressure']['T'] = gas['T0']
    for patch in mesh['patches']:
        patch['params'] = dict(params[patch['kind']])
    t_mesh = time.perf_counter()
    solver, report = (solve_mixing if mixing else solve_inviscid)(
        native, mesh, case, closed, progress,
        time_budget_s or TIME_BUDGET_S[case['model']])
    U = report['U']
    found = measure(solver, mesh, U, case)
    converged = bool(report['converged'])
    verdict = judge(found, closed, case, converged)
    ok = verdict['verdict'] == 'within_band'
    if not ok:                      # tutmayan koşunun sayısı yayımlanmaz
        for row in verdict['rows']:
            row['value'] = None
    t_solve = time.perf_counter()
    copies = mesh['meta']['sector']
    result = {
        'schema': SCHEMA, 'case': 'ports',
        'status': 'ok' if converged else 'not_converged',
        'level': case['level'], 'stage': case['stage'], 'model': case['model'],
        'sector': copies,
        'mesh': {'cells': int(m3.cell_count(mesh)),
                 'blocks': len(mesh['blocks']),
                 'n_core': mesh['meta']['n_core'],
                 'axial_cells': mesh['meta']['n_port_axial']
                 + mesh['meta']['n_aft'] + mesh['meta']['n_axial'],
                 'x_throat_m': float(mesh['meta']['x_throat_m']),
                 'r_throat_m': float(r_throat),
                 'port_length_m': case['port_length_m'],
                 'aft_length_m': case['aft_length_m']},
        'inputs': {'P0_pa': gas['P0'], 'T0_k': gas['T0'],
                   'gamma': gas['gamma'], 'R_j_kgk': gas['R']},
        'convergence': {
            'converged': converged, 'reason': str(report['reason']),
            'residual': float(report['residual']),
            'residual_target': run3d.RESIDUAL_TOLERANCE,
            'evaluations': report['calls_total'],
            'cfl_caps': report['cfl_caps'],
            'mass_balance_rel': found['mass_balance_rel'],
            'mass_balance_target': MASS_BALANCE_BAND,
            'history': report['history_total']},
        'closed_form': closed, 'gate': verdict,
        'eddy_viscosity_pa_s': eddy_viscosity(case, closed) if mixing
        else None,
        # Eş portların payı dilimin bakışımından gelir, çözülmez.
        'equal_ports_by_symmetry': len(case['ports']) == 1,
        'ports': [dict(
            name=p['name'], count=p['count'], area_mm2=1e6 * p['area_m2'],
            share=found['ports'][p['name']]['share'] if ok else None,
            flow_kg_s=found['ports'][p['name']]['flow_kg_s'] if ok else None,
            pressure_drop_pa=found['ports'][p['name']]['pressure_drop_pa']
            if ok else None) for p in case['ports']],
        'mass_flow_kg_s': found['mass_flow_kg_s'] if ok else None,
        # Karışma kaybı girdap modeline bağlıdır (ÖLÇÜLDÜ, 24 Ara 2026, 6 dilim
        # + merkez: SA 4,9, sabit viskozite 9,1, kapalı hesap 6,3 kPa): çok
        # portta yayımlanmaz.
        'mixing_loss_pa': found['mixing_loss_pa'] if ok and not mixing
        else None,
        'field': None, 'field_reason': None if ok else verdict['verdict'],
        'notes': case['notes'],
        'not_modelled': ['chemistry', 'fuel_addition',
                         'wall_friction' if mixing else 'viscosity',
                         'condensed_phase', 'radiation'],
    }
    if ok and field_path:
        if progress is not None:
            progress('field')
        values = run3d.node_fields(mesh, U, gas, 360.0 / copies)
        result['field'] = run3d.write_field(field_path, mesh, values)
    done = time.perf_counter()
    result['threads'] = threads
    result['timing_s'] = {'mesh': t_mesh - started, 'solve3d': t_solve - t_mesh,
                          'gate_and_field': done - t_solve,
                          'total': done - started}
    result['load_average_1min'] = (os.getloadavg()[0]
                                   if hasattr(os, 'getloadavg') else None)
    return result
