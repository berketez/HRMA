# -*- coding: utf-8 -*-
"""3B nozul akışının çalışma anı kapısı: aynı girdiyle 2B koşu ve fark hükmü.

3B alan ancak iki koşul birden sağlanırsa yayımlanır:

1. 3B ve 2B çözüm yakınsadı;
2. dört ölçü bantta: kütle debisi, vakum itkisi, duvar basıncının istasyon
   ortalaması farkı ve en büyük farkı.

Neden 2B: nozul eksenel simetriktir, doğru cevap iki çözücüde aynıdır. 2B
çözücü 22 Aralık 2026'da deneyle ölçüldü (debi, itki, duvar basıncı farkı en
çok %6,5; karar K15). Kapı 3B ağ, arayüz eşlemesi ve sınır koşulu hatalarını
yakalar; iki çözücünün ortak model hatasını YAKALAMAZ (kalorik mükemmel gaz,
aynı akı ve sınır formülleri). Bu cümle yanıtta da yazar.

SÜRTÜNMELİ KOŞU. 2B çözücünün sürtünmeli, türbülanslı koşusu bu nozullarda
kapı için kullanılamıyor (ÖLÇÜLDÜ, 23 Ara 2026, sıvı örnek: 800 K cidarda
``cfl_floor``; 2000 K'de 150 s'de türbülans kalıntısı inmedi). Kıyas bu yüzden
sürtünmesiz 2B koşuyladır: debi ve duvar basıncı doğrudan, itki SÜRTÜNME
KUVVETİ GERİ EKLENEREK (eksenel momentum dengesi: F_sürtünmesiz ≈ F + D).
Sürtünme kuvvetinin kendisi bu kapıyla doğrulanmaz; yanıtta öyle yazar.
"""

from __future__ import annotations

import math
import time

import numpy as np

#: Çözücünün "kalıntı artık inmiyor" nedenleri (steady_control.hpp).
PLATEAU_REASONS = ('residual_plateau', 'residual_stalled')

#: Bantlar BİZİM KARARIMIZ (22-23 Ara 2026), literatür değeri değildir. Dayanak:
#: önceki gün ölçülen farklar, sıvı örneği, 2B 240×48'e göre: ``n_core`` 16'da
#: debi −%0,53, itki −%0,86; 32'de −%0,020 ve −%0,090
#: (native/cfd/tools/ag3b/OLCUM.md). Kabul belgesi koşudan önce yazıldı:
#: docs/scofield/raw/OH/V310/ekran-cfd3b/OLCUT.md, G1.
MASS_FLOW_BAND = 0.010
THRUST_BAND = 0.010
WALL_PRESSURE_MEAN_BAND = 0.020      # istasyon ortalaması |p3/p2 − 1|
WALL_PRESSURE_MAX_BAND = 0.010       # en büyük |p3 − p2| / P0

#: 2B kıyas ağı (eksenel, ışınsal). 3B düzeylerinin hepsinden incedir; kıyas
#: ağı 3B düzeyiyle birlikte değişmez, yoksa iki hata birlikte küçülürdü.
REFERENCE_GRID = (240, 48)
#: Sınır kapanışının mertebesi: 3B çözücü ve 2B kıyas HER ZAMAN aynı mertebede.
#: 2'ye geçiş ölçüldü (24 Ara 2026, G8): ölçü de yüz değerinden alınınca üç
#: örnekte fark mertebe 1'dekiyle aynı büyüklükte (debi %0,34–0,54, itki
#: %0,48–0,71); kaba sıvı ağında boğazın hemen arkasındaki TEK duvar yüzü %1,02
#: ile %1 bandını aşıyor. Kazanç olmadığı için 1 kalır.
REFERENCE_BOUNDARY_ORDER = 1

#: Kararlı 2B çözüm eşiği: 3B koşununkiyle aynı (``run3d.RESIDUAL_TOLERANCE``;
#: ölçüm orada). Ürünün 2B ucu 1e-8 ister; kapı yüzde birlik fark ölçer.
REFERENCE_RESIDUAL_TOLERANCE = 1.0e-5

#: CFL tavanı merdiveni: kalıntı bir basamakta takılırsa koşu o durumdan bir
#: sonraki tavanla sürer. ÖLÇÜLDÜ (23 Ara 2026): hangi tavanın takılmadığı
#: motora bağlı. Katı örnek, 2B 240×48: sınırsız 7e-4'te, 1e3 1,1e-6'da takıldı,
#: 3e2 1e-6'ya indi; hibrit örnek, 3B kaba: sınırsız 1,7e-5'te takıldı, 1e3 indi.
#: Yakınsayan bütün tavanlar debide altı basamak aynı kökü verdi.
CFL_LADDER = (1.0e3, 3.0e2, 1.0e2)


def _step(row):
    """(kalıntı çağrısı, kalıntı): 2B çözücü sözlük, 3B demet döndürür."""
    if isinstance(row, dict):
        return int(row['residual_calls']), float(row['residual'])
    return int(row[7]), float(row[2])


def climb(solve, state, options, ladder=CFL_LADDER):
    """``solve(durum, seçenek)``i merdivenin basamaklarıyla dener.

    Yalnız kalıntı takılması (``PLATEAU_REASONS``) bir sonraki
    basamağa geçirir; süre bütçesi, iptal ve fiziksel olmayan durum geçirmez.
    Dönen rapora toplam çağrı (``calls_total``), birleşik geçmiş
    (``history_total``) ve denenen tavanlar (``cfl_caps``) eklenir.
    """
    calls, history, caps = 0, [], []
    for cap in ladder:
        report = solve(state, dict(options, cfl_max=cap))
        caps.append(cap)
        history += [[calls + n, r] for n, r in map(_step, report['steps'])]
        calls += int(report['residual_calls'])
        if report['converged'] or report['reason'] not in PLATEAU_REASONS:
            break
        state = report['U']
    return dict(report, calls_total=calls, history_total=history, cfl_caps=caps)


BANDS = (
    ('mass_flow', MASS_FLOW_BAND),
    ('thrust_vacuum', THRUST_BAND),
    ('wall_pressure_mean', WALL_PRESSURE_MEAN_BAND),
    ('wall_pressure_max', WALL_PRESSURE_MAX_BAND),
)


class ReferenceNotConverged(RuntimeError):
    """2B kıyas koşusu yakınsamadı: kapı kurulamaz, 3B alan yayımlanmaz."""


def build_reference_grid(contour, grid=REFERENCE_GRID):
    """Ürünün 2B CFD ucuyla aynı ızgara kuralı (``app._cfd_build_grid``)."""
    from hrma.cfd.grid_axisym import build_grid_from_wall
    p = np.asarray(contour, dtype=float)
    z = np.linspace(p[0, 0], p[-1, 0], int(grid[0]) + 1)
    return build_grid_from_wall(z, np.interp(z, p[:, 0], p[:, 1]), int(grid[1]))


def _minmod(a, b):
    return np.where(a * b > 0.0, np.where(np.abs(a) < np.abs(b), a, b), 0.0)


def wall_face_pressure(grid, w, gamma, order=REFERENCE_BOUNDARY_ORDER):
    """Kaygan duvar yüzü basıncı p* (2B), minmod'lu kenar durumundan.

    p* bağıntısı 2B çözücünün kendi işlevidir (``euler_core.
    wall_star_pressure_trrs``; Toro, 3. bs., §4.3.2). Oradaki
    ``wall_star_pressure`` hücre merkezi durumunu kullanır (birinci mertebe);
    3B çekirdek ``wall_pressure``da rekonstrükte kenar durumunu kullandığı için
    burada da kenar durumu alınır, yoksa kıyas iki ayrı büyüklüğü ölçerdi.
    """
    from hrma.cfd.euler_core import (extrapolate_face_states,
                                     wall_star_pressure_trrs)
    n = grid.face_j[:, -1] / np.linalg.norm(grid.face_j[:, -1], axis=-1,
                                            keepdims=True)
    ghost = w[:, -1].copy()
    vn = np.sum(ghost[:, 1:3] * n, -1)
    ghost[:, 1:3] -= 2.0 * vn[:, None] * n
    e = (w[:, -1] + 0.5 * _minmod(w[:, -1] - w[:, -2], ghost - w[:, -1])
         if order == 1 else extrapolate_face_states(w[:, -1], w[:, -2]))
    mn = np.sum(e[:, 1:3] * n, -1) / np.sqrt(gamma * e[:, 3] / e[:, 0])
    return wall_star_pressure_trrs(e[:, 3], mn, gamma)


def _measure_2d(g, U, gas, order=REFERENCE_BOUNDARY_ORDER):
    """Kıyas ölçüleri. ``order`` 2'de çıkış ve cidar YÜZÜNÜN durumu okunur (şemanın
    kendi dışdeğeri); hücre merkezi okununca itkide %1,2'lik sahte fark çıkıyordu."""
    from hrma.cfd import euler_core as ec
    k = gas['gamma']
    w = ec.cons_to_prim_axisym(U, k)
    e = w[-1] if order == 1 else ec.extrapolate_face_states(w[-1], w[-2])
    un = np.sum(e[:, 1:3] * g.face_i[-1], -1)
    return {
        'grid': [int(g.ni), int(g.nj)],
        'mass_flow_kg_s': float(np.sum(e[:, 0] * un)),
        'thrust_vacuum_n': float(np.sum(
            e[:, 0] * e[:, 1] * un + e[:, 3] * g.face_i[-1, :, 0])),
        'wall_x_m': 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1]),
        'wall_pressure_pa': wall_face_pressure(g, w, k, order),
    }


def reference_2d(native, contour, gas, *, p_back=None,
                 tol=REFERENCE_RESIDUAL_TOLERANCE,
                 progress=None, time_budget_s=0.0, grid=REFERENCE_GRID):
    """Aynı girdiyle 2B eksenel simetrik Euler koşusu ve kıyas ölçüleri."""
    from hrma.cfd.steady import _isentropic_initial_state
    started = time.perf_counter()
    g = build_reference_grid(contour, grid)
    U0 = _isentropic_initial_state(g, gas['P0'], gas['T0'], gas['gamma'],
                                   gas['R'], Pb=p_back)[0]
    # Kıyas AYNI sınır mertebesinde yapılır: 3B sıvı/duvar kapanışı 1'dedir ve
    # bantlar iki çözücü de 1'deyken ölçüldü. 2B sürücünün varsayılanı 3.1.0'da
    # 2 oldu; örnek sıvıda cidar basıncının en büyük farkı o hâlde %1,28'di
    # (bant %1) ve hiçbir 3B alan yayımlanmıyordu (ölçüldü 23 Ara 2026).
    solver = native.solver.AxisymSolver(
        g, Pb=p_back, boundary_order=REFERENCE_BOUNDARY_ORDER, **gas)

    def attempt(state, options):
        return solver.solve(np.ascontiguousarray(state), options=options,
                            progress=progress, time_budget_s=time_budget_s)
    r = climb(attempt, U0, dict(tol_residual=tol, settle_tol=tol,
                                max_steps=2000, max_residual_calls=100000))
    if not r['converged']:
        raise ReferenceNotConverged(
            f"{r['reason']}, residual {r['residual']:.1e}")
    return dict(_measure_2d(g, np.asarray(r['U']), gas,
                            REFERENCE_BOUNDARY_ORDER), model='inviscid',
                residual=float(r['residual']),
                residual_calls=r['calls_total'],
                seconds=time.perf_counter() - started)


def _row(name, value, reference, difference, band):
    ok = bool(math.isfinite(difference) and abs(difference) <= band)
    return {'name': name, 'value_3d': value, 'value_2d': reference,
            'difference': difference if math.isfinite(difference) else None,
            'band': band, 'within_band': ok}


def average_over(edges, x, p):
    """Parçalı doğrusal p(x)'in [edges[n], edges[n+1]] aralıklarındaki ortalaması."""
    x, p = np.asarray(x, float), np.asarray(p, float)
    area = np.concatenate([[0.0], np.cumsum(0.5 * (p[1:] + p[:-1])
                                            * np.diff(x))])

    def integral(at):
        q = np.clip(np.searchsorted(x, at) - 1, 0, len(x) - 2)
        t = at - x[q]
        slope = (p[q + 1] - p[q]) / (x[q + 1] - x[q])
        return area[q] + p[q] * t + 0.5 * slope * t * t
    edges = np.asarray(edges, float)
    return np.diff(integral(edges)) / np.diff(edges)


def judge(run, reference, p0_pa, friction_shown=True):
    """3B ölçülerini 2B'ye karşı tartar.

    run: ``mass_flow_kg_s``, ``thrust_vacuum_n``, ``friction_axial_n`` (yalnız
    sürtünmeli koşuda), ``wall_pressure_pa`` (duvar
    yüzü başına), ``wall_edges_m`` (yüz sınırları, x artan).

    Duvar basıncında 3B yüzün değeri o yüzün ORTALAMASIDIR; bu yüzden ince 2B
    eğri aynı yüz aralığında ortalanıp kıyaslanır. (Tersi, kaba 3B noktaları
    arasını doğrusal doldurmak, boğazda ara değer hatasını akış farkı diye
    ölçerdi.) 2B'nin kapsamadığı uç yüzler kıyasa girmez.

    ``friction_shown`` False (cidar tabakası çözülmedi): itki satırında yalnız
    fark yayımlanır; toplam yazılsa sürtünme ondan geri çıkardı.
    """
    band = dict(BANDS)
    edges = np.asarray(run['wall_edges_m'], float)
    p3 = np.asarray(run['wall_pressure_pa'], float)
    x2 = np.asarray(reference['wall_x_m'], float)
    inside = (edges[:-1] >= x2[0]) & (edges[1:] <= x2[-1])
    p2 = np.full(len(p3), np.nan)
    first, last = np.flatnonzero(inside)[[0, -1]]
    p2[first:last + 1] = average_over(edges[first:last + 2], x2,
                                      reference['wall_pressure_pa'])
    centre = 0.5 * (edges[1:] + edges[:-1])[inside]
    p3i, p2i = p3[inside], p2[inside]
    rel = np.abs(p3i / p2i - 1.0)
    dif = np.abs(p3i - p2i)
    q = int(np.argmax(dif))

    friction = run.get('friction_axial_n')
    thrust = run['thrust_vacuum_n'] + (friction or 0.0)
    rows = [
        _row('mass_flow', run['mass_flow_kg_s'], reference['mass_flow_kg_s'],
             run['mass_flow_kg_s'] / reference['mass_flow_kg_s'] - 1.0,
             band['mass_flow']),
        _row('thrust_vacuum' if friction is None else 'thrust_plus_friction',
             thrust, reference['thrust_vacuum_n'],
             thrust / reference['thrust_vacuum_n'] - 1.0,
             band['thrust_vacuum']),
        _row('wall_pressure_mean', None, None, float(np.mean(rel)),
             band['wall_pressure_mean']),
        dict(_row('wall_pressure_max', float(p3i[q]), float(p2i[q]),
                  float(dif[q] / p0_pa), band['wall_pressure_max']),
             x_m=float(centre[q])),
    ]
    if friction is not None and not friction_shown:
        rows[1].update(value_3d=None, value_2d=None)
    passed = all(r['within_band'] for r in rows)
    return {
        'verdict': 'within_band' if passed else 'outside_band',
        'rows': rows,
        'stations_compared': int(inside.sum()),
        'reference_grid': reference['grid'],
        'reference_model': 'inviscid',
        'friction_verified': None if friction is None else False,
        'basis': ('3D result compared with a 2D axisymmetric run of the same '
                  'inputs; the bands are an HRMA decision based on measured '
                  'differences, not a literature value. The two solvers share '
                  'the gas model and the flux and boundary formulas, so this '
                  'check does not test those.'),
    }
