# -*- coding: utf-8 -*-
"""COKBLOK kâhin sürücüsü — Python Euler çekirdeği + yerel hayalet değişimi.

AMAÇ: yerel çok blok modülünün (``hrma_cfd_native.multiblock``) ızgarasını,
hayalet değişimini ve sınır koşullarını, akısı ZATEN bekçili olan Python
çekirdeğiyle (``hrma/cfd/euler_core.py``: HLLC + MUSCL-minmod + JST hücre
sensörü) sınamak. Bu dosya ürün yolu DEĞİLDİR ve hız iddiası taşımaz; C++
kalıntı (EULER kulvarı) bağlandığında yerini ona bırakır.

``residual`` tek blokta ``residual_axisym`` ile BİT-AYNIDIR (ölçüm:
``mb_measure.py``, ölçüt: tests/cfd_native/test_mb_exchange.py); çok
blokta fark yalnız hayaletlerin yerel modülden gelmesidir.

Yerleşim: korunum durumu Python kâhinininki gibi ``(ni, nj, 4)``; yerel
modüle ``(4, ni, nj)`` ilkel dizi verilir.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from hrma.cfd import euler_core as ec

_TWO_PI = 2.0 * np.pi
_WALL_KINDS = ('slip_wall', 'noslip_wall')


def soa(w):
    """(ni, nj, 4) → C-bitişik (4, ni, nj)."""
    return np.ascontiguousarray(np.moveaxis(w, -1, 0))


class MultiBlockEuler:
    """Bir ``multiblock.Domain`` üstünde açık Euler sürücüsü.

    ``external(k, w_list) -> (2, 4, n)``: 'external' yamaların hayaletini
    üreten işlev (k: ``dom.patches()`` içindeki sıra). ``None`` ise çağıran
    hayaletleri önceden ``dom.set_external`` ile doldurmuştur.
    """

    def __init__(self, mb, dom, gamma, ambient, external=None,
                 second_order=True, sensor=True, exchange_sensor=True):
        self.mb = mb
        self.dom = dom
        self.g = float(gamma)
        self.ambient = ambient
        self.external = external
        self.second_order = second_order
        self.sensor = sensor
        # False yalnız TERS KANIT içindir (sensör çarpanı arayüzde taşınmaz).
        self.exchange_sensor = exchange_sensor
        self.patches = dom.patches()
        self.grids = []
        self.geoms = []
        for b in range(dom.num_blocks):
            grid = SimpleNamespace(**dom.grid(b))
            self.grids.append(grid)
            self.geoms.append(ec.precompute_geometry(grid))

    # -- hayaletler --------------------------------------------------------
    def fill(self, w):
        soas = [soa(x) for x in w]
        if self.external is not None:
            for k, p in enumerate(self.patches):
                if p['kind'] == 'external':
                    self.dom.set_external(
                        p['block'], p['side'], p['begin'],
                        np.ascontiguousarray(self.external(k, w), dtype=float))
        self.dom.fill_ghosts(soas, self.g, self.ambient)

    def _extend(self, b, w):
        """Hayaletli diziler: w_i (ni+4, nj, 4), w_j (nj+4, ni, 4)."""
        def layers(side):
            return np.moveaxis(self.dom.ghosts(b, side), 1, -1)   # (2, n, 4)
        a, z = layers('imin'), layers('imax')
        w_i = np.concatenate([a[1][None], a[0][None], w,
                              z[0][None], z[1][None]], axis=0)
        a, z = layers('jmin'), layers('jmax')
        w_j = np.concatenate([a[1][None], a[0][None], np.moveaxis(w, 1, 0),
                              z[0][None], z[1][None]], axis=0)
        return w_i, w_j

    # -- JST hücre sensörü (euler_core.shock_cell_weight'in blok aşan hâli) --
    def _sensor(self, w, ext):
        """Eğim çarpanı φ (blok başına) ve arayüz hayaletleri.

        Python'daki 3×3 komşuluk maksimumu önce i, sonra j geçişidir; blok
        aşan hâlde her geçişten önce ara dizi arayüzde değiştirilir (köşe
        komşusu ikinci geçişte, komşu bloğun birinci geçişi üstünden gelir).
        """
        upper, lower = ec.SHOCK_SENSOR_THRESHOLD, ec.SHOCK_SENSOR_THRESHOLD_LOW
        nu = []
        for b, (w_i, w_j) in enumerate(ext):
            uz, ur = w[b][..., 1], w[b][..., 2]
            pi, pj = w_i[..., 3], w_j[..., 3]
            m, o, p = pi[1:-3], pi[2:-2], pi[3:-1]
            n_i = np.abs(p - 2.0 * o + m) / (p + 2.0 * o + m)
            n_i = np.where((p - m) * np.sign(uz) > 0.0, n_i, 0.0)
            m, o, p = pj[1:-3], pj[2:-2], pj[3:-1]
            n_j = (np.abs(p - 2.0 * o + m) / (p + 2.0 * o + m)).T
            n_j = np.where((p - m).T * np.sign(ur) > 0.0, n_j, 0.0)
            nu.append(np.ascontiguousarray(np.maximum(n_i, n_j)))
        if not any(np.any(x > lower) for x in nu):
            return None, None
        for axis_name in ('i', 'j'):
            h = self.dom.exchange_scalar(nu, 0.0)
            new_nu = []
            for b, x in enumerate(nu):
                if axis_name == 'i':
                    u = np.concatenate([h[b]['imin'][None], x,
                                        h[b]['imax'][None]], axis=0)
                    y = np.maximum(np.maximum(u[:-2], u[1:-1]), u[2:])
                else:
                    u = np.concatenate([h[b]['jmin'][:, None], x,
                                        h[b]['jmax'][:, None]], axis=1)
                    y = np.maximum(np.maximum(u[:, :-2], u[:, 1:-1]), u[:, 2:])
                new_nu.append(np.ascontiguousarray(y))
            nu = new_nu
        phi = [np.clip((upper - x) / (upper - lower), 0.0, 1.0) for x in nu]
        phi = [np.ascontiguousarray(x) for x in phi]
        if self.exchange_sensor:
            return phi, self.dom.exchange_scalar(phi, 1.0)
        ones = [{s: np.ones(x.shape[1] if s[0] == 'i' else x.shape[0])
                for s in ('imin', 'imax', 'jmin', 'jmax')} for x in phi]
        return phi, ones

    # -- kalıntı -----------------------------------------------------------
    def residual(self, U):
        """dU/dt listesi ve yüz akıları (blok başına (flux_i, flux_j))."""
        g = self.g
        w = [ec.cons_to_prim_axisym(u, g) for u in U]
        self.fill(w)
        ext = [self._extend(b, x) for b, x in enumerate(w)]
        phi = h_phi = None
        if self.second_order and self.sensor:
            phi, h_phi = self._sensor(w, ext)
        dudt, fluxes = [], []
        for b, (w_i, w_j) in enumerate(ext):
            grid, geom = self.grids[b], self.geoms[b]
            s_i = s_j = None
            if self.second_order:
                s_i, s_j = ec.limited_slopes(w_i), ec.limited_slopes(w_j)
                if phi is not None:
                    s_i[1:-1] *= phi[b][..., None]
                    s_i[0] *= h_phi[b]['imin'][..., None]
                    s_i[-1] *= h_phi[b]['imax'][..., None]
                    s_j[1:-1] *= phi[b].T[..., None]
                    s_j[0] *= h_phi[b]['jmin'][..., None]
                    s_j[-1] *= h_phi[b]['jmax'][..., None]
            l_i, r_i = ec._edge_states(w_i, s_i)
            f_i = ec._directional_flux(l_i, r_i, geom['n_hat_i'],
                                       geom['area_i'], g)
            l_j, r_j = ec._edge_states(w_j, s_j)
            l_j, r_j = np.moveaxis(l_j, 0, 1), np.moveaxis(r_j, 0, 1)
            f_j = ec._directional_flux(l_j, r_j, geom['n_hat_j'],
                                       geom['area_j'], g)
            self._apply_wall_flux(b, l_i, r_i, l_j, r_j, f_i, f_j)
            net = (-(f_i[1:] - f_i[:-1]) - (f_j[:, 1:] - f_j[:, :-1]))
            net[..., 2] += w[b][..., 3] * _TWO_PI * grid.area_planar
            dudt.append(net / grid.volume[..., None])
            fluxes.append((f_i, f_j))
        return dudt, fluxes

    def _apply_wall_flux(self, b, l_i, r_i, l_j, r_j, f_i, f_j):
        geom = self.geoms[b]
        for p in self.patches:
            if p['block'] != b or p['kind'] not in _WALL_KINDS:
                continue
            sel = slice(p['begin'], p['end'])
            side = p['side']
            if side == 'jmax':
                edge, n = l_j[sel, -1], geom['n_hat_j'][sel, -1]
                area, max_side = geom['area_j'][sel, -1], True
            elif side == 'jmin':
                edge, n = r_j[sel, 0], -geom['n_hat_j'][sel, 0]
                area, max_side = geom['area_j'][sel, 0], False
            elif side == 'imax':
                edge, n = l_i[-1, sel], geom['n_hat_i'][-1, sel]
                area, max_side = geom['area_i'][-1, sel], True
            else:
                edge, n = r_i[0, sel], -geom['n_hat_i'][0, sel]
                area, max_side = geom['area_i'][0, sel], False
            wall_f = self.mb.slip_wall_flux(
                np.ascontiguousarray(edge.T), np.ascontiguousarray(n[:, 0]),
                np.ascontiguousarray(n[:, 1]), np.ascontiguousarray(area),
                max_side, self.g).T
            if side == 'jmax':
                f_j[sel, -1] = wall_f
            elif side == 'jmin':
                f_j[sel, 0] = wall_f
            elif side == 'imax':
                f_i[-1, sel] = wall_f
            else:
                f_i[0, sel] = wall_f

    # -- zaman -------------------------------------------------------------
    def rk2(self, U, dt):
        """SSP-RK2 (steady.py ile aynı şema). dt: skaler ya da blok listesi."""
        dts = dt if isinstance(dt, list) else [dt] * len(U)
        dts = [np.asarray(d)[..., None] if np.ndim(d) else d for d in dts]
        k1, _ = self.residual(U)
        U1 = [u + d * k for u, d, k in zip(U, dts, k1)]
        k2, _ = self.residual(U1)
        return [0.5 * u + 0.5 * (v + d * k)
                for u, v, d, k in zip(U, U1, dts, k2)], k1

    def local_dt(self, U, cfl):
        return [ec.local_dt_axisym(u, gr, self.g, cfl)
                for u, gr in zip(U, self.grids)]

    def flux_defect(self, fluxes):
        """Yerel modülün arayüz akı farkı ölçümü (değişken başına)."""
        fi = [soa(a) for a, _ in fluxes]
        fj = [soa(c) for _, c in fluxes]
        return self.dom.interface_flux_defect(fi, fj)


def uniform(dom, gamma, rho, uz, ur, p):
    """Düzgün alan, korunum değişkenleri, blok listesi."""
    out = []
    for b in range(dom.num_blocks):
        ni, nj = dom.grid(b)['ni'], dom.grid(b)['nj']
        a = np.ones((ni, nj))
        out.append(ec.prim_to_cons_axisym(rho * a, uz * a, ur * a, p * a,
                                          gamma))
    return out


def reservoir_inlet(gamma, R, P0, T0):
    """'external' lüle girişi: Python kâhininin karakteristik rezervuarı."""
    def ghost(_k, w):
        h = ec.inlet_state_from_stagnation(w[0][0], gamma, R, P0, T0)
        return np.stack([h.T, h.T])
    return ghost
