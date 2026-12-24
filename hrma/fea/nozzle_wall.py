"""FEA'nın nozul cidarı: CAD planının çizdiği nozul gövdesi (3.1.0, G6).

3.0.x'te köprü motorun tek hazne cidarını nozul boyunca da kullanıyordu
(örnek hibrit 5,47 mm, katı 2,00 mm). Çizilen motorda nozulu ayrı bir gövde
taşır: planın ``nozzle_housing`` parçası (H10 10,5 mm, S09 7,5 mm; kütle, tam
montaj STEP'i ve 3B sahne de onu kullanır). Et ve iç yüz artık oradan okunur;
burada yeni sayı yoktur.

* **Gövdenin içindekiler** (grafit boğaz, yalıtım, ablatif astar) dayanıma
  sayılmaz, ama gazın eksenel itişini gövdeye aktarırlar.
* **Eşdeğer et.** Gövdenin iç yüzü gaz konturundan bu parçalar kadar
  dışarıdadır. Basınç ve eksenel kuvvet doğru kalsın diye ağın iç yüzü gaz
  konturudur; et, gövdenin çember gerilmesini aynen verecek kadar inceltilir::

      t_eş = t_gövde · r_gaz / r_gövde,iç    →    p·r_gaz/t_eş = p·r_gövde,iç/t_gövde

  Eksenel gerilme (r_gövde/r_gaz)² kat yüksek çıkar: güvenli yan. ``t_gövde``
  çizilen iç ve dış yüzün yarıçap farkıdır (``OFFSET_MODE``).
* **Hazneden gövdeye geçiş.** Çizilen motorda silindirin ucunda gövdeden de
  kalın bir flanş halkası vardır; bu eksenel simetrik modelde yalnız et
  geçişi olarak durur (birleşimi 3B "cıvatalı flanş" işi çözer). Geçiş
  silindir yanında, 3:1 eğimledir (``closeout_wall.EXTENSION_TAPER_RATIO``).
* **Sıvı motor.** Soğutmasız nozulda planın L10'u ``nozzle_wall_profile``dır
  (o da radyal). Soğutmalıda gövde dış kabuktur (köprü, dik et).
* **Isıl hesap** nozulun tek parça çizimini kullanır (``thermal_wall_m``):
  çözücü tek malzemelidir ve o çizim nozul malzemesindendir. Gerçek boğaz
  halkası daha kalındır, yani hesap sıcak (güvenli) yanda kalır.

Kayıt kod ve sayı taşır, cümle taşımaz; metni ekran sözlüğü yazar.
"""
from __future__ import annotations

import copy

import numpy as np

from hrma.analysis.closeout_wall import EXTENSION_TAPER_RATIO

__all__ = ['drawn_nozzle_wall', 'join_chamber', 'HOUSING_PARTS',
           'OFFSET_MODE']

#: Planda nozul gövdesinin kimliği (``part_throat_insert``).
HOUSING_PARTS = {'solid': 'S09', 'hybrid': 'H10'}
#: Çizilen dış yüz iç yüzden yarıçap doğrultusunda ötelenir (STEP, STL, plan).
OFFSET_MODE = 'radial'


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
    """Planın nozul gövdesi: (iç yarıçap, radyal et, anma eti [m], malzeme)."""
    from hrma.export.assembly_full import size_full_motor
    plan = size_full_motor(motor_results, layout)
    part = next((p for p in plan['parts']
                 if p['id'] == HOUSING_PARTS[layout]), None)
    if part is None:
        raise ValueError('housing_not_drawn')
    P = np.asarray(part['geometry']['profile_rz_mm'], dtype=float) / 1000.0
    P[:, 0] -= P[:, 0].min()
    z = np.clip(points[:, 0], 0.0, P[:, 0].max())
    r = _bound(P, z, upper=False)
    if not np.all(np.isfinite(r)) or np.any(r < points[:, 1]):
        raise ValueError('housing_profile')
    t = _bound(P, z, upper=True) - r
    if not np.all(np.isfinite(t)) or np.any(t <= 0.0):
        raise ValueError('housing_wall')
    return (r, t, float(part['dims']['wall_thickness_mm']['value']) / 1000.0,
            part['material']['key'])


def drawn_nozzle_wall(motor_results, layout, points):
    """Çizilen nozul cidarı; ``(kayıt, None)`` ya da ``(None, neden kodu)``.

    ``points``: gaz tarafı nozul konturu [z, r] (m), z = 0 yakınsak girişi.
    Kayıtta ``wall_m`` çizilen anma eti, ``thickness_m`` ağın nokta başına
    (radyal, eşdeğer) etidir.
    """
    pts = np.asarray(points, dtype=float)
    try:
        t_tek, kaynak = _single_piece(motor_results, layout)
    except Exception as exc:  # noqa: BLE001 — neden adıyla kayda geçer
        return None, f'nozzle_not_drawn:{type(exc).__name__}'
    out = {'source': kaynak, 'thermal_wall_m': t_tek, 'part': None,
           'wall_m': t_tek, 'material': None}
    if layout not in HOUSING_PARTS:
        return dict(out, thickness_m=np.full(len(pts), t_tek)), None
    try:
        r, t, anma, malzeme = _housing(motor_results, layout, pts)
    except Exception as exc:  # noqa: BLE001 — neden adıyla kayda geçer
        return None, f'housing_not_sized:{type(exc).__name__}'
    return dict(out, source='assembly_plan', part=HOUSING_PARTS[layout],
                wall_m=anma, material=malzeme,
                thickness_m=t * pts[:, 1] / r), None


def join_chamber(points, thickness_m, chamber_length_m, t_chamber_m):
    """Hazne silindiri + nozul: ``(kontur, radyal et, geçiş boyu)``.

    Silindir ``chamber_length_m`` boyundadır (z < 0). Etler silindirin son
    ``geçiş boyu``nda birleşir: çizilen motorda flanş halkası oradadır."""
    pts, t = np.asarray(points, dtype=float), np.asarray(thickness_m, float)
    length = min(EXTENSION_TAPER_RATIO * abs(t[0] - t_chamber_m),
                 0.5 * chamber_length_m)
    front, t_front = [[-chamber_length_m, pts[0, 1]]], [t_chamber_m]
    if length > 0.0:
        front.append([-length, pts[0, 1]])
        t_front.append(t_chamber_m)
    return (np.vstack([front, pts]), np.concatenate([t_front, t]),
            float(length))
