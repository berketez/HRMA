"""FEA'nın nozul cidarı: CAD planının çizdiği nozul gövdesi (3.1.0, G6 + H6).

3.0.x'te köprü motorun tek hazne cidarını nozul boyunca da kullanıyordu
(örnek hibrit 5,47 mm, katı 2,00 mm). Çizilen motorda nozulu ayrı bir gövde
taşır: planın ``nozzle_housing`` parçası (H10 10,5 mm, S09 7,5 mm; kütle, tam
montaj STEP'i ve 3B sahne de onu kullanır). Ağ o parçanın kesitini aynen
taşır; burada yeni sayı yoktur.

* **Kontur gövdenin iç yüzüdür**, gaz konturu değil. Gövdenin içindekiler
  (grafit boğaz, yalıtım, ablatif astar) dayanıma sayılmaz; basıncı gövdeye
  aktarırlar: iç yüzde p(z), motorun gaz konturundan okunur.
  (H6, 24 Ara: ilk hâl gaz konturunu tutup eti "eşdeğer" inceltiyordu. Aynı
  gövdenin bağımsız ağıyla kıyasta boğaz önünde ortalama gerilmeyi %60–80
  yüksek, boğaz ardında %40'a kadar düşük veriyordu; çünkü p·r/t eşitliği
  yalnız silindirde geçerlidir. Ölçüm: ``olcum/govde_ayri_ag.txt``.)
* **Eksenel kuvvet** motorun gaz konturununkidir: içteki parçalar itişi
  gövdenin oturma konisine verir (``GasContourPressure``, statik denge).
* **Hazneden gövdeye geçiş.** Çizilen motorda silindirin ucunda gövdeden de
  kalın bir flanş halkası vardır; bu eksenel simetrik modelde yalnız geçiş
  konisi olarak durur, silindir yanında, 3:1 eğimle
  (``closeout_wall.EXTENSION_TAPER_RATIO``). Oradaki gerilme hükme girmez
  (``joint_band``); birleşimi 3B "cıvatalı flanş" işi çözer.
* **Sıvı motor.** Soğutmasız nozulda planın L10'u ``nozzle_wall_profile``dır
  (gaz konturu + radyal et). Soğutmalıda gövde dış kabuktur (köprü, dik et).
* **Isıl hesap** nozulun tek parça çizimini kullanır (``thermal_wall_m``):
  çözücü tek malzemelidir ve nozul malzemesini çözer. Tek parça çizimin eti
  metal gövdenin etidir; çizilen boğaz eki ondan inceyse (küçük motor) ekin
  eti alınır (T27). Böylece hesap gerçek ekten kalın bir cidara güvenmez,
  sıcak (güvenli) yanda kalır.

Kayıt kod ve sayı taşır, cümle taşımaz; metni ekran sözlüğü yazar.
"""
from __future__ import annotations

import copy

import numpy as np

from hrma.analysis.closeout_wall import EXTENSION_TAPER_RATIO

__all__ = ['drawn_nozzle_wall', 'join_chamber', 'joint_band',
           'GasContourPressure', 'axial_pressure_force', 'housing_pressure',
           'HOUSING_PARTS', 'OFFSET_MODE']

#: Planda nozul gövdesinin kimliği (``part_throat_insert``).
HOUSING_PARTS = {'solid': 'S09', 'hybrid': 'H10'}
#: Çizilen dış yüz iç yüzden yarıçap doğrultusunda ötelenir (STEP, STL, plan).
OFFSET_MODE = 'radial'
#: Gövde kesitinin örnek sayısı (çizim ayrıntısı; ağ sıklığı değil) ve düşey
#: basamağın eğimli kenara dönüştüğü boy [m]. Sonuca etkisi ölçüldü: 0,25 ve
#: 1 mm basamak boyunda hüküm gerilmesi %0,3'ten az oynar.
PROFILE_SAMPLES = 160
STEP_RAMP_M = 5e-4
#: Geçiş konisinin köşelerine konan yardımcı noktanın uzaklığı [m].
JOINT_CORNER_M = 5e-4


def _single_piece(motor_results, layout):
    """Tek parça nozul çizimi (``nozzle_wall_profile``): (radyal et [m], kaynak)."""
    from hrma.export.cad_visualization import nozzle_wall_profile
    from hrma.export.motor_geometry import normalise_export_geometry
    if layout == 'solid':
        body = motor_results.get('motor_geometry')
        if not isinstance(body, dict):
            raise ValueError('motor_geometry')
    else:
        body = normalise_export_geometry(copy.deepcopy(motor_results))[0]
    p = nozzle_wall_profile(body, unit='m')
    design, t = p['wall_design'], float(p['wall'])
    if not (np.isfinite(t) and t > 0.0):
        raise ValueError('wall')
    return t, ('two_layer_stack' if design.get('two_layer') else
               'published' if design.get('published') else 'drawing_rule')


def _drawn_insert_m(motor_results):
    """Çizilen boğaz ekinin boğazdaki eti [m]; yayımlanmadıysa sonsuz."""
    from hrma.export.nozzle_body import is_drawn
    ek = (is_drawn(motor_results.get('nozzle_geometry')) or {}).get('insert')
    return float(ek['thickness_mm']) / 1000.0 if ek else float('inf')


def _bound(profile, z, upper):
    """Kapalı kesit çokgeninin ``z``lerdeki alt ya da üst sınırı (yarıçap)."""
    a, b = profile, np.roll(profile, -1, axis=0)
    pick, r = ((np.maximum, np.full(z.shape, -np.inf)) if upper else
               (np.minimum, np.full(z.shape, np.inf)))
    lo, hi = np.minimum(a[:, 0], b[:, 0]), np.maximum(a[:, 0], b[:, 0])
    for k in np.flatnonzero(hi > lo):                  # düşey kenar sınır değil
        i = (z >= lo[k]) & (z <= hi[k])
        w = (z[i] - a[k, 0]) / (b[k, 0] - a[k, 0])
        r[i] = pick(r[i], a[k, 1] + w * (b[k, 1] - a[k, 1]))
    return r


def _housing(motor_results, layout, points):
    """Planın nozul gövdesi: (iç kontur [z, r], radyal et, anma eti [m],
    malzeme). z = 0 gövdenin ön yüzü = yakınsak girişi."""
    from hrma.export.assembly_full import size_full_motor
    plan = size_full_motor(motor_results, layout)
    part = next((p for p in plan['parts']
                 if p['id'] == HOUSING_PARTS[layout]), None)
    if part is None:
        raise ValueError('housing_not_drawn')
    P = np.asarray(part['geometry']['profile_rz_mm'], dtype=float) / 1000.0
    P[:, 0] -= P[:, 0].min()
    son = float(P[:, 0].max())
    dy = np.abs(P[:, 0] - np.roll(P[:, 0], -1)) < 1e-9     # düşey kenarlar
    basamak = np.unique(P[dy, 0])
    basamak = basamak[(basamak > 1e-9) & (basamak < son - 1e-9)]
    z = np.sort(np.concatenate([
        np.linspace(0.0, son, PROFILE_SAMPLES + 1), P[:, 0],
        basamak - 0.5 * STEP_RAMP_M, basamak + 0.5 * STEP_RAMP_M]))
    z = z[(z >= 0.0) & (z <= son)]
    # basamağın içinde nokta kalmaz: iki yanı düz çizgiyle birleşir
    z = z[[not np.any(np.abs(basamak - v) < 0.5 * STEP_RAMP_M - 1e-12)
           for v in z]]
    z = z[np.r_[True, np.diff(z) > 1e-7]]
    r = _bound(P, z, upper=False)
    if not np.all(np.isfinite(r)) or np.any(
            r < np.interp(z, points[:, 0], points[:, 1]) - 1e-9):
        raise ValueError('housing_profile')
    t = _bound(P, z, upper=True) - r
    if not np.all(np.isfinite(t)) or np.any(t <= 0.0):
        raise ValueError('housing_wall')
    return (np.column_stack([z, r]), t,
            float(part['dims']['wall_thickness_mm']['value']) / 1000.0,
            part['material']['key'])


def drawn_nozzle_wall(motor_results, layout, points):
    """Çizilen nozul cidarı; ``(kayıt, None)`` ya da ``(None, neden kodu)``.

    ``points``: gaz tarafı nozul konturu [z, r] (m), z = 0 yakınsak girişi.
    Kayıtta ``wall_m`` çizilen anma eti; ``contour`` (N, 2) ağın iç yüzü,
    ``thickness_m`` (N,) onun nokta başına radyal etidir.
    """
    pts = np.asarray(points, dtype=float)
    try:
        t_tek, kaynak = _single_piece(motor_results, layout)
    except Exception as exc:  # noqa: BLE001 — neden adıyla kayda geçer
        return None, f'nozzle_not_drawn:{type(exc).__name__}'
    out = {'source': kaynak, 'part': None, 'one_piece_wall_m': t_tek,
           'thermal_wall_m': min(t_tek, _drawn_insert_m(motor_results)),
           'wall_m': t_tek, 'material': None, 'contour': pts}
    if layout not in HOUSING_PARTS:
        return dict(out, thickness_m=np.full(len(pts), t_tek)), None
    try:
        kontur, t, anma, malzeme = _housing(motor_results, layout, pts)
    except Exception as exc:  # noqa: BLE001 — neden adıyla kayda geçer
        return None, f'housing_not_sized:{type(exc).__name__}'
    return dict(out, source='assembly_plan', part=HOUSING_PARTS[layout],
                wall_m=anma, material=malzeme, contour=kontur,
                thickness_m=t), None


class GasContourPressure:
    """Çizilen gövdenin iç yüzündeki normal basınç p(z) [Pa].

    ``profile(z, r)`` motorun basınç işlevidir (r: gaz yarıçapı); gövdede r
    gaz konturundan okunur. İki yerde değişir:

    * **Oturma konisi** (0 … ``seat_end_m``): grafit ve astar sürtünmesiz
      oturur; onlara etkiyen eksenel gaz kuvveti gövdeye yalnız bu yüzün
      normal basıncıyla geçebilir. Basınç ``seat_factor`` katıdır; kat,
      gövdenin eksenel toplamını motorun gaz konturununkine eşitler
      (statik denge, katsayı seçimi değil).
    * **Geçiş konisi** (``-blend_m`` … 0): çizilen motorda orası flanş
      halkasının içidir, gaz değmez; basınç sıfırdır.
    """

    def __init__(self, profile, gas_points, blend_m=0.0, seat_end_m=0.0,
                 seat_factor=1.0):
        g = np.asarray(gas_points, dtype=float)
        self.profile, self.z, self.r = profile, g[:, 0], g[:, 1]
        self.blend_m, self.seat_end_m = float(blend_m), float(seat_end_m)
        self.seat_factor = float(seat_factor)

    def __call__(self, z, r):
        z = np.asarray(z, dtype=float)
        p = np.asarray(self.profile(z, np.where(
            z < self.z[0], np.asarray(r, float),
            np.interp(z, self.z, self.r))), dtype=float)
        p = np.where((z > -self.blend_m) & (z < 0.0), 0.0, p)
        return np.where((z >= 0.0) & (z < self.seat_end_m),
                        self.seat_factor * p, p)


def axial_pressure_force(contour, pressure, cuts=()):
    """İç yüz basıncının eksenel bileşkesi [N], +z çıkışa doğru (kenar × 8
    noktalı Gauss; ``cuts``: basıncın kırıldığı z'ler)."""
    c = np.asarray(contour, dtype=float)
    z = np.unique(np.concatenate([c[:, 0], [
        v for v in cuts if c[0, 0] < v < c[-1, 0]]]))
    r = np.interp(z, c[:, 0], c[:, 1])
    xi, w = np.polynomial.legendre.leggauss(8)
    xi, w = 0.5 * (xi + 1.0), 0.5 * w
    dz, dr = np.diff(z)[:, None], np.diff(r)[:, None]
    zz, rr = z[:-1, None] + dz * xi, r[:-1, None] + dr * xi
    return -float(np.sum(pressure(zz, rr) * 2.0 * np.pi * rr * dr * w))


def housing_pressure(profile, gas_points, contour, blend_m, gas_axial_n,
                     cuts=()):
    """``GasContourPressure`` ve oturma konisinin kat sayısı.

    ``contour``: gövdenin iç yüzü (z ≥ 0); ``gas_axial_n``: nozulda gazın
    eksenel kuvveti (+z), motorun gaz konturundan."""
    c = np.asarray(contour, dtype=float)
    son = float(c[int(np.argmin(c[:, 1])), 0])
    duz = GasContourPressure(profile, gas_points)
    koni = axial_pressure_force(c[c[:, 0] <= son], duz, cuts)
    ard = axial_pressure_force(c[c[:, 0] >= son], duz, cuts)
    if not koni > 0.0:
        raise ValueError('the housing pocket has no seat cone')
    kat = (float(gas_axial_n) - ard) / koni
    if not (np.isfinite(kat) and kat > 0.0):
        raise ValueError('the axial load of the nozzle cannot be seated')
    return GasContourPressure(profile, gas_points, blend_m, son, kat)


def joint_band(contour, blend_m, r_chamber_m, t_chamber_m, decay_factor):
    """Hükme girmeyen birleşim aralığı (z_a, z_b) [m]: geçiş konisi ve
    silindirin kenar sönüm boyu (``decay_factor``·√(R t)); çizilen motorda
    orada flanş halkası vardır, ağda yoktur."""
    d = decay_factor * np.sqrt((r_chamber_m + 0.5 * t_chamber_m)
                               * t_chamber_m)
    a = max(-blend_m - d, float(np.asarray(contour)[0, 0]) + 1e-9)
    return (float(a), 0.0)


def join_chamber(points, thickness_m, chamber_length_m, t_chamber_m,
                 r_chamber_m=None):
    """Hazne silindiri + nozul: ``(kontur, radyal et, geçiş boyu)``.

    Silindir ``chamber_length_m`` boyundadır (z < 0), yarıçapı
    ``r_chamber_m`` (verilmezse nozulun girişi). Et ve yarıçap silindirin son
    ``geçiş boyu``nda birleşir: çizilen motorda flanş halkası oradadır."""
    pts, t = np.asarray(points, dtype=float), np.asarray(thickness_m, float)
    r_c = float(pts[0, 1]) if r_chamber_m is None else float(r_chamber_m)
    fark = max(abs(t[0] - t_chamber_m), abs(pts[0, 1] - r_c))
    length = min(EXTENSION_TAPER_RATIO * fark, 0.5 * chamber_length_m)
    front, t_front = [[-chamber_length_m, r_c]], [t_chamber_m]
    if length > 0.0:
        front.append([-length, r_c])
        t_front.append(t_chamber_m)
    if length > 0.0 and abs(pts[0, 1] - r_c) > 1e-9:
        # Ağ üreticisi köşeyi komşu kenarın boyuna oranla yuvarlatır; uzun
        # kenarda yay basınçlı silindire taşıp sahte eksenel kuvvet doğurur.
        # Köşelerin iki yanına yakın nokta yayı yerinde tutar.
        e = JOINT_CORNER_M
        w = e / length
        front[1:] = [[-length - e, r_c], [-length, r_c],
                     [-length + e, r_c + w * (pts[0, 1] - r_c)],
                     [-e, pts[0, 1] - w * (pts[0, 1] - r_c)]]
        t_front[1:] = [t_chamber_m, t_chamber_m,
                       t_chamber_m + w * (t[0] - t_chamber_m),
                       t[0] - w * (t[0] - t_chamber_m)]
    return (np.vstack([front, pts]), np.concatenate([t_front, t]),
            float(length))
