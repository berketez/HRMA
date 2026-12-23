"""Cıvatalı flanş vakası (F2b): ön yük, ayrılma, gerilme — tek sektör.

Ağ ve model iskeleti ``blok_aglari.flange_bolt_sector`` /
``flange_sector_model``: iki flanş + cıvata, çevrimsel simetri, KESİN tek
yönlü temas (Signorini), ön yük kesiti. Bu modül yükü, adımları ve depodaki
kapalı formla (``analysis.bolted_joint``; Shigley §8-5…8-9, Wileman 1991)
kıyası ekler. Hesaplanamayan alan ``None`` + ``*_status``.

YÜK DURUMU (beyan)
------------------
Cıvata başına dış çekme P, iki flanşın DIŞ yüzlerine (oturma halkası dışı)
eşit ve zıt yayılı basınçla verilir. Kendi kendine dengeli yük; eksenel rijit
hareket tek düğümde tutulur (tepkisi ≈ 0, kapıyla denetlenir). Yükün etki
merkezi cıvata çemberinde DEĞİLSE (``load_eccentricity_m`` ≠ 0) flanş döner,
uçta temas kalır (kaldıraç/prying) ve N hiç sıfırlanmaz; kapalı form bu
durumu içermez. Kıyas bu yüzden eş merkezli geometride yapılır.

Ölçülen: F_b(P) (ön yük kesiti kuvveti), N(P) = temas kuvveti; denge
F_b = P + N. Cıvata payı C = (F_b(P) − F_i)/P. Ayrılma yükü P_sep: N = 0.

SINIR: cıvata gövdesi nominal çaptadır (diş dibi alanı A_t değil) ve baş/
somun yapışık bağlıdır; kapalı form k_b'yi A_t ile alır. Fark kıyas
tablosunda ``bolt_area_ratio`` ile açıkça verilir.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

from hrma.fea3d.assembly3d import pressure_load
from hrma.fea3d.blok_aglari import (FlangeGeometry, flange_bolt_sector,
                                    flange_sector_model)
from hrma.fea3d.contact3d import solve_steps
from hrma.fea3d.model import DisplacementBC, PressureLoad, Step
from hrma.fea3d.solve3d import SolverError

__all__ = ['FlangeCaseError', 'concentric_flange_model', 'load_eccentricity',
           'flange_response',
           'closed_form_joint', 'compare_with_closed_form',
           'two_material_member_stiffness']

#: Tek düğüm tutamağının tepkisi / P (yük dengesi kapısı).
BALANCE_REL_TOL = 1e-6
UNVERIFIED_LABEL = 'doğrulanmamış büyüklük'


class FlangeCaseError(SolverError):
    """Flanş vakası kurulamadı ya da sonucu kabul edilmedi."""


def _alan(nodes, elems, yuz):
    """Birim basıncın z bileşkesi [m²]: eğri kenarlı yüzde köşe üçgeni
    alanından farklıdır (ölçüldü: %2), yük dengesi bununla kurulur."""
    f = pressure_load(nodes, elems, yuz, 1.0).reshape(-1, 3)
    return abs(float(f[:, 2].sum()))


def concentric_flange_model(geom: FlangeGeometry, flange_material,
                            bolt_material, preload_n, loads_n, mesh=None):
    """Adımlar: ``on_yuk`` (kuvvet kipi) → her P için ``P<i>`` (kilit).

    ``loads_n``: cıvata başına dış çekme [N] listesi (> 0)."""
    loads_n = [float(p) for p in loads_n]
    if not preload_n > 0 or not loads_n or min(loads_n) <= 0:
        raise FlangeCaseError('ön yük ve dış yükler > 0 olmalı')
    m = flange_bolt_sector(geom, **(mesh or {}))
    G = dict(m.groups)
    yukler, adimlar = [], [Step('on_yuk', 'static', (),
                                ('displacement', 'stress'),
                                active_gaps=True)]
    A = {}
    for ad in ('FL1_Z0', 'FL2_Z1'):
        # oturma halkası ayrı etikettir (NUT_SEAT/HEAD_SEAT); bu grup dış yüz
        A[ad] = _alan(m.nodes, m.elems, G[ad][1])
    for i, p in enumerate(loads_n):
        adlar = []
        for ad in A:
            y = PressureLoad(f'P{i}_{ad}', ad, -p / A[ad])
            yukler.append(y)
            adlar.append(y.name)
        adimlar.append(Step(f'P{i}', 'static', tuple(adlar),
                            ('displacement', 'stress'), active_gaps=True,
                            pretension_mode='lock'))
    # eksenel tutamak: flanş 1 dış yüzünün θ = 0 orta düzlemindeki bir düğümü
    orta = np.intersect1d(G['FL1_N_Z0'][1], G['FL1_N_MID'][1])
    dis = orta[np.argmax(np.hypot(m.nodes[orta, 0], m.nodes[orta, 1]))]
    G['FL1_N_TUTAMAK'] = ('node', np.array([dis]))
    m = dataclasses.replace(m, groups=G)
    model, beyan = flange_sector_model(
        m, flange_material, bolt_material, preload_force=float(preload_n),
        bcs=(DisplacementBC('tutamak', 'FL1_N_TUTAMAK', (2,)),),
        loads=tuple(yukler))
    return dataclasses.replace(model, steps=tuple(adimlar)), beyan


def load_eccentricity(geom: FlangeGeometry) -> float:
    """Yayılı yük merkezi − cıvata çemberi [m] (halka − oturma dairesi)."""
    ri, ro, rb = geom.inner_radius, geom.outer_radius, geom.bolt_circle_radius
    b = math.pi / geom.n_bolts                      # yarım sektör açısı
    A = b * (ro ** 2 - ri ** 2)
    S = 2 / 3 * (ro ** 3 - ri ** 3) * math.sin(b)
    a = math.pi / 4 * geom.bearing_diameter ** 2
    return (S - a * rb) / (A - a) - rb


def flange_response(geom, flange_material, bolt_material, preload_n, loads_n,
                    mesh=None) -> dict:
    """Ön yük + yük taraması: F_b, N, C, ayrılma yükü.

    ``separation_load_n``: N(P) = 0 kökü, YALNIZ tarama kökü kuşatıyorsa
    (son adımda temas kuvveti ≤ 0,02·F_i) doğrusal ara değerle; değilse None
    + ``separation_status``."""
    loads_n = sorted(float(p) for p in loads_n)
    model, beyan = concentric_flange_model(geom, flange_material,
                                           bolt_material, preload_n, loads_n,
                                           mesh)
    sonuc = solve_steps(model)
    satir = []
    for p, r in zip([0.0] + loads_n, sonuc):
        Fb = float(r.info['pretension']['on_yuk']['section_force'])
        t = r.info['contact']['ara_yuz']
        N = float(t['total_force'])
        tepki = float(np.abs(r.reaction[:, 2].sum()))
        if tepki > BALANCE_REL_TOL * max(preload_n, p) + 1e-6 * preload_n:
            raise FlangeCaseError(f'P = {p:.1f} N: tutamak tepkisi {tepki:.3e}'
                                  ' N — yük dengesi bozuk')
        satir.append({'external_load_n': p, 'bolt_force_n': Fb,
                      'contact_force_n': N,
                      'balance_rel': (Fb - p - N) / preload_n,
                      'open_fraction': float(1 - np.mean(t['active'])),
                      'load_share': None if p == 0 else (Fb - preload_n) / p})
    P = np.array([s['external_load_n'] for s in satir])
    N = np.array([s['contact_force_n'] for s in satir])
    ps, durum = None, 'sweep_does_not_reach_separation'
    k = np.flatnonzero(N <= 0.02 * preload_n)
    if k.size:
        i = int(k[0])
        ps = float(P[i - 1] + (P[i] - P[i - 1]) * N[i - 1]
                   / max(N[i - 1] - N[i], 1e-30))
        durum = 'ok'
    return {'status': 'ok', 'label': UNVERIFIED_LABEL,
            'n_dof': int(sonuc[0].info['n_dof']), 'preload_n': float(preload_n),
            'steps': satir, 'load_share_initial': satir[1]['load_share'],
            'separation_load_n': ps, 'separation_status': durum,
            'load_eccentricity_m': load_eccentricity(geom),
            'declared': beyan, 'results': sonuc, 'model': model}


def closed_form_joint(size, bolt_count, grip_m, member_material,
                      property_class='8.8') -> dict:
    """Depodaki kapalı form (``BoltedJointAnalyzer``): F_i, k_b, k_m, C."""
    from hrma.analysis.bolted_joint import BoltedJointAnalyzer
    a = BoltedJointAnalyzer(size=size, property_class=property_class,
                            bolt_count=bolt_count,
                            grip_length_mm=grip_m * 1e3,
                            member_material=member_material)
    r = a.stiffness()
    Fi = a.preload()['preload_N']
    C = r['joint_constant_C']
    return {'preload_n': Fi, 'k_bolt_n_per_m': r['k_bolt_N_per_m'],
            'k_member_n_per_m': r['k_member_N_per_m'], 'load_share': C,
            'separation_load_n': Fi / (1 - C), 'tensile_area_m2':
            a.A_t_mm2 * 1e-6, 'notes': list(r['notes'])}


def compare_with_closed_form(resp, cf, geom) -> dict:
    """3B ⟷ kapalı form; ``nominal_area``: k_b gövde alanıyla (3B cıvata
    nominal çapta) yeniden kurulmuş kapalı form."""
    A = math.pi / 4 * geom.bolt_diameter ** 2
    oran = A / cf['tensile_area_m2']
    kb = cf['k_bolt_n_per_m'] * oran
    Cn = kb / (kb + cf['k_member_n_per_m'])
    C3 = resp['load_share_initial']
    ps = resp['separation_load_n']
    return {'load_share_3d': C3, 'load_share_closed_form': cf['load_share'],
            'load_share_closed_form_nominal_area': Cn,
            'bolt_area_ratio': oran,
            'load_share_rel': C3 / cf['load_share'] - 1,
            'load_share_rel_nominal_area': C3 / Cn - 1,
            'separation_rel_to_own_c': None if ps is None else
            ps / (resp['preload_n'] / (1 - C3)) - 1}


def two_material_member_stiffness(E_stiff, E_soft, soft_length, grip, d_bolt):
    """İki malzemeli sıkma paketinin k_m'i [N/m] (Wileman 1991 bağıntısı,
    Musto eşdeğer modülüyle).

    E_eff = 1/(1/E_ms + n(1/E_ls − 1/E_ms)), n = l_ls/l. Kaynak: K. H. Brown
    vd., *Guideline for Bolted Joint Design and Analysis: Version 1.0*,
    SAND2008-0371 (2008) denk. 19–21; Wileman çelik katsayıları depodaki
    ``bolted_joint._WILEMAN_CONSTANTS`` (tek kaynak)."""
    from hrma.analysis.bolted_joint import _WILEMAN_CONSTANTS
    if not (E_stiff >= E_soft > 0 and 0 <= soft_length <= grip and d_bolt > 0):
        raise FlangeCaseError('E_stiff ≥ E_soft > 0 ve 0 ≤ l_ls ≤ l olmalı')
    n = soft_length / grip
    Ee = 1.0 / (1.0 / E_stiff + n * (1.0 / E_soft - 1.0 / E_stiff))
    k = _WILEMAN_CONSTANTS['steel']
    return Ee * d_bolt * k['A'] * math.exp(k['B'] * d_bolt / grip)
