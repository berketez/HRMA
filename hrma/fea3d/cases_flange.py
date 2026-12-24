"""Cıvatalı flanş vakası (F2b): ön yük, ayrılma, gerilme — tek sektör.

Ağ ve model iskeleti ``blok_aglari.flange_bolt_sector`` /
``flange_sector_model``: iki flanş + cıvata, çevrimsel simetri, KESİN tek
yönlü temas (Signorini), ön yük kesiti. Bu modül yükü, adımları ve depodaki
kapalı formla (``analysis.bolted_joint``; Shigley §8-5…8-9, Wileman 1991)
kıyası ekler. Hesaplanamayan alan ``None`` + ``*_status``.

YÜK DURUMU (beyan)
------------------
Cıvata başına dış çekme P, iki flanşa eşit ve zıt yayılı basınçla verilir;
nereden girdiği (``load_zone``) sonucu değiştirir (NASA-STD-5020B Ek A.4):
``outer_faces`` oturma halkası dışındaki dış yüzler; ``under_head`` baş ve
somun oturma halkası (yük giriş düzlemi = sıkma boyunun uçları, n = 1);
``('band', r0, r1)`` dış yüzün [r0, r1] yarıçap bandı (boru cidarından giren
yük); ``('ring', r0, r1)`` cıvata eksenine uzaklığı [r0, r1] olan yüzler.
Kendi kendine dengeli yük; eksenel rijit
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
from hrma.fea3d.surface import face_node_ids

__all__ = ['FlangeCaseError', 'concentric_flange_model', 'load_eccentricity',
           'flange_response', 'contact_summary', 'parting_load',
           'separation_load',
           'effective_stiffnesses', 'ring_prying_input',
           'closed_form_joint', 'compare_with_closed_form',
           'two_material_member_stiffness']

#: Tek düğüm tutamağının tepkisi / P (yük dengesi kapısı).
BALANCE_REL_TOL = 1e-6
UNVERIFIED_LABEL = 'doğrulanmamış büyüklük'
#: Ayrılma aramasının basamağı (tahminin payı) ve basamak sayısı: tahminin
#: sekiz katına kadar bakılır.
SEPARATION_SCAN, SEPARATION_SCAN_STEPS = 0.1, 80


class FlangeCaseError(SolverError):
    """Flanş vakası kurulamadı ya da sonucu kabul edilmedi."""


def _alan(nodes, elems, yuz):
    """Birim basıncın z bileşkesi [m²]: eğri kenarlı yüzde köşe üçgeni
    alanından farklıdır (ölçüldü: %2), yük dengesi bununla kurulur."""
    f = pressure_load(nodes, elems, yuz, 1.0).reshape(-1, 3)
    return abs(float(f[:, 2].sum()))


def _yuk_yuzu(m, G, flans, zone, r_b):
    """``load_zone``un yüz kümesi (k, 2)."""
    dis = {'FL1': 'FL1_Z0', 'FL2': 'FL2_Z1'}[flans]
    if zone == 'outer_faces':
        return np.asarray(G[dis][1])
    if zone == 'under_head':
        return np.asarray(G[{'FL1': 'FL1_NUT_SEAT',
                             'FL2': 'FL2_HEAD_SEAT'}[flans]][1])
    if isinstance(zone, tuple) and len(zone) == 3 and \
            zone[0] in ('band', 'ring'):
        yuz = np.asarray(G[dis][1])
        c = m.nodes[face_node_ids(m.elems, yuz)[:, :3]].mean(axis=1)
        ro = np.hypot(c[:, 0] - (r_b if zone[0] == 'ring' else 0.0), c[:, 1])
        sec = yuz[(ro >= zone[1]) & (ro <= zone[2])]
        if not len(sec):
            raise FlangeCaseError(f'yük bandı {zone[1:]} m hiçbir ağ yüzü '
                                  'içermiyor — n_rad artırın')
        return sec
    if isinstance(zone, tuple) and len(zone) == 2 and zone[0] == 'radius':
        return _yaricapta_yuz(m, np.asarray(G[dis][1]), float(zone[1]))
    raise FlangeCaseError(f"load_zone {zone!r}: 'outer_faces', 'under_head', "
                          "('band'|'ring', r0, r1) ya da ('radius', r)")


def _yaricapta_yuz(m, yuz, r_yuk):
    """İç kenardan dışa sıralı yüzlerden, bileşkesi ``r_yuk``a en yakın takım.

    Aynı yarıçaptaki yüzler (θ = 0'a göre ayna çiftleri) birlikte girer."""
    c = m.nodes[face_node_ids(m.elems, yuz)[:, :3]].mean(axis=1)
    f = np.abs(np.array([pressure_load(
        m.nodes, m.elems, yuz[i:i + 1], 1.0).reshape(-1, 3)[:, 2].sum()
        for i in range(len(yuz))]))
    ro = np.round(np.hypot(c[:, 0], c[:, 1]), 7)
    sira = np.argsort(ro, kind='stable')
    son = np.flatnonzero(np.r_[np.diff(ro[sira]) > 0, True])
    merkez = np.cumsum(f[sira] * c[sira, 0])[son] / np.cumsum(f[sira])[son]
    k = int(np.argmin(np.abs(merkez - r_yuk)))
    return yuz[np.sort(sira[:son[k] + 1])]


def _yuk_merkezi(m, yuz, r_b):
    """(bileşkenin cıvata eksenine radyal kaçıklığı, yükün eksene ortalama
    uzaklığı) [m]."""
    f = pressure_load(m.nodes, m.elems, yuz, 1.0).reshape(-1, 3)[:, 2]
    ro = np.hypot(m.nodes[:, 0] - r_b, m.nodes[:, 1])
    return (float(np.sum(f * m.nodes[:, 0]) / np.sum(f)) - r_b,
            float(np.sum(f * ro) / np.sum(f)))


def concentric_flange_model(geom: FlangeGeometry, flange_material,
                            bolt_material, preload_n, loads_n, mesh=None,
                            load_zone='outer_faces'):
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
    A, merkez = {}, []
    for ad in ('FL1', 'FL2'):
        yuz = _yuk_yuzu(m, G, ad, load_zone, geom.bolt_circle_radius)
        G[ad + '_LOAD'] = ('face', yuz)
        A[ad + '_LOAD'] = _alan(m.nodes, m.elems, yuz)
        merkez.append(_yuk_merkezi(m, yuz, geom.bolt_circle_radius))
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
    kac, uzak = np.mean(merkez, axis=0)
    beyan = list(beyan) + [f'load zone {load_zone!r}, resultant '
                           f'{kac * 1e3:+.3f} mm from the bolt '
                           'axis (positive outwards)']
    model = dataclasses.replace(
        model, steps=tuple(adimlar),
        mesh_params=dict(model.mesh_params, load_zone=str(load_zone),
                         load_resultant_offset_m=float(kac),
                         load_mean_radius_m=float(uzak)))
    return model, beyan


def load_eccentricity(geom: FlangeGeometry) -> float:
    """Yayılı yük merkezi − cıvata çemberi [m] (halka − oturma dairesi)."""
    ri, ro, rb = geom.inner_radius, geom.outer_radius, geom.bolt_circle_radius
    b = math.pi / geom.n_bolts                      # yarım sektör açısı
    A = b * (ro ** 2 - ri ** 2)
    S = 2 / 3 * (ro ** 3 - ri ** 3) * math.sin(b)
    a = math.pi / 4 * geom.bearing_diameter ** 2
    return (S - a * rb) / (A - a) - rb


def contact_summary(model, t, geom):
    """Temas bileşkesinin cıvata eksenine uzaklığı [m] (artı: dışarıda),
    iç kenardaki (conta yanı) en büyük açıklık [m] ve pul çapının içindeki
    temas kuvveti [N] (sıkmanın kendisi; dış kenarda kaldıraç teması kalır)."""
    x = model.nodes[np.asarray(model.gaps[0].pairs)[:, 0]]
    f = np.asarray(t['force'], dtype=float)
    ro = np.hypot(x[:, 0], x[:, 1])
    ic = np.abs(ro - geom.inner_radius) <= 1e-6 * geom.inner_radius
    bas = np.hypot(x[:, 0] - geom.bolt_circle_radius, x[:, 1]) <= \
        0.5 * geom.bearing_diameter * (1 + 1e-9)
    return {'contact_under_head_n': float(f[bas].sum()),
            'contact_resultant_offset_m': None if not f.sum() > 0 else
            float(np.sum(f * x[:, 0]) / f.sum()) - geom.bolt_circle_radius,
            'inner_edge_gap_m': float(np.max(np.asarray(t['gap'])[ic]))}


def parting_load(loads_n, clamp_n, preload_n, share):
    """Pul altındaki temasın ``share``·F_i'ye indiği yük [N].

    Kaldıraçlı flanşta toplam temas hiç sıfırlanmaz (dış kenar dayalı kalır);
    sıkmanın bittiğini cıvatanın altındaki temas gösterir. Eşik iki basamağın
    arasındaysa doğrusal ara değer; taranan yüklerin ötesindeyse son iki
    basamağın doğrusu uzatılır (eğri yatıklaştığı için erken, güvenli)."""
    P, N = (np.asarray(v, dtype=float) for v in (loads_n, clamp_n))
    N = N / preload_n
    if P.size < 2 or np.any(np.diff(P) <= 0):
        raise FlangeCaseError('ayrılma için artan en az iki yük gerekir')
    k = np.flatnonzero(N <= share)
    if k.size and k[0] == 0:                    # ilk basamakta bitmiş
        return float(P[0])
    i = int(k[0]) if k.size else P.size - 1
    if not N[i - 1] > N[i]:
        raise FlangeCaseError('pul altındaki temas yükle azalmıyor')
    return float(P[i - 1] + (P[i] - P[i - 1]) * (N[i - 1] - share)
                 / (N[i - 1] - N[i]))


def separation_load(condensed, step, load_n, shortening, geom, share,
                    guess_n):
    """Pul altındaki temasın ilk kez ``share``·F_i'ye indiği yük [N].

    ``condensed``: ``contact_condensed.CondensedContact``; ``step`` adımının
    yükü ``load_n``dir ve çarpanla büyütülür. Yük ``guess_n``in onda biri
    adımlarla artırılır, eşiğin ilk aşıldığı aralıkta kök bulunur: iki yük
    arasında ara değer YOK. ``parting_load`` aynı eşiğin, elde yalnız birkaç
    yük basamağı varken kullanılan kestirimidir."""
    from scipy.optimize import brentq
    seen = {'active': None}

    def excess(p):
        state = condensed.solve(step, shortening, scale=p / load_n,
                                active=seen['active'])
        seen['active'] = state.active
        t = {'force': state.force, 'gap': state.gap}
        return contact_summary(condensed.model, t, geom)[
            'contact_under_head_n'] / condensed.preload - share

    low = SEPARATION_SCAN * guess_n
    if excess(low) <= 0:
        return low
    for k in range(2, SEPARATION_SCAN_STEPS + 1):
        high = k * SEPARATION_SCAN * guess_n
        if excess(high) <= 0:
            return float(brentq(excess, low, high, rtol=1e-6))
        low = high
    raise FlangeCaseError(f'pul altındaki temas {low:.0f} N yükte de '
                          f'bitmiyor (tahmin {guess_n:.0f} N)')


def flange_response(geom, flange_material, bolt_material, preload_n, loads_n,
                    mesh=None, load_zone='outer_faces', max_dof=None) -> dict:
    """Ön yük + yük taraması: F_b, N, C, ayrılma yükü.

    ``separation_load_n``: N(P) = 0 kökü, YALNIZ tarama kökü kuşatıyorsa
    (son adımda temas kuvveti ≤ 0,02·F_i) doğrusal ara değerle; değilse None
    + ``separation_status``."""
    loads_n = sorted(float(p) for p in loads_n)
    model, beyan = concentric_flange_model(geom, flange_material,
                                           bolt_material, preload_n, loads_n,
                                           mesh, load_zone)
    sonuc = solve_steps(model, max_dof=max_dof)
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
                      'load_share': None if p == 0 else (Fb - preload_n) / p,
                      'shortening_m': float(r.info['pretension']['on_yuk'][
                          'shortening']),
                      **contact_summary(model, t, geom)})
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
            'load_eccentricity_m': model.mesh_params[
                'load_resultant_offset_m'], 'load_zone': load_zone,
            'load_mean_radius_m': model.mesh_params['load_mean_radius_m'],
            'declared': beyan, 'results': sonuc, 'model': model}


def effective_stiffnesses(resp) -> dict:
    """3B'den etkin k_b ve k_m [N/m]; YALNIZ ``under_head`` yükünde (n = 1).

    Ön yük kısalması δ = F_i (1/k_b + 1/k_m) ve C = k_b/(k_b + k_m) →
    1/k_b = (1 − C) δ/F_i, 1/k_m = C δ/F_i."""
    if resp['load_zone'] != 'under_head':
        raise FlangeCaseError('etkin rijitlikler yalnız under_head yükünde '
                              'ayrılır (öteki bölgelerde C = n·φ)')
    e = abs(resp['steps'][0]['shortening_m']) / resp['preload_n']
    C = resp['load_share_initial']
    return {'k_bolt_n_per_m': 1 / ((1 - C) * e), 'k_member_n_per_m':
            1 / (C * e)}


def closed_form_joint(size, bolt_count, grip_m, member_material,
                      property_class='8.8', member_thicknesses_m=None,
                      loading_planes_m=None, geom=None,
                      load_offset_m=None, bearing_diameter_m=None,
                      method='stiffness') -> dict:
    """Depodaki kapalı form (``BoltedJointAnalyzer``): F_i, k_b, k_m, C.

    ``member_thicknesses_m`` verilirse C = n·φ (NASA-STD-5020B Denk. 47/56);
    ``geom`` + ``load_offset_m`` (yük bileşkesi − cıvata çemberi, içeride < 0)
    verilirse ``bolt_force(P)`` kaldıraçlı cıvata kuvvetini de döndürür."""
    from hrma.analysis.bolted_joint import BoltedJointAnalyzer
    ek = {}
    if member_thicknesses_m is not None:
        ek['load_introduction'] = {
            'member_thicknesses_mm': [t * 1e3 for t in member_thicknesses_m],
            'loading_planes_mm': None if loading_planes_m is None else
            [z * 1e3 for z in loading_planes_m], 'method': method,
            'bearing_diameter_mm': None if bearing_diameter_m is None else
            bearing_diameter_m * 1e3}
    if geom is not None:
        ek['prying'] = ring_prying_input(geom, load_offset_m)
    a = BoltedJointAnalyzer(size=size, property_class=property_class,
                            bolt_count=bolt_count,
                            grip_length_mm=grip_m * 1e3,
                            member_material=member_material, **ek)
    r = a.stiffness()
    Fi = a.preload()['preload_N']
    n = 1.0 if a._lif is None else a._lif['n_bolt']
    C = n * r['joint_constant_C']
    Ca = r['joint_constant_C'] * (1.0 if a._lif is None
                                  else a._lif['n_separation'])
    return {'load_introduction_factor': n, 'stiffness_factor_phi':
            r['joint_constant_C'],
            'bolt_force': lambda P: a.bolt_force_with_prying(P, Fi, C, r),
            'preload_n': Fi, 'k_bolt_n_per_m': r['k_bolt_N_per_m'],
            'k_member_n_per_m': r['k_member_N_per_m'], 'load_share': C,
            'separation_load_n': Fi / (1 - Ca), 'tensile_area_m2':
            a.A_t_mm2 * 1e-6, 'notes': list(r['notes'])}


def ring_prying_input(geom: FlangeGeometry, load_offset_m) -> dict:
    """``FlangeGeometry`` → ``BoltedJointAnalyzer(prying=...)`` girdisi [mm]."""
    if load_offset_m is None:
        raise FlangeCaseError('kaldıraç için load_offset_m zorunlu')
    w = geom.outer_radius - geom.inner_radius - geom.hole_diameter
    rc = 0.5 * (geom.outer_radius + geom.inner_radius)
    return {'load_radius_mm': (geom.bolt_circle_radius + load_offset_m) * 1e3,
            'bolt_radius_mm': geom.bolt_circle_radius * 1e3,
            'outer_radius_mm': geom.outer_radius * 1e3,
            'rings': [(w * 1e3, t * 1e3, rc * 1e3) for t in
                      (geom.thickness_1, geom.thickness_2)]}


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
