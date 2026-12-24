# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · ortak: sınama ağları ve BAĞIMSIZ NumPy kâhini.

ÖLÇÜTLER: ``native/cfd/tools/euler3d/KABUL_3B.md`` (koşumdan önce yazıldı).

AĞLAR (``hrma-mesh3d/1`` sözlüğü, ``native/cfd/SOZLESME_3B.md``): kutu, bükülmüş
kutu, eksenden uzak halka dilimi, dönel lüle dilimi, tam çevre O-H lülesi ve
herhangi bir ağı ikiye bölüp ikinci yarının dizinlerini döndüren işlev.

KÂHİN çekirdekten kod, formül biçimi ve veri düzeni almaz:
  * yüz vektörü iki üçgenin toplamı, hacim merkezden altı piramidin toplamı;
  * akı açık (n̂, t1, t2) tabanında, bütün HLLC dalları hesaplanıp seçilerek
    (çekirdek tabansız vektör biçimi kullanır: teğet taban seçiminin akıyı
    değiştirmediği de böylece sınanır);
  * hayaletler hücre hücre Python döngüsüyle, arayüzler CGNS matrisiyle;
  * emiş kökü ikiye bölmeyle (çekirdek Newton).
Küçük ağlar içindir; hız iddiası yoktur.
"""

from __future__ import annotations

import itertools

import numpy as np
import pytest

from tests.cfd_native.test_ortuk_ortak import (SIVI_GAZ, SIVI_KONTUR, YAPILAR,
                                               hata_adi, olcum)

__all__ = ['YAPILAR', 'olcum', 'hata_adi']

YUZLER = ('i-', 'i+', 'j-', 'j+', 'k-', 'k+')
HAVA = dict(gamma=1.4, R=287.05)


# --- ağ kurucular ------------------------------------------------------------

def yuz_dilimi(n, yuz):
    """Yüzün tam aralığı: iki teğet yönün [0, n) hücresi (artan harf sırası)."""
    d = YUZLER.index(yuz) // 2
    return [[0, n[t]] for t in range(3) if t != d]


def yama(ad, tur, blok, n, yuz, aralik=None, **params):
    return dict(name=ad, kind=tur, block=blok, face=yuz,
                range=aralik or yuz_dilimi(n, yuz), params=params)


def ag(bloklar, arayuzler, yamalar, **meta):
    return dict(schema='hrma-mesh3d/1', length_unit='m',
                blocks=[dict(name=ad, nodes=np.ascontiguousarray(x, dtype=float))
                        for ad, x in bloklar],
                interfaces=arayuzler, patches=yamalar, meta=meta)


def hucre(x):
    return tuple(s - 1 for s in x.shape[:3])


def izgara_dugumleri(n, f=None):
    """Birim küpün (ni+1, nj+1, nk+1, 3) düğümleri; ``f(xi) -> x``."""
    eksen = [np.linspace(0.0, 1.0, m + 1) for m in n]
    xi = np.stack(np.meshgrid(*eksen, indexing='ij'), axis=-1)
    return xi if f is None else f(xi)


def bukum(xi, siddet=0.06):
    """Pürüzsüz, tersinir, hiçbir yüzü düzlem bırakmayan eşleme (birim küpten)."""
    x, y, z = xi[..., 0], xi[..., 1], xi[..., 2]
    p = np.pi
    return np.stack([
        x + siddet * np.sin(1.3 * p * y + 0.4) * np.cos(1.1 * p * z) + 0.3 * y,
        1.1 * y + siddet * np.sin(1.2 * p * z + 0.2) * np.cos(0.9 * p * x) + 0.2 * z,
        0.9 * z + siddet * np.sin(1.1 * p * x + 0.3) * np.cos(1.2 * p * y) - 0.1 * x,
    ], axis=-1)


def tek_blok(x, turler, **meta):
    """``turler``: yüz → (tür, params)."""
    n = hucre(x)
    return ag([('blok', x)], [],
              [yama(f'{t}_{y}', t, 0, n, y, **p) for y, (t, p) in turler.items()],
              **meta)


def hepsi(tur, **p):
    return {y: (tur, dict(p)) for y in YUZLER}


# Blok dizinlerini döndüren sağ elli dönüşümler: eski yön d → (yeni yön, işaret).
DONUS_A = ((1, 1), (0, -1), (2, 1))     # i→+j', j→−i', k→+k'
DONUS_B = ((2, -1), (1, 1), (0, 1))     # i→−k', j→+j', k→+i'
DONGU = ((2, 1), (0, 1), (1, 1))        # (i, j, k) → (j, k, i) dizin sırası


def dugum_cevir(x, donus):
    """Düğüm (ya da hücre) dizisini yeni dizin yönlerine taşır (son eksen alan)."""
    sira = [0, 0, 0]
    for d, (m, _) in enumerate(donus):
        sira[m] = d
    y = np.transpose(x, sira + [3])
    for m, s in donus:
        if s < 0:
            y = np.flip(y, axis=m)
    return np.ascontiguousarray(y)


def aralik_cevir(yuz, aralik, n, donus):
    """Eski bloktaki yüz + aralık → yeni bloktaki yüz + aralık."""
    d = YUZLER.index(yuz) // 2
    art = yuz[1] == '+'
    m, s = donus[d]
    yeni_yuz = 'ijk'[m] + ('+' if art == (s > 0) else '-')
    teget = [t for t in range(3) if t != d]
    yeni = {}
    for t, (lo, hi) in zip(teget, aralik):
        mt, st = donus[t]
        yeni[mt] = [lo, hi] if st > 0 else [n[t] - hi, n[t] - lo]
    return yeni_yuz, [yeni[q] for q in sorted(yeni)]


def dondur_blok(a, b, donus):
    """``a`` ağının ``b`` bloğunu yeni dizin yönleriyle yeniden yazar."""
    x = a['blocks'][b]['nodes']
    n = hucre(x)
    bloklar = [(q['name'], q['nodes']) for q in a['blocks']]
    bloklar[b] = (bloklar[b][0], dugum_cevir(x, donus))
    ileri = {d + 1: s * (m + 1) for d, (m, s) in enumerate(donus)}
    geri = {abs(v): (k if v > 0 else -k) for k, v in ileri.items()}

    def uc(e):
        if e['block'] != b:
            return dict(e)
        y, r = aralik_cevir(e['face'], e['range'], n, donus)
        return dict(e, face=y, range=r)

    arayuz = []
    for f in a['interfaces']:
        t = list(f['transform'])
        if f['b']['block'] == b:                    # eski b yönü → yeni b yönü
            t = [int(np.sign(q)) * ileri[abs(q)] for q in t]
        if f['a']['block'] == b:                    # satırlar a'nın yönleri
            t = [int(np.sign(geri[q + 1])) * t[abs(geri[q + 1]) - 1]
                 for q in range(3)]
        arayuz.append(dict(a=uc(f['a']), b=uc(f['b']), transform=t,
                           rotation_deg=f.get('rotation_deg', 0.0)))
    return ag(bloklar, arayuz, [uc(p) for p in a['patches']], **a['meta'])


def ikiye_bol(a, kes, donus=None):
    """Tek bloklu ağı i = ``kes`` düzleminden böler; ikinci yarı ``donus``'lü."""
    assert len(a['blocks']) == 1 and not a['interfaces']
    x = a['blocks'][0]['nodes']
    n = hucre(x)
    n1, n2 = (kes, n[1], n[2]), (n[0] - kes, n[1], n[2])
    yamalar = []
    for p in a['patches']:
        if p['face'] == 'i-':
            yamalar.append(dict(p, block=0))
        elif p['face'] == 'i+':
            yamalar.append(dict(p, block=1))
        else:                                       # i aralığı ikiye ayrılır
            (lo, hi), diger = p['range']
            if lo < kes:
                yamalar.append(dict(p, block=0, range=[[lo, min(hi, kes)], diger]))
            if hi > kes:
                yamalar.append(dict(p, block=1,
                                    range=[[max(lo, kes) - kes, hi - kes], diger]))
    arayuz = [dict(a=dict(block=0, face='i+', range=yuz_dilimi(n1, 'i+')),
                   b=dict(block=1, face='i-', range=yuz_dilimi(n2, 'i-')),
                   transform=[1, 2, 3], rotation_deg=0.0)]
    s = ag([('on', x[:kes + 1]), ('arka', x[kes:])], arayuz, yamalar, **a['meta'])
    return s if donus is None else dondur_blok(s, 1, donus)


def alan_bol(U, kes, donus=None):
    """(5, ni, nj, nk) → iki bloğun alanları."""
    b = np.moveaxis(U[:, kes:], 0, -1)
    b = b if donus is None else dugum_cevir(b, donus)
    return [np.ascontiguousarray(U[:, :kes]),
            np.ascontiguousarray(np.moveaxis(b, -1, 0))]


def halka_dilimi(n, aci=np.pi / 5, r0=0.4, r1=1.0, boy=1.2, uclar=None):
    """Eksenden uzak halka dilimi; k- ↔ k+ dönük periyodik."""
    xi = izgara_dugumleri(n)
    r = r0 + (r1 - r0) * xi[..., 1] * (1.0 + 0.1 * np.sin(np.pi * xi[..., 0]))
    t = aci * xi[..., 2]
    x = np.stack([boy * xi[..., 0], r * np.cos(t), r * np.sin(t)], axis=-1)
    uclar = uclar or {}
    y = {q: uclar.get(q, ('slip_wall', {})) for q in YUZLER[:4]}
    s = tek_blok(x, y)
    s['interfaces'] = [dict(a=dict(block=0, face='k-', range=yuz_dilimi(n, 'k-')),
                            b=dict(block=0, face='k+', range=yuz_dilimi(n, 'k+')),
                            transform=[1, 2, 3], rotation_deg=float(np.degrees(aci)))]
    return s


def sivi_duvar(ni):
    """HRMA sıvı örneğinin iç konturu, ``sivi_vaka`` ile aynı istasyonlar."""
    p = np.array(SIVI_KONTUR)
    z = np.linspace(p[0, 0], p[-1, 0], ni + 1)
    return z, np.interp(z, p[:, 0], p[:, 1])


def lule_uclari(gaz=SIVI_GAZ, p_cikis=1000.0):
    return dict(giris=('inlet_total', dict(p0=gaz['P0'], T0=gaz['T0'])),
                cikis=('outlet_pressure', dict(p=p_cikis)))


def lule_dilimi(ni, nj, nk, aci):
    """2B lüle ağının x ekseni çevresinde ``aci`` radyanlık dilimi (eksende
    tekil; j- yüzü sıfır alanlı 'symmetry'). (x, r) düğümleri 2B ile aynı."""
    z, rw = sivi_duvar(ni)
    r = rw[:, None] * np.linspace(0.0, 1.0, nj + 1)[None, :]
    t = np.linspace(0.0, aci, nk + 1)
    x = np.stack([np.broadcast_to(z[:, None, None], (ni + 1, nj + 1, nk + 1)),
                  r[..., None] * np.cos(t), r[..., None] * np.sin(t)], axis=-1)
    u = lule_uclari()
    s = tek_blok(x, {'i-': u['giris'], 'i+': u['cikis'], 'j-': ('symmetry', {}),
                     'j+': ('slip_wall', {})})
    n = (ni, nj, nk)
    s['interfaces'] = [dict(a=dict(block=0, face='k-', range=yuz_dilimi(n, 'k-')),
                            b=dict(block=0, face='k+', range=yuz_dilimi(n, 'k+')),
                            transform=[1, 2, 3], rotation_deg=float(np.degrees(aci)))]
    return s


def lule_oh(ni, nc, nr, cekirdek=0.5, kabarik=0.35):
    """Tam çevre O-H lülesi: kare çekirdek (nc × nc) + dört kabuk (nr × nc).

    Çekirdek kenarı r = ``cekirdek``·r_w'li çember ile kare arasında
    ``kabarik`` ağırlıklı bir eğridir. Eksende tekillik yoktur.
    """
    z, rw = sivi_duvar(ni)
    s = np.linspace(-1.0, 1.0, nc + 1)
    a = np.pi / 4 * s

    def kenar(q):
        """q. kabuğun iç kenarı (birim r_w), nc+1 nokta, artan θ."""
        kare = np.stack([np.ones_like(s), s], -1) * cekirdek / np.sqrt(2.0)
        cember = np.stack([np.cos(a), np.sin(a)], -1) * cekirdek
        e = (1 - kabarik) * kare + kabarik * cember
        c, d = [(1, 0), (0, 1), (-1, 0), (0, -1)][q]
        return np.stack([c * e[:, 0] - d * e[:, 1], d * e[:, 0] + c * e[:, 1]], -1)

    # Çekirdek: j = +y, k = +z; dört kenardan sınır ötesi (transfinite) dolgu.
    sag, ust, sol, alt = (kenar(q) for q in range(4))
    j_ust, j_alt = sag, sol[::-1]           # y = ±: k artan
    k_ust, k_alt = ust[::-1], alt           # z = ±: j artan
    u = np.linspace(0.0, 1.0, nc + 1)[:, None, None]
    v = np.linspace(0.0, 1.0, nc + 1)[None, :, None]
    c2 = ((1 - u) * j_alt[None] + u * j_ust[None]
          + (1 - v) * k_alt[:, None] + v * k_ust[:, None]
          - (1 - u) * (1 - v) * j_alt[0] - (1 - u) * v * j_alt[-1]
          - u * (1 - v) * j_ust[0] - u * v * j_ust[-1])
    # Kenar düğümleri kabukla BİREBİR aynı sayı olsun.
    c2[-1], c2[0], c2[:, -1], c2[:, 0] = j_ust, j_alt, k_ust, k_alt

    def yuru(kesit):
        yz = kesit[None] * rw.reshape(-1, 1, 1, 1)
        x = np.broadcast_to(z.reshape(-1, 1, 1, 1), yz.shape[:3] + (1,))
        return np.concatenate([x, yz], axis=-1)

    bloklar = [('cekirdek', yuru(c2))]
    w = np.linspace(0.0, 1.0, nr + 1)[:, None, None]
    for q in range(4):
        dis = np.stack([np.cos(a + q * np.pi / 2), np.sin(a + q * np.pi / 2)], -1)
        bloklar.append((f'kabuk{q}', yuru((1 - w) * kenar(q)[None] + w * dis[None])))
    ncore, nsh = (ni, nc, nc), (ni, nr, nc)
    ara = []
    # Kabuk q'nun j- yüzü ↔ çekirdek yüzü; k (artan θ) ↔ çekirdek yönü.
    for q, (yuz, tr) in enumerate([('j+', [1, -2, 3]), ('k+', [1, -3, -2]),
                                   ('j-', [1, 2, -3]), ('k-', [1, 3, 2])]):
        # a = kabuk j-: normal yönü; + ↔ (min, max), − ↔ aynı tür.
        d = 'ijk'.index(yuz[0]) + 1
        t = list(tr)
        t[1] = d if yuz[1] == '+' else -d
        ara.append(dict(a=dict(block=q + 1, face='j-', range=yuz_dilimi(nsh, 'j-')),
                        b=dict(block=0, face=yuz, range=yuz_dilimi(ncore, yuz)),
                        transform=t, rotation_deg=0.0))
        ara.append(dict(a=dict(block=q + 1, face='k+', range=yuz_dilimi(nsh, 'k+')),
                        b=dict(block=(q + 1) % 4 + 1, face='k-',
                               range=yuz_dilimi(nsh, 'k-')),
                        transform=[1, 2, 3], rotation_deg=0.0))
    e = lule_uclari()
    yam = []
    for b, n in enumerate([ncore] + [nsh] * 4):
        yam += [yama('giris', e['giris'][0], b, n, 'i-', **e['giris'][1]),
                yama('cikis', e['cikis'][0], b, n, 'i+', **e['cikis'][1])]
        if b:
            yam.append(yama('duvar', 'slip_wall', b, n, 'j+'))
    # Kabuk kenarları komşusuyla aynı sayı: ortak düğümler tek kaynaktan.
    for q in range(4):
        bloklar[(q + 1) % 4 + 1][1][:, :, 0] = bloklar[q + 1][1][:, :, -1]
    return ag(bloklar, ara, yam)


# --- durum yardımcıları ------------------------------------------------------

def cons(w, gamma):
    """İlkel (5, …) → korunumlu (5, …)."""
    r, u, v, z, p = w
    return np.ascontiguousarray(np.stack(
        [r, r * u, r * v, r * z,
         p / (gamma - 1) + 0.5 * r * (u * u + v * v + z * z)]))


def prim(U, gamma):
    r = U[0]
    u, v, z = U[1] / r, U[2] / r, U[3] / r
    return np.stack([r, u, v, z,
                     (gamma - 1) * (U[4] - 0.5 * r * (u * u + v * v + z * z))])


def merkez(x):
    """Hücrenin sekiz düğüm ortalaması."""
    return sum(x[i:x.shape[0] - 1 + i, j:x.shape[1] - 1 + j, k:x.shape[2] - 1 + k]
               for i, j, k in itertools.product((0, 1), repeat=3)) / 8.0


def karisik_alan(a, gaz, tohum=3, mach=0.6, atlama=0.35, p0=2.0e5, T0=600.0):
    """Tohumlu, fiziksel, pürüzsüz OLMAYAN alan: sensörü ve her dalı uyarır."""
    r = np.random.default_rng(tohum)
    out = []
    c0 = np.sqrt(gaz['gamma'] * gaz['R'] * T0)
    for b in a['blocks']:
        n = hucre(b['nodes'])
        c = merkez(b['nodes'])
        dalga = np.sin(5.0 * c[..., 0] + 3.0 * c[..., 1] - 4.0 * c[..., 2])
        p = p0 * (1.0 + atlama * np.sign(dalga)) * (1 + 0.05 * r.uniform(-1, 1, n))
        T = T0 * (1.0 + 0.1 * r.uniform(-1, 1, n))
        u = mach * c0 * (np.array([1.0, 0.3, -0.2]).reshape(3, 1, 1, 1)
                         + 0.3 * r.uniform(-1, 1, (3,) + n))
        out.append(cons(np.stack([p / (gaz['R'] * T), *u, p]), gaz['gamma']))
    return out


def fark(A, B):
    """Değişken başına maks|ΔA|/maks|B| (bütün bloklar); en büyüğü."""
    e = 0.0
    for q in range(5):
        pay = max(float(np.max(np.abs(x[q] - y[q]))) for x, y in zip(A, B))
        payda = max(float(np.max(np.abs(y[q]))) for y in B)
        e = max(e, pay / payda)
    return e


# --- NumPy kâhini ------------------------------------------------------------

def _kose(x, d, a, b):
    """d yönünün yüz düğümleri: teğet yönlerde (a, b) kaydırılmış."""
    t1, t2 = (d + 1) % 3, (d + 2) % 3
    s = [slice(None)] * 3
    s[t1] = slice(a, x.shape[t1] - 1 + a)
    s[t2] = slice(b, x.shape[t2] - 1 + b)
    return x[tuple(s)]


def k_yuzler(x):
    """Üç yönün (…, 3) yüz vektörleri ve yüz ortaları (iki üçgen toplamı)."""
    S, orta = [], []
    for d in range(3):
        A, B, C, D = (_kose(x, d, *q) for q in ((0, 0), (1, 0), (1, 1), (0, 1)))
        S.append(0.5 * (np.cross(B - A, C - A) + np.cross(C - A, D - A)))
        orta.append(0.25 * (A + B + C + D))
    return S, orta


def k_normal(x, d):
    """Yüz vektörü; sıfır alanlı yüzde (eksen) hücrenin d çizgi doğrultusu."""
    S, orta = k_yuzler(x)
    S = np.moveaxis(S[d], d, 0).copy()
    cizgi = np.diff(np.moveaxis(orta[d], d, 0), axis=0)
    cizgi = np.concatenate([cizgi[:1], cizgi])          # yüz 0 → hücre 0
    bos = np.linalg.norm(S, axis=-1) == 0.0
    S[bos] = cizgi[bos]
    return np.moveaxis(S, 0, d)


def k_cerceve(x, d):
    """Yeniden kurma çerçevesi (…, 3, 3), satırlar x̂, ê2, ê3; birim normal; alan.
    Tanım: native/cfd/src/e3_metrics.hpp (karmaşık sayıyla, y + iz düzleminde)."""
    A, B, C, D = (_kose(x, d, *q) for q in ((0, 0), (1, 0), (1, 1), (0, 1)))
    S = k_yuzler(x)[0][d]
    alan = np.linalg.norm(S, axis=-1, keepdims=True)
    n = k_normal(x, d)
    n = n / np.linalg.norm(n, axis=-1, keepdims=True)

    def yon(v):
        c = v[..., 1] + 1j * v[..., 2]
        return c / np.where(np.abs(c) > 0, np.abs(c), 1.0)
    orta = yon(B + C - A - D) + yon(C + D - A - B)
    orta = orta / np.where(np.abs(orta) > 0, np.abs(orta), 1.0)
    e = np.where(np.hypot(n[..., 1], n[..., 2]) > np.abs(n[..., 0]), yon(n), orta)
    sifir, bir = np.zeros(e.shape), np.ones(e.shape)
    Q = np.stack([np.stack([bir, sifir, sifir], -1),
                  np.stack([sifir, e.real, e.imag], -1),
                  np.stack([sifir, -e.imag, e.real], -1)], axis=-2)
    return Q, n, alan


def k_hacim(x):
    """Hücre merkezinden altı yüze piramit hacimleri."""
    S, orta = k_yuzler(x)
    c = merkez(x)
    V = 0.0
    for d in range(3):
        n = x.shape[d] - 1
        lo = np.take(S[d], range(n), axis=d)
        hi = np.take(S[d], range(1, n + 1), axis=d)
        ol = np.take(orta[d], range(n), axis=d)
        oh = np.take(orta[d], range(1, n + 1), axis=d)
        V = V + (np.sum((oh - c) * hi, -1) - np.sum((ol - c) * lo, -1)) / 3.0
    return V


def _don(deg):
    t = np.radians(deg)
    return np.array([[1, 0, 0], [0, np.cos(t), -np.sin(t)],
                     [0, np.sin(t), np.cos(t)]])


def _hucreler(e):
    """Yüz aralığının (p, q) hücreleri."""
    (a, b), (c, d) = e['range']
    return itertools.product(range(a, b), range(c, d))


def _yer(e, n, p, q, derinlik):
    """Yüz hücresi → blok dizini; derinlik ≥ 0 içeride, < 0 hayalet."""
    d = YUZLER.index(e['face']) // 2
    t = [m for m in range(3) if m != d]
    c = [0, 0, 0]
    c[d] = derinlik if e['face'][1] == '-' else n[d] - 1 - derinlik
    c[t[0]], c[t[1]] = p, q
    return tuple(c)


def _baslangic(e, n):
    """Aralığın CGNS 'begin' hücresi (yüzdeki iç hücre)."""
    return np.array(_yer(e, n, e['range'][0][0], e['range'][1][0], 0))


def _arayuz_ciftleri(f, ns):
    """(a hayaleti, b içi) ve (b hayaleti, a içi) hücre çiftleri.

    CGNS 1-1: Index2 = T·(Index1 − Begin1) + Begin2; T sütunu d, a'nın d
    yönünün b'deki birim adımıdır. Begin2, ters yönlerde aralığın SONudur.
    """
    a, b = f['a'], f['b']
    na, nb = ns[a['block']], ns[b['block']]
    T = np.zeros((3, 3), dtype=int)
    for d, t in enumerate(f['transform']):
        T[abs(t) - 1, d] = 1 if t > 0 else -1
    A0, B0 = _baslangic(a, na), _baslangic(b, nb)
    da = YUZLER.index(a['face']) // 2
    db = YUZLER.index(b['face']) // 2
    tb = [m for m in range(3) if m != db]
    for d in range(3):
        m = abs(f['transform'][d]) - 1
        if d != da and f['transform'][d] < 0:
            B0[m] = b['range'][tb.index(m)][1] - 1
    dis_a = 1 if a['face'][1] == '+' else -1
    # Yüzün hemen dışındaki a hayaleti, b'nin yüzdeki iç hücresine düşer.
    B0 = B0 - T[:, da] * dis_a
    for g in (1, 2):
        for p, q in _hucreler(a):
            c = np.array(_yer(a, na, p, q, -g))
            yield (a['block'], tuple(c)), (b['block'], tuple(T @ (c - A0) + B0)), 1
            c = np.array(_yer(a, na, p, q, g - 1))
            yield (b['block'], tuple(T @ (c - A0) + B0)), (a['block'], tuple(c)), -1


def k_ses(w, g):
    return np.sqrt(g * w[4] / w[0])


def k_sinir(p, w, n, g, R):
    """Yamanın hayalet durumu; n̂ dışa. Formüller KABUL_3B.md'deki kaynaklardan
    (Blazek §8.4; CFL3D §6.1.4) doğrudan 3B yazıldı."""
    q = p['params']
    u = w[1:4]
    un = u @ n
    ut = u - un * n
    a = k_ses(w, g)
    k = 2.0 / (g - 1.0)

    def izentrop(rho0, p0, a0, ab):
        return rho0 * (ab / a0) ** k, p0 * (ab / a0) ** (g * k)

    if p['kind'] == 'inlet_total':
        a0 = np.sqrt(g * R * q['T0'])
        J = np.clip(-un - k * a, -k * a0, a0 * np.sqrt(k))
        # u − k a = J ve a² + (γ−1)/2 u² = a0² → a'nın büyük kökü
        A = (g + 1) / (g - 1)
        ab = (-2 * J + np.sqrt(4 * J * J - 4 * A * ((g - 1) / 2 * J * J - a0 * a0))) / (2 * A)
        ub = J + k * ab
        rb, pb = izentrop(q['p0'] / (R * q['T0']), q['p0'], a0, ab)
        return np.array([rb, *(-ub * n), pb])
    if p['kind'] == 'outlet_pressure':
        if un >= a:
            return w.copy()
        lin = un + (w[4] - q['p']) / (w[0] * a)
        if un >= 0 or lin >= 0:
            return np.array([w[0] + (q['p'] - w[4]) / a ** 2, *(u + (lin - un) * n), q['p']])
        aa = np.sqrt(g * R * q['T'])

        def basinc(v):
            return q['p'] * (1 - (g - 1) / 2 * v * v / aa ** 2) ** (g / (g - 1))
        lo, hi = -aa * np.sqrt(2 / (g + 1)), 0.0
        f = (lambda v: basinc(v) - w[4] - w[0] * a * (un - v))
        if f(lo) >= 0:
            hi = lo
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
        v = 0.5 * (lo + hi)
        pb = basinc(v)
        return np.array([q['p'] / (R * q['T']) * (pb / q['p']) ** (1 / g), *(v * n), pb])
    if p['kind'] == 'farfield':
        ua = np.array([q['u'], 0.0, 0.0]) if np.isscalar(q['u']) else np.array(q['u'])
        rho_a, aa = q['p'] / (R * q['T']), np.sqrt(g * R * q['T'])
        una = ua @ n
        if un >= a:
            return w.copy()
        if una <= -aa:
            return np.array([rho_a, *ua, q['p']])
        rp, rm = un + k * a, una - k * aa
        ub, ab = 0.5 * (rp + rm), (rp - rm) / (2 * k)
        if ub >= 0:
            rb, pb = izentrop(w[0], w[4], a, ab)
            return np.array([rb, *(ut + ub * n), pb])
        rb, pb = izentrop(rho_a, q['p'], aa, ab)
        return np.array([rb, *(ua - una * n + ub * n), pb])
    raise AssertionError(p['kind'])


def k_minmod(a, b):
    return np.where(a * b > 0, np.sign(a) * np.minimum(np.abs(a), np.abs(b)), 0.0)


def k_van_albada(a, b, e2):
    """Ağırlıklı ortalama biçimi: (w_a a + w_b b)/(w_a + w_b), w_a = b² + ε²."""
    wa, wb = b * b + e2, a * a + e2
    return a * (wa / (wa + wb)) + b * (wb / (wa + wb))


def k_aki(L, R, n, g, hll=False):
    """(…, 5), (…, 5), (…, 3) → (…, 5). Açık (n̂, t1, t2) tabanı."""
    yardim = np.zeros_like(n)
    np.put_along_axis(yardim, np.argmin(np.abs(n), -1)[..., None], 1.0, -1)
    t1 = np.cross(n, yardim)
    t1 /= np.linalg.norm(t1, axis=-1, keepdims=True)
    t2 = np.cross(n, t1)

    def yerel(w):
        v = w[..., 1:4]
        return (w[..., 0], np.sum(v * n, -1), np.sum(v * t1, -1),
                np.sum(v * t2, -1), w[..., 4])
    rl, ul, vl, wl, pl = yerel(L)
    rr, ur, vr, wr, pr = yerel(R)
    El = pl / (g - 1) + 0.5 * rl * (ul ** 2 + vl ** 2 + wl ** 2)
    Er = pr / (g - 1) + 0.5 * rr * (ur ** 2 + vr ** 2 + wr ** 2)
    agl, agr = np.sqrt(rl), np.sqrt(rr)

    def roe(x, y):
        return (agl * x + agr * y) / (agl + agr)
    ut, vt, wt = roe(ul, ur), roe(vl, vr), roe(wl, wr)
    H = roe((El + pl) / rl, (Er + pr) / rr)
    at = np.sqrt(np.maximum((g - 1) * (H - 0.5 * (ut ** 2 + vt ** 2 + wt ** 2)), 0))
    sl = np.minimum(ul - np.sqrt(g * pl / rl), ut - at)
    sr = np.maximum(ur + np.sqrt(g * pr / rr), ut + at)

    def F(r, u, v, w, p, E):
        return np.stack([r * u, r * u * u + p, r * u * v, r * u * w, (E + p) * u], -1)
    Ul = np.stack([rl, rl * ul, rl * vl, rl * wl, El], -1)
    Ur = np.stack([rr, rr * ur, rr * vr, rr * wr, Er], -1)
    Fl, Fr = F(rl, ul, vl, wl, pl, El), F(rr, ur, vr, wr, pr, Er)
    a, b = sl[..., None], sr[..., None]
    if hll:
        orta = (b * Fl - a * Fr + a * b * (Ur - Ul)) / (b - a)
        f = np.where(a >= 0, Fl, np.where(b <= 0, Fr, orta))
    else:
        ss = ((pr - pl + rl * ul * (sl - ul) - rr * ur * (sr - ur))
              / (rl * (sl - ul) - rr * (sr - ur)))

        def yildiz(r, u, v, w, p, E, s):
            c = r * (s - u) / (s - ss)
            return np.stack([c, c * ss, c * v, c * w,
                             c * (E / r + (ss - u) * (ss + p / (r * (s - u))))], -1)
        Fsl = Fl + a * (yildiz(rl, ul, vl, wl, pl, El, sl) - Ul)
        Fsr = Fr + b * (yildiz(rr, ur, vr, wr, pr, Er, sr) - Ur)
        f = np.where(a >= 0, Fl, np.where(ss[..., None] >= 0, Fsl,
                                          np.where(b >= 0, Fsr, Fr)))
    mom = f[..., 1:2] * n + f[..., 2:3] * t1 + f[..., 3:4] * t2
    return np.concatenate([f[..., :1], mom, f[..., 4:]], -1)


THETA, THETA_ALT = 0.08, 0.04


def k_yuz_ikinci(p, w1, w2, n, g, R):
    """boundary_order=2: giriş/çıkış YÜZ durumu (tanım: e3_bc.hpp başlığı)."""
    def yuze(q):                                   # yüze doğrusal dışdeğer
        return q(w1) + 0.5 * (q(w1) - q(w2))
    if p['kind'] == 'inlet_total':
        k = 2.0 / (g - 1.0)
        J = yuze(lambda w: -(w[1:4] @ n) - k * k_ses(w, g))
        # k_sinir J'yi durumdan okur: aynı J'yi veren (a = a1) durum kurulur.
        w = w1.copy()
        w[1:4] = -(J + k * k_ses(w1, g)) * n
        return k_sinir(p, w, n, g, R)
    w = np.array([max(yuze(lambda w, v=v: w[v]), 0.5 * w1[v]) if v in (0, 4)
                  else yuze(lambda w, v=v: w[v]) for v in range(5)])
    return k_sinir(p, w, n, g, R)


def k_duvar_ikinci(w1, w2, n):
    """boundary_order=2: kaygan duvarın 1. hayaleti; dik hız ayna, kalanı doğrusal."""
    q = w1 + (w1 - w2)
    q[[0, 4]] = np.maximum(q[[0, 4]], 0.0)
    q[1:4] += -(q[1:4] @ n) * n - (w1[1:4] @ n) * n
    return q


def k_hayalet(a, U, g, R, dis=None, mertebe=1, yuzler=None):
    """Blok başına dolgulu ilkel (ni+4, nj+4, nk+4, 5); köşe hayaletleri NaN.
    ``yuzler`` (sözlük): mertebe 2'de açık yüzlerin durumu, (blok, d, yüz) → w."""
    ns = [hucre(b['nodes']) for b in a['blocks']]
    W = []
    for n, u in zip(ns, U):
        w = np.full(tuple(m + 4 for m in n) + (5,), np.nan)
        w[2:-2, 2:-2, 2:-2] = np.moveaxis(prim(u, g), 0, -1)
        W.append(w)

    def al(b, c):
        return W[b][c[0] + 2, c[1] + 2, c[2] + 2]
    for f in a['interfaces']:
        Q = _don(f.get('rotation_deg', 0.0))
        for (hb, hc), (ib, ic), yon in _arayuz_ciftleri(f, ns):
            w = al(ib, ic).copy()
            w[1:4] = (Q.T if yon > 0 else Q) @ w[1:4]    # a'nın hayaleti: Rᵀ u_b
            al(hb, hc)[:] = w
    for m, p in enumerate(a['patches']):
        n = ns[p['block']]
        d = YUZLER.index(p['face']) // 2
        S = k_normal(a['blocks'][p['block']]['nodes'], d)
        isaret = 1.0 if p['face'][1] == '+' else -1.0
        (lo0, _), (lo1, _) = p['range']
        for s, t in _hucreler(p):
            ic = _yer(p, n, s, t, 0)
            yuz = list(ic)
            yuz[d] += 1 if isaret > 0 else 0
            nn = isaret * S[tuple(yuz)]
            uz = np.linalg.norm(nn)
            w1, w2 = (al(p['block'], _yer(p, n, s, t, q)) for q in (0, 1))
            if mertebe == 2 and p['kind'] in ('inlet_total', 'outlet_pressure'):
                b = k_yuz_ikinci(p, w1, w2, nn / uz, g, R)
                yuzler[(p['block'], d, tuple(yuz))] = b
                for gh in (1, 2):
                    al(p['block'], _yer(p, n, s, t, -gh))[:] = 2.0 * b - w1
                continue
            for gh in (1, 2):
                if p['kind'] == 'external':
                    w = dis[m][:, s - lo0, t - lo1, gh - 1]
                elif p['kind'] in ('slip_wall', 'symmetry'):
                    w = al(p['block'], _yer(p, n, s, t, gh - 1)).copy()
                    w[1:4] -= 2 * (w[1:4] @ nn) / uz ** 2 * nn
                    if mertebe == 2 and p['kind'] == 'slip_wall' and gh == 1:
                        w = k_duvar_ikinci(w1, w2, nn / uz)
                else:
                    w = k_sinir(p, al(p['block'], ic), nn / uz, g, R)
                al(p['block'], _yer(p, n, s, t, -gh))[:] = w
    return W


def _tasi(a, A, deger):
    """Skaler alanın 1. hayalet katmanı arayüzlerden; sınırda ``deger``."""
    ns = [hucre(b['nodes']) for b in a['blocks']]
    for x in A:
        ic = x[1:-1, 1:-1, 1:-1].copy()
        x[...] = deger
        x[1:-1, 1:-1, 1:-1] = ic
    for f in a['interfaces']:
        for (hb, hc), (ib, ic), _ in _arayuz_ciftleri(f, ns):
            if all(-1 <= c <= n for c, n in zip(hc, ns[hb])):
                A[hb][tuple(c + 1 for c in hc)] = A[ib][tuple(c + 1 for c in ic)]


def k_rampa(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def k_phi(a, W, g, surekli=False):
    """φ, bir hayalet katmanlı: ham ν arayüzden alınır, 27 komşunun maksimumu.
    Blok kenarı ve köşesi hayaletleri 0'dır (çapraz komşu okunmaz)."""
    nu = []
    for b, w in zip(a['blocks'], W):
        x = b['nodes']
        _, orta = k_yuzler(x)
        n = hucre(x)
        c = w[2:-2, 2:-2, 2:-2]
        en = np.zeros(n)
        for d in range(3):
            s = [slice(2, -2)] * 3
            lo, hi = list(s), list(s)
            lo[d], hi[d] = slice(1, -3), slice(3, -1)
            pm, pp, p0 = w[tuple(lo)][..., 4], w[tuple(hi)][..., 4], c[..., 4]
            e = np.diff(orta[d], axis=d)
            hiz = np.sum(c[..., 1:4] * e, -1)
            durgun = 1e-10 * np.linalg.norm(e, axis=-1) * np.sqrt(g * p0 / c[..., 0])
            hiz = np.where(np.abs(hiz) > durgun, hiz, 0.0)
            v = np.abs(pp - 2 * p0 + pm) / (pp + 2 * p0 + pm)
            if surekli:
                u = np.sum(c[..., 1:4] * e, -1) / np.linalg.norm(e, axis=-1)
                yon = u / np.hypot(u, 0.05 * np.sqrt(g * p0 / c[..., 0]))
                en = np.maximum(en, v * k_rampa((pp - pm) / (pp + pm) * yon / THETA_ALT))
                continue
            en = np.maximum(en, np.where((pp - pm) * np.sign(hiz) > 0, v, 0.0))
        y = np.zeros(tuple(m + 2 for m in n))
        y[1:-1, 1:-1, 1:-1] = en
        nu.append(y)
    _tasi(a, nu, 0.0)
    for y in nu:
        kom = [y[1 + i:y.shape[0] - 1 + i, 1 + j:y.shape[1] - 1 + j,
                 1 + k:y.shape[2] - 1 + k]
               for i, j, k in itertools.product((-1, 0, 1), repeat=3)]
        y[1:-1, 1:-1, 1:-1] = np.max(np.stack(kom), axis=0)
    phi = [np.clip((THETA - y) / (THETA - THETA_ALT), 0, 1) for y in nu]
    phi = [k_rampa(y) for y in phi] if surekli else phi
    _tasi(a, phi, 1.0)
    return phi


def k_komsu_hacim(a, b, d, Vd, L3):
    """Vd'nin (n+2, m1, m2) iki uç katmanına arayüz komşusunun V/L³'ü."""
    ns = [hucre(q['nodes']) for q in a['blocks']]
    for f in a['interfaces']:
        for (hb, hc), (ib, ic), _ in _arayuz_ciftleri(f, ns):
            if hb == b and hc[d] in (-1, ns[b][d]):
                yer = (hc[d] + 1,) + tuple(hc[m] for m in range(3) if m != d)
                Vd[yer] = k_hacim(a['blocks'][ib]['nodes'])[ic] / L3
    return Vd


def kahin_kalinti(a, U, gamma, R, limiter='minmod', band='hllc', dis=None,
                  ayrinti=False, sensor='jst', mertebe=1, eps=1.0):
    """dU/dt blok listesi (5, ni, nj, nk); ``ayrinti``: (kalıntı, akılar, φ)."""
    yuzler = {}
    W = k_hayalet(a, U, gamma, R, dis, mertebe, yuzler)
    phi = (k_phi(a, W, gamma, sensor == 'continuous')
           if limiter != 'first_order' and sensor != 'off' else None)
    dugum = np.concatenate([b['nodes'].reshape(-1, 3) for b in a['blocks']])
    L3 = np.linalg.norm(np.ptp(dugum, axis=0)) ** 3
    kapali = [dict() for _ in a['blocks']]
    for p in a['patches']:
        if p['kind'] in ('slip_wall', 'symmetry'):
            m = kapali[p['block']].setdefault(
                p['face'], np.zeros([r[1] for r in yuz_dilimi(
                    hucre(a['blocks'][p['block']]['nodes']), p['face'])], bool))
            (i0, i1), (j0, j1) = p['range']
            m[i0:i1, j0:j1] = True
    cikti, akilar = [], []
    for b, (blok, w) in enumerate(zip(a['blocks'], W)):
        x = blok['nodes']
        n = hucre(x)
        V = k_hacim(x)
        r = np.zeros(n + (5,))
        akilar.append([])
        for d in range(3):
            s = [slice(2, -2)] * 3
            s[d] = slice(None)
            z = np.moveaxis(w[tuple(s)], d, 0)              # (n+4, m1, m2, 5)
            Q, nn, A = (np.moveaxis(t, d, 0) for t in k_cerceve(x, d))
            # Şablonun dört hücresi (yüz f: f, f+1 | f+2, f+3), hız çerçevede.
            sab = [np.concatenate([z[m:m + n[d] + 1, ..., :1],
                                   np.einsum('...ab,...b->...a', Q,
                                             z[m:m + n[d] + 1, ..., 1:4]),
                                   z[m:m + n[d] + 1, ..., 4:]], -1) for m in range(4)]

            Vd = np.moveaxis(V, d, 0) / L3                  # V/L³; sınırda iç hücreninki
            Vd = np.concatenate([Vd[:1], Vd, Vd[-1:]])
            if limiter == 'van_albada':                     # arayüzde komşununki
                Vd = k_komsu_hacim(a, b, d, Vd, L3)

            def egim(geri, ileri, w, e2):
                olcek = np.stack([w[..., 0] ** 2]
                                 + [gamma * w[..., 4] / np.where(w[..., 0] > 0, w[..., 0], 1.0)] * 3
                                 + [w[..., 4] ** 2], -1)
                return {'minmod': lambda: k_minmod(geri, ileri),
                        'van_albada': lambda: k_van_albada(geri, ileri,
                                                           eps * e2[..., None] * olcek),
                        'none': lambda: 0.5 * (geri + ileri),
                        'first_order': lambda: 0.0 * geri}[limiter]()
            es = egim(sab[1] - sab[0], sab[2] - sab[1], sab[1], Vd[:-1])
            eg = egim(sab[2] - sab[1], sab[3] - sab[2], sab[2], Vd[1:])
            acik = [(y, wb) for (bb, dd, y), wb in yuzler.items() if bb == b and dd == d]
            if limiter != 'first_order':                    # açık hücrede merkezî eğim
                for y, _ in acik:
                    q = (y[d],) + tuple(y[m] for m in range(3) if m != d)
                    sol, ic = (q, 1) if y[d] == 0 else ((q[0] - 1,) + q[1:], -1)
                    hc = (sol[0],) + q[1:]                  # hücre dizini (d yönü)
                    f0, f1 = hc, (hc[0] + 1,) + hc[1:]      # hücrenin iki yüzü
                    eg[f0] = 0.5 * (sab[3][f0] - sab[1][f0])
                    es[f1] = 0.5 * (sab[2][f1] - sab[0][f1])
            cekirdek = None
            if phi is not None:
                q = [slice(1, -1)] * 3
                q[d] = slice(None)
                f = np.moveaxis(phi[b][tuple(q)], d, 0)     # (n+2, m1, m2)
                es, eg = es * f[:-1, ..., None], eg * f[1:, ..., None]
                cekirdek = (f[:-1] <= 0) | (f[1:] <= 0)
            L, Rr = sab[1] + 0.5 * es, sab[2] - 0.5 * eg
            L[..., 1:4] = np.einsum('...ab,...a->...b', Q, L[..., 1:4])
            Rr[..., 1:4] = np.einsum('...ab,...a->...b', Q, Rr[..., 1:4])
            for y, wb in acik:
                q = (y[d],) + tuple(y[m] for m in range(3) if m != d)
                (L if y[d] == 0 else Rr)[q] = wb
            for yon, sira in (('-', 0), ('+', -1)):         # kapalı yüzün hayalet yanı
                m = kapali[b].get('ijk'[d] + yon)
                if mertebe == 2 and m is not None:
                    (L if sira == 0 else Rr)[sira][m] = (Rr if sira == 0 else L)[sira][m]
            F = k_aki(L, Rr, nn, gamma)
            if band == 'hll' and cekirdek is not None:
                H = k_aki(L, Rr, nn, gamma, True)
                kal = (f[:-1] * f[1:] if sensor == 'continuous' else ~cekirdek)[..., None]
                F = kal * F + (1.0 - kal) * H
            for yon, sira, yan, isaret in (('-', 0, Rr, -1.0), ('+', -1, L, 1.0)):
                m = kapali[b].get('ijk'[d] + yon)
                if m is None:
                    continue
                e = yan[sira]
                mn = isaret * np.sum(e[..., 1:4] * nn[sira], -1) / np.sqrt(
                    gamma * e[..., 4] / e[..., 0])
                taban = np.maximum(1 + 0.5 * (gamma - 1) * mn, 0)
                ps = e[..., 4] * taban ** (2 * gamma / (gamma - 1))
                duv = np.zeros_like(F[sira])
                duv[..., 1:4] = ps[..., None] * nn[sira]
                F[sira] = np.where(m[..., None], duv, F[sira])
            F = np.moveaxis(F * A, 0, d)
            akilar[-1].append(F)
            r -= np.diff(F, axis=d)
        cikti.append(np.moveaxis(r / V[..., None], -1, 0))
    if ayrinti:
        return cikti, akilar, phi
    return cikti


def kahin_dt(a, U, gamma, cfl):
    out = []
    for blok, u in zip(a['blocks'], U):
        x = blok['nodes']
        S, _ = k_yuzler(x)
        w = np.moveaxis(prim(u, gamma), 0, -1)
        c = np.sqrt(gamma * w[..., 4] / w[..., 0])
        top = 0.0
        for d in range(3):
            n = x.shape[d] - 1
            for kay in (0, 1):
                s = np.take(S[d], range(kay, n + kay), axis=d)
                top = top + (np.abs(np.sum(w[..., 1:4] * s, -1))
                             + c * np.linalg.norm(s, axis=-1))
        out.append(cfl * k_hacim(x) / top)
    return out


def kahin_adim(a, U, gamma, R, cfl, adim, **k):
    """``adim`` kez yerel Δt'li SSP-RK2 (Heun)."""
    U = [u.copy() for u in U]
    for _ in range(adim):
        h = kahin_dt(a, U, gamma, cfl)
        r1 = kahin_kalinti(a, U, gamma, R, **k)
        U1 = [u + t * r for u, t, r in zip(U, h, r1)]
        r2 = kahin_kalinti(a, U1, gamma, R, **k)
        U = [0.5 * u + 0.5 * (v + t * r) for u, v, t, r in zip(U, U1, h, r2)]
    return U


# --- altyapının kendi bekçisi ------------------------------------------------

def olc_kayit():
    import hrma_cfd_native as m
    return dict(kayit=list(m._registered), build=m.build_info()['build'],
                sema=m.e3.MESH_SCHEMA)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kayit(cfg):
    s = olcum(cfg, 'test_e3_ortak', 'olc_kayit')
    assert s['build'] == cfg
    assert 'bind_euler3d' in s['kayit']
    assert s['sema'] == 'hrma-mesh3d/1'
