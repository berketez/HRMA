"""Düzlemsel nokta kütle uçuşu: ürünün çözücüsünden BAĞIMSIZ ikinci hesap.

Yörünge çapaları bugüne kadar "ürün bugün bunu veriyor" sayısıydı ve motorun
her onaylı değişikliğinde yeniden ölçülüyordu. Burada aynı uçuş sabit adımlı
dördüncü mertebe Runge–Kutta ile baştan hesaplanır; ürünün yalnız GİRDİLERİ
(kütleler, çap, Cd0, itki eğrisi, çıkış alanı, başvuru basıncı, atış açısı)
okunur. Atmosfer US Standard Atmosphere 1976'nın ilk üç katmanıdır (32 km).
"""
import math

import numpy as np

G0, R_AIR, GAMMA, R_EARTH = 9.80665, 287.05287, 1.4, 6356766.0
#: (taban geopotansiyel yüksekliği m, sıcaklık K, basınç Pa, eğim K/m); USSA 1976.
_LAYERS = ((0.0, 288.15, 101325.0, -0.0065), (11000.0, 216.65, 22632.06, 0.0),
           (20000.0, 216.65, 5474.889, 0.001))
_TAVAN_M = 32000.0


def ussa76(z):
    """(yoğunluk, basınç, ses hızı) geometrik ``z`` [m] yüksekliğinde."""
    h = R_EARTH * z / (R_EARTH + z)
    if not -1.0 <= h <= _TAVAN_M:
        raise ValueError('atmosfer tablosu 0–32 km: %r m' % z)
    h0, T0, p0, a = [k for k in _LAYERS if k[0] <= max(h, 0.0)][-1]
    T = T0 + a * (h - h0)
    p = (p0 * (T / T0) ** (-G0 / (a * R_AIR)) if a
         else p0 * math.exp(-G0 * (h - h0) / (R_AIR * T0)))
    return p / (R_AIR * T), p, math.sqrt(GAMMA * R_AIR * T)


def cd_orani(m):
    """Beyan edilen sürükleme yasası (Cd/Cd0): 0,8'e dek 1; 1,05'te 1,5;
    1,2'de 1,3; sonra 1,05'e üstel iniş (sabit 2,0 Mach)."""
    if m >= 1.2:
        return 1.05 + 0.25 * math.exp(-(m - 1.2) / 2.0)
    return float(np.interp(m, (0.0, 0.8, 1.05, 1.2), (1.0, 1.0, 1.5, 1.3)))


def apoje_m(dry_kg, loaded_kg, diameter_m, cd0, time_s, thrust_n, angle_deg,
            exit_area_m2=0.0, p_ref_pa=101325.0, dt=0.005):
    """Raysız, tutumu atış doğrultusunda tutulan yanma + sürüklemeli serbest
    uçuş; tepe noktasının yüksekliği [m]."""
    t, f = np.asarray(time_s, float), np.asarray(thrust_n, float)
    impuls = float(np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(t)))
    itici, alan = loaded_kg - dry_kg, math.pi / 4.0 * diameter_m ** 2
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    t_son = float(t[-1])

    def turev(ta, y, yanma):
        _x, z, vx, vz, m = y
        rho, p, ses = ussa76(max(z, 0.0))
        v = math.hypot(vx, vz)
        k = 0.5 * rho * v * cd0 * cd_orani(v / ses) * alan
        F = mdot = 0.0
        if yanma:
            F0 = float(np.interp(ta, t, f))
            mdot = itici * F0 / impuls
            F = max(0.0, F0 + (p_ref_pa - p) * exit_area_m2)
        g = G0 * (6371000.0 / (6371000.0 + max(z, 0.0))) ** 2
        return np.array([vx, vz, (F * c - k * vx) / m,
                         (F * s - k * vz) / m - g, -mdot])

    y, ta = np.array([0.0, 0.0, 0.0, 0.0, loaded_kg]), 0.0
    n = max(1, int(math.ceil(t_son / dt)))
    for yanma, h in ((True, t_son / n), (False, 2.0 * dt)):
        for i in range(n if yanma else 200000):
            k1 = turev(ta, y, yanma)
            k2 = turev(ta + 0.5 * h, y + 0.5 * h * k1, yanma)
            k3 = turev(ta + 0.5 * h, y + 0.5 * h * k2, yanma)
            k4 = turev(ta + h, y + h * k3, yanma)
            yeni = y + h / 6.0 * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
            if not yanma and yeni[3] <= 0.0:
                pay = y[3] / (y[3] - yeni[3])     # hızın sıfır geçişi
                return float(y[1] + 0.5 * y[3] * pay * h)
            y, ta = yeni, ta + h
    raise RuntimeError('tepe noktası bulunamadı')
