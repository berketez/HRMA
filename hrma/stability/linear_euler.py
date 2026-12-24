# hrma/stability/linear_euler.py — sonlu Mach'lı doğrusal Euler, mod açılımı
"""Yanmalı silindirik oda + yakınsak nozul: sonlu Mach'ta doğrusal Euler.

``n_tau`` ortalama akışta birinci mertebedir ve nozulda yalnız dönmesiz
geçirgenliği (α) kullanır. Burada iki kısıt birden kalkar: denklemler ū'nun
her mertebesinde yazılır, çözüm akustikle birlikte ENTROPİ ve GİRDAP dalgasını
taşır, nozul da bu dalgaların üçüne birden cevap verir (SP-194 Denk. 3.6.1-2,
U + 𝒜P + ℬV + 𝒞Σ = 0).

Ortalama akış (tek boyutlu, sabit kesit, kütle kaynağı ṁ'; yanan gazın
eksenel ve enine momentumu sıfır, toplam entalpisi h₀ sabit; damla ortalama
sürüklemesi yok)::

    ρ̄ū = m(x),   p̄ + ρ̄ū² = p̄(0),   ā² = a₀² − (γ−1)ū²/2
    ⇒  m = ū/(1 + (γ+1)ū²/2)            [ρ₀ = a₀ = 1, p̄(0) = 1/γ]

Bozuntu, akı değişkenleriyle (enine biçim J_ν(s_νη r)e^{iνθ}, k = s_νη/R_c,
v'_⊥ = V∇Ψ)::

    m₁ = ρ'ū + ρ̄u'            m₁' = ṁ'·P·p'/p̄ − sρ' + k²ρ̄V
    J₁ = p' + ρ'ū² + 2ρ̄ūu'    J₁' = −s·m₁ + k²ρ̄ūV − Du'
    T₁ = ρ̄ūV                  T₁' = −sρ̄V − p' − DV
    K₁ = ρ̄ūH'                 K₁' = −s[(ρE)' − h₀ρ']

P = n(1 − e^{−sτ})·A_νη yanma tepkisi, D = ρ_L·k_d·s/(s + k_d) damla
sürüklemesi (``DropletDrag``). ū = 0'daki tekil nokta düzenli çözümle
başlatılır (enjektör yüzü geçirimsizdir).

Nozul (yarı tek boyutlu, izentropik ortalama akış; W = r_w·v_⊥,
σ = p'/(γp̄) − ρ'/ρ̄, P̂ = p'/(γp̄))::

    ūP̂' + u'' = −sP̂ + u'ū'/ū + (s_νη/r_w)²W
    ā²P̂' + ūu'' = −su' − u'ū' + [(γ−1)P̂ + σ]ūū'
    sσ + ūσ' = 0 ,    sW + ūW' = −ā²P̂

Boğazda düzenlilik tek bir doğrusal koşul verir; bu koşulun satır vektörü eşlenik
denklemle (ℓ' = −ℓA) girişe taşınır. σ = 0 ve dönmesiz akışta ``nozzle_
admittance``ın α'sı birebir çıkar; 𝒜 ve ℬ SP-194 Şek. 3.6.2c-d ile sınandı.

Kaynak: Harrje & Reardon (ed.), NASA SP-194 (1972) §3.6.1, §4.2; sayısal
kıyaslar docs/scofield/raw/OH/V310/kararsizlik-onarim/. KARARLI/KARARSIZ
hükmü verilmez; ``n_tau``daki kısıtların akustik dışındakileri geçerlidir.
"""

import math

import numpy as np
from scipy.integrate import solve_ivp

from hrma.stability.chamber import _positive
from hrma.stability.n_tau import NTauMode
from hrma.stability.nozzle_admittance import (_THROAT_OFFSET,
                                              admittance_of_chamber_frequency)

__all__ = ['LinearEulerMode', 'nozzle_condition_row',
           'sp194_admittance_coefficients', 'entrance_condition']

#: Sayısal kararlar (yarıya inince sonuç değişmez: test_lee_sayisal_kararlar).
#: ū = 0'dan başlayan aralıkta Chebyshev düğüm sayısı (düzenli çözüm orada
#: analitiktir, hızlı dalga taşımaz) ve ω·boy başına ek düğüm.
_COLLOCATION = 16
_COLLOCATION_PER_WAVE = 3
#: Eğimli öbür aralıklarda Magnus adımı: taşınan dalganın faz adımı [rad].
_PHASE_STEP = 1.2
#: Hızı sabit ama katsayısı değişen (sürüklemeli) aralıkta adım sayısı.
_DRAG_STEPS = 12


# ---------------------------------------------------------------------------
# Nozul
# ---------------------------------------------------------------------------
def _nozzle_rows(nozzle, x, s, s_transverse):
    """(ū, ā², kütle satırı, boğazda sıfır olması gereken satır); s dizisi.

    z' = A z, z = (P̂, u', σ, W), boğaz birimleri (a*, r_t).
    """
    g = nozzle.gamma
    u, du, a2, r = nozzle.mean_flow(x)
    zero = 0.0 * s
    mass = np.array([-s, zero + du / u, zero,
                     zero + (s_transverse / r) ** 2])
    mom = np.array([zero + (g - 1.0) * u * du, -s - du, zero + u * du,
                    zero])
    return u, a2, mass, mom - u * mass


def nozzle_condition_row(nozzle, s_a_star_r_t, s_transverse, x_end=None,
                         rtol=1e-8, return_profile=False):
    """ℓ·(P̂, u'/a*, σ, W/(a* r_t)) = 0; ℓ girişte, u' katsayısı 1.

    ``s_a_star_r_t``: karmaşık s·r_t/a* (sayı ya da dizi; dizide sonuç
    (B, 4)'tür ve bütün frekanslar aynı adımlarla yürür).
    ``return_profile``: (x, ℓ(x)) dizisi; yalnız tek frekansta.
    """
    scalar = np.ndim(s_a_star_r_t) == 0
    s = np.atleast_1d(np.asarray(s_a_star_r_t, dtype=complex))
    x0 = -_THROAT_OFFSET
    x1 = nozzle.x_entrance if x_end is None else float(x_end)
    st = float(s_transverse)
    start = _nozzle_rows(nozzle, 0.0, s, st)[3]

    def rhs(x, flat):
        y = flat.reshape(4, -1)
        u, a2, mass, row = _nozzle_rows(nozzle, x, s, st)
        # A satırları: P̂' = row/(ā²−ū²) ; u'' = mass − ū·P̂' ;
        #              σ' = −(s/ū)σ ; W' = −(ā²P̂ + sW)/ū
        out = -((y[0] - u * y[1]) / (a2 - u * u) * row + y[1] * mass)
        out[2] += y[2] * s / u
        out[0] += y[3] * a2 / u
        out[3] += y[3] * s / u
        return out.ravel()

    sol = solve_ivp(rhs, (x0, x1), (start / np.max(np.abs(start), axis=0)
                                    ).ravel(),
                    method='DOP853', rtol=rtol, atol=rtol * 1e-6,
                    dense_output=return_profile)
    if not sol.success:
        raise RuntimeError(f'nozzle adjoint integration: {sol.message}')
    if return_profile:
        if not scalar:
            raise ValueError('return_profile needs a single frequency.')
        xs = np.linspace(x0, x1, 600)
        rows = sol.sol(xs)
        return xs, (rows / rows[1]).T
    end = sol.y[:, -1].reshape(4, -1)
    end = (end / end[1]).T
    return end[0] if scalar else end


def sp194_admittance_coefficients(nozzle, omega, s_transverse, points=600):
    """SP-194'ün 𝒜, ℬ, 𝒞 katsayıları X boyunca (Denk. 3.6.1-2 işaretiyle).

    U = u'/a₀, P = p'/p₀, V = v_⊥/a₀, Σ = σ. ``omega`` = ωr_t/a* (SP-194
    s. 160: "nondimensionalized by a_th and the throat radius r_th").
    """
    g = nozzle.gamma
    xs, rows = nozzle_condition_row(nozzle, 1j * omega, s_transverse,
                                    return_profile=True)
    a0 = math.sqrt(0.5 * (g + 1.0))
    p0 = (0.5 * (g + 1.0)) ** (1.0 / (g - 1.0)) * a0 * a0 / g
    flow = np.array([nozzle.mean_flow(x) for x in xs])
    a2, r = flow[:, 2], flow[:, 3]
    rho = a2 ** (1.0 / (g - 1.0))
    return {'x': xs, 'A': rows[:, 0] * p0 / (rho * a2 * a0),
            'B': rows[:, 3] * r, 'C': rows[:, 2] / a0}


class entrance_condition:
    """ŝ = sR_c/a₀ → oda birimlerinde ℓ (P̂, u'/a₀, σ, V/(a₀R_c)).

    Dizi alır; aynı dizi yeniden sorulursa (aynı kipin öbür yanma dağılımı)
    önceki sonuç döner.
    """
    vectorised = True

    def __init__(self, nozzle, s_transverse, rtol=1e-8):
        self.nozzle, self.s, self.rtol = nozzle, float(s_transverse), rtol
        self._cache = {}

    def __call__(self, s_hat):
        key = np.asarray(s_hat, dtype=complex).tobytes()
        if key not in self._cache:
            a0 = math.sqrt(0.5 * (self.nozzle.gamma + 1.0))
            re = self.nozzle.r_entrance
            ell = nozzle_condition_row(
                self.nozzle, np.asarray(s_hat) * a0 / re, self.s,
                rtol=self.rtol)
            self._cache[key] = ell * np.array([1.0 / a0, 1.0, 1.0 / a0, re])
        return self._cache[key]


# ---------------------------------------------------------------------------
# Oda
# ---------------------------------------------------------------------------
def _ordered_product(m):
    """m[S−1]···m[1]·m[0]; (S, B, 4, 4) → (B, 4, 4), ikişer ikişer."""
    while len(m) > 1:
        tail = m[-1:] if len(m) % 2 else m[:0]
        m = np.concatenate((m[1::2] @ m[0:len(m) - len(tail):2], tail))
    return m[0]


def _expm(m):
    """(…, 4, 4) dizisinin üsteli: ölçekle-karele + 10. derece Taylor."""
    norm = float(np.max(np.sum(np.abs(m), axis=-1)))
    k = max(0, int(math.ceil(math.log2(max(norm, 1e-300) / 0.25))))
    a = m / 2.0 ** k
    eye = np.broadcast_to(np.eye(4, dtype=complex), m.shape)
    out = eye + a / 10.0
    for j in range(9, 0, -1):
        out = eye + (a @ out) / j
    for _ in range(k):
        out = out @ out
    return out


class LinearEulerMode(NTauMode):
    """Tek kipin sonlu Mach'lı öz değeri; arayüzü ``NTauMode`` ile aynı.

    Args (``NTauMode``dan farklı olanlar):
        nozzle: ``ConvergentNozzle``/``SampledNozzle``. Verilmezse
            ``boundary``: ŝ → oda birimli dört öğeli satır.
        drag: ``droplet_drag.DropletDrag`` ya da None.
        response_pressure: yığılmış yanmada tepkinin gördüğü basınç:
            'downstream' (yanmış gaz, p(0⁺)) ya da 'face' (enjektör yüzü).
        convected_waves: 'coherent' — odada doğan entropi ve girdap dalgası
            nozula bozulmadan varır (doğrusal kuramın kendisi); 'dispersed'
            — türbülansla dağılıp nozul girişine hiç ulaşmaz (yalnız akustik
            bileşen girer). Gerçek ikisinin arasındadır; ölçüm verisi yok.
    """

    def __init__(self, chamber_radius_m, chamber_length_m, sound_speed_m_s,
                 gamma, entrance_mach, profile, nozzle=None, axial_j=0,
                 s_transverse=0.0, injection_coefficient=1.0, boundary=None,
                 drag=None, alpha=None, response_pressure='downstream',
                 convected_waves='coherent'):
        if (nozzle is None) == (boundary is None):
            raise ValueError('give exactly one of nozzle and boundary.')
        if response_pressure not in ('downstream', 'face'):
            raise ValueError("response_pressure: 'downstream' or 'face'.")
        if convected_waves not in ('coherent', 'dispersed'):
            raise ValueError("convected_waves: 'coherent' or 'dispersed'.")
        self._dispersed = convected_waves == 'dispersed'
        if alpha is None:
            if nozzle is None:
                raise ValueError('boundary also needs alpha (start guess).')
            alpha = admittance_of_chamber_frequency(nozzle, s_transverse,
                                                    rtol=1e-6)
        super().__init__(chamber_radius_m, chamber_length_m, sound_speed_m_s,
                         gamma, entrance_mach, alpha, profile, axial_j,
                         s_transverse, injection_coefficient)
        g = self.gamma
        self.u_e = self.mach / math.sqrt(1.0 + 0.5 * (g - 1.0)
                                         * self.mach ** 2)
        self._face = response_pressure == 'face'
        self._drag = drag
        if self._u[0] == 0.0 and self._u[1] == 0.0:
            raise ValueError('the first segment of the profile carries no '
                             'flow; start the chamber where burning starts.')
        self._row = self._fit_row(boundary or entrance_condition(
            nozzle, s_transverse))
        self._grid = self._steps()
        self._first = self._build_first() if self._u[0] == 0.0 else None
        self._segments = self._segment_matrices()

    # --- nozul satırı ------------------------------------------------------
    def _fit_row(self, row):
        """ℓ(ŝ)'yi izleme aralığında Chebyshev'e oturtur (karmaşık ŝ)."""
        lo, hi = (self.omega0 * v for v in self._track_window())
        mid, half = 0.5 * (lo + hi), 0.5 * (hi - lo)
        deg = 18
        t = np.cos(np.pi * (np.arange(deg + 1) + 0.5) / (deg + 1))
        nodes = 1j * (mid + half * t)
        val = np.array(row(nodes) if getattr(row, 'vectorised', False)
                       else [row(v) for v in nodes], dtype=complex)
        coef = (np.polynomial.chebyshev.chebfit(t, val.real, deg)
                + 1j * np.polynomial.chebyshev.chebfit(t, val.imag, deg))

        def evaluate(s):
            x = (-1j * np.asarray(s) - mid) / half
            return np.polynomial.chebyshev.chebval(x, coef).T   # (B, 4)
        return evaluate

    # --- ortalama akış ve adımlar --------------------------------------------
    def _mean(self, u, du):
        """(m, dm/dx, ρ̄, p̄, ā²) — ρ₀ = a₀ = 1."""
        g = self.gamma
        q = 0.5 * (g + 1.0) * u * u
        m = u / (1.0 + q)
        p = 1.0 / g - m * u
        a2 = 1.0 - 0.5 * (g - 1.0) * u * u
        return m, du * (1.0 - q) / (1.0 + q) ** 2, g * p / a2, p, a2

    def _steps(self):
        """[(x0, x1, ū0, ū1)] Magnus adımları (R_c birimi).

        İlk aralıkta ū = 0'dan başlanıyorsa o aralık ``_first_segment``indir.
        """
        out, x, u = [], self._x * self.ell, self._u * self.u_e
        for i in range(1 if u[0] == 0.0 else 0, len(x) - 1):
            x0, x1, ua, ub = x[i], x[i + 1], u[i], u[i + 1]
            if ub == ua:
                n = 1 if self._drag is None else _DRAG_STEPS
                edges = np.linspace(x0, x1, n + 1)
            else:
                # taşınan dalganın fazı ∫ω dx/ū = (ω/ū')·ln(ub/ua)
                du = (ub - ua) / (x1 - x0)
                n = int(math.ceil(self.omega0 / du * math.log(ub / ua)
                                  / _PHASE_STEP)) + 2
                edges = x0 + (ua * (ub / ua) ** (np.arange(n + 1) / n)
                              - ua) / du
                edges[-1] = x1
            vel = np.interp(edges, [x0, x1], [ua, ub])
            out.extend(zip(edges[:-1], edges[1:], vel[:-1], vel[1:]))
        return out

    def _flux_and_source(self, u, du):
        """F ve S = S₀ + s·S₁ + P·S₂ + D·S₃ (ilkel değişkenlere göre)."""
        g, k2 = self.gamma, self.k ** 2
        m, dm, rho, p, a2 = self._mean(u, du)
        h, h0 = a2 / (g - 1.0), 1.0 / (g - 1.0)
        flux = np.array([[0.0, rho, u, 0.0],
                         [1.0, 2.0 * m, u * u, 0.0],
                         [0.0, 0.0, 0.0, m],
                         [m * h / p, m * u, -u * h, 0.0]])
        s0, s1, s2, s3 = (np.zeros((4, 4)) for _ in range(4))
        s0[0, 3], s0[1, 3], s0[2, 0] = k2 * rho, k2 * m, -1.0
        s1[0, 2], s1[1, 1], s1[1, 2] = -1.0, -rho, -u
        s1[2, 3] = -rho
        s1[3] = [-1.0 / (g - 1.0), -m, h0 - 0.5 * u * u, 0.0]
        s2[0, 0] = dm / p
        s3[1, 1] = s3[2, 3] = -1.0
        return flux, s0, s1, s2, s3

    def _build_first(self):
        """ū = 0'dan başlayan aralığın sıralama matrisleri (s'den bağımsız)."""
        x1, u1 = self._x[1] * self.ell, self._u[1] * self.u_e
        n = _COLLOCATION + int(_COLLOCATION_PER_WAVE * self.omega0 * x1
                               / math.pi) * 2
        j = np.arange(n + 1)
        t = -np.cos(math.pi * j / n)                  # -1 … 1
        c = np.where((j == 0) | (j == n), 2.0, 1.0) * (-1.0) ** j
        dt = t[:, None] - t[None, :]
        d = np.outer(c, 1.0 / c) / (dt + np.eye(n + 1))
        d = d - np.diag(d.sum(axis=1))
        d *= 2.0 / x1
        nodes = 0.5 * x1 * (t + 1.0)
        blocks = [self._flux_and_source(u1 * x / x1, u1 / x1) for x in nodes]
        size = 4 * (n + 1)
        base = [np.zeros((size, size)) for _ in range(3)]
        drag = np.zeros((size, size))
        for i in range(n + 1):
            for k in range(n + 1):
                base[0][4 * i:4 * i + 4, 4 * k:4 * k + 4] = (d[i, k]
                                                             * blocks[k][0])
            sl = slice(4 * i, 4 * i + 4)
            base[0][sl, sl] -= blocks[i][1]
            base[1][sl, sl] -= blocks[i][2]
            base[2][sl, sl] -= blocks[i][3]
            drag[sl, sl] -= blocks[i][4]
        # x = 0: p' = 1 ve u' = 0 (kütle ve momentum satırlarının yerine)
        for b in base + [drag]:
            b[0], b[1] = 0.0, 0.0
        base[0][0, 0] = base[0][1, 1] = 1.0
        rhs = np.zeros(size)
        rhs[0] = 1.0
        return base, drag, rhs, nodes, blocks[-1][0]

    def _first_segment(self, s, resp):
        """Düzenli çözümün ilk aralık sonundaki akıları."""
        base, drag, rhs, nodes, flux = self._first
        a = (base[0] + s[:, None, None] * base[1]
             + resp[:, None, None] * base[2])
        if self._drag is not None:
            term = np.stack([self._drag_term(x, s) for x in nodes], axis=1)
            a = a + np.repeat(term, 4, axis=1)[:, :, None] * drag
        q = np.linalg.solve(a, np.broadcast_to(rhs, a.shape[:2])[..., None])
        return (flux @ q[:, -4:, :])[:, :, 0]

    def _drag_term(self, x, s):
        return self._drag.term(x / self.ell, s * self.sound / self.radius,
                               self.sound, self.radius)

    def _segment_matrices(self):
        """Magnus düğümlerinde A = M₀ + s·M₁ + P·M₂ + D·M₃'ün parçaları.

        A = S·F⁻¹, Y' = A·Y, Y = (m₁, J₁, T₁, K₁). Dönen: (h, x düğümleri,
        M [4, S, 2, 4, 4]); hızı ve katsayısı sabit adımda iki düğüm aynıdır.
        """
        g, c = self.gamma, math.sqrt(3.0) / 6.0
        size = np.array([x1 - x0 for x0, x1, _, _ in self._grid])
        nodes = np.zeros((len(size), 2))
        parts = np.zeros((4, len(size), 2, 4, 4))
        for i, (x0, _, ua, ub) in enumerate(self._grid):
            du = (ub - ua) / size[i]
            for k, frac in enumerate((0.5 - c, 0.5 + c)):
                step = frac * size[i]
                u = ua + du * step
                nodes[i, k] = x0 + step
                m, _, rho, p, a2 = self._mean(u, du)
                h = a2 / (g - 1.0)
                # ilkel değişkenler akılardan: satırlar p', u', ρ', V
                det = (a2 - u * u) / (g - 1.0)
                inv = np.zeros((4, 4))
                inv[1] = [(h * u * u / p + h / rho) / det, -h / p * u / det,
                          0.0, 1.0 / rho / det]
                inv[2] = [1.0 / u - rho / u * inv[1, 0],
                          -rho / u * inv[1, 1], 0.0, -rho / u * inv[1, 3]]
                inv[0] = [-u - rho * u * inv[1, 0],
                          1.0 - rho * u * inv[1, 1], 0.0,
                          -rho * u * inv[1, 3]]
                inv[3, 2] = 1.0 / m
                for q, src in enumerate(self._flux_and_source(u, du)[1:]):
                    parts[q, i, k] = src @ inv
        return size, nodes, parts

    def _transfer(self, s, resp):
        """Bütün Magnus adımlarının çarpımı; (B, 4, 4) ya da None."""
        size, nodes, (m0, m1, m2, m3) = self._segments
        if not len(size):
            return None
        a = (m0[:, :, None] + s[:, None, None] * m1[:, :, None]
             + resp[:, None, None] * m2[:, :, None])
        if self._drag is not None:
            d = np.array([[self._drag_term(x, s) for x in row]
                          for row in nodes])
            a = a + d[..., None, None] * m3[:, :, None]
        h = size[:, None, None, None]
        a1, a2 = a[:, 0], a[:, 1]
        om = 0.5 * h * (a1 + a2) + (math.sqrt(3.0) / 12.0 * h * h
                                    * (a2 @ a1 - a1 @ a2))
        return _ordered_product(_expm(om))

    def _start(self, s, resp):
        """Magnus adımlarının başındaki akılar; genlik ölçeği p' = 1."""
        g = self.gamma
        if self._first is not None:
            return self._first_segment(s, resp)
        # enjektörde yığılmış yanma: V = 0, H' = 0, m₁ = m·P·p'/p̄
        u = self._u[0] * self.u_e
        one = np.ones(len(s), dtype=complex)
        m, _, rho, p, a2 = self._mean(u, 0.0)
        h = a2 / (g - 1.0)
        gain, e = m * resp, 1.0 + u * u / h
        # H' = h(p'/p̄ − ρ'/ρ̄) + ūu' = 0 ⇒ ρ' = ρ̄p'/p̄ + ρ̄ūu'/h
        if self._face:              # tepki yüz basıncına: p'(yüz) = J₁ = 1
            c, b = g * gain / (rho * e), u / (p * e)
            pr = (1.0 - u * g * gain - rho * u * c) / (1.0 - rho * u * b)
            vel = c - b * pr
        else:                       # tepki yanmış gazın basıncına: p'(0⁺) = 1
            pr, vel = one, (gain - u * rho) / (p * rho * e)
        den = rho * pr / p + rho * u * vel / h
        return np.stack([den * u + rho * vel,
                         pr + den * u * u + 2.0 * rho * u * vel,
                         0.0 * one, 0.0 * one], axis=1)

    def end_state(self, s, response):
        """Nozul girişinde (P̂, u'/a₀, σ, V/(a₀R_c)); s ve P dizileri."""
        s = np.atleast_1d(np.asarray(s, dtype=complex))
        resp = np.broadcast_to(np.asarray(response, dtype=complex)
                               * self.inj, s.shape)
        y = self._start(s, resp)[:, :, None]
        carry = self._transfer(s, resp)
        if carry is not None:
            y = carry @ y
        y = y[:, :, 0]
        g, u = self.gamma, self.u_e
        m, _, rho, p, a2 = self._mean(u, 0.0)
        h = a2 / (g - 1.0)
        h1 = y[:, 3] / m
        vel = ((h1 - h / p * (y[:, 1] - y[:, 0] * u) + h * y[:, 0] / m)
               * u * (g - 1.0) / (a2 - u * u))
        pr = y[:, 1] - y[:, 0] * u - rho * u * vel
        den = (y[:, 0] - rho * vel) / u
        return np.stack([pr / (g * p), vel, pr / (g * p) - den / rho,
                         y[:, 2] / m], axis=1)

    def residual(self, s, response):
        """ℓ(s)·z(L; s, P): nozul koşulunun artığı (dizi)."""
        s = np.atleast_1d(np.asarray(s, dtype=complex))
        z = self.end_state(s, response)
        if self._dispersed:
            z = self._acoustic_part(s, z)
        return np.sum(self._row(s) * z, axis=1)

    def _acoustic_part(self, s, z):
        """Giriş durumundan entropi ve girdap dalgası çıkarılır.

        Sabit ortalama akışta girdap dalgası ıraksamasızdır, basınçsızdır:
        u_g = −(k²ū/s)V_g; dönmesiz kalan sV + ā²P̂ + ūu' = 0'ı sağlar.
        """
        u, k2 = self.u_e, self.k ** 2
        a2 = 1.0 - 0.5 * (self.gamma - 1.0) * u * u
        vort = ((z[:, 3] + (a2 * z[:, 0] + u * z[:, 1]) / s)
                / (1.0 - k2 * u * u / (s * s)))
        return np.stack([z[:, 0], z[:, 1] + k2 * u / s * vort,
                         0.0 * vort, z[:, 3] - vort], axis=1)

    # --- kökler --------------------------------------------------------------
    def _secant_batch(self, func, s, step, limit, tol, iters=40):
        """Dizi üstünde kiriş yöntemi; (kök, yakınsadı mı)."""
        s0 = np.array(s, dtype=complex)
        s1 = s0 + step
        f0, f1 = func(s0), func(s1)
        done = np.zeros(len(s0), dtype=bool)
        for _ in range(iters):
            den = f1 - f0
            with np.errstate(all='ignore'):
                d = np.where(den == 0.0, 0.0, -f1 * (s1 - s0) / den)
            d = np.where(np.isfinite(d), d, 0.0)
            big = np.abs(d) > limit
            d = np.where(big, d * limit / np.maximum(np.abs(d), 1e-300), d)
            d = np.where(done, 0.0, d)
            s0, f0 = np.where(done, s0, s1), np.where(done, f0, f1)
            s1 = s1 + d
            done |= np.abs(d) < tol
            if np.all(done):
                break
            f1 = np.where(done, f1, func(s1))
        return s1, done

    def _loaded_root(self):
        """n = 0 kökü: birinci mertebe kökünden bu denkleme geçilir.

        (1 − f)·F₁ + f·F ailesi 8 adımda izlenir; komşu kipe atlanmaz.
        """
        if self._loaded is None:
            base = NTauMode._loaded_root(self)
            self._loaded = None
            if base is None:
                self._loaded = (False,)
                return None
            root, ok = base, True

            def first(s):
                return NTauMode._residual(self, complex(s), 0.0)
            for i in range(1, 9):
                f = i / 8.0
                new, good = self._secant(
                    lambda s: (1 - f) * first(s)
                    + f * complex(self.residual(s, 0.0)[0]), root)
                ok = good and abs(new - root) < 0.5 * self._axial_gap()
                if not ok:
                    break
                root = new
            self._loaded = (root if ok else False,)
        return self._loaded[0] or None

    def _residual(self, s, response, factor=1.0):
        if factor != 1.0 or self._loaded is None:
            return NTauMode._residual(self, s, response, factor)
        return complex(self.residual(s, response)[0])

    def solve(self, n, tau_s, steps=8):
        """Bir dizi (n, τ) için (büyüme 1/s, frekans Hz, tamam mı).

        Kökler n = 0'dan ``steps`` eşit adımda birlikte izlenir; adım başına
        kayma komşu eksenel kipe uzaklığın yarısını geçerse o nokta düşer.
        Düşen noktalar üç ve dokuz kat sık adımla yeniden izlenir.
        """
        a, f, ok = self._solve(n, tau_s, steps)
        for finer in (3, 9):
            if np.all(ok):
                break
            n_all, t_all = np.broadcast_arrays(
                np.atleast_1d(np.asarray(n, float)), np.asarray(tau_s, float))
            k = np.nonzero(~ok)[0]
            a[k], f[k], ok[k] = self._solve(n_all[k], t_all[k],
                                            finer * steps)
        return a, f, ok

    def _solve(self, n, tau_s, steps):
        """``solve``un tek geçişi."""
        n, tau = np.broadcast_arrays(np.atleast_1d(np.asarray(n, float)),
                                     np.asarray(tau_s, float))
        if np.any(n < 0) or np.any(tau <= 0):
            raise ValueError('n must be >= 0 and tau_s > 0.')
        base = self._loaded_root()
        if base is None:
            return (np.full(len(n), np.nan), np.full(len(n), np.nan),
                    np.zeros(len(n), dtype=bool))
        t = tau * self.sound / self.radius
        root = np.full(len(n), base, dtype=complex)
        good = np.ones(len(n), dtype=bool)
        gap = 0.5 * self._axial_gap()
        prev = root
        for i in range(1, steps + 1):
            part = n * i / steps
            new, ok = self._secant_batch(
                lambda s: self.residual(
                    s, part * (1.0 - np.exp(-s * t))),
                root + (root - prev if i > 1 else 0.0),
                1e-5 * self.omega0, 0.05 * self.omega0, 1e-10 * self.omega0)
            good &= ok & (np.abs(new - root) < gap)
            prev, root = root, np.where(good, new, root)
        lo, hi = self._track_window()
        good &= (root.imag > lo * self.omega0) & (root.imag < hi
                                                  * self.omega0)
        scale = self.sound / self.radius
        return (np.where(good, root.real * scale, np.nan),
                np.where(good, root.imag * scale / (2.0 * math.pi), np.nan),
                good)

    def growth(self, n, tau_s):
        """``NTauMode.growth`` ile aynı sözlük; tek nokta."""
        _positive('tau_s', tau_s)
        a, f, ok = self.solve([float(n)], [float(tau_s)])
        if not ok[0]:
            return {'status': 'not_converged', 'growth_rate_1_s': None,
                    'frequency_hz': None,
                    'basis': 'The root of this acoustic mode could not be '
                             'followed inside its frequency window; no '
                             'number is published.'}
        return {'status': 'ok', 'growth_rate_1_s': float(a[0]),
                'frequency_hz': float(f[0]),
                'basis': 'Root of the finite-Mach linearised Euler equations '
                         'with mass-adding mean flow; acoustic, entropy and '
                         'vorticity waves carried to a numerical nozzle '
                         'condition (NASA SP-194 sec. 3.6.1 and 4.2).'}

    def neutral_curve(self, points=61):
        """Gerçel ω'da F(iω, P) = 0 → n, τ, f (``NTauMode`` ile aynı)."""
        window = self._neutral_window()
        empty = {k: np.array([]) for k in ('n', 'tau_s', 'frequency_hz')}
        if window is None:
            return empty
        lo, hi, _ = window
        w = np.linspace(lo, hi, points)
        # başlangıç: birinci mertebe çözümün tepkisi yoksa P = 2n₀ ≈ 1
        p, ok = self._secant_batch(lambda q: self.residual(1j * w, q),
                                   np.ones(points), 1e-3, 1.0, 1e-9)
        ok &= p.real > 0.0
        if not np.any(ok):
            return empty
        p, w = p[ok], w[ok]
        return {'n': np.abs(p) ** 2 / (2.0 * p.real),
                'tau_s': 2.0 * np.arctan2(p.real, p.imag) / w
                * self.radius / self.sound,
                'frequency_hz': w * self.sound / (2.0 * math.pi
                                                  * self.radius)}
