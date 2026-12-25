"""Kafa üstündeki halka yükü: itki gövdesinin (L13) bastığı yerde yerel zar ve
eğilme gerilmesi (V310/Y3).

Soru: itkinin tamamı kafaya ince bir halkadan girer. Kubbe yalnız iç basınçla
boyutlandırılıyordu; halkanın altındaki eğilme hesaplanmıyor, eksik listesinde
duruyordu.

KUBBE (2:1 elipsoidal kabuk, ``dome_foot_stress``)
--------------------------------------------------
Eksenel çizgi yükü ``P = N / (2 pi r)`` iki paya ayrılır:

1. **Zar.** Eksenel denge halkanın DIŞINDA ``N_phi = -P r0 / (r sin phi)``
   ister; ``N_phi/R1 + N_theta/R2 = 0``dan ``N_theta = -N_phi R2/R1``. Halkanın
   içinde ikisi de sıfırdır.
2. **Kenar etkisi.** Zar çözümü halkada yarıçap ve dönme sıçraması bırakır;
   yükün kabuğa dik payı da (``P cos phi``) taşınmamış kalır. İkisini de
   Geckeler'in kenar çözümü kapatır: meridyen boyunca ``D w'''' + (E t/R2²) w
   = 0``, ``beta = [3(1-nu²)]^(1/4) / sqrt(R2 t)``. Halkanın iki yanında
   sönümlü çözüm; dört sabit dört şarttan: yarıçap, dönme, moment sürekli,
   kesme sıçraması ``-P cos phi``.

Ayağın eni ``w``: yük o boya düzgün yayılıdır; çizgi çözümü o pencerede
ortalanır (doğrusal üst üste bindirme).

BASINÇLA BİRLEŞİM: ayak yükünün von Mises'i ile kubbenin kendi basınç
gerilmesi (UG-32(d), ``(D + 0,2t)/2t``; kenar bölgesini de kapsar) TOPLANIR.
Von Mises bir normdur: iki yükün birlikte gerilmesi bu toplamı aşamaz. Yerel
zar gerilmesiyle (``p R2/2t``) işaretli toplama denendi ve BIRAKILDI: kubbe
kenarına yakın ayakta basıncın kenar eğilmesini saymıyor ve eksenel simetrik
FEA'nın altında kalıyordu.

Varsayımlar: kabuk halkanın iki yanında ``~3/beta`` boyunca sürer. Dışta kubbe
flanşı daha yakındaysa gerçek yapı daha rijittir (projenin eksenel simetrik
FEA'sıyla ölçüldü: flanşlı kubbede kapalı biçim yüksek kalıyor,
``tests/test_v310_yg_y3_kubbe.py``). İçteki giriş ağızları hesaba girmez:
UG-37 alan defteri kesilen metali geri koyar.

DÜZ KAPAK (``flat_foot_stress``): ``part_retention.annular_plate``, cıvata
dairesinde tutulu dolu plaka.

MOMENT: ``M cos(theta)`` dağılımının en yüksek çizgi yükü ``M/(pi r²)`` bütün
çevrede varmış gibi alınır (``N ± 2M/r``; ``ring_seat_bending`` ile aynı kural).

Kaynak: S. Timoshenko, S. Woinowsky-Krieger, Theory of Plates and Shells, 2.
bs., böl. 14 (dönel kabuk zar dengesi) ve böl. 16 (küre kabukta yaklaşık kenar
çözümü, Geckeler); Roark's Formulas for Stress and Strain, Tablo 13.3 (kısmi
küre, kenar yükü) aynı esneklik katsayılarını verir. Sayfa doğrulanmadı.
Birimler mm, N, MPa.
"""

import functools
import math
from typing import Dict

import numpy as np

__all__ = ['dome_foot_stress', 'flat_foot_stress', 'head_foot_check',
           'required_dome_thickness_mm', 'METHOD', 'CITATION']

METHOD = ('local membrane and bending stress of the head under the stub ring '
          'load: Geckeler edge solution on both sides of the ring plus the '
          'membrane forces that carry the axial load outward, von Mises on '
          'both faces; the pressure stress of the head (UG-32(d)) is added '
          'in full')
CITATION = ('Timoshenko & Woinowsky-Krieger, Theory of Plates and Shells, '
            '2nd ed., Ch. 14 and Ch. 16 (approximate edge solution for '
            'shells of revolution); Roark Table 13.3')
#: Meridyen örnek sayısı (elips parametresinde) ve bakılan bölge / sönüm boyu.
MERIDIAN_SAMPLES = 6000
WINDOW_BETA = 3.5
#: Geckeler çözümü sığ tepede geçersizdir: ``beta R2 sin(phi)`` = tepeye
#: uzaklık / sönüm boyu. Altında hüküm verilmez.
MIN_SHELL_PARAMETER = 1.4
#: Önerilen kubbe eti aranırken denenecek en büyük et / iç yarıçap.
MAX_THICKNESS_RATIO = 0.25


@functools.lru_cache(maxsize=64)
def _meridian(radius, t):
    """2:1 elipsoidal kubbenin orta yüzeyi, tepeden kenara doğru."""
    b = radius / 2.0
    f = np.linspace(math.pi / 2.0 - 1e-6, 0.0, MERIDIAN_SAMPLES)
    nx, nr = radius * np.sin(f), b * np.cos(f)
    k = np.hypot(nx, nr)
    R1, R2 = k ** 3 / (radius * b) + t / 2.0, radius * k / b + t / 2.0
    r = radius * np.cos(f) + t / 2.0 * nr / k
    x = -b * np.sin(f) - t / 2.0 * nx / k
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(r), np.diff(x)))])
    sin = np.minimum(r / R2, 1.0)
    return {'r': r, 'r_out': radius * np.cos(f) + t * nr / k, 's': s,
            'R1': R1, 'R2': R2, 'sin': sin, 'cos': np.sqrt(1.0 - sin ** 2)}


def _smear(v, s, width):
    """``v(s)``nin ``width`` genişliğindeki pencerede ortalaması."""
    ic = np.concatenate([[0.0], np.cumsum(0.5 * (v[1:] + v[:-1])
                                          * np.diff(s))])
    a = np.clip(s - width / 2.0, s[0], s[-1])
    b = np.clip(s + width / 2.0, s[0], s[-1])
    return (np.interp(b, s, ic) - np.interp(a, s, ic)) / np.maximum(
        b - a, 1e-12)


@functools.lru_cache(maxsize=256)
def _ring_solution(radius, t, nu, foot_r, foot_w):
    """BİRİM eksenel kuvvetin (1 N, kubbeyi içeri iter) gerilmeleri.

    E sadeleşir. Döner ``(s, zar_phi, zar_theta, egilme_phi, bölge, bilgi)``;
    eğilme dış yüzde çekme pozitif."""
    g = _meridian(radius, t)
    i = int(np.argmin(np.abs(g['r_out'] - foot_r)))
    si, co, R2 = float(g['sin'][i]), float(g['cos'][i]), float(g['R2'][i])
    r0 = float(g['r'][i])
    be = (3.0 * (1.0 - nu ** 2)) ** 0.25 / math.sqrt(R2 * t)
    D = t ** 3 / 12.0 / (1.0 - nu ** 2)                 # E = 1
    P = 1.0 / (2.0 * math.pi * r0)
    # 1) halkanın dışındaki zar
    q = 1.0 / (2.0 * math.pi * g['r'] * g['sin'])
    Nf, Nt = -q, q * g['R2'] / g['R1']
    dr = g['r'] / t * (Nt - nu * Nf)                    # yarıçap artışı
    s = g['s'] - g['s'][i]
    egim = np.gradient(dr, s)[i]
    donme = ((Nf[i] - nu * Nt[i]) / t * co - egim) / si
    # 2) kenar etkisi: dışta (A, B), içte (C, G)
    A, B, C, G = np.linalg.solve(
        np.array([[-1.0, 0.0, 1.0, 0.0], [-be, be, -be, be],
                  [0.0, 1.0, 0.0, -1.0], [1.0, 1.0, 1.0, 1.0]]),
        np.array([dr[i] / si, donme, 0.0,
                  -P * co / (2.0 * be ** 3 * D)]))
    dis = s >= 0.0
    z = np.abs(s)
    X, Y = np.where(dis, A, C), np.where(dis, B, G)
    e, c, n = np.exp(-be * z), np.cos(be * z), np.sin(be * z)
    w = e * (X * c + Y * n)
    w2 = -2.0 * be ** 2 * e * (Y * c - X * n)
    w3 = np.where(dis, 1.0, -1.0) * 2.0 * be ** 3 * e * (
        (X + Y) * c + (Y - X) * n)
    zar_f = -D * w3 * g['cos'] / g['sin'] + np.where(dis, Nf, 0.0)
    zar_t = t * w / g['R2'] + np.where(dis, Nt, 0.0)
    egilme = -6.0 * D * w2 / t ** 2
    bolge = (z * be <= WINDOW_BETA) & (g['r'] > 0.05 * radius)
    if foot_w > 0.0:
        zar_f, zar_t, egilme = (_smear(v, s, foot_w / co) for v in (
            zar_f, zar_t, egilme))
    return (s, zar_f / t, zar_t / t, egilme, bolge, {
        'shell_parameter': be * R2 * si, 'decay_length_mm': 1.0 / be,
        'phi_deg': math.degrees(math.asin(si)), 'r_mid_mm': r0})


def dome_foot_stress(radius_mm: float, thickness_mm: float, nu: float,
                     axial_n: float, foot_r_mm: float, foot_w_mm: float = 0.0,
                     lateral_n: float = 0.0) -> Dict:
    """Ayak yükünün halka çevresindeki en büyük von Mises'i [MPa].

    ``foot_r_mm``: ayağın ortası, kubbenin DIŞ yüzünde. ``lateral_n``: yanal
    kuvvet; kubbede ``V/(pi r t)`` kayması olarak eklenir."""
    s, mf, mt, b, bolge, bilgi = _ring_solution(
        float(radius_mm), float(thickness_mm), float(nu), float(foot_r_mm),
        float(foot_w_mm))
    r_out = _meridian(float(radius_mm), float(thickness_mm))['r_out']
    tau = abs(lateral_n) / (math.pi * bilgi['r_mid_mm'] * thickness_mm)
    en = None
    for ad, isaret in (('outer', 1.0), ('inner', -1.0)):
        f = axial_n * (mf + isaret * b)
        h = axial_n * (mt + isaret * nu * b)
        vm = np.where(bolge, np.sqrt(f * f - f * h + h * h
                                     + 3.0 * tau * tau), -1.0)
        j = int(np.argmax(vm))
        if en is None or vm[j] > en['stress_mpa']:
            zf, zt = axial_n * mf[j], axial_n * mt[j]
            en = {'stress_mpa': float(vm[j]), 'face': ad,
                  'offset_mm': float(s[j]), 'radius_mm': float(r_out[j]),
                  'membrane_mpa': float(math.sqrt(zf * zf - zf * zt
                                                  + zt * zt)),
                  'bending_mpa': float(abs(axial_n * b[j]))}
    return dict(en, **bilgi)


def flat_foot_stress(outer_r_mm: float, support_r_mm: float,
                     thickness_mm: float, nu: float, axial_n: float,
                     foot_r_mm: float) -> float:
    """Düz kapakta ayak yükünün eğilme gerilmesi [MPa]."""
    from hrma.analysis.part_retention import annular_plate
    if not axial_n:
        return 0.0
    return float(annular_plate(outer_r_mm, 0.0, support_r_mm, thickness_mm,
                               nu, line_load_n=abs(axial_n),
                               load_r=foot_r_mm)['stress_max_mpa'])


def required_dome_thickness_mm(radius_mm, nu, axial_n, lateral_n, foot_r_mm,
                               foot_w_mm, pressure_mpa, allowable_mpa,
                               start_mm):
    """Ayak yükü + basınçla hedefi tutan ilk standart kubbe eti [mm]
    (``None``: aranan aralıkta yok)."""
    from hrma.analysis.part_manifold import (head_stress_per_pa,
                                             standard_series)
    for t in standard_series(start_mm):
        if t > MAX_THICKNESS_RATIO * radius_mm:
            return None
        if dome_foot_stress(radius_mm, t, nu, axial_n, foot_r_mm, foot_w_mm,
                            lateral_n)['stress_mpa'] + pressure_mpa \
                * head_stress_per_pa(2.0 * radius_mm, t) <= allowable_mpa:
            return t
    return None


def head_foot_check(head, joint, design, foot_r_mm, yield_mpa, nu,
                    sf) -> Dict:
    """Gövdenin bastığı kafanın (kubbe ``L02`` ya da düz kapak ``L16``)
    yerel dayanımı.

    ``design``: ``part_mount.design_mount`` çıktısı; ``joint``: baş birleşimin
    denetimi (düz kapağın kendi basınç emniyeti). Döner ``ok`` (hesap
    kurulamazsa ``None`` + neden), ayak ve basınç gerilmesi, emniyet; hedef
    tutmazsa gereken kubbe eti."""
    dims = head.get('dims') or {}

    def olcu(ad):
        v = (dims.get(ad) or {}).get('value')
        return float(v) if v else None
    F, V, w = (design[k] for k in ('axial_n', 'lateral_n', 'stub_wall_mm'))
    # Momentin en yüksek çizgi yükü M/(pi r²), bütün çevrede: N ± 2M/r.
    ek = 2.0 * abs(design['root_moment_n_mm']) / foot_r_mm
    t = olcu('thickness_mm')
    out = {'foot_radius_mm': foot_r_mm, 'foot_width_mm': w,
           'target_safety_factor': sf, 'yield_mpa': yield_mpa}
    if head.get('id') == 'L02':
        D = olcu('inner_diameter_mm')
        yuk = ((head.get('safety') or {}).get('load_cases') or {}).get(
            'steady') or {}
        if None in (D, t, yuk.get('pressure_bar'), yuk.get('stress_MPa')):
            return dict(out, ok=None, reason='the dome does not publish its '
                        'diameter, thickness or pressure stress')
        yerel = dome_foot_stress(D / 2.0, t, nu, F + ek, foot_r_mm, w, V)
        if yerel['shell_parameter'] < MIN_SHELL_PARAMETER:
            return dict(out, ok=None, reason=(
                'the stub stands too close to the dome apex for the edge '
                f"solution (shell parameter {yerel['shell_parameter']:.2f}, "
                f'at least {MIN_SHELL_PARAMETER:g} is needed)'))
        ayak, basinc = yerel['stress_mpa'], float(yuk['stress_MPa'])
        # İtki basınca karşı iter; bu yardım sayılmaz.
        toplam = ayak + basinc
        out.update(model='shell_edge_solution', method=METHOD,
                   citation=CITATION, local=yerel,
                   pressure_bar=float(yuk['pressure_bar']))
    else:
        bc = olcu('bolt_circle_diameter_mm')
        kapak = ((joint or {}).get('structural_safety_factors') or {}).get(
            'closure_bending')
        if None in (t, bc) or not kapak:
            return dict(out, ok=None, reason='the closure does not publish '
                        'its bolt circle, thickness or bending safety factor')

        def duz(f):
            return flat_foot_stress(float(head['bbox_mm']['r_mm'][1]),
                                    bc / 2.0, t, nu, f, foot_r_mm)
        # Yalnız momentin itkiyi aşan çekme payı basınçla aynı yöndedir.
        ayak, basinc = duz(F + ek), yield_mpa / kapak
        toplam = basinc + duz(max(0.0, ek - F))
        out['model'] = 'flat_plate'
    sigma = max(ayak, toplam)
    out.update(foot_stress_mpa=ayak, pressure_stress_mpa=basinc,
               stress_mpa=sigma, safety_factor=yield_mpa / sigma,
               safety_factors={'foot_load_alone': yield_mpa / ayak,
                               'with_pressure': yield_mpa / toplam})
    out['ok'] = bool(out['safety_factor'] >= sf * (1.0 - 1e-9))
    if not out['ok'] and head.get('id') == 'L02':
        out['drawn_dome_thickness_mm'] = t
        out['required_dome_thickness_mm'] = required_dome_thickness_mm(
            D / 2.0, nu, F + ek, V, foot_r_mm, w,
            float(yuk['pressure_bar']) / 10.0, yield_mpa / sf, t)
    return out
