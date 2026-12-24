# hrma/cfd — karışım kesrinin denge tablosu: T(Z), O/F(Z), c*(Z) (CFD-R1)
"""Oda basıncında karışım kesri Z → denge sıcaklığı, c*, γ, molekül ağırlığı.

Tablo NASA CEA'dan (RocketCEA köprüsü, ``hrma.engines.cea_bridge``) kurulur:
O/F = (1 − Z)/Z, basınç sabit. Sıvı yakıtlar köprünün kendi kartlarını, hibrit
yakıtlar HRMA'nın tanımından üretilen kartları kullanır (``cea_karsilastirma``).

SON İŞLEMDİR: tablo akışa geri beslenmez; akış odanın denge gazıyla çözülür.
Uçlarda (saf yakıt, saf oksitleyici) CEA yakınsamaz: o düğümler GEÇERSİZDİR,
oradaki T boş (NaN) kalır ve payı ``coverage`` ile söylenir.
"""

from __future__ import annotations

import functools

import numpy as np

#: Düğüm sayısı ve [0, 2·Z_t] payı: T'nin tepesi ve yakıtça fakir yanın dik eğimi orada.
NODES = 64
LEAN_NODES = 40
#: RocketCEA karışım oranını iki ondalığa yuvarlar (ölçüldü: O/F 0,0554 ile 0,0638 aynı
#: sonucu veriyor). Yakıtça zengin uçta bu %2–3'lük basamak demektir; düğümler bu yüzden
#: O/F'nin temsil edilebilir değerlerine oturtulur ve uçta O/F = 0,01 adımla dizilir.
OF_STEP = 0.01
RICH_OF_STEPS = 11


def representable(z):
    """CEA'nın gerçekten çözdüğü Z: O/F iki ondalığa yuvarlanmış."""
    of = round((1.0 - z) / z / OF_STEP) * OF_STEP
    return 1.0 / (1.0 + of) if of > 0.0 else 1.0


class CeaTableError(RuntimeError):
    """Tablo kurulamadı (``code`` makine okur)."""

    def __init__(self, code, text_tr, text_en):
        super().__init__(text_tr)
        self.code, self.text_tr, self.text_en = code, text_tr, text_en


def z_nodes(z_design):
    knee = min(2.0 * z_design, 0.8)
    rich = 1.0 / (1.0 + OF_STEP * np.arange(RICH_OF_STEPS, -1, -1))    # … O/F 0,01; 0 (saf yakıt)
    middle = NODES - LEAN_NODES - rich.size
    z = np.concatenate([np.linspace(0.0, knee, LEAN_NODES),
                        np.linspace(knee, rich[0], middle + 2)[1:-1], rich])
    return np.array([z[0]] + [representable(q) for q in z[1:]])


def _liquid_point(fuel, oxidizer, pc_bar, of):
    from hrma.engines.cea_bridge import get_combustion_properties
    r = get_combustion_properties(fuel, oxidizer, pc_bar, of)
    if r.get('source') != 'rocketcea':
        raise CeaTableError('no_cea', f'{fuel}/{oxidizer} için CEA çözümü yok: {r.get("source")}',
                            f'no CEA solution for {fuel}/{oxidizer}: {r.get("source")}')
    return r['tc_k'], r['c_star_m_s'], r['gamma_chamber'], r['mw_g_mol']


def _hybrid_cards(motor):
    from hrma.analysis import cea_karsilastirma as kk
    from hrma.engines.combustion_analysis import CombustionAnalyzer
    from hrma.engines import cea_bridge
    try:
        d = kk._itici_tanimi(motor, CombustionAnalyzer())
        if 'error' in d:
            raise CeaTableError('no_cea_card', f'itici kartı kurulamadı: {d["error"][1]}',
                                f'propellant card could not be built: {d["error"][1]}')
        return tuple(cea_bridge.ensure_hybrid_card(k, d[k]['cea_card']) for k in ('fuel', 'oxidizer'))
    except cea_bridge.HybridCardError as exc:
        raise CeaTableError('no_cea_card', str(exc), str(exc)) from exc


def _hybrid_point(cards, _unused, pc_bar, of):
    from hrma.analysis.cea_karsilastirma import _cea_noktasi
    _, c_star, T, mw, gam, _ = _cea_noktasi(cards[0], cards[1], pc_bar, of, 2.0)
    return T, c_star, gam, mw


class CeaTable:
    """Z düğümlerinde denge çözümü; ara değer parçalı kübik (PCHIP, taşmasız)."""

    def __init__(self, point, first, second, pc_bar, z_design, label):
        self.point, self.args, self.pc_bar, self.label = point, (first, second), pc_bar, label
        self.Z = z_nodes(z_design)
        self.data = np.full((self.Z.size, 4), np.nan)
        for k, z in enumerate(self.Z):
            v = self.at(z)
            if v is not None:
                self.data[k] = v
        good = np.isfinite(self.data[:, 0])
        if good.sum() < 8:
            raise CeaTableError('too_few_points', 'CEA tablosu kurulamadı: geçerli düğüm 8\'den az',
                                'the CEA table has fewer than 8 valid nodes')
        first, last = np.flatnonzero(good)[[0, -1]]
        if not good[first:last + 1].all():
            raise CeaTableError('hole_in_table', 'CEA tablosunun ortasında yakınsamayan düğüm var',
                                'the CEA table has an unconverged node in its interior')
        self.valid = (float(self.Z[first]), float(self.Z[last]))
        from scipy.interpolate import PchipInterpolator
        self._f = PchipInterpolator(self.Z[good], self.data[good], extrapolate=False)

    def at(self, z):
        """Tek noktanın CEA çözümü ya da None (saf akım ya da yakınsamadı)."""
        if not 0.0 < z < 1.0:
            return None
        v = self.point(*self.args, self.pc_bar, (1.0 - z) / z)
        ok = all(x is not None and np.isfinite(x) and x > 0.0 for x in v)
        return tuple(float(x) for x in v) if ok else None

    def temperature(self, Z):
        return self._f(np.asarray(Z, float))[..., 0]

    def c_star(self, Z):
        """Geçerli aralık dışındaki akımda en yakın geçerli düğümün değeri (payı ayrıca söylenir)."""
        return self._f(np.clip(np.asarray(Z, float), *self.valid))[..., 1]

    def declaration(self):
        return dict(source='rocketcea', propellants=self.label, pressure_bar=self.pc_bar, nodes=NODES,
                    valid_z=list(self.valid), valid_of=[(1 - z) / z for z in self.valid[::-1]],
                    basis='NASA CEA equilibrium at chamber pressure; post-processing only, not fed '
                          'back into the flow')


@functools.lru_cache(maxsize=16)
def _cached(kind, first, second, pc_bar, z_design, label):
    return CeaTable(_liquid_point if kind == 'liquid' else _hybrid_point, first, second, pc_bar,
                    z_design, label)


def table_for(motor, motor_type, pc_bar, z_design):
    if motor_type == 'liquid':
        f, o = str(motor.get('fuel_type')), str(motor.get('oxidizer_type'))
        return _cached('liquid', f, o, float(pc_bar), float(z_design), f'{f}/{o}')
    cards = _hybrid_cards(motor)
    name = (motor.get('combustion_analysis') or {}).get('inputs') or {}
    label = f"{motor.get('fuel_type')}/{name.get('oxidizer_type')}"
    return _cached('hybrid', cards, None, float(pc_bar), float(z_design), label)


def of_ratio(Z):
    """Yerel O/F; Z = 0'da sonsuz (saf oksitleyici)."""
    Z = np.asarray(Z, float)
    with np.errstate(divide='ignore'):
        return np.where(Z > 0.0, (1.0 - Z) / np.where(Z > 0.0, Z, 1.0), np.inf)
