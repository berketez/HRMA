# -*- coding: utf-8 -*-
"""Yan yük doğrulama vakasının kurulumu: Baars ve ark. 2012, TOP nozul, NPR 25.

Ürüne bağlı DEĞİL. Burada yalnız KURULUM vardır (kontur, ağ, koşullar, sonda
yerleri, istatistik penceresi, kaba çözümden başlangıç alanı); kabul hükmü
``data/cfd3d_referans/a5/olcut_a5.json``ındır (kilitli, okunur) ve burada
verilmez. Koşu: ``python -m hrma.cfd3d.cases_sideload --out DİZİN --hours 10``
(sürücü ``sideload_run.py``; zaman doğru ``unsteady`` + ``urans3.Urans3D``,
A17). Eski betik ``native/cfd/tools/jet3b/yan_yuk.py`` aynı işi yapar.

KONTUR: metin koordinat vermiyor, ama Şekil 6a-d'nin kontur çizgisi raporun
PDF'inde vektördür (``baars_kontur.py`` → ``baars_2012_top_kontur.json``).
Uçları metindeki iki bağımsız sayıya oturur (18,40 ve √38). Boğazdan önceki
yakınsak bölüm yayımlanmamıştır: :data:`CONVERGENT` bir VARSAYIMDIR.
"""

from __future__ import annotations

import json
import math
import pathlib

import numpy as np

from . import plume3d as pl
from .nozzle_mesh import graded, graded_count, segment_nodes

SCHEMA = 'hrma-sideload-setup/1'
ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / 'data' / 'cfd3d_referans' / 'a5' / 'kurulum'
CONTOUR_FILE = DATA / 'baars_2012_top_kontur.json'

#: Deney koşulları (B12 = NASA NTRS 20120014182; sayfalar PDF).
CASE = {
    'name': 'baars_2012_top_npr25',
    'throat_radius_m': 0.01905,            # s. 9
    'p0_pa': 932190.0,                     # s. 9: 9,2 atm
    'T0_K': 340.0,                         # s. 9
    'npr': 25.0,                           # s. 10; s. 13: serbest ayrılma (FSS)
    'separation_x_over_rt': 6.0,           # s. 12: "around x_s/r* = 6"
    'separation_band_x_over_rt': 0.45,     # s. 9: port aralığı
    'kulite_x_over_rt': (9.73, 12.07, 14.40, 16.73),        # s. 10
    'kulite_azimuths': 8,                                   # s. 10: Δθ = 45°
    'static_ports': 37,                                     # s. 9
}
GAMMA, R_AIR = 1.4, 287.053                # olcut_a5.json: gamma, R_hava
#: Yakınsak bölüm VARSAYIMI: r* cinsinden yay ve giriş yarıçapı, derece.
CONVERGENT = {'arc_over_rt': 1.5, 'inlet_radius_over_rt': 2.5,
              'half_angle_deg': 30.0, 'straight_over_rt': 0.5,
              'basis': 'varsayım; B12 yakınsak bölümü vermiyor'}
#: Ortam sıcaklığı raporda yok; plenumla aynı alınır (VARSAYIM).
#: Dudak kalınlığı / çıkış yarıçapı: ağ seçimi, deney ölçüsü değil.
LIP_FRACTION = 0.1
AMBIENT_T_K = 340.0
#: Hava viskozitesi: Sutherland. Katsayılar A17 (tools/cfd3d_a5_kisa.py) ile
#: aynı; White, Viscous Fluid Flow künyesi okunmadı: KAYNAK DOĞRULANMADI.
AIR = {'law': 'sutherland', 'mu_ref': 1.716e-5, 'T_ref': 273.0, 'S': 111.0,
       'prandtl': 0.72, 'prandtl_turbulent': 0.9, 'turbulent': True}
#: İç şoklu akış ayarı (C3 onarımı, tools/euler3d/onarim.py SOK_VAN_ALBADA).
SCHEME = {'limiter': 'van_albada', 'shock_sensor': 'continuous',
          'shock_band_flux': 'hll'}
#: Serbest akım türbülansı ν̃/ν (NASA TMR, SA: 3–5).
FREESTREAM_NU = 3.0


class SideLoadError(ValueError):
    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


def ambient_pressure(case=CASE):
    return case['p0_pa'] / case['npr']


def read_contour_file(path=CONTOUR_FILE):
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as e:
        raise SideLoadError('contour_missing', f'{path}: {e}') from e
    if data.get('schema') != 'hrma.cfd3d.kontur/1':
        raise SideLoadError('contour_schema', f'{path}: {data.get("schema")!r}')
    return data


def top_shape(x, Rd, theta_n, theta_e, length, r_exit):
    """Boğaz arkası yay + teğet parabol; r* cinsinden, x ≥ 0."""
    xn = Rd * math.sin(theta_n)
    rn = 1.0 + Rd * (1.0 - math.cos(theta_n))
    a, b = math.tan(theta_n), math.tan(theta_e)
    xq = (r_exit - rn + a * xn - b * length) / (a - b)
    rq = rn + a * (xq - xn)
    # Bézier x(t)'nin kökü: x tekdüze artar, t kapalı biçimde bulunur.
    A, B = xn - 2.0 * xq + length, 2.0 * (xq - xn)
    x = np.asarray(x, float)
    C = xn - x
    t = np.clip(-2.0 * C / (B + np.sqrt(np.maximum(B * B - 4.0 * A * C, 0.0))),
                0.0, 1.0)
    curve = (1 - t) ** 2 * rn + 2 * t * (1 - t) * rq + t * t * r_exit
    arc = 1.0 + Rd - np.sqrt(np.maximum(Rd * Rd - np.minimum(x, xn) ** 2, 0.0))
    return np.where(x < xn, arc, curve)


def contour(case=CASE, points=(40, 40, 160), path=CONTOUR_FILE):
    """(x, r) [m]; x = 0 boğaz. Dönen ikinci değer: dayanak sözlüğü."""
    data = read_contour_file(path)
    fit = data['top_uyumu']
    length = data['denetim']['cikis_x_bolu_rt']['metin']
    re_ = math.sqrt(38.0)
    c = CONVERGENT
    Ru, half = c['arc_over_rt'], math.radians(c['half_angle_deg'])
    ang = np.linspace(-half, 0.0, points[0], endpoint=False)
    up = np.stack([Ru * np.sin(ang), 1.0 + Ru * (1.0 - np.cos(ang))], 1)
    rc = c['inlet_radius_over_rt']
    x1 = up[0, 0] - (rc - up[0, 1]) / math.tan(half)
    # Koni ile silindir arasında aynı yarıçaplı yay (kırık köşe yok).
    x2 = x1 - Ru * math.tan(0.5 * half)
    ang = np.linspace(0.0, half, 12)
    corner = np.stack([x2 + Ru * np.sin(ang), rc - Ru * (1.0 - np.cos(ang))], 1)
    head = np.array([[x2 - c['straight_over_rt'], rc]])
    x = np.concatenate([np.linspace(0.0, 1.2, points[1], endpoint=False),
                        np.linspace(1.2, length, points[2])])
    down = np.stack([x, top_shape(
        x, fit['Rd_bolu_rt'], math.radians(fit['theta_n_derece']),
        math.radians(fit['theta_e_derece']), length, re_)], 1)
    down[0], down[-1] = (0.0, 1.0), (length, re_)
    out = np.concatenate([head, corner, up, down]) * case['throat_radius_m']
    return out, {'diverging': data['nitelik'], 'fit': fit, 'converging': c}


def stations(case=CASE, count=8, path=CONTOUR_FILE):
    """Sonda yerleri: 4 × 8 dinamik ve 37 statik port (x, r, θ) [m, rad]."""
    c, _ = contour(case, path=path)
    rt = case['throat_radius_m']
    x = np.array(case['kulite_x_over_rt']) * rt
    ports = np.array(read_contour_file(path)['duvar_basinci_pw_bolu_pa'][
        f'{case["npr"]:.1f}'])[:, 0] * rt
    return {'dynamic': {'x_m': x.tolist(),
                        'r_m': np.interp(x, c[:, 0], c[:, 1]).tolist(),
                        'theta_rad': (2 * math.pi * np.arange(count)
                                      / count).tolist()},
            'static': {'x_m': ports.tolist(),
                       'r_m': np.interp(ports, c[:, 0], c[:, 1]).tolist(),
                       'theta_rad': [0.5 * math.pi, -0.5 * math.pi]}}


def measured_pressure(npr, path=CONTOUR_FILE):
    """Şekil 6'nın statik portları: (x/r*, p_w/p_a)."""
    d = read_contour_file(path)['duvar_basinci_pw_bolu_pa']
    key = f'{float(npr):.1f}'
    if key not in d:
        raise SideLoadError('no_measurement', f'NPR {npr}; var olanlar {sorted(d)}')
    return np.array(d[key])


# --- ağlar ------------------------------------------------------------------------

def _apply_conditions(mesh, case):
    pa = ambient_pressure(case)
    for p in mesh['patches']:
        k = p['kind']
        if k == 'slip_wall':
            p['kind'], p['params'] = 'noslip_adiabatic', {}
        elif k == 'inlet_total':
            p['params'] = {'p0': case['p0_pa'], 'T0': case['T0_K']}
        elif k in ('farfield', 'outlet_pressure'):
            # Alan sonu da durgun uzak alandır: çıkan akışta ikisi aynı işlevdir
            # (p = p_a), geri dönen akışta 'outlet_pressure' SA'nın ν̃'sünü
            # İÇERİDEN alıyor (e3_viscous.hpp ``boundary``) ve çıkış girdabında
            # ν̃/ν 7,6e10'a tırmandı (ölçüldü, 23 Ara 2026).
            p['kind'] = 'farfield'
            p['params'] = {'p': pa, 'T': AMBIENT_T_K, 'u': 0.0, 'stagnant': True}
    return mesh


def full_mesh(n_theta=48, *, first_cell=5.0e-6, jet_length=3.0, far_radius=2.0,
              growth=1.2, axial_cell=None, case=CASE):
    """Tam çevre nozul + jet + ortam (``plume_mesh``), bütün duvarlar kaymaz.

    ``n_theta``: çevredeki hücre (4'ün katı). Boy ve büyüme A17'nin maliyet
    ağıyla aynı seçilir ki bütçe tablosu bu ağa da uysun.
    ``axial_cell``: ıraksak bölümün en büyük eksen hücresi [r*]. Verilmezse hücre
    çevredekiyle eş boyutludur; N_θ 24'te ayrılma yerinde 1,1 r* eder, deneyin
    port aralığının (0,45 r*) iki katından fazla (ölçüldü, 24 Ara 2026).
    """
    from .mesh3d import validate
    from .plume_mesh import plume_mesh
    if n_theta % 8:
        raise SideLoadError('bad_n_theta', 'n_theta 8\'in katı olmalı')
    c, _ = contour(case)
    # Deney nozulunun dudak kalınlığı yayımlanmadı: 0,1·r_e ağ seçimidir
    # (A32'den beri ``plume_mesh`` kalınlık uydurmaz, çağıran verir).
    mesh = plume_mesh(c, n_core=n_theta // 4, first_cell=first_cell,
                      lip_thickness=LIP_FRACTION * float(c[-1, 1]),
                      **({} if axial_cell is None else dict.fromkeys(
                          ('h_exit', 'h_max'),
                          float(axial_cell) * case['throat_radius_m'])),
                      growth=growth, growth_axial=growth, jet_length=jet_length,
                      far_radius=far_radius, upstream=0.4, check=False)
    # Koşullardan ÖNCE denetlenir: sözleşme denetimi çıkıştaki T'yi ve uzak
    # alanın 'stagnant' anahtarını tanımaz, çekirdek ikisini de ister.
    mesh['meta'].update(n_theta=int(n_theta), validation=validate(mesh))
    return _apply_conditions(mesh, case)


def coarse_mesh(*, first_cell=5.0e-6, h_throat=1.0e-3, h_sep=1.5e-3,
                h_exit=5.0e-3, jet_length=3.0, far_radius=2.0, growth=1.2,
                angle_deg=5.0, nozzle_only=False, case=CASE):
    """Eksenel simetrik dilim (kaba çözüm): nozul, jet, dış halka, yan.

    ``nozzle_only``: yalnız nozul içi; çıkış düzlemi durgun ortama açılır.
    Ayrılmış bölge ortamdan doğrudan dolar, çözüm dakikalar içinde oturur.
    """
    c, _ = contour(case)
    rt = case['throat_radius_m']
    re_, x_e = float(c[-1, 1]), float(c[-1, 0])
    de = 2.0 * re_
    marks = [(float(c[0, 0]), 2.5e-3), (0.0, h_throat), (4.0 * rt, h_sep),
             (8.0 * rt, h_sep), (x_e, h_exit)]
    x = [np.array([marks[0][0]])]
    for (a, h0), (b, h1) in zip(marks, marks[1:]):
        s = segment_nodes(b - a, h0, h1, growth, max(h0, h1))
        x.append(a + s[1:])
        x[-1][-1] = b
    x = np.concatenate(x)
    down = segment_nodes(jet_length * de, h_exit, 2.5 * h_exit, 1.1, 2.5 * h_exit)
    xd = x_e + down
    xs = np.concatenate([x, xd[1:]])
    rw = np.where(xs <= x_e, np.interp(xs, c[:, 0], c[:, 1]), re_)
    # Işınsal: duvardan eksene, ilk hücre first_cell. Jette tabaka çabuk açılır:
    # duvarın µm'lik çizgileri aşağı akışa uzayınca en-boyu binlerce olan
    # hücrelerde yerel zaman adımlı SA ıraksadı (ölçüldü, 23 Ara 2026).
    grow = np.clip((xs - x_e) / de, 0.0, None)
    d1 = 0.045 * rw
    d0 = np.minimum(first_cell * (1.0 + 2000.0 * grow), 0.4 * d1)
    n = graded_count(rw, d0, d1, growth)
    s, _ = graded(n, rw, d0, d1)
    r = (rw[:, None] - s)[:, ::-1]
    r[:, 0], r[:, -1] = 0.0, rw
    X = np.broadcast_to(xs[:, None], r.shape)
    ie = len(x) - 1
    if nozzle_only:
        mesh = pl.wedge_mesh({'nozzle': (X[:ie + 1], r[:ie + 1])}, {
            ('nozzle', 'i-'): ('inlet', 'inlet_total'),
            ('nozzle', 'i+'): ('outlet', 'outlet_pressure'),
            ('nozzle', 'j-'): ('axis', 'symmetry'),
            ('nozzle', 'j+'): ('nozzle_wall', 'slip_wall')}, angle_deg=angle_deg,
            meta={'exit_diameter_m': de, 'x_exit_m': x_e, 'jet_length_m': 0.0,
                  'first_cell_m': float(first_cell), 'case': case['name'],
                  'nozzle_only': True})
        return _apply_conditions(mesh, case)
    lip = 0.05 * re_
    nl = 2 * graded_count(np.array([0.5 * lip]), np.array([first_cell]),
                          np.array([0.2 * lip]), growth)
    half, _ = graded(nl // 2, np.array([0.5 * lip]), np.array([first_cell]),
                     np.array([0.2 * lip]))
    half = half[0]
    lip_r = np.concatenate([half, lip - half[-2::-1]])
    out = lip + segment_nodes(far_radius * de - re_ - lip, first_cell,
                              0.25 * de, 1.25, 0.25 * de)
    ro = re_ + np.concatenate([lip_r, out[1:]])
    ro[-1] = far_radius * de
    i0 = len(lip_r) - 1
    # Dış halka da aynı nedenle yarım çapta eşit büyüyen dağılıma açılır.
    n_out = len(ro) - 1
    even, _ = graded(n_out, np.array([ro[-1] - re_]), np.array([0.02 * re_]),
                     np.array([0.25 * de]))
    w = np.clip((xd - x_e) / (0.5 * de), 0.0, 1.0)
    w = (w * w * (3.0 - 2.0 * w))[:, None]
    r_out = (1.0 - w) * ro[None] + w * (re_ + even[0])[None]
    r_out[:, 0], r_out[:, -1] = re_, ro[-1]
    xu = x_e - segment_nodes(0.4 * de, h_exit, 2.5 * h_exit, 1.2, 2.5 * h_exit)[::-1]
    xu[-1] = x_e
    grid = lambda a, b: tuple(np.broadcast_to(q, (len(a), len(b)))
                              for q in (a[:, None], b[None]))
    planes = {'nozzle': (X[:ie + 1], r[:ie + 1]), 'jet': (X[ie:], r[ie:]),
              'outer': (np.broadcast_to(xd[:, None], r_out.shape), r_out),
              'side': grid(xu, ro[i0:])}
    tags = {('nozzle', 'i-'): ('inlet', 'inlet_total'),
            ('nozzle', 'j-'): ('axis', 'symmetry'),
            ('nozzle', 'j+'): ('nozzle_wall', 'slip_wall'),
            ('jet', 'j-'): ('axis', 'symmetry'),
            ('jet', 'i+'): ('outlet', 'outlet_pressure'),
            ('outer', 'i-'): ('lip', 'slip_wall'),
            ('outer', 'i+'): ('outlet', 'outlet_pressure'),
            ('outer', 'j+'): ('farfield', 'farfield'),
            ('side', 'i-'): ('upstream', 'farfield'),
            ('side', 'j-'): ('outer_wall', 'slip_wall'),
            ('side', 'j+'): ('farfield', 'farfield')}
    mesh = pl.wedge_mesh(planes, tags, angle_deg=angle_deg, meta={
        'exit_diameter_m': de, 'x_exit_m': x_e, 'jet_length_m': jet_length * de,
        'first_cell_m': float(first_cell), 'case': case['name']})
    return _apply_conditions(mesh, case)


# --- başlangıç alanı ----------------------------------------------------------------

def viscosity(T, air=AIR):
    return air['mu_ref'] * (T / air['T_ref']) ** 1.5 * (
        (air['T_ref'] + air['S']) / (T + air['S']))


def start_field(mesh, *, attached_to=6.0, case=CASE):
    """1B izantropik nozul akışı ``attached_to``·r*'a dek, ötesi durgun ortam.

    Yalnız kaba kararlı çözümün başlangıç tahminidir; ayrılmanın yeri buradan
    DEĞİL çözümden çıkar (``attached_to`` ile duyarlılığı sınanır).
    """
    from .run3d import isentropic_mach
    c, _ = contour(case)
    rt, g = case['throat_radius_m'], GAMMA
    pa = ambient_pressure(case)
    cut = attached_to * rt
    ratio = np.maximum((c[:, 1] / rt) ** 2, 1.0)
    mach = np.where(c[:, 0] < 0.0, isentropic_mach(ratio, g, False),
                    isentropic_mach(ratio, g, True))
    out = []
    for block in mesh['blocks']:
        q = pl.cell_centres(block['nodes'])
        x, r = q[..., 0], np.hypot(q[..., 1], q[..., 2])
        inside = block['name'].startswith('nozzle') & (x < cut)
        m = np.interp(x, c[:, 0], mach)
        t = 1.0 + 0.5 * (g - 1.0) * m * m
        p = np.where(inside, case['p0_pa'] / t ** (g / (g - 1.0)), pa)
        T = np.where(inside, case['T0_K'] / t, AMBIENT_T_K)
        wall = np.interp(x, c[:, 0], c[:, 1])
        u = np.where(inside, m * np.sqrt(g * R_AIR * T), 0.0)
        u = u * np.clip(1.0 - r / wall, 1e-4, 1.0) ** (1.0 / 7.0)
        rho = p / (R_AIR * T)
        zero = np.zeros_like(rho)
        U = pl.conserved(rho, u, zero, zero, p, g)
        out.append(np.ascontiguousarray(np.concatenate(
            [U, FREESTREAM_NU * viscosity(T)[None]])))
    return out


def revolve(coarse, U, mesh):
    """Kaba dilim çözümünü tam çevre ağına taşır (en yakın üç hücre, ters uzaklık).

    Hız (x, r) bileşenleri hücrenin açısına döndürülür. Duvar tabakasında
    uzaklık duvara dik boyla ölçülsün diye (x, r) yerine (x/ölçek, r) aranır.
    """
    from scipy.spatial import cKDTree
    groups = ('nozzle', 'jet', 'outer', 'side')
    source = {}
    for block, u in zip(coarse['blocks'], U):
        c = pl.cell_centres(block['nodes'])[:, :, 0]
        r = np.hypot(c[..., 1], c[..., 2])
        w = u[:, :, :, 0]
        ur = (w[2] * c[..., 1] + w[3] * c[..., 2]) / r          # ρ v_r
        kin = 0.5 * (w[2] ** 2 + w[3] ** 2 - ur ** 2) / w[0]    # teğet pay (≈ 0)
        source[block['name']] = (np.stack([c[..., 0].ravel(), r.ravel()], 1),
                                 np.stack([w[0], w[1], ur, w[4] - kin, w[5]]
                                          ).reshape(5, -1))
    stretch = 20.0        # en-boy: eksen aralığı / duvara dik aralık
    out, rest = [], None
    for ib, block in enumerate(mesh['blocks']):
        name = block['name'].split('_')[0]
        if name in groups[1:] and coarse['meta'].get('nozzle_only'):
            # Kaba çözüm yalnız nozulu kapsar: dışarısı durgun ortamla başlar.
            rest = start_field(mesh) if rest is None else rest
            out.append(rest[ib])
            continue
        if name not in groups or name not in source:
            raise SideLoadError('no_source', f'{block["name"]} için kaba blok yok')
        xy, w = source[name]
        c = pl.cell_centres(block['nodes'])
        r = np.hypot(c[..., 1], c[..., 2])
        tree = cKDTree(xy / [stretch, 1.0])
        d, k = tree.query(np.stack([c[..., 0].ravel() / stretch, r.ravel()], 1), 3)
        a = 1.0 / np.maximum(d, 1e-12) ** 2
        a /= a.sum(1, keepdims=True)
        v = (w[:, k] * a).sum(-1).reshape((5,) + r.shape)
        rr = np.maximum(r, 1e-30)
        out.append(np.ascontiguousarray(np.stack([
            v[0], v[1], v[2] * c[..., 1] / rr, v[2] * c[..., 2] / rr, v[3], v[4]])))
    return out


def seed_mode_one(mesh, U, amplitude=1.0e-3, case=CASE):
    """Ayrılmış bölgeye bir kez verilen m = 1 basınç bozuntusu (yarıçapla artar).

    Simetrik alan sayısal gürültüden asimetriye çok geç geçer (A17: 1,1 ms
    sonra 7e-3 N). Bozuntu yalnız BAŞLANGIÇTIR, koşu boyunca zorlama yoktur;
    geçiş süresi istatistiğe girmez.
    """
    if not 0.0 <= amplitude < 0.05:
        raise SideLoadError('bad_seed', f'genlik {amplitude!r} ∉ [0; 0,05)')
    rt, out = case['throat_radius_m'], []
    for block, u in zip(mesh['blocks'], U):
        if not block['name'].startswith('nozzle'):
            out.append(u)
            continue
        c = pl.cell_centres(block['nodes'])
        g = np.clip((c[..., 0] / rt - 7.0) / 2.0, 0.0, 1.0)
        shape = 1.0 + amplitude * g * c[..., 1] / (math.sqrt(38.0) * rt)
        p = pl.primitive(u[:5], GAMMA)[4]
        v = u.copy()
        v[4] += (shape - 1.0) * p / (GAMMA - 1.0)
        out.append(np.ascontiguousarray(v))
    return out


# --- ölçüler ------------------------------------------------------------------------

def wall_curve(mesh, solver, patch_name='nozzle_wall'):
    """Çevre ortalamalı duvar basıncı: (x [m], p [Pa]), x'e göre sıralı."""
    xs, ps = [], []
    for q, p in enumerate(mesh['patches']):
        if p['name'] != patch_name:
            continue
        c = pl.cell_centres(mesh['blocks'][p['block']]['nodes'])[:, -1, :, 0]
        (i0, i1), (k0, k1) = p['range']
        xs.append(c[i0:i1, k0:k1].mean(1))
        ps.append(np.asarray(solver.wall_pressure(q)).mean(1))
    x, p = np.concatenate(xs), np.concatenate(ps)
    order = np.argsort(x, kind='stable')
    x, p = x[order], p[order]
    ux, inv = np.unique(np.round(x, 9), return_inverse=True)
    return ux, np.bincount(inv, p) / np.bincount(inv)


def separation_point(x, p, p_ambient):
    """Ayrılma başlangıcı: duvar basıncının ilk en küçük değeri (x), ya da None.

    B12 s. 12 ayrılmayı "statik basıncın hızlı yükselişi" ile tanımlıyor. En
    küçük değerden sonra basınç p_a'nın en az 0,2'si kadar yükselmiyorsa akış
    ayrılmamıştır.
    """
    down = np.flatnonzero(x > 0.0)
    if down.size < 3:
        return None
    k = down[0]
    for i in down:
        if p[i] < p[k]:
            k = i
        elif p[i] - p[k] > 0.2 * p_ambient:
            return float(x[k])
    return None


# --- pencere ve bütçe ---------------------------------------------------------------

def run_plan(cells, *, dt_s=2.5e-6, lowest_hz=250.0, periods=20, flushes=3.0,
             calls_per_step=31.6, us_per_cell_call=1.0, checkpoint_s=1800.0,
             case=CASE):
    """İstatistik penceresi, geçiş ve süre tahmini.

    ``periods``: kilitli ölçüt K4 (≥ 20 dönem). ``lowest_hz``: B12 s. 12'nin
    10–250 Hz bandının ÜST ucu; 10 Hz ucu 2 s ister ve bütçeye sığmaz (A17).
    ``calls_per_step`` ve ``us_per_cell_call``: A17 ölçümü (kaba ağ; alt sınır).
    Geçiş: ``flushes`` × (nozul boyu / geri akış hızı ~ 0,1 a₀) — VARSAYIM;
    gerçek geçiş sonu ``stats.transient_end`` ile koşudan bulunur.
    """
    window = periods / lowest_hz
    a0 = math.sqrt(GAMMA * R_AIR * case['T0_K'])
    transient = flushes * 18.4 * case['throat_radius_m'] / (0.1 * a0)
    steps = int(math.ceil((window + transient) / dt_s))
    seconds = steps * calls_per_step * cells * us_per_cell_call * 1e-6
    return {'dt_s': dt_s, 'window_s': window, 'transient_s': transient,
            'steps': steps, 'lowest_resolved_hz': lowest_hz,
            'sampling_hz': 1.0 / dt_s, 'checkpoint_every_s': checkpoint_s,
            'wall_days_serial_lower_bound': seconds / 86400.0,
            'basis': 'A17 maliyet ölçümü; tek iş parçacığı, alt sınır'}


if __name__ == '__main__':                    # sürücü: sideload_run.py
    from hrma.cfd3d.sideload_run import main
    raise SystemExit(main())
