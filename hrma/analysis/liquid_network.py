"""Tanktan enjektöre sıvı yolunun 1B geçici ağ çözücüsü.

Bileşenler ``liquid_network_components``tedir. Çözüm düzeni:

* Kararlı: düğüm basınçları ve bağ debileri tek Newton sisteminde.
* Geçici: borular karakteristiklerle (Courant = 1; ortak Δt için dalga hızı
  en çok ``wave_speed_tolerance`` kadar ayarlanır, aşımda ret), düğümler ve
  toplu bağlar her adımda aynı Newton sistemiyle. Boru ucu::

      C+ : m = (C_P - p)/B_P,   C- : m = (p - C_M)/B_M

* Kolon ayrılması: hazır devrede (``feed_circuit``) iç düğümler ayrık GAZ
  kovuğudur (DGCM): (p - p_v)·V_g = sabit. ``gas_fraction=None`` ile ayrık
  BUHAR kovuğu (DVCM) seçilir: basınç p_v'ye inerse p = p_v alınır, iki yanın debi farkı
  kovuğu büyütür; hacim sıfıra inince kovuk kapanır. DVCM çok kovuklu akışta
  ağ inceldikçe yapay tepe üretir (varsayılan olmamasının nedeni).
* Oda: θ·dp/dt + p = (c*/A_t)·Σ m(t - σ).

Düşük frekans kararlılığı (``chugging_analysis``): aynı oda modelinin
doğrusallaştırılmışı. Karakteristik denklem (NASA TN D-3080 Eş. 22), besleme
empedansı eklenerek::

    0 = 1 + e^(-σ_m s)/(θs + 1) · Σ_k (∂P_c/∂W_k)·e^(-σ_k s)
                                      / (Z_enj,k + Z_besleme,k(s))

Z_enj = Δp/(a·W) (a = 0,5 karesel delik); Z_besleme rezervuar–boru için
(a/A)·tanh(sL/a) biçimindedir. ∂P_c/∂W_k TN D-3080 Eş. 28–29'dur. Belgenin
Eş. 31'inde oksitleyici teriminin c* türevi eksi işaretle basılıdır; Eş. 28
artı verir ve sayısal türev artıyı doğrular, burada Eş. 28 kullanılır.

Kaynaklar: boru denklemleri Lee, Xing & Sela (2022)
doi:10.2166/9781789062380_0215; DVCM verisi ve kapanma yasası Fluids 3(3):64
(2018), Tablo 5–7. Wylie & Streeter kitabı açılamadı: KAYNAK DOĞRULANMADI.
Kullanıcıya görünen metinler İngilizcedir. Ürüne bağlı değildir.
"""

import math
from typing import Dict, List, Optional, Sequence, Union

import numpy as np
from scipy.optimize import root

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive,
                                         require_whole_number)
from hrma.analysis.feed_route import not_computed
from hrma.analysis.liquid_network_components import (Chamber, GasPocket,
                                                     Junction, Pipe,
                                                     PressureBoundary, Pump,
                                                     Resistance, Tank, Valve,
                                                     _Lumped,
                                                     resistance_from_drop)
from hrma.utils.numeric_compat import trapezoid

__all__ = ['LiquidNetwork', 'NOT_MODELLED', 'chugging_analysis',
           'chugging_gains', 'feed_circuit', 'line_impedance']

NOT_MODELLED = {
    'unsteady_friction': (
        'Unsteady (frequency-dependent) friction is NOT modelled; late '
        'cycles decay faster in reality.'),
    'column_separation': (
        'Vapour cavities are discrete (gas-seeded DGCM in feed circuits, '
        'DVCM at pipe ends and where selected) at grid nodes. Distributed '
        'cavitation, dissolved gas release and thermal lag of cryogenic '
        'bubbles are NOT modelled; multi-cavity collapse can produce '
        'artificial spikes.'),
    'two_phase_line': (
        'Liquid density and wave speed are constant in every pipe. A line '
        'that flashes in steady flow is rejected here; use '
        'liquid_two_phase.flashing_line.'),
    'fluid_structure_interaction': 'Pipe motion is NOT modelled.',
    'combustion': (
        'The chamber is a lumped volume with constant c* and dead times; '
        'mixture-ratio and acoustic effects are NOT in the time solution.'),
    'pump': (
        'The pump follows its steady head curve; suction performance loss '
        'under cavitation and rotor inertia are NOT modelled.'),
}

#: Newton durdurma ölçütü (basınç denklemleri p_ölçek, debi m_ölçek ile).
_TOL = 1e-11
#: Bunun altında Newton adımı iyileştirmiyorsa kalıntı yuvarlamadır.
_ROUND_OFF = 1e-9
_MAX_ITER = 60
MAX_GRID_POINTS = 80_000_000


def _pressure_scaled(s, p_m):
    """Debi biriminde yazılmış bağ satırını basınç ölçeğine taşır."""
    return s[:4] if s[4] == 'p' else tuple(z * p_m for z in s[:4])


class LiquidNetwork:
    """Düğüm–bağ ağı. ``nodes`` ve ``links`` bileşen listeleridir."""

    def __init__(self, nodes: Sequence, links: Sequence):
        self.nodes = {n.name: n for n in nodes}
        if len(self.nodes) != len(nodes):
            raise ValueError('node names must be unique')
        self.links = {b.name: b for b in links}
        if len(self.links) != len(links):
            raise ValueError('link names must be unique')
        for b in links:
            for uc in (b.up, b.down):
                if uc not in self.nodes:
                    raise ValueError(f"link '{b.name}' refers to the unknown "
                                     f"node '{uc}'")
        self.pipes: List[Pipe] = [b for b in links if isinstance(b, Pipe)]
        self.lumped = [b for b in links if isinstance(b, _Lumped)]
        self.fixed = [n for n in nodes
                      if isinstance(n, (PressureBoundary, Tank))]
        self.free = [n for n in nodes if isinstance(n, (Junction, Chamber))]
        self.ix = {n.name: i for i, n in enumerate(self.free)}
        if not self.fixed:
            raise ValueError('the network needs at least one tank or pressure '
                             'boundary')
        for n in self.free:
            if not any(n.name in (b.up, b.down) for b in links):
                raise ValueError(f"node '{n.name}' is not connected")
        for n in self.free:
            if isinstance(n, Chamber):
                for k in n.delays_s:
                    if k not in self.links:
                        raise ValueError(f"chamber '{n.name}' delays the "
                                         f"unknown link '{k}'")

    # --- ortak ------------------------------------------------------------
    def _fixed_pressures(self, t: float) -> Dict[str, float]:
        return {n.name: n.pressure(t) for n in self.fixed}

    def _newton(self, kur, x, olcek, ad):
        """Newton; yakınsamazsa karesel satırların debi biçimiyle yeniden."""
        try:
            return self._newton_once(kur, x, olcek, ad)
        except ValueError:
            for b in self.lumped:
                b.flow_form = True
            try:
                return self._newton_once(kur, x, olcek, ad)
            except ValueError:
                # Son çare: güven bölgeli en küçük kareler; kalıntı aynı
                # ölçütle denetlenir, tutmazsa hata adıyla çıkar.
                xs = np.where(np.arange(len(x)) < len(self.free),
                              np.max(np.abs(olcek)), np.min(np.abs(olcek)))

                def olcekli(z):
                    r, j = kur(z * xs)
                    return r / olcek, j * xs / olcek[:, None]
                for bas in (x, np.where(np.arange(len(x)) < len(self.free),
                                        x, 0.1 * xs)):
                    c = root(olcekli, bas / xs, jac=True, method='lm',
                             options={'xtol': 1e-14, 'ftol': 1e-14,
                                      'maxiter': 400})
                    if np.max(np.abs(olcekli(c.x)[0])) < 1e-8:
                        return self._newton_once(kur, c.x * xs, olcek, ad)
                raise
            finally:
                for b in self.lumped:
                    b.flow_form = False

    @staticmethod
    def _newton_once(kur, x, olcek, ad):
        """Sönümlü Newton; ``kur(x)`` (kalıntı, Jacobi) döndürür."""
        r, j = kur(x)
        hata = np.max(np.abs(r / olcek))
        for _ in range(_MAX_ITER):
            if hata < _TOL:
                return x
            try:
                dx = np.linalg.solve(j, -r)
            except np.linalg.LinAlgError:
                dx = np.linalg.lstsq(j, -r, rcond=None)[0]
            adim = 1.0
            for _ in range(30):
                x2 = x + adim * dx
                r2, j2 = kur(x2)
                h2 = np.max(np.abs(r2 / olcek))
                if h2 < hata or h2 < _TOL:
                    break
                if hata < _ROUND_OFF:
                    return x               # yuvarlama tabanı: iyileşmez
                adim *= 0.5
            else:
                if hata < 1e-8:
                    return x
                raise ValueError(f'{ad}: the network equations did not '
                                 f'converge (scaled residual {hata:.2e})')
            # Karesel dirençte tam adım 2 kat aşar; küçülüyorsa kabul.
            x, r, j, hata = x2, r2, j2, h2
        if hata < 1e-8:
            return x
        raise ValueError(f'{ad}: the network equations did not converge '
                         f'(scaled residual {hata:.2e})')

    # --- kararlı ------------------------------------------------------------
    def steady(self, t: float = 0.0,
               mass_flow_guess_kg_s: float = 1.0) -> Dict:
        """Kararlı akış: düğüm basınçları ve bağ debileri."""
        sabit = self._fixed_pressures(t)
        bag = self.pipes + self.lumped
        n, m = len(self.free), len(bag)
        p_ol = max(sabit.values())
        g_ol = abs(require_positive(mass_flow_guess_kg_s,
                                    'mass_flow_guess_kg_s', '[kg/s]'))

        def kur(x):
            r, j = np.zeros(n + m), np.zeros((n + m, n + m))
            for k, b in enumerate(bag):
                iu, jd = self.ix.get(b.up), self.ix.get(b.down)
                p_u = sabit[b.up] if iu is None else x[iu]
                p_d = sabit[b.down] if jd is None else x[jd]
                q = x[n + k]
                if isinstance(b, Pipe):
                    c = b.resistance
                    s = (p_u - p_d - b.static_drop_Pa - c * q * abs(q),
                         -2.0 * c * abs(q), 1.0, -1.0)
                else:
                    s = _pressure_scaled(b.residual(q, p_u, p_d, t),
                                         p_ol / g_ol)
                r[n + k] = s[0]
                j[n + k, n + k] = s[1]
                if iu is not None:
                    j[n + k, iu] = s[2]
                    r[iu] -= q
                    j[iu, n + k] -= 1.0
                if jd is not None:
                    j[n + k, jd] = s[3]
                    r[jd] += q
                    j[jd, n + k] += 1.0
            for dugum in self.free:
                if dugum.name in soguk:
                    # Yanma yok: oda çevre basıncında (debi denklemi yerine)
                    i = self.ix[dugum.name]
                    r[i] = (dugum.ambient_pressure_Pa - x[i]) * g_ol / p_ol
                    j[i, :] = 0.0
                    j[i, i] = -g_ol / p_ol
                elif isinstance(dugum, Chamber):
                    i = self.ix[dugum.name]
                    r[i] += (dugum.other_mass_flow_kg_s
                             - x[i] / dugum.pressure_per_flow)
                    j[i, i] -= 1.0 / dugum.pressure_per_flow
            return r, j
        olcek = np.concatenate([np.full(n, g_ol), np.full(m, p_ol)])
        x0 = np.concatenate([
            np.linspace(0.95, 0.55, n) * p_ol if n else np.zeros(0),
            np.full(m, g_ol)])
        soguk = set()
        x = self._newton(kur, x0, olcek, 'steady state')
        yeni = {d.name for d in self.free if isinstance(d, Chamber)
                and x[self.ix[d.name]] < d.ambient_pressure_Pa}
        if yeni:
            soguk |= yeni
            x = self._newton(kur, x0, olcek, 'steady state')
        p = {**sabit, **{a: float(x[i]) for a, i in self.ix.items()}}
        akis = {b.name: float(x[n + k]) for k, b in enumerate(bag)}
        out = {'status': 'computed', 'pressure_Pa': p, 'mass_flow_kg_s': akis,
               'temperature_rise_K': self._heat(akis), 'warnings': []}
        self._screen_steady(out, t)
        return out

    def _heat(self, akis):
        out = {}
        for ad, b in self.links.items():
            q, c = getattr(b, 'heat_W', 0.0), getattr(
                b, 'specific_heat_J_kgK', None)
            if q:
                if c is None:
                    raise ValueError(f"link '{ad}' has heat_W but no "
                                     'specific_heat_J_kgK')
                out[ad] = q / (abs(akis[ad]) * c) if akis[ad] else None
        return out

    def _screen_steady(self, out, t):
        """Kararlı hâlde kaynama ve NPSH; geçersizse sonuç geri çekilir."""
        p, m = out['pressure_Pa'], out['mass_flow_kg_s']
        for n in self.free:
            pv = getattr(n, 'vapor_pressure_Pa', None)
            if pv is not None and p[n.name] < pv:
                out['warnings'].append(
                    f"node '{n.name}' is below the vapour pressure in steady "
                    'flow: the line flashes and the liquid solution is not '
                    'valid')
                out['status'] = 'two_phase'
        for b in self.pipes:
            pv = b.vapor_pressure_Pa
            if pv is not None and min(p[b.up], p[b.down]) < pv:
                out['warnings'].append(
                    f"pipe '{b.name}' is below the vapour pressure in steady "
                    'flow: the line flashes and the liquid solution is not '
                    'valid')
                out['status'] = 'two_phase'
        out['npsh'] = {}
        for b in self.lumped:
            if isinstance(b, Pump) and b.npsh_required_m is not None:
                var = b.npsh_available_m(p[b.up], m[b.name])
                out['npsh'][b.name] = {
                    'available_m': var, 'required_m': b.npsh_required_m,
                    'margin_m': var - b.npsh_required_m}
                if var < b.npsh_required_m:
                    out['warnings'].append(
                        f"pump '{b.name}' has no suction margin (NPSHa "
                        f'{var:.2f} m < NPSHr {b.npsh_required_m:.2f} m): the '
                        'head curve does not hold under cavitation')
                    out['status'] = 'cavitating'

    def state_from_flows(self, mass_flow_kg_s: Dict[str, float],
                         pressure_Pa: Optional[Dict[str, float]] = None,
                         t: float = 0.0) -> Dict:
        """Verilen debilerden başlangıç hâli (kararlı OLMASI GEREKMEZ).

        Dolumdan sonra hareket eden kolon gibi durumlar içindir: basınçlar
        sabit uçlardan bağ düşümleriyle yürünür; ulaşılamayan düğümün
        basıncı ``pressure_Pa`` ile verilmelidir.
        """
        eksik = [a for a in self.links if a not in mass_flow_kg_s]
        if eksik:
            raise ValueError(f'mass_flow_kg_s is missing the links {eksik}')
        p = {**self._fixed_pressures(t), **(pressure_Pa or {})}
        degisti = True
        while degisti:
            degisti = False
            for ad, b in self.links.items():
                m = float(mass_flow_kg_s[ad])
                if b.up not in p or b.down in p:
                    continue
                if isinstance(b, Pipe):
                    p[b.down] = (p[b.up] - b.static_drop_Pa
                                 - b.resistance * m * abs(m))
                else:
                    r = b.residual(m, p[b.up], 0.0, t)
                    if r[4] != 'p' or r[3] == 0.0:
                        continue
                    p[b.down] = -r[0] / r[3]
                degisti = True
        yok = [n.name for n in self.free if n.name not in p]
        if yok:
            raise ValueError(f'the pressures of {yok} cannot be derived from '
                             'the flows; supply them in pressure_Pa')
        out = {'status': 'computed', 'pressure_Pa': p,
               'mass_flow_kg_s': {a: float(mass_flow_kg_s[a])
                                  for a in self.links},
               'temperature_rise_K': {}, 'warnings': [], 'npsh': {}}
        self._screen_steady(out, t)
        return out

    # --- ızgara -------------------------------------------------------------
    def _grid(self, reaches_min: int, tolerans: float, dt):
        if not self.pipes:
            if dt is None:
                raise ValueError('a network without pipes needs dt_s')
            return require_positive(dt, 'dt_s', '[s]'), []
        sure = np.array([b.length_m / b.wave_speed_m_s for b in self.pipes])
        taban = sure.min() / reaches_min
        if dt is not None:
            taban = min(taban, require_positive(dt, 'dt_s', '[s]'))
        for bol in np.linspace(1.0, 4.0, 1201):
            d = sure.min() / round(sure.min() / taban * bol)
            n = np.maximum(1, np.round(sure / d)).astype(int)
            if np.max(np.abs(sure / (n * d) - 1.0)) <= tolerans:
                return float(d), [int(k) for k in n]
        raise ValueError(
            'no common time step keeps every wave-speed adjustment within '
            f'{tolerans:.1%}; raise reaches_min')

    # --- geçici -------------------------------------------------------------
    def transient(self, duration_s: float, *, initial: Optional[Dict] = None,
                  reaches_min: int = 20, dt_s: Optional[float] = None,
                  wave_speed_tolerance: float = 0.01,
                  record_every: int = 1) -> Dict:
        """Geçici çözüm. ``initial`` ``steady()`` çıktısıdır (yoksa çözülür).

        Dönen diziler: ``pressure_Pa[düğüm]``, ``mass_flow_kg_s[bağ]``
        (boruda ayrıca ``/up`` ve ``/down``), ``cavity_m3``.
        """
        sure = require_positive(duration_s, 'duration_s', '[s]')
        for n_ in self.fixed:
            if isinstance(n_, Tank):
                n_.reset()
        bas = initial if initial is not None else self.steady()
        if bas['status'] != 'computed':
            return not_computed('the initial state is not a valid liquid '
                                'flow: ' + '; '.join(bas['warnings']),
                                ['initial'])
        dt, bolme = self._grid(require_whole_number(
            reaches_min, 'reaches_min', '[-]'),
            require_positive(wave_speed_tolerance, 'wave_speed_tolerance',
                             '[-]'), dt_s)
        adim = int(math.ceil(sure / dt - 1e-9))
        if (adim + 1) * (sum(bolme) + len(bolme) + 1) > MAX_GRID_POINTS:
            raise ValueError('the requested duration and grid exceed the '
                             'grid limit')
        # Boru dizileri: p, m_u (yukarı yandan gelen), m_d (aşağı yana giden)
        boru = []
        ayar = {}
        for b, n in zip(self.pipes, bolme):
            m0 = bas['mass_flow_kg_s'][b.name]
            a_ayar = b.length_m / (n * dt)
            ayar[b.name] = a_ayar / b.wave_speed_m_s - 1.0
            p_u = bas['pressure_Pa'][b.up]
            sb = b.static_drop_Pa / n
            rs = b.resistance / n
            k = np.arange(n + 1)
            v_g = (None if b.gas_fraction is None else
                   b.gas_fraction * b.area_m2 * b.length_m / n)
            boru.append({
                # DGCM sabiti: (p - p_v)·V_g, yerel başlangıç basıncında
                'gaz': v_g, 'b': b, 'n': n,
                'Z': a_ayar / b.area_m2, 'R': rs, 'S': sb,
                'p': p_u - k * (sb + rs * m0 * abs(m0)),
                'mu': np.full(n + 1, m0), 'md': np.full(n + 1, m0),
                'V': np.zeros(n + 1), 'pv': b.vapor_pressure_Pa})
        for g in boru:
            if g['gaz'] is not None:
                g['V'][1:-1] = g['gaz']
                g['gaz'] = g['gaz'] * (g['p'][1:-1] - g['pv'])
        v_bas = [g['V'].sum() for g in boru]
        ns, nl = len(self.free), len(self.lumped)
        x = np.array([bas['pressure_Pa'][n.name] for n in self.free]
                     + [bas['mass_flow_kg_s'][b.name] for b in self.lumped])
        kap = np.array([getattr(n, 'capacitance', 0.0) for n in self.free])
        pv = [getattr(n, 'vapor_pressure_Pa', None) for n in self.free]
        kovuk = np.zeros(ns)
        # Oda kaynağı: gecikmeli debi geçmişi (adım başına toplu bağ debisi)
        akis_ad = [b.name for b in self.lumped] + [b.name for b in self.pipes]
        gecmis = np.empty((adim + 1, len(akis_ad)))
        gecmis[0] = [bas['mass_flow_kg_s'][a] for a in akis_ad]
        p_ol = max(max(self._fixed_pressures(0.0).values()), 1.0)
        # Durgun başlangıçta debi ölçeği dalga empedansından gelir
        m_ol = max([np.max(np.abs(gecmis[0])), 1e-3]
                   + [1e-2 * p_ol / g['Z'] for g in boru])
        olcek = np.concatenate([np.full(ns, m_ol), np.full(nl, p_ol)])
        net_eski = np.zeros(ns)
        P = np.empty((adim + 1, ns))
        F = np.empty((adim + 1, len(self.fixed)))
        P[0] = x[:ns]
        F[0] = [n.pressure(0.0) for n in self.fixed]
        K = np.zeros((adim + 1, ns))
        uc = np.empty((adim + 1, len(boru), 2))
        for i, g in enumerate(boru):
            uc[0, i] = g['md'][0], g['mu'][-1]
        en_az = np.empty((adim + 1, len(boru)))
        en_az[0] = [g['p'].min() for g in boru]
        en_cok = en_az.copy()
        en_cok[0] = [g['p'].max() for g in boru]
        kv = np.zeros((adim + 1, len(boru)))
        npsh = {b.name: np.empty(adim + 1) for b in self.lumped
                if isinstance(b, Pump) and b.npsh_required_m is not None}
        for ad in npsh:
            npsh[ad][0] = bas['npsh'][ad]['margin_m']
        for k in range(1, adim + 1):
            t = k * dt
            sabit = self._fixed_pressures(t)
            # 1) karakteristikler; iç düğümler kapalı biçimde
            for g in boru:
                p, mu, md = g['p'], g['mu'], g['md']
                g['cp'] = p[:-1] + g['Z'] * md[:-1] - g['S']
                g['bp'] = g['Z'] + g['R'] * np.abs(md[:-1])
                g['cm'] = p[1:] - g['Z'] * mu[1:] + g['S']
                g['bm'] = g['Z'] + g['R'] * np.abs(mu[1:])
            # 2) düğümler ve toplu bağlar
            x = self._boundary_step(x, t, dt, sabit, boru, kap, kovuk, pv,
                                    net_eski, gecmis, k, olcek, p_ol / m_ol)
            # 3) boru içi güncelleme
            for g in boru:
                self._interior(g, dt, sabit, x)
            for i, g in enumerate(boru):
                uc[k, i] = g['md'][0], g['mu'][-1]
                en_az[k, i], en_cok[k, i] = g['p'].min(), g['p'].max()
                kv[k, i] = g['V'].sum() - v_bas[i]
            gecmis[k, :nl] = x[ns:]
            gecmis[k, nl:] = uc[k, :, 1]
            P[k], K[k] = x[:ns], kovuk
            for i, n_ in enumerate(self.fixed):
                F[k, i] = sabit[n_.name]
                if isinstance(n_, Tank):
                    n_.advance(dt * self._outflow(n_.name, boru, x, ns))
            for b in self.lumped:
                if b.name in npsh:
                    iu = self.ix.get(b.up)
                    npsh[b.name][k] = b.npsh_available_m(
                        sabit[b.up] if iu is None else x[iu],
                        x[ns + self.lumped.index(b)]) - b.npsh_required_m
        return self._pack(dt, adim, bolme, ayar, P, F, gecmis, uc, en_az,
                          en_cok, kv, K, npsh, record_every, boru, nl)

    def _outflow(self, ad, boru, x, ns):
        q = 0.0
        for g in boru:
            if g['b'].up == ad:
                q += g['md'][0]
            if g['b'].down == ad:
                q -= g['mu'][-1]
        for i, b in enumerate(self.lumped):
            q += x[ns + i] * ((b.up == ad) - (b.down == ad))
        return q

    def _boundary_step(self, x, t, dt, sabit, boru, kap, kovuk, pv, net_eski,
                       gecmis, k, olcek, p_m):
        ns = len(self.free)
        kapali = kovuk > 0.0          # kovuk taşıyan düğümde p = p_v

        def net_akis(x):
            """Düğüme giren net debi ve dp türevi (borular + toplu bağlar)."""
            net, tur = np.zeros(ns), np.zeros(ns)
            for g in boru:
                iu, jd = self.ix.get(g['b'].up), self.ix.get(g['b'].down)
                if jd is not None:
                    net[jd] += (g['cp'][-1] - x[jd]) / g['bp'][-1]
                    tur[jd] -= 1.0 / g['bp'][-1]
                if iu is not None:
                    net[iu] -= (x[iu] - g['cm'][0]) / g['bm'][0]
                    tur[iu] -= 1.0 / g['bm'][0]
            for i, b in enumerate(self.lumped):
                iu, jd = self.ix.get(b.up), self.ix.get(b.down)
                if iu is not None:
                    net[iu] -= x[ns + i]
                if jd is not None:
                    net[jd] += x[ns + i]
            return net, tur

        def kur(x):
            boy = len(x)
            r, j = np.zeros(boy), np.zeros((boy, boy))
            net, tur = net_akis(x)
            r[:ns] = net
            j[np.arange(ns), np.arange(ns)] = tur
            for i, b in enumerate(self.lumped):
                iu, jd = self.ix.get(b.up), self.ix.get(b.down)
                p_u = sabit[b.up] if iu is None else x[iu]
                p_d = sabit[b.down] if jd is None else x[jd]
                s = _pressure_scaled(b.residual(x[ns + i], p_u, p_d, t),
                                     p_m)
                r[ns + i], j[ns + i, ns + i] = s[0], s[1]
                if iu is not None:
                    j[ns + i, iu] = s[2]
                    j[iu, ns + i] -= 1.0
                if jd is not None:
                    j[ns + i, jd] = s[3]
                    j[jd, ns + i] += 1.0
            for i, n in enumerate(self.free):
                if isinstance(n, Chamber):
                    self._chamber_row(n, i, x, r, j, t, dt, gecmis, k)
                elif isinstance(n, GasPocket):
                    # Yamuk kuralı: ρ·(V_eski - V(p)) = Δt·(net + net_eski)/2
                    c = 2.0 * n.density_kg_m3 / dt
                    p = max(x[i], 1e-3 * abs(self._x_eski[i]))
                    v = n.gas_volume(p)
                    r[i] += net_eski[i] - c * (
                        n.gas_volume(self._x_eski[i]) - v)
                    j[i, i] -= c * v / (n.polytropic_exponent * p)
                elif kapali[i]:
                    r[i] = (x[i] - pv[i]) / p_m
                    j[i, :] = 0.0
                    j[i, i] = 1.0 / p_m
                elif kap[i] > 0.0:
                    # Yamuk kuralı: C·Δp/Δt = (net_yeni + net_eski)/2
                    c = 2.0 * kap[i] / dt
                    r[i] += net_eski[i] - c * (x[i] - self._x_eski[i])
                    j[i, i] -= c
            return r, j
        self._x_eski, self._soguk_oda = x.copy(), set()
        y = self._newton(kur, x, olcek, f't = {t:.6g} s')
        yeniden = False
        for i, n in enumerate(self.free):
            if isinstance(n, Chamber) and \
                    y[i] < n.ambient_pressure_Pa * (1.0 - 1e-9):
                self._soguk_oda.add(i)
                yeniden = True
        for i, n in enumerate(self.free):
            if pv[i] is not None and not kapali[i] and y[i] < pv[i]:
                kapali[i] = yeniden = True
        if yeniden:
            y = self._newton(kur, y, olcek, f't = {t:.6g} s')
        # Kovuk hacmi: açık kovukta giren - çıkan debi hacmi küçültür
        net, _ = net_akis(y)
        yeniden = False
        for i, n in enumerate(self.free):
            if not kapali[i]:
                continue
            v = kovuk[i] - dt * net[i] / n.density_kg_m3
            if v <= 0.0:
                kovuk[i], kapali[i], yeniden = 0.0, False, True
            else:
                kovuk[i] = v
        if yeniden:
            y = self._newton(kur, y, olcek, f't = {t:.6g} s')
            net, _ = net_akis(y)
        net_eski[:] = np.where(kapali, 0.0, net)
        return y

    def _chamber_row(self, n, i, x, r, j, t, dt, gecmis, k):
        """θ·dp/dt + p = Γ·Σm(t - σ); geri Euler yerine yamuk kuralı."""
        ns = len(self.free)
        kaynak = n.other_mass_flow_kg_s
        eski = n.other_mass_flow_kg_s
        r[i], j[i, :] = 0.0, 0.0
        nl = len(self.lumped)
        for q, b in enumerate(self.lumped + self.pipes):
            isaret = (b.down == n.name) - (b.up == n.name)
            if not isaret:
                continue
            gec = n.delays_s.get(b.name, 0.0) / dt
            eski += isaret * self._delayed(gecmis, q, k - 1 - gec)
            if gec >= 1.0:
                kaynak += isaret * self._delayed(gecmis, q, k - gec)
            elif q < nl:
                # σ < Δt: yeni debi ile eskisi arasında doğrusal
                kaynak += isaret * ((1.0 - gec) * x[ns + q]
                                    + gec * gecmis[k - 1, q])
                j[i, ns + q] += 0.5 * isaret * (1.0 - gec)
            else:
                raise ValueError(
                    f"pipe '{b.name}' ends in chamber '{n.name}' without a "
                    'delay: put an injector between them')
        g = n.pressure_per_flow
        c = n.residence_time_s / (g * dt)
        p0 = self._x_eski[i]
        r[i] = 0.5 * (kaynak + eski) - c * (x[i] - p0) \
            - 0.5 * (x[i] + p0) / g
        j[i, i] -= c + 0.5 / g
        if i in self._soguk_oda or (
                p0 <= n.ambient_pressure_Pa
                and g * kaynak < n.ambient_pressure_Pa):
            # Yanma çevre basıncını tutamıyor: oda çevre basıncında
            r[i] = (n.ambient_pressure_Pa - x[i]) / g
            j[i, :] = 0.0
            j[i, i] = -1.0 / g

    @staticmethod
    def _delayed(gecmis, q, konum):
        if konum <= 0.0:
            return gecmis[0, q]
        i = int(konum)
        a = konum - i
        return gecmis[i, q] if a == 0.0 else (
            (1.0 - a) * gecmis[i, q] + a * gecmis[i + 1, q])

    def _interior(self, g, dt, sabit, x):
        """Boru düğümleri: önce kovuksuz, sonra DVCM düzeltmesi."""
        b, cp, bp, cm, bm = g['b'], g['cp'], g['bp'], g['cm'], g['bm']
        p, mu, md = (np.empty(g['n'] + 1) for _ in range(3))
        iu, jd = self.ix.get(b.up), self.ix.get(b.down)
        p[0] = sabit[b.up] if iu is None else x[iu]
        p[-1] = sabit[b.down] if jd is None else x[jd]
        md[0] = mu[0] = (p[0] - cm[0]) / bm[0]
        mu[-1] = md[-1] = (cp[-1] - p[-1]) / bp[-1]
        c1, b1, c2, b2 = cp[:-1], bp[:-1], cm[1:], bm[1:]
        p[1:-1] = (c1 * b2 + c2 * b1) / (b1 + b2)
        if g['gaz'] is not None:
            # V_yeni = V + k·(P - P0) = C/P;  P = p - p_v, k = Δt(1/B1+1/B2)/ρ
            kk = dt * (1.0 / b1 + 1.0 / b2) / b.density_kg_m3
            y = g['V'][1:-1] - kk * (p[1:-1] - g['pv'])
            kok = np.sqrt(y * y + 4.0 * kk * g['gaz'])
            pay = np.where(y > 0.0, 2.0 * g['gaz'] / (y + kok),
                           (kok - y) / (2.0 * kk))
            p[1:-1] = g['pv'] + pay
            g['V'][1:-1] = g['gaz'] / pay
        elif g['pv'] is not None:
            v = g['V'][1:-1]
            kov = (v > 0.0) | (p[1:-1] < g['pv'])
            if kov.any():
                gir = (c1 - g['pv']) / b1
                cik = (g['pv'] - c2) / b2
                yeni = v + dt * (cik - gir) / b.density_kg_m3
                kov &= yeni > 0.0
                g['V'][1:-1] = np.where(kov, yeni, 0.0)
                p[1:-1] = np.where(kov, g['pv'], p[1:-1])
        mu[1:-1] = (c1 - p[1:-1]) / b1
        md[1:-1] = (p[1:-1] - c2) / b2
        g['p'], g['mu'], g['md'] = p, mu, md

    def _pack(self, dt, adim, bolme, ayar, P, F, gecmis, uc, en_az, en_cok,
              kv, K, npsh, her, boru, nl):
        t = dt * np.arange(adim + 1)
        s = slice(None, None, require_whole_number(her, 'record_every',
                                                   '[-]'))
        basinc = {n.name: P[s, i] for i, n in enumerate(self.free)}
        basinc.update({n.name: F[s, i] for i, n in enumerate(self.fixed)})
        akis = {b.name: gecmis[s, i] for i, b in enumerate(self.lumped)}
        for i, b in enumerate(self.pipes):
            akis[b.name + '/up'] = uc[s, i, 0]
            akis[b.name + '/down'] = uc[s, i, 1]
        # DGCM'de gaz hacmi hep değişir; ayrılma = basıncın p_v'ye inmesi
        ayrildi = bool(K.any()) or any(
            (kv[:, i].any() if b.gas_fraction is None
             else (en_az[:, i] <= 1.05 * b.vapor_pressure_Pa).any())
            for i, b in enumerate(self.pipes)
            if b.vapor_pressure_Pa is not None)
        uyari = []
        if ayrildi:
            uyari.append('column separation occurs; rejoining peaks come '
                         'from the discrete vapour cavity model')
            dvcm = [b.name for i, b in enumerate(self.pipes)
                    if b.vapor_pressure_Pa is not None
                    and b.gas_fraction is None and kv[:, i].any()]
            if dvcm:
                uyari.append('vapour cavities formed inside '
                             + ', '.join(dvcm) + ' with the DVCM option: its '
                             'late peaks grow with grid refinement; set '
                             "gas_fraction='auto' (DGCM)")
        izlenmeyen = [b.name for b in self.pipes
                      if b.vapor_pressure_Pa is None]
        if izlenmeyen:
            uyari.append('column separation was NOT evaluated in: '
                         + ', '.join(izlenmeyen)
                         + ' (no vapour pressure supplied)')
            if min((en_az[:, i].min() for i, b in enumerate(self.pipes)
                    if b.vapor_pressure_Pa is None), default=1.0) <= 0.0:
                uyari.append('the pressure falls below absolute zero in a '
                             'pipe without a vapour pressure: the result is '
                             'not physical')
        for i, n in enumerate(self.free):
            esik = getattr(n, 'vapor_watch_Pa', None)
            # Ateşleme öncesi (ilk an) düşük basınç boş manifolddur, sayılmaz
            if esik is not None and P[0, i] > esik and (
                    P[:, i] <= esik).any():
                k = int(np.argmax(P[:, i] <= esik))
                uyari.append(
                    f"node '{n.name}' falls to the vapour pressure at t = "
                    f'{t[k]:.4g} s: the liquid left there flashes and drains '
                    'through the injector, which is not modelled')
        gecerli_son = None
        for ad, pay in npsh.items():
            if (pay < 0.0).any():
                i = int(np.argmax(pay < 0.0))
                gecerli_son = min(t[i], gecerli_son or math.inf)
                uyari.append(f"pump '{ad}' loses its suction margin at "
                             f't = {t[i]:.4g} s; later results are not valid')
        return {
            'status': 'computed', 't_s': t[s], 'pressure_Pa': basinc,
            'mass_flow_kg_s': akis,
            'pipe_min_Pa': {b.name: en_az[s, i]
                            for i, b in enumerate(self.pipes)},
            'pipe_max_Pa': {b.name: en_cok[s, i]
                            for i, b in enumerate(self.pipes)},
            'cavity_m3': {**{b.name: kv[s, i]
                             for i, b in enumerate(self.pipes)},
                          **{n.name: K[s, i]
                             for i, n in enumerate(self.free)
                             if getattr(n, 'vapor_pressure_Pa', None)}},
            'final_line_mass_kg': {
                g['b'].name: float(trapezoid(g['p'], dx=1.0)
                                   * g['b'].area_m2 * g['b'].length_m
                                   / g['n']
                                   / (g['Z'] * g['b'].area_m2) ** 2)
                for g in boru},
            'npsh_margin_m': {k: v[s] for k, v in npsh.items()},
            'valid_until_s': gecerli_son,
            'column_separation': ayrildi, 'warnings': uyari,
            'numerics': {'dt_s': dt, 'steps': adim,
                         'reaches': dict(zip([b.name for b in self.pipes],
                                             bolme)),
                         'wave_speed_adjustment': ayar},
            'not_modelled': dict(NOT_MODELLED)}


# ===========================================================================
# Hazır devre
# ===========================================================================
def feed_circuit(*, name: str, mass_flow_kg_s: float, density_kg_m3: float,
                 wave_speed_m_s: float, line_length_m: float,
                 line_diameter_m: float, parallel_lines: int,
                 drops_Pa: Dict[str, float], source, chamber: str,
                 manifold_volume_m3: float, pump: Optional[Dict] = None,
                 vapor_pressure_Pa: Optional[float] = None,
                 gas_fraction: Union[float, str, None] = 'auto',
                 valve_opening=1.0, jacket_heat_W: float = 0.0,
                 jacket_specific_heat_J_kgK: Optional[float] = None) -> Dict:
    """Tek itici devresi: kaynak → (pompa) → filtre → hat(lar) → vana(lar)
    → (ceket) → manifold → enjektör → ``chamber``.

    ``drops_Pa`` TOPLAM anma debisindeki düşümlerdir: ``line``, ``valve``,
    ``injector`` zorunlu; ``filter``, ``jacket`` verilmezse bağ kurulmaz ve
    ``omitted`` içinde yazılır. ``source`` ``Tank`` ya da
    ``PressureBoundary`` düğümüdür. ``pump``: ``Pump`` alanları
    (head_coefficients …). Hat sürtünmesi ``line`` düşümünden geri
    çözülür (dirsek kayıpları hatta yayılmış olur). ``gas_fraction``: kolon
    ayrılması yöntemi; varsayılan DGCM, ``None`` DVCM.
    """
    m = require_positive(mass_flow_kg_s, 'mass_flow_kg_s', '[kg/s]')
    kol = require_whole_number(parallel_lines, 'parallel_lines', '[-]')
    if kol < 1:
        raise ValueError('parallel_lines must be at least 1')
    eksik = [k for k in ('line', 'valve', 'injector')
             if drops_Pa.get(k) is None]
    if eksik:
        return not_computed('the circuit needs the nominal pressure drops of '
                            'the line, the valve and the injector',
                            [f'drops_Pa.{k}' for k in eksik])

    def ad(x):
        return f'{name}_{x}'

    def direnc(x, u, d, pay=1.0, **ek):
        return Resistance(ad(x), u, d, resistance_from_drop(
            drops_Pa[x], m * pay), **ek)
    kovuk = dict(vapor_pressure_Pa=vapor_pressure_Pa,
                 density_kg_m3=(None if vapor_pressure_Pa is None
                                else density_kg_m3))
    dugum, bag, atlanan = [source], [], []
    uc = source.name
    if pump is not None:
        dugum.append(Junction(ad('discharge'), **kovuk))
        bag.append(Pump(ad('pump'), uc, ad('discharge'), density_kg_m3,
                        **pump))
        uc = ad('discharge')
    if drops_Pa.get('filter') is not None:
        dugum.append(Junction(ad('filter_out'),
                              vapor_watch_Pa=vapor_pressure_Pa))
        bag.append(direnc('filter', uc, ad('filter_out')))
        uc = ad('filter_out')
    else:
        atlanan.append('filter')
    cikis = ad('manifold')
    dugum.append(Junction(cikis, require_positive(
        manifold_volume_m3, 'manifold_volume_m3', '[m^3]'), wave_speed_m_s,
        vapor_watch_Pa=vapor_pressure_Pa))
    if drops_Pa.get('jacket') is not None:
        dugum.append(Junction(ad('jacket_in'),
                              vapor_watch_Pa=vapor_pressure_Pa))
        bag.append(direnc('jacket', ad('jacket_in'), cikis, role='jacket',
                          heat_W=jacket_heat_W,
                          specific_heat_J_kgK=jacket_specific_heat_J_kgK))
        cikis = ad('jacket_in')
    else:
        atlanan.append('jacket')
    alan = 0.25 * math.pi * require_positive(
        line_diameter_m, 'line_diameter_m', '[m]') ** 2
    hiz = m / kol / (density_kg_m3 * alan)
    f = (require_positive(drops_Pa['line'], 'drops_Pa.line', '[Pa]')
         * line_diameter_m / (line_length_m * 0.5 * density_kg_m3 * hiz ** 2))
    vanalar = []
    for i in range(1, kol + 1):
        onu, vana = ad(f'valve_in{i}'), ad(f'valve{i}')
        dugum.append(Junction(onu, **kovuk))
        bag.append(Pipe(ad(f'line{i}'), uc, onu, line_length_m,
                        line_diameter_m, density_kg_m3, wave_speed_m_s, f,
                        vapor_pressure_Pa=vapor_pressure_Pa,
                        gas_fraction=gas_fraction))
        bag.append(Valve(vana, onu, cikis, resistance_from_drop(
            drops_Pa['valve'], m / kol), valve_opening))
        vanalar.append(vana)
    bag.append(direnc('injector', ad('manifold'), chamber, role='injector'))
    return {'status': 'computed', 'nodes': dugum, 'links': bag,
            'valves': vanalar,
            'valve_inlets': [ad(f'valve_in{i}') for i in range(1, kol + 1)],
            'injector': ad('injector'), 'omitted': atlanan,
            'line_velocity_m_s': hiz, 'effective_friction_factor': f}


# ===========================================================================
# Düşük frekans kararlılığı
# ===========================================================================
def line_impedance(s: complex, *, length_m: float, area_m2: float,
                   wave_speed_m_s: float, resistance: float = 0.0,
                   mass_flow_kg_s: float = 0.0,
                   density_kg_m3: Optional[float] = None) -> complex:
    """Sabit basınçlı kaynaktan boru: Z = δp/(-δm) = Z_c·tanh(γL).

    Sürtünme doğrusallaştırılır (2R·m eşit dağılmış); ``resistance`` boru
    toplam R'sidir [Pa·s²/kg²].
    """
    s = np.asarray(s, dtype=complex)
    s = np.where(s == 0.0, 1e-9, s)         # s → 0 sınırı: 2R·m
    seri = s / area_m2 + 2.0 * resistance * abs(mass_flow_kg_s) / length_m
    sont = s * area_m2 / wave_speed_m_s ** 2
    yay = np.sqrt(seri * sont)              # Z_c = seri/γ: dal seçimi tutarlı
    z = seri / yay * np.tanh(yay * length_m)
    return z if z.ndim else complex(z)


def chugging_gains(*, chamber_pressure_Pa: float, mass_flows_kg_s: Dict,
                   oxidizer: Optional[str] = None,
                   dcstar_dmr_over_cstar: float = 0.0) -> Dict:
    """∂P_c/∂W_k [Pa·s/kg] — TN D-3080 Eş. 28 (oksitleyici), Eş. 29 (yakıt).

    ``dcstar_dmr_over_cstar`` = (∂c*/∂R)/c*; verilmezse c* sabittir.
    """
    p = require_positive(chamber_pressure_Pa, 'chamber_pressure_Pa', '[Pa]')
    w = {k: require_positive(v, f'mass_flows_kg_s[{k}]', '[kg/s]')
         for k, v in mass_flows_kg_s.items()}
    top = sum(w.values())
    if dcstar_dmr_over_cstar == 0.0:
        return {k: p / top for k in w}
    if len(w) != 2 or oxidizer not in w:
        raise ValueError('the c* slope needs exactly two flows and the name '
                         'of the oxidizer')
    r = w[oxidizer] / (top - w[oxidizer])
    e = float(dcstar_dmr_over_cstar)
    return {k: p / top * (1.0 + (r + 1.0) * e if k == oxidizer
                          else 1.0 - r * (r + 1.0) * e) for k in w}


def chugging_analysis(*, chamber_pressure_Pa: float, residence_time_s: float,
                      circuits: Dict, mixing_delay_s: float = 0.0,
                      oxidizer: Optional[str] = None,
                      dcstar_dmr_over_cstar: float = 0.0,
                      max_frequency_Hz: float = 1000.0,
                      points: int = 40000) -> Dict:
    """Besleme–yanma düşük frekans kararlılığı (Nyquist + en zayıf kök).

    ``circuits``: ad → {mass_flow_kg_s, injector_drop_Pa, delay_s,
    injector_exponent (vars. 0,5), feed_impedance (karmaşık s DİZİSİ → Z,
    vars. ayrık)}.
    Açık çevrimin sağ yarı düzlemde kutbu yoktur (pasif empedans), bu yüzden
    karakteristik fonksiyonun sarım sayısı kararsız kök sayısıdır.
    """
    theta = require_positive(residence_time_s, 'residence_time_s', '[s]')
    s_m = require_non_negative(mixing_delay_s, 'mixing_delay_s', '[s]')
    f_ust = require_positive(max_frequency_Hz, 'max_frequency_Hz', '[Hz]')
    if not circuits:
        return not_computed('no propellant circuit was supplied',
                            ['circuits'])
    eksik = [f'{k}.{a}' for k, c in circuits.items()
             for a in ('mass_flow_kg_s', 'injector_drop_Pa', 'delay_s')
             if c.get(a) is None]
    if eksik:
        return not_computed('the injector drop, the flow and the combustion '
                            'delay of every circuit are needed; there are no '
                            'defaults', eksik)
    kazanc = chugging_gains(
        chamber_pressure_Pa=chamber_pressure_Pa, oxidizer=oxidizer,
        mass_flows_kg_s={k: c['mass_flow_kg_s'] for k, c in circuits.items()},
        dcstar_dmr_over_cstar=dcstar_dmr_over_cstar)

    def acik(s):
        top = 0.0
        for k, c in circuits.items():
            z = (c['injector_drop_Pa']
                 / (c.get('injector_exponent', 0.5) * c['mass_flow_kg_s']))
            zf = c.get('feed_impedance')
            top = top + kazanc[k] * np.exp(-c['delay_s'] * s) / (
                z + (zf(s) if zf else 0.0))
        return np.exp(-s_m * s) / (theta * s + 1.0) * top

    w = 2.0 * math.pi * np.linspace(0.0, f_ust, points + 1)
    l = np.asarray(acik(1j * w), dtype=complex)
    f = 1.0 + l
    if abs(l[-1]) > 0.5:
        return not_computed('the open loop has not decayed at '
                            'max_frequency_Hz; raise it',
                            ['max_frequency_Hz'])
    buyuk = np.nonzero(np.abs(l) > 0.2)[0]
    g0_ = max(float(np.max(np.abs(l))), 1.0)
    gec = s_m + min(c['delay_s'] for c in circuits.values())
    kokler = _roots(acik, float(w[max(int(buyuk[-1]), 10)])
                    if len(buyuk) else float(w[-1]),
                    min(math.log(g0_) / gec if gec > 0.0 else math.inf,
                        g0_ / theta), 1.0 / theta)
    kok = kokler[0] if kokler else None
    aci = np.unwrap(np.angle(f))
    # Kök eksenin üstündeyse eğri başlangıç noktasından geçer: sarım tanımsız
    notr = (kok is not None
            and bool(abs(kok.real) <= 1e-6 * abs(kok.imag)))
    if np.max(np.abs(np.diff(aci))) > 1.0 and not notr:
        return not_computed('the frequency grid is too coarse for the '
                            'winding count; raise points', ['points'])
    # Yarı düzlem konturu: ω 0 → ∞ açısı -π·N (eşlenik yarısı ile -2π·N).
    kararsiz = (None if notr
                else int(round(-(aci[-1] - aci[0]) / math.pi)))
    # Sarım sayısı eşlenik çiftleri de sayar; ``kokler`` üst yarı düzlemdir
    if not notr and 2 * sum(z.real > 0.0 for z in kokler) != kararsiz:
        # Hüküm sarım sayısından gelir; kök listesi eksikse kök yayımlanmaz
        kok = None
    # Faz -180° geçişleri: kazanç payı
    faz = np.unwrap(np.angle(l))
    gecis = []
    for i in np.nonzero(np.diff(np.floor((faz + math.pi)
                                         / (2.0 * math.pi))))[0]:
        a, b = l[i], l[i + 1]
        if a.imag == b.imag:
            continue
        o = a.imag / (a.imag - b.imag)
        re = a.real + o * (b.real - a.real)
        if re < 0.0:
            gecis.append((float((w[i] + o * (w[i + 1] - w[i]))
                                / (2.0 * math.pi)), float(-re)))
    en = max(gecis, key=lambda g: g[1]) if gecis else None
    return {'status': 'computed', 'unstable_roots': kararsiz,
            # Sınırın üstü kararlı SAYILMAZ
            'stable': kararsiz == 0, 'neutral': notr,
            'roots_1_s': [[z.real, z.imag] for z in kokler[:6]],
            'dominant_root_1_s': (None if kok is None else
                                  [kok.real, kok.imag]),
            'frequency_Hz': (None if kok is None
                             else kok.imag / (2.0 * math.pi)),
            'growth_rate_1_s': None if kok is None else kok.real,
            'critical_frequency_Hz': en[0] if en else None,
            'gain_margin': 1.0 / en[1] if en else None,
            'gains_Pa_s_kg': kazanc,
            '_basis': ('lumped chamber with dead times, NASA TN D-3080 '
                       'Eq. 22 with Eqs. 28-29, extended with the feed-line '
                       'impedance; linear, low frequency only')}


def _roots(acik, w_ust, buyume_ust, sonum):
    """1 + L(s) = 0'ın üst yarı düzlemdeki kökleri; çok başlangıçlı Newton.

    Başlangıçlar (α, ω) ızgarasıdır; kök sayısı çağıranda sarım sayısıyla
    karşılaştırılır, yani atlanan kararsız kök sessiz kalmaz.
    """
    omega = np.linspace(w_ust / 400.0, w_ust, 200)
    alfa = np.array([-sonum, -0.3 * sonum, 0.0, 0.5 * buyume_ust,
                     buyume_ust])
    s = (alfa[:, None] + 1j * omega[None, :]).ravel()
    with np.errstate(all='ignore'):
        for _ in range(40):
            h = 1e-6 * np.maximum(np.abs(s), 1.0)
            tur = (acik(s + h) - acik(s - h)) / (2.0 * h)
            ds = (1.0 + acik(s)) / tur
            s = s - ds
        iyi = (np.isfinite(s) & (np.abs(ds) < 1e-9 * np.maximum(np.abs(s),
                                                                1.0))
               & (s.imag > 1e-6 * w_ust) & (s.imag <= 1.5 * w_ust))
    out = []
    for z in sorted(s[iyi], key=lambda q: -q.real):
        if all(abs(z - q) > 1e-6 * abs(z) for q in out):
            out.append(complex(z))
    return out
