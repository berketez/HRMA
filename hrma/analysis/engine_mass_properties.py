"""Motor kütle özellikleri — CAD montaj planından (V35 BESLEME, G4).

``hrma.export.motor_assembly`` planının dönel parçalarını (r-x kesit
çokgeni) yoğunlukla çarpıp kütle, ağırlık merkezi ve gimbal eksenine göre
atalet verir. Gimbal atalet momenti ve motorun sallanma frekansı buradan
okur.

Kesitin eksen etrafında dönmesiyle (Pappus-Guldinus ve ikinci momentleri)::

    V    = 2π ∬ r dA
    x_cg = 2π ∬ x·r dA / V
    I_xx = ρ·2π ∬ r³ dA                          (motor ekseni)
    I_yy = ρ·∬ (π·r³ + 2π·x²·r) dA               (x = 0'dan geçen dik eksen)

Alan integralleri kenar integraline çevrilir (Green). İntegrandlar çokgen
kenarı boyunca en çok 5. derecedendir; üç noktalı Gauss-Legendre TAMDIR.

Toplam ALT SINIRDIR: planda çizilmeyen parçalar (turbopompa, vanalar,
hatlar, gimbal donanımı) kütleye girmez; ``coverage`` onları adıyla yazar,
çağıran ``point_masses`` ile ekleyebilir. Korelasyon kütlesinin
(``component_masses``) yerini ALMAZ. Hiçbir motor modülü ithal edilmez.
Kullanıcıya görünen metinler İngilizcedir.
"""

import math
from typing import Dict, List, Optional, Sequence

import numpy as np

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.analysis.feed_route import not_computed
from hrma.data.materials_db import canonical_name, get_material

__all__ = [
    'revolved_section_integrals',
    'revolved_body_properties',
    'engine_mass_properties',
]

_GAUSS_X, _GAUSS_W = np.polynomial.legendre.leggauss(3)
_MM = 1e-3


def revolved_section_integrals(profile_xr_m: Sequence[Sequence[float]]
                               ) -> Dict:
    """Kesitin ∬r, ∬xr, ∬r³, ∬x²r integralleri [SI]; yönden bağımsız."""
    p = np.asarray(profile_xr_m, dtype=float)
    if p.ndim != 2 or p.shape[1] != 2 or not np.all(np.isfinite(p)):
        raise ValueError('profile must be a list of finite (x, r) points')
    if len(p) > 1 and np.array_equal(p[0], p[-1]):
        p = p[:-1]
    if len(p) < 3:
        raise ValueError('profile needs at least three distinct points')
    if np.any(p[:, 1] < 0.0):
        raise ValueError('profile radius must not be negative')
    a, b = p, np.roll(p, -1, axis=0)
    s = 0.5 * (_GAUSS_X + 1.0)
    x = a[:, :1] + (b - a)[:, :1] * s
    r = a[:, 1:] + (b - a)[:, 1:] * s
    agirlik = 0.5 * _GAUSS_W * (b - a)[:, :1]
    # Green: ∬ x^m r^n dA = -∮ x^m r^(n+1)/(n+1) dx   (saat yönü tersi).
    alan = -float((agirlik * r).sum())
    if abs(alan) <= 1e-12 * np.ptp(p[:, 0]) * p[:, 1].max():
        raise ValueError('profile encloses no area')
    yon = math.copysign(1.0, alan)
    return {
        'r': -yon * float((agirlik * r ** 2).sum()) / 2.0,
        'xr': -yon * float((agirlik * x * r ** 2).sum()) / 2.0,
        'r3': -yon * float((agirlik * r ** 4).sum()) / 4.0,
        'x2r': -yon * float((agirlik * x ** 2 * r ** 2).sum()) / 2.0,
    }


def revolved_body_properties(profile_xr_m, density_kg_m3: float) -> Dict:
    """Tek dönel cismin hacmi, kütlesi, x_cg'si, I_xx'i ve x=0'a göre I_yy'si."""
    rho = require_positive(density_kg_m3, 'density_kg_m3', '[kg/m^3]')
    q = revolved_section_integrals(profile_xr_m)
    hacim = 2.0 * math.pi * q['r']
    return {
        'volume_m3': hacim,
        'mass_kg': rho * hacim,
        'cg_x_m': q['xr'] / q['r'],
        'i_axial_kg_m2': rho * 2.0 * math.pi * q['r3'],
        'i_transverse_origin_kg_m2': rho * math.pi * (q['r3']
                                                      + 2.0 * q['x2r']),
    }


def _holes(geo: Dict, rho: float) -> List[Dict]:
    """Plakayı boydan geçen eksenel deliklerin eksi kütle katkısı.

    Delikler ``n`` adet, ``ring_r_mm`` yarıçaplı halkada eşit aralıklıdır;
    n >= 3'te dik eksen ataletine katkı yönden bağımsızdır.
    """
    kesit = np.asarray(geo['profile_rz_mm'], dtype=float) * _MM
    x0, x1 = kesit[:, 0].min(), kesit[:, 0].max()
    boy, orta = x1 - x0, 0.5 * (x0 + x1)
    out = []
    for h in geo.get('holes') or ():
        cap = h['d_mm'] * _MM
        r_c = h['ring_r_mm'] * _MM
        m = -h['n'] * rho * math.pi * cap ** 2 / 4.0 * boy
        out.append({'mass_kg': m, 'cg_x_m': orta,
                    'i_axial_kg_m2': m * (cap ** 2 / 8.0 + r_c ** 2),
                    'i_transverse_origin_kg_m2': m * (
                        cap ** 2 / 16.0 + r_c ** 2 / 2.0
                        + boy ** 2 / 12.0 + orta ** 2)})
    return out


def engine_mass_properties(plan: Optional[Dict] = None, *,
                           pivot_x_mm: Optional[float] = None,
                           point_masses: Sequence[Dict] = (),
                           exclude_roles: Sequence[str] = ('propellant',)
                           ) -> Dict:
    """Montaj planının kütlesi, ağırlık merkezi ve atalet momentleri.

    ``pivot_x_mm`` gimbal ekseninin plan koordinatıdır; verilmezse pivot
    ataleti hesaplanmaz. ``point_masses``: ``{'name', 'mass_kg', 'x_mm'}``
    kayıtları, isteğe bağlı ``r_mm`` ile (eksenden uzaklık).
    """
    if plan is None:
        return not_computed('no CAD assembly plan was supplied', ['plan'])
    parcalar = plan.get('parts')
    if not parcalar:
        return not_computed('the assembly plan has no drawn part', ['plan'])
    satirlar: List[Dict] = []
    haric: List[Dict] = []
    for p in parcalar:
        ad = str(p.get('id') or p.get('name') or '?')
        geo = p.get('geometry') or {}
        neden = None
        if p.get('role') in exclude_roles:
            neden = f"role '{p.get('role')}' is excluded from the dry mass"
        elif geo.get('kind') != 'revolve':
            neden = f"geometry kind '{geo.get('kind')}' is not supported"
        elif tuple(geo.get('profile_axes') or ('x', 'r')) != ('x', 'r'):
            neden = 'profile axes are not (x, r)'
        malzeme = p.get('material')
        anahtar = (malzeme.get('key') if isinstance(malzeme, dict)
                   else malzeme)
        kanon = None if anahtar is None else canonical_name(anahtar)
        if neden is None and kanon is None:
            neden = (f"material '{anahtar}' has no density in the material "
                     'database')
        if neden is not None:
            haric.append({'part': ad, 'reason': neden})
            continue
        rho = float(get_material(kanon)['density'])
        govde = revolved_body_properties(
            np.asarray(geo['profile_rz_mm'], dtype=float) * _MM, rho)
        cisimler = [govde] + _holes(geo, rho)
        satirlar.append({
            'part': ad, 'material': kanon,
            'mass_kg': sum(c['mass_kg'] for c in cisimler),
            'mx': sum(c['mass_kg'] * c['cg_x_m'] for c in cisimler),
            'ixx': sum(c['i_axial_kg_m2'] for c in cisimler),
            'iyy0': sum(c['i_transverse_origin_kg_m2'] for c in cisimler)})
    for q in point_masses:
        m = require_positive(q.get('mass_kg'), 'point_masses.mass_kg',
                             '[kg]')
        x_mm = q.get('x_mm')
        if x_mm is None or not math.isfinite(float(x_mm)):
            raise ValueError('point_masses.x_mm must be a finite position '
                             '[mm]')
        x = float(x_mm) * _MM
        r = require_non_negative(q.get('r_mm', 0.0), 'point_masses.r_mm',
                                 '[mm]') * _MM
        # Dik eksen: kütlenin gimbal düzleminde olduğu tutucu hâl (r tam).
        satirlar.append({'part': str(q.get('name') or 'point mass'),
                         'material': None, 'mass_kg': m, 'mx': m * x,
                         'ixx': m * r * r, 'iyy0': m * (x * x + r * r),
                         'user_supplied': True})
    if not satirlar:
        return not_computed('no part of the plan has both a supported '
                            'geometry and a known density', ['plan'],
                            coverage={'included': [], 'excluded': haric})
    kutle = sum(q['mass_kg'] for q in satirlar)
    x_cg = sum(q['mx'] for q in satirlar) / kutle
    iyy0 = sum(q['iyy0'] for q in satirlar)
    iyy_cg = iyy0 - kutle * x_cg ** 2
    i_pivot = None
    if pivot_x_mm is not None:
        x_p = float(pivot_x_mm) * _MM
        if not math.isfinite(x_p):
            raise ValueError('pivot_x_mm must be finite [mm]')
        i_pivot = iyy_cg + kutle * (x_cg - x_p) ** 2
    return {
        'status': 'computed',
        'mass_kg': kutle,
        'cg_x_mm': x_cg / _MM,
        'i_axial_kg_m2': sum(q['ixx'] for q in satirlar),
        'i_transverse_cg_kg_m2': iyy_cg,
        'pivot_x_mm': None if pivot_x_mm is None else float(pivot_x_mm),
        'i_pivot_kg_m2': i_pivot,
        'i_pivot_reason': (None if i_pivot is not None else
                           'pivot_x_mm was not supplied'),
        'mass_is_lower_bound': True,
        'coverage': {
            'included': [{'part': q['part'], 'mass_kg': q['mass_kg'],
                          'material': q['material'],
                          'user_supplied': bool(q.get('user_supplied'))}
                         for q in satirlar],
            'excluded': haric,
            'not_drawn': [str(q.get('id') or q.get('part') or q)
                          for q in (plan.get('not_modelled') or ())],
        },
        '_basis': ('solids of revolution from the CAD assembly plan times '
                   'the material-database density. Undrawn hardware '
                   '(turbopump, valves, lines, gimbal) is missing, so the '
                   'mass and the inertia are lower bounds unless it is '
                   'added through point_masses.'),
    }
