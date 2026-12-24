# hrma/stability/solid_cavity.py — katı motorun gerçek gaz boşluğunda 1T kipi
"""Katı motorda birinci teğetsel kip (1T): eşdeğer silindir yerine gerçek boşluk.

Karar K4 (22 Ara 2026). Eşdeğer silindir (boy ve hacim korunur) enine kipte
yanıltır: hacmin çoğu tane deliğinde değil, tanenin arkasındaki geniş
boşluktadır ve 1T orada oturur. Örnek motorda (KNDX BATES 75 mm) silindir
7916 Hz, gerçek boşluk 4336 Hz verir; arka boşluğun kapalı formu
1,8412·a/(π·D) = 4222 Hz'tir.

Boşluğun kuruluşu (ateşleme anı, t = 0; dönel simetrik):

    tane deliği (yarıçap r_p, boy L_tane) → kasa iç çapı → çizilen nozulun
    yakınsağı → boğaz

* ``r_p`` tane hacminden: r_p = sqrt(R² − V/(π·L)). Dairesel delikte deliğin
  kendisidir; yıldız, kanatçık ve benzeri kesitte eşit alanlı dairedir.
* Tanenin eksen boyunca yeri çözücüde yoktur: tane ön kapağa dayalı alınır
  (karardaki boşluk). CAD'in yerleşimi (önde 35 mm) örnek motorda 1T'yi
  +%0,2 değiştirir.
* Basamak, yükseklik farkının onda biri boyunda koniyle geçilir (dönel
  eşleme r = η·R(x) düşey basamak kabul etmez).
* Kasa iç yüzü çıplaktır: astar ve yalıtım CAD'de yalnız tane boyuncadır.

Hesap ``chamber_acoustics_fem``dedir (durgun gaz, rijit cidar, kapalı boğaz).
"""

import math

import numpy as np
from scipy.interpolate import PchipInterpolator

from .chamber_acoustics_fem import ChamberContour, solve_chamber_modes

__all__ = ['solid_cavity_contour', 'first_tangential_mode',
           'equivalent_port_radius', 'STEP_RAMP_FRACTION']

#: Basamağı geçen koninin boyu / yarıçap farkı (sayısal ağ kararı).
STEP_RAMP_FRACTION = 0.1

#: Hattın eleman kenarına oturan yerleri: eğim sıçraması [rad] ya da komşu
#: nokta aralığının bu kattan çok değişmesi (sayısal ağ kararı).
_KINK_RAD = math.radians(2.0)
_SPACING_RATIO = 3.0

#: Ağ: derece 6; örnek motorda dört kat sık ağdan farkı 1e-4'ün altında.
_MESH = {'order': 6, 'n_axial': 10, 'n_radial': 2}


def equivalent_port_radius(grain_outer_radius_m, grain_length_m,
                           propellant_volume_m3):
    """Tane deliğinin eşit alanlı yarıçapı [m]; uç yanmada 0."""
    area = (math.pi * grain_outer_radius_m ** 2
            - propellant_volume_m3 / grain_length_m)
    if area <= 1e-9 * grain_outer_radius_m ** 2:
        return 0.0
    return math.sqrt(area / math.pi)


def solid_cavity_contour(case_bore_radius_m, case_length_m, grain_length_m,
                         port_radius_m, nozzle_points_m):
    """Boşluğun (x_m, r_m) dış hattı; x = 0 ön kapağın iç yüzü.

    ``nozzle_points_m``: yayımlanan nozul hattı ``[[x, r], ...]``, x = 0
    yakınsak girişi. Hat boğazda (en küçük yarıçapta) kesilir. Kurulamayan
    boşlukta ``ValueError`` (yedek biçim yok).
    """
    bore, length = float(case_bore_radius_m), float(case_length_m)
    grain, port = float(grain_length_m), float(port_radius_m)
    if not all(map(math.isfinite, (bore, length, grain, port))):
        raise ValueError('the cavity needs finite dimensions.')
    if not (bore > port >= 0.0 and length > grain > 0.0):
        raise ValueError('the cavity needs case bore > port radius >= 0 and '
                         'case length > grain length > 0.')
    pts = np.asarray(nozzle_points_m if nozzle_points_m is not None else [],
                     dtype=float)
    if pts.ndim != 2 or pts.shape[0] < 3 or pts.shape[1] < 2 \
            or not np.all(np.isfinite(pts[:, :2])):
        raise ValueError('the nozzle contour is not published.')
    k = int(np.argmin(pts[:, 1]))
    if k < 1 or np.any(np.diff(pts[:k + 1, 0]) <= 0) or pts[k, 1] <= 0:
        raise ValueError('the nozzle contour has no convergent section.')
    xn, rn = pts[:k + 1, 0] - pts[0, 0], pts[:k + 1, 1]
    if port > 0.0:
        ramp = STEP_RAMP_FRACTION * (bore - port)
        x, r = [0.0, grain, grain + ramp], [port, port, bore]
    else:                                   # uç yanma: boşluk tanenin arkası
        x, r = [grain], [bore]
    inlet_gap = abs(rn[0] - bore)
    if inlet_gap > 1e-9 * bore:             # nozul girişi kasa çapında değil
        x.append(length - STEP_RAMP_FRACTION * inlet_gap)
        r.append(bore)
    if not length > x[-1]:
        raise ValueError('no free space is left behind the grain.')
    return (np.concatenate((x, length + xn)), np.concatenate((r, rn)))


def _monotone_contour(x_m, r_m):
    """Noktalar arasında taşmayan (parça parça tekdüze) dış hat.

    ``ChamberContour`` noktalı hattı kübik eğriyle geçer. Uzun düz kasa ile
    sık örneklenmiş nozul aynı parçaya düşerse o eğri taşar (ölçüldü: 105 mm
    düz bölümde 13,6 mm). Burada kırıklar arası PCHIP'tir; düz bölüm düz
    kalır.
    """
    x, r = np.asarray(x_m, dtype=float), np.asarray(r_m, dtype=float)
    slope = np.arctan(np.diff(r) / np.diff(x))
    step = np.diff(x)
    cut = [0] + [i for i in range(1, len(x) - 1)
                 if abs(slope[i] - slope[i - 1]) > _KINK_RAD
                 or not 1.0 / _SPACING_RATIO
                 < step[i] / step[i - 1] < _SPACING_RATIO] + [len(x) - 1]
    breaks = x[cut]
    parts = [PchipInterpolator(x[a:b + 1], r[a:b + 1]) if b - a > 1 else None
             for a, b in zip(cut[:-1], cut[1:])]

    def radius(xq):
        xq = np.asarray(xq, dtype=float)
        k = int(np.clip(np.searchsorted(breaks, float(np.mean(xq)),
                                        side='right') - 1, 0, len(parts) - 1))
        if parts[k] is not None:
            return parts[k](xq), parts[k](xq, 1)
        a = cut[k]
        m = (r[a + 1] - r[a]) / (x[a + 1] - x[a])
        return r[a] + m * (xq - x[a]), np.full(xq.shape, m)
    return ChamberContour(breaks, radius_fn=radius)


def first_tangential_mode(contour, sound_speed_m_s, **mesh):
    """En düşük bir düğüm çaplı kip: ``{'frequency_hz', 'label', ...}``."""
    out = solve_chamber_modes(_monotone_contour(*contour), sound_speed_m_s,
                              azimuthal_m=1, n_modes=1,
                              **dict(_MESH, **mesh))
    mode = out['modes'][0]
    if not (math.isfinite(mode['frequency_hz']) and mode['frequency_hz'] > 0):
        raise ValueError('the eigenvalue solution is not usable.')
    return {'frequency_hz': mode['frequency_hz'],
            'azimuthal_nodes': 1, 'radial_nodes': mode['radial_nodes'],
            'axial_nodes': mode['axial_nodes'], 'basis': out['basis'],
            'not_modelled': out['not_modelled']}
