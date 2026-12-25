"""Enjektör plakasının iç yakıt galerisi (L01) ve kapatma halkaları.

V310 TAM-MOTOR-2 (22 Ara 2026). Kanıt:
``docs/scofield/raw/OH/V310/tam-motor-2/``.

NEDEN
-----
Soğutucu ceketten çıkan yakıt plakaya ÇEVRESİNDEN girer; yakıt orifisleri ise
yüzeye yayılmıştır ve aralarından oksitleyici delikleri geçer. Eski yerleşimde
(bütün elemanların yakıtı dışta, halka başına eşit eleman) pencereler yalnız
en dış yakıt dairesine ulaşıyordu; içteki halkalara yakıt YOLU YOKTU.

NASIL
-----
Plakanın arka (oksitleyici) yüzünden yakıt sıralarının üstüne halka kanallar
tornalanır, ağızları kaynaklı halkalarla kapatılır. Kanallar arasındaki
duvardan, oksitleyici deliklerinin tam arasından, radyal geçitler delinir::

    çevre penceresi -> çevre galerisi -> radyal geçit -> halka kanal -> ...

* **Yerleşim** (``gallery_layout``): halkalar dönüşümlü yönlüdür (en dışta
  yakıt cidar tarafında, içteki halkada yakıt içeride), böylece iki
  oksitleyici sırası ve iki yakıt sırası yan yana düşer. Aranan: her yakıt
  sırası bir galeriye oturur; oksitleyici deliği ile her yakıt boşluğu arasında
  en az 2,54 mm metal kalır (SP-8089 s. 98); eleman yoğunluğunun halkalar
  arası sapması sınırlıdır; bağ verimi EN BÜYÜK olan seçilir.
* **Akış** (``feed_network``): geçit başına süreklilik, keskin giriş 0,5 +
  çıkış 1,0 hız yükü (``part_manifold`` ile aynı) + Haaland sürtünmesi; halka
  kanalda iki geçit arası yarı yol. Eleman debisi ``sqrt(dP)`` ile değişir;
  geçit çapı, sapma ``FLOW_DEVIATION_MAX``ı aşmayan en küçük basamaktır.
* **Dayanım:** galeri katmanı plakanın eğilme dayanımına SAYILMAZ
  (``layer_mm`` hesaplanan plaka etine EKLENİR; temkinli). Kapatma halkası,
  iki kenarı basit mesnetli şerit olarak boyutlanır.
"""

import functools
import math

from hrma.analysis.part_manifold import INTERPROPELLANT_METAL_MM, Missing

__all__ = ['gallery_layout', 'feed_network', 'cover_required_mm',
           'design_gallery', 'cover_parts']

#: Galeri duvarı ile yakıt havşasının kenarı arası [mm] (torna payı).
MOUTH_LAND_MM = 0.5
#: Radyal geçit matkap basamağı ve en küçük çap [mm] (imalat sınırı).
PASSAGE_STEP_MM = 0.5
PASSAGE_MIN_MM = 2.0
#: En büyük geçit [mm]: galeri katmanı bununla kalınlaşır (arama sınırı).
PASSAGE_MAX_MM = 6.0
#: Elemanlar arası yakıt debi sapmasının üst sınırı (kabul ölçütü G4).
FLOW_DEVIATION_MAX = 0.05
#: Halkanın eleman yoğunluğunun plaka ortalamasından en büyük sapması.
FLUX_DEVIATION_MAX = 0.25
#: Halkanın, kendi bölgesinin alan ortasından en büyük kaçıklığı (bölge
#: alanının yarısına oranla): halkalar yalnız dışa yığılıp ortayı boş bırakmaz.
RING_OFFSET_MAX = 0.6
#: Oksitleyici sırası geçmeyen duvarda en çok/en az geçit adedi.
FREE_PASSAGE_COUNTS = (6, 24)
#: Keskin girişli geçit: giriş 0,5 + çıkış 1,0 hız yükü.
PASSAGE_LOSS_HEADS = 1.5
#: Delinmiş/tornalanmış yüzey pürüzlülüğü [m] (deponun soğutma kanalı
#: değeri, ``station_march`` ``wall_roughness``).
ROUGHNESS_M = 3.2e-6
MAX_RINGS = 4
#: Bir seferde dizi olarak sınanan adet × faz adayı (yalnız bellek sınırı;
#: sonucu değiştirmez).
CANDIDATE_BLOCK = 1 << 16
VISCOSITY_FIELDS = (
    'detailed_feed_system.valve_feedline.fuel_line.viscosity_Pa_s',)

_M = 'hrma.analysis.part_injector_gallery.'
ASSUMED_RULES = {
    'FUEL_GALLERY_LAYOUT_RULE': {
        'class': 'layout',
        'constant': (_M + 'FLUX_DEVIATION_MAX', _M + 'RING_OFFSET_MAX',
                     _M + 'MOUTH_LAND_MM', _M + 'FREE_PASSAGE_COUNTS',
                     _M + 'MAX_RINGS'),
        'text': ('assumed: element rings alternate (fuel toward the wall on '
                 'the outermost ring, inward on the next one) so that fuel '
                 'rows and oxidizer rows pair up; a turned groove covers '
                 'every fuel row and radial passages cross between the '
                 'oxidizer orifices; the layout with the largest ligament '
                 'efficiency is taken'),
        'parts': ('L01',), 'replaced_by': None}}


# ---------------------------------------------------------------------------
# Yerleşim
# ---------------------------------------------------------------------------
def _rows(member, centre, flip, z_mm, counterbore):
    """Halkanın sıraları, havşa düzleminde: ``(yarıçap, havşa yarıçapı,
    yakıt mı, orifis kaydı)``. ``flip`` −1: eleman ters döner."""
    out = []
    for ad, kac, eg, d in member:
        k, e = flip * kac, flip * eg
        out.append((centre + k + z_mm * math.tan(math.radians(e)),
                    counterbore * d / 2.0, ad == 'fuel', (ad, k, e, d)))
    return out


def _grooves(yakit, R):
    """Yakıt sıralarından galeriler ``[(r_iç, r_dış)]``, dıştan içe. İlki
    çevre galerisidir (plaka kenarına kadar). Aralarında geçit duvarı
    kalmayan komşu kanallar birleşir."""
    out = []
    for r, rh in sorted(yakit, reverse=True):
        a, b = r - rh - MOUTH_LAND_MM, r + rh + MOUTH_LAND_MM
        if not out:
            out.append([a, R])
        elif out[-1][0] - b < 2.0 * MOUTH_LAND_MM:
            out[-1][0] = min(out[-1][0], a)
        else:
            out.append([a, b])
    return [tuple(q) for q in out]


def _crossing(oks, dis, ic):
    """İki galeri arasındaki duvardan geçen radyal geçitlerin adedi, fazı ve
    oksitleyici deliklerine göre en büyük çapı.

    Duvardaki oksitleyici sıraları aynı adet ve fazda olmalı: geçit bütün
    sıralarda iki deliğin ortasından geçer. Döner ``None`` ya da
    ``(n, faz, çap)``; sıra yoksa adet ``None`` (serbest)."""
    ara = [q for q in oks if ic < q[0] < dis]
    if not ara:
        return (None, 0.0, PASSAGE_MAX_MM)
    n, faz = ara[0][2], ara[0][3]
    if any(q[2] != n or abs(q[3] - faz) > 1e-9 for q in ara):
        return None
    if n < 2:
        return None
    cap = min(2.0 * (r * math.sin(math.pi / n) - rh
                     - INTERPROPELLANT_METAL_MM) for r, rh, _n, _f in ara)
    return (n, faz + 180.0 / n, min(cap, PASSAGE_MAX_MM))


def _spacing(kume, z_max):
    """Hızlı bağ verimi: iki uç düzlemde bütün delik çiftleri."""
    import numpy as np
    en = 1.0
    for z, buyuk in z_max:
        P, d = [], []
        for h in kume:
            a = math.radians(h['phase_deg']) \
                + 2.0 * math.pi * np.arange(h['n']) / h['n']
            r = h['ring_r_mm'] + z * math.tan(math.radians(h['incline_deg']))
            P.append(np.column_stack((r * np.cos(a), r * np.sin(a))))
            d.append(np.full(h['n'], h['d_mm'] * buyuk))
        P, d = np.vstack(P), np.concatenate(d)
        i, j = np.triu_indices(len(P), 1)
        u = np.hypot(*(P[i] - P[j]).T)
        en = min(en, float((1.0 - (d[i] + d[j]) / (2.0 * np.maximum(
            u, 1e-12))).min()))
    return en


def _shares(merkez, R, r_i):
    """Halkaların yüz alanı (sınırlar komşu halkaların ortası)."""
    k = [r_i] + [0.5 * (a + b) for a, b in zip(merkez, merkez[1:])] + [R]
    return [b * b - a * a for a, b in zip(k, k[1:])]


def _count_sets(N, alan, bagli, izinli):
    """Toplamı N olan eleman bölüşümleri, ``(m, K)`` tam sayı dizisi.

    ``bagli``: aynı adette olması gereken halka çiftleri; ``izinli(k, n)``:
    halkanın tek başına kabul ettiği adetler (maske). Sıra sözlük sırasıdır
    (önce bağlı çiftler, adet büyükten küçüğe): eşit verimde ilk bulunan
    kalır, o yüzden sıra sonucun parçasıdır."""
    import numpy as np
    K = len(alan)
    grup, ait = [], {}
    for a, b in bagli:
        grup.append([a, b])
        ait[a] = ait[b] = True
    grup += [[k] for k in range(K) if k not in ait]
    top = sum(alan)
    eksen = []
    for g in grup[:-1]:
        ideal = N * sum(alan[k] for k in g) / top / len(g)
        n = np.arange(int(ideal * (1.0 + FLUX_DEVIATION_MAX)) + 1,
                      max(1, int(ideal * (1.0 - FLUX_DEVIATION_MAX))) - 1, -1)
        for k in g:
            n = n[izinli(k, n)]
        eksen.append(n)
    # Eksenler sırayla açılır; kalanı tükenen dal hemen kesilir.
    secim, kalan = np.zeros((1, 0), dtype=int), np.array([N])
    for g, n in zip(grup, eksen):
        i, j = np.nonzero(kalan[:, None] - len(g) * n[None, :] > 0)
        secim = np.column_stack((secim[i], n[j]))
        kalan = kalan[i] - len(g) * n[j]
    w = len(grup[-1])
    n = kalan // w
    m = (kalan % w == 0) & (n >= 1)
    for k in grup[-1]:
        m &= izinli(k, n)
    secim = np.column_stack((secim[m], n[m]))
    out = np.empty((len(secim), K), dtype=int)
    for s, g in enumerate(grup):
        for k in g:
            out[:, k] = secim[:, s]
    return out


class _Rings:
    """Halka merkezleri ve yönleri sabitken adet ve fazdan BAĞIMSIZ olan her
    şey bir kez hesaplanır; adet/faz adayları dizi olarak sınanır.

    Her halkanın bütün sıraları aynı adette (n) ve fazdadır (0 ya da yarım
    adım, ``180 b / n``). İki sıranın delikleri arasındaki açılar
    ``360 / ekok(n1, n2)`` adımlı bir dizidir; faz farkı bu adımın ya tam ya
    yarım katıdır. En yakın delik çifti bu yüzden kapalı biçimle bulunur:
    açı farkı 0 ya da ``180 / ekok`` derecedir. Adet × faz bileşimlerini tek
    tek delik çifti sayarak sınamak gerekmez."""

    def __init__(self, member, merkez, yon, R, r_i, z, counterbore, duz):
        self.ok = False
        self.K = K = len(merkez)
        oks, yakit, self.sira = [], [], []
        for k, (c, f) in enumerate(zip(merkez, yon)):
            for r, rh, y, (_ad, kac, eg, d) in _rows(member, c, f, z,
                                                     counterbore):
                if r - rh < r_i or c + kac - d / 2.0 < r_i:
                    return
                (yakit if y else oks).append((r, rh) if y else (r, rh, k))
                self.sira.append((k, y, d, c + kac + z * math.tan(
                    math.radians(eg)), [(c + kac + q * math.tan(
                        math.radians(eg)), d * buyuk) for q, buyuk in duz]))
        gal = _grooves(yakit, R)
        if gal[-1][0] < r_i:
            return
        for r, rh, _k in oks:
            if any(a - rh - INTERPROPELLANT_METAL_MM < r
                   < b + rh + INTERPROPELLANT_METAL_MM for a, b in gal):
                return
        self.duvar = []
        for (a, _b), (_c, d) in zip(gal, gal[1:]):
            ara = [q for q in oks if d < q[0] < a]
            if ara:
                self.duvar.append((a, ara))
        self.ok = True

    def passage_caps(self, n_max):
        """Duvar başına, adet → geçit çapı tablosu (``_crossing`` ile aynı
        işlem sırası; adet 2'den küçükse geçit yok)."""
        import numpy as np
        for _a, ara in self.duvar:
            t = np.full(n_max + 1, -math.inf)
            for n in range(2, n_max + 1):
                t[n] = min(min(2.0 * (r * math.sin(math.pi / n) - rh
                                      - INTERPROPELLANT_METAL_MM)
                               for r, rh, _k in ara), PASSAGE_MAX_MM)
            yield t

    def feasible(self, sayi, bit, caplar, alan_orani):
        """``_evaluate``in adet ve faza bağlı şartları, dizi olarak."""
        import numpy as np
        m = np.ones(len(sayi), dtype=bool)
        for (a, ara), cap in zip(self.duvar, caplar):
            k0 = ara[0][2]
            for k in {q[2] for q in ara} - {k0}:
                m &= (sayi[:, k] == sayi[:, k0]) & (bit[:, k] == bit[:, k0])
            g = cap[sayi[:, k0]]
            m &= g >= PASSAGE_MIN_MM
            c = np.floor(np.where(m, g, 0.0) / PASSAGE_STEP_MM + 1e-9) \
                * PASSAGE_STEP_MM
            icte = np.zeros(len(sayi))
            for k, yakit, d, r_z, _p in self.sira:
                if yakit and r_z < a:
                    icte = icte + sayi[:, k] * d ** 2
            m &= ~(sayi[:, k0] * c * c < alan_orani * icte)
        return m

    def ring_efficiency(self, k, n):
        """Halkanın kendi delikleri arasındaki bağ verimi (dizi ``n``)."""
        import numpy as np
        en = np.ones(np.shape(n))
        r_k = [p for j, _y, _d, _r, p in self.sira if j == k]
        s = np.sin(np.pi / np.maximum(n, 2))
        for i, p in enumerate(r_k):
            for r, d in p:
                en = np.where(n >= 2, np.minimum(
                    en, 1.0 - d / np.maximum(2.0 * r * s, 1e-12)), en)
            for q in r_k[:i]:
                for (r, d), (r2, d2) in zip(p, q):
                    en = np.minimum(en, 1.0 - (d + d2) / (
                        2.0 * max(abs(r - r2), 1e-12)))
        return en

    def cross_efficiency(self, i, j, ni, nj, bi, bj):
        """İki halkanın delikleri arasındaki bağ verimi (diziler)."""
        import numpy as np
        L = np.lcm(ni, nj)
        yarim = (bi * (L // ni) + bj * (L // nj)) % 2 == 1
        c = np.where(yarim, np.sin(0.5 * np.pi / L), 0.0) ** 2
        en = np.ones(len(L))
        for a, _y, _d, _r, p in self.sira:
            if a != i:
                continue
            for b, _y2, _d2, _r2, q in self.sira:
                if b != j:
                    continue
                for (r, d), (r2, d2) in zip(p, q):
                    u = np.sqrt((r - r2) ** 2 + 4.0 * r * r2 * c)
                    en = np.minimum(en, 1.0 - (d + d2) / (
                        2.0 * np.maximum(u, 1e-12)))
        return en


def _rounding(v):
    """Kapalı biçimli verim ile ``_spacing``in yuvarlama farkının üst sınırı.
    Delik uzaklığının hatası ~1e-12 mm'dir; ``1 - v = d / u`` olduğundan
    verimin hatası ``(1 - v)^2`` ile büyür."""
    return 1e-11 * (1.0 + (1.0 - v) ** 2)


def _evaluate(member, merkez, yon, sayi, faz, R, r_i, z, counterbore,
              alan_orani):
    """Bir adayı sınar: galeriler, geçitler ve delik kayıtları.
    ``alan_orani``: geçit alanı / içeride kalan yakıt orifis alanı alt
    sınırı (akış ölçütünün yerleşim karşılığı)."""
    oks, yakit, halka = [], [], []
    for c, f, n, p in zip(merkez, yon, sayi, faz):
        for r, rh, y, (ad, kac, eg, d) in _rows(member, c, f, z,
                                                counterbore):
            if r - rh < r_i or c + kac - d / 2.0 < r_i:
                return None
            (yakit if y else oks).append((r, rh) if y else (r, rh, n, p))
            halka.append({'circuit': ad, 'n': n, 'd_mm': d,
                          'ring_r_mm': c + kac, 'phase_deg': p,
                          'incline_deg': eg})
    gal = _grooves(yakit, R)
    if gal[-1][0] < r_i:
        return None
    for r, rh, _n, _p in oks:
        if any(a - rh - INTERPROPELLANT_METAL_MM < r
               < b + rh + INTERPROPELLANT_METAL_MM for a, b in gal):
            return None
    gecit = []
    for (a, _b), (_c, d) in zip(gal, gal[1:]):
        g = _crossing(oks, a, d)
        if g is None or g[2] < PASSAGE_MIN_MM:
            return None
        if g[0] is not None:
            c = math.floor(g[2] / PASSAGE_STEP_MM + 1e-9) * PASSAGE_STEP_MM
            icte = sum(h['n'] * h['d_mm'] ** 2 for h in halka
                       if h['circuit'] == 'fuel' and h['ring_r_mm']
                       + z * math.tan(math.radians(h['incline_deg'])) < a)
            if g[0] * c * c < alan_orani * icte:
                return None
        gecit.append(g)
    return {'rings': halka, 'grooves': gal, 'crossings': gecit}


@functools.lru_cache(maxsize=64)
def gallery_layout(member, N, centre_out, R, r_i, z_mm, counterbore,
                   alan_orani=0.0):
    """Galerili eleman yerleşimi ya da ``None`` (sığmıyor).

    ``member``: ``((devre, kaçıklık, eğim, çap), ...)``; ``centre_out``: en dış
    halkanın merkezi (orifis ile cidar arası bir eleman aralığı). Halka
    merkezleri 1 mm, sonra 0,25 mm adımla taranır."""
    genis = max(abs(q[0]) + q[1] for q in _rows(member, 0.0, 1, z_mm,
                                                counterbore))
    tek_yon = all(a == 0.0 for _x, a, _e, _d in member)
    duz = ((0.0, 1.0), (z_mm, counterbore))
    en = None
    import numpy as np

    def dene(merkez, yon):
        nonlocal en
        K = len(merkez)
        alan = _shares(merkez, R, r_i)
        if min(alan) <= 0.0:
            return
        sinir = [r_i] + [0.5 * (a + b) for a, b in zip(
            merkez, merkez[1:])] + [R]
        if any(abs(2.0 * c * c - a * a - b * b) > RING_OFFSET_MAX
               * (b * b - a * a) for c, a, b in zip(merkez, sinir,
                                                    sinir[1:])):
            return
        # Geçidin geçtiği oksitleyici sıraları: komşu iki halkanın karşılıklı
        # sıraları aynı adette olmalı.
        bagli = [(k - 1, k) for k in range(K - 1, 0, -1)
                 if yon[k] == 1 and yon[k - 1] == -1]
        h = _Rings(member, merkez, yon, R, r_i, z_mm, counterbore, duz)
        if not h.ok:
            return
        tavan = []
        for k in range(K):
            r_o = [(r, rh) for r, rh, y, _q in _rows(
                member, merkez[k], yon[k], z_mm, counterbore) if not y]
            tavan.append(min([N] + [int(math.pi / math.asin(min(1.0, (
                rh + INTERPROPELLANT_METAL_MM + PASSAGE_MIN_MM / 2.0) / r)))
                if r > 0 else 0 for r, rh in r_o])
                if k > 0 or yon[k] == -1 else N)
        top = sum(alan)

        def esik():
            """Bugünkü en iyiyi geçemeyeceği kesin olan verim."""
            if en is None:
                return -math.inf
            v = en['efficiency'] + 1e-9
            return v - _rounding(v)

        def sapma(k, n):
            return np.abs(n / alan[k] * top / N - 1.0)

        def izinli(k, n):
            return (n <= tavan[k]) & (sapma(k, n) <= FLUX_DEVIATION_MAX) & (
                h.ring_efficiency(k, n) > esik())
        S = _count_sets(N, alan, bagli, izinli)
        if not len(S):
            return
        # Faz bitleri: en dış halka 0; bağlı halka dıştaki komşusuyla aynı.
        serbest = [k for k in range(K - 2, -1, -1) if (k, k + 1) not in bagli]
        f = 2 ** len(serbest)
        bit = np.zeros((f, K), dtype=int)
        for k in range(K - 2, -1, -1):
            bit[:, k] = (np.arange(f) >> serbest.index(k)) & 1 \
                if k in serbest else bit[:, k + 1]
        caplar = list(h.passage_caps(int(S.max())))
        sira = np.arange(len(S) * f)
        for ilk in range(0, len(sira), CANDIDATE_BLOCK):
            q = sira[ilk:ilk + CANDIDATE_BLOCK]
            n, b = S[q // f], bit[q % f]
            m = h.feasible(n, b, caplar, alan_orani)
            n, b = n[m], b[m]
            v = np.ones(len(n))
            for k in range(K):
                v = np.minimum(v, h.ring_efficiency(k, n[:, k]))
            for j in range(1, K):
                for i in range(j - 1, -1, -1):
                    m = v > esik()
                    n, b, v = n[m], b[m], v[m]
                    if len(v):
                        v = np.minimum(v, h.cross_efficiency(
                            i, j, n[:, i], n[:, j], b[:, i], b[:, j]))
            bas = 0
            while True:
                w = np.flatnonzero(v[bas:] > esik())
                if not len(w):
                    break
                bas += int(w[0]) + 1
                sayi = [int(x) for x in n[bas - 1]]
                faz = [180.0 / c if p else 0.0
                       for c, p in zip(sayi, b[bas - 1])]
                a = _evaluate(member, merkez, yon, sayi, faz, R, r_i, z_mm,
                              counterbore, alan_orani)
                e = _spacing(a['rings'], duz)
                if en is None or e > en['efficiency'] + 1e-9:
                    en = dict(a, efficiency=e, flux_deviation=max(
                        abs(c / q_a * top / N - 1.0) for c, q_a in zip(
                            sayi, alan)), centres=list(merkez),
                        flips=list(yon), ring_count=K)

    def tara(K, adimlar, ilk=None):
        def gez(k, merkez, yon):
            if k == 0:
                dene(merkez, yon)
                return
            for s in adimlar(k, ilk):
                c = merkez[0] - s
                if c - genis < r_i - genis and c <= r_i:
                    continue
                gez(k - 1, [c] + merkez, yon)
        yonler = [[1 if (K - 1 - k) % 2 == 0 else -1 for k in range(K)]]
        if K > 1:
            yonler.append([1] * K)
        for yon in yonler if not tek_yon else yonler[-1:]:
            if ilk is None or ilk['flips'] == yon:
                gez(K - 1, [centre_out], yon)
    for K in range(1, MAX_RINGS + 1):
        adim = 1.5 if K <= 3 else 3.0
        tara(K, lambda _k, _i, a=adim: [a * i for i in range(
            int(4.0 / a) + 1, int(26.0 / a) + 1)])
        if en is not None and K >= 3:
            break
    if en is None:
        return None
    ilk = en
    fark = [b - a for a, b in zip(ilk['centres'], ilk['centres'][1:])]
    tara(ilk['ring_count'], lambda k, _i: [
        fark[k - 1] + 0.25 * i for i in range(-3, 4)], ilk)
    return en


# ---------------------------------------------------------------------------
# Akış
# ---------------------------------------------------------------------------
def _friction(m_dot, alan, D_h, L, rho, mu):
    """Sürtünme + hız: ``(v [m/s], hız yükü [Pa], sürtünme [Pa], Re)``."""
    from hrma.analysis.regen_cooling import (darcy_weisbach_dp,
                                             haaland_friction_factor)
    v = m_dot / (rho * alan)
    Re = rho * v * D_h / mu
    f = haaland_friction_factor(Re, ROUGHNESS_M / D_h)
    return v, 0.5 * rho * v * v, darcy_weisbach_dp(f, L, D_h, rho, v), Re


def feed_network(layout, passages_mm, void_mm, mdot, rho, mu, dp_pa):
    """Galeri ağı: her yakıt sırasının giriş basıncı kaybı ve debi sapması.

    ``passages_mm``: duvar başına ``(adet, çap)``. Döner ``{'rows',
    'passages', 'grooves', 'max_flow_deviation'}``; basınçlar Pa, hız m/s."""
    gal = layout['grooves']
    satir = [(h['ring_r_mm'] + layout['bore_axial_mm'] * math.tan(
        math.radians(h['incline_deg'])), h['n']) for h in layout['rings']
        if h['circuit'] == 'fuel']
    top = sum(n for _r, n in satir)

    def icinde(r):
        return next(i for i, (a, b) in enumerate(gal) if a <= r <= b)
    pay = [0] * len(gal)
    for r, n in satir:
        pay[icinde(r)] += n
    kayip, gecit, kanal = [0.0], [], []
    for i, (n, d) in enumerate(passages_mm):
        m = mdot * sum(pay[i + 1:]) / top
        A = math.pi / 4.0 * (d * 1e-3) ** 2
        L = (gal[i][0] - gal[i + 1][1]) * 1e-3
        v, q, dp, Re = _friction(m / n, A, d * 1e-3, L, rho, mu)
        dp += PASSAGE_LOSS_HEADS * q
        gecit.append({'count': n, 'diameter_mm': d, 'length_mm': L * 1e3,
                      'mdot_kg_s': m, 'velocity_m_s': v, 'reynolds': Re,
                      'pressure_drop_Pa': dp})
        # Halka kanal: geçitten iki yana yarım adım, debi ikiye bölünür.
        a, b = gal[i + 1]
        w = (b - a) * 1e-3
        boy = math.pi * 0.5 * (a + b) * 1e-3 / n
        v2, q2, dp2, Re2 = _friction(m / (2 * n), w * void_mm * 1e-3,
                                     2 * w * void_mm * 1e-3
                                     / (w + void_mm * 1e-3), boy, rho, mu)
        kanal.append({'inner_r_mm': a, 'outer_r_mm': b, 'depth_mm': void_mm,
                      'velocity_m_s': v2, 'reynolds': Re2,
                      'pressure_drop_Pa': dp2 + q2})
        kayip.append(kayip[-1] + dp + dp2 + q2)
    rows = []
    for r, n in sorted(satir, reverse=True):
        dp = kayip[icinde(r)]
        rows.append({'radius_mm': r, 'orifices': n, 'feed_loss_Pa': dp,
                     'flow_ratio': (math.sqrt(1.0 - dp / dp_pa)
                                    if dp < dp_pa else 0.0)})
    en = max(q['flow_ratio'] for q in rows)
    return {'rows': rows, 'passages': gecit, 'grooves': kanal,
            'max_flow_deviation': 1.0 - min(q['flow_ratio']
                                            for q in rows) / en,
            'max_loss_fraction': max(kayip) / dp_pa}


def cover_required_mm(p_pa, width_mm, allowable_pa):
    """Kapatma halkası: iki kenarı basit mesnetli şerit, ``M = p w²/8``,
    ``t = w sqrt(3 p / (4 S))``. Kaynak kökü dayanımı ayrıca sayılmaz."""
    return width_mm * math.sqrt(0.75 * p_pa / allowable_pa)


# ---------------------------------------------------------------------------
# Tasarım ve kayıt
# ---------------------------------------------------------------------------
def design_gallery(body, member, N, centre_out, R, r_i, z_mm, counterbore,
                   fuel, window_mm, load_pa, allowable_pa,
                   min_efficiency=0.0, centre_film=math.inf):
    """Galerili plaka deseni: yerleşim, geçit çapı, katman kalınlığı.

    ``window_mm``: çevredeki yakıt girişinin eksenel boyu (pencere ya da
    delik çapı). Sığmazsa adlı ``Missing`` (``fit_failed``)."""
    mu, mu_yol = body.num(*VISCOSITY_FIELDS)
    if mu is None:
        raise Missing('the gallery pressure drop needs the fuel viscosity',
                      VISCOSITY_FIELDS)
    # Tek geçitte izin verilen kayıp: sapma sınırının dörtte üçü (kalanı
    # sürtünme ve halka kanala). Hız yükü orifis hızından ölçeklenir.
    A_o = sum(math.pi / 4.0 * q[3] ** 2 for q in member if q[0] == 'fuel') * N
    q_o = 0.5 * fuel['rho'] * (fuel['mdot'] / (fuel['rho'] * A_o * 1e-6)) ** 2
    izin = 0.75 * (1.0 - (1.0 - FLOW_DEVIATION_MAX) ** 2) * fuel['dp_bar'] \
        * 1e5
    # Film varsa önce oluğuna yer bırakan yerleşim (``centre_film``)
    # denenir; o desen bağ verimi tabanını (``min_efficiency``) tutmuyorsa
    # halka yerinde kalır.
    for c in sorted({min(centre_out, centre_film), centre_out}):
        y = gallery_layout(
            tuple(tuple(q) for q in member), N, c, R, r_i, z_mm, counterbore,
            round(math.sqrt(PASSAGE_LOSS_HEADS * q_o / izin), 6))
        if y is not None and y['efficiency'] >= min_efficiency:
            break
    if y is None:
        raise Missing(
            f'no ring layout of {N} elements leaves {INTERPROPELLANT_METAL_MM:g} '
            'mm of metal between the fuel galleries and the oxidizer '
            'orifices', ['injection_system.number_of_elements',
                         'chamber_diameter'], code='fit_failed')
    y = dict(y, bore_axial_mm=z_mm)
    dp = fuel['dp_bar'] * 1e5
    secim = None
    adimlar = int(PASSAGE_MAX_MM / PASSAGE_STEP_MM)
    for i in range(int(PASSAGE_MIN_MM / PASSAGE_STEP_MM), adimlar + 1):
        d = i * PASSAGE_STEP_MM
        cap = [min(d, math.floor(g[2] / PASSAGE_STEP_MM + 1e-9)
                   * PASSAGE_STEP_MM) for g in y['crossings']]
        # Oksitleyici sırası geçmeyen duvarda adet serbesttir: geçitler
        # arasında en az bir geçit çapı kadar metal kalır.
        n = [g[0] if g[0] is not None else int(min(max(
            math.pi * a / PASSAGE_MAX_MM, FREE_PASSAGE_COUNTS[0]),
            FREE_PASSAGE_COUNTS[1])) for g, (a, _b) in zip(
                y['crossings'], y['grooves'])]
        void = max([window_mm] + cap)
        ag = feed_network(y, list(zip(n, cap)), void, fuel['mdot'],
                          fuel['rho'], mu, dp)
        secim = (cap, n, void, ag)
        if ag['max_flow_deviation'] <= FLOW_DEVIATION_MAX or \
                all(c < d for c in cap) or not cap:
            break
    cap, n, void, ag = secim
    if ag['max_flow_deviation'] > FLOW_DEVIATION_MAX:
        raise Missing(
            'the widest gallery passages that fit between the oxidizer '
            f"orifices leave {100 * ag['max_flow_deviation']:.3g} % fuel flow "
            f'deviation between elements (limit '
            f'{100 * FLOW_DEVIATION_MAX:g} %)',
            ['injection_system.number_of_elements'], code='fit_failed')
    kapak = [cover_required_mm(load_pa, b - a, allowable_pa)
             for a, b in y['grooves'][1:]]
    dudak = y['grooves'][0]
    dudak = cover_required_mm(4.0 * load_pa, dudak[1] - dudak[0],
                              allowable_pa)       # konsol: M = p w²/2
    t_k = max([INTERPROPELLANT_METAL_MM, dudak] + kapak)
    y.update({
        'cover_mm': t_k, 'cover_required_mm': kapak, 'rim_lip_required_mm':
        dudak, 'void_mm': void, 'layer_mm': t_k + void,
        'passage_x_mm': t_k + void / 2.0,
        'passages': [{'n': a, 'd_mm': b, 'phase_deg': g[1]} for a, b, g in
                     zip(n, cap, y['crossings'])],
        'network': ag, 'viscosity_Pa_s': mu, 'viscosity_field': mu_yol,
        'min_metal_mm': _min_metal(y, cap)})
    return y


def _min_metal(y, cap):
    """Yakıt boşluğu (galeri, geçit) ile oksitleyici deliği arasındaki en ince
    metal [mm]; yerleşim kayıtlarından yeniden ölçülür."""
    from hrma.analysis.part_injector_plate import COUNTERBORE_RATIO
    en = math.inf
    for h in y['rings']:
        if h['circuit'] == 'fuel':
            continue
        r = h['ring_r_mm'] + y['bore_axial_mm'] * math.tan(
            math.radians(h['incline_deg']))
        rh = COUNTERBORE_RATIO * h['d_mm'] / 2.0
        for a, b in y['grooves']:
            en = min(en, max(a - r, r - b) - rh)
        for (a, _b), (_c, d), g, c in zip(y['grooves'], y['grooves'][1:],
                                          y['crossings'], cap):
            if d < r < a:
                adim = 360.0 / h['n']
                fark = abs(math.remainder(g[1] - h['phase_deg'], adim))
                en = min(en, r * math.sin(math.radians(fark)) - rh - c / 2.0)
    return en


def plate_profile(t, r_i, R, y):
    """Galeri kanalları açık plaka kesiti ve kenar etiketleri. Kanallar arka
    yüzden (x = 0) galeri tabanına kadardır; çevre galerisi yalnız kenara
    açılır (arka yüzde ``cover_mm`` dudak kalır)."""
    x_k, x_t = y['cover_mm'], y['layer_mm']
    a0 = y['grooves'][0][0]
    p = [(0.0, r_i), (t, r_i), (t, R), (x_t, R), (x_t, a0), (x_k, a0),
         (x_k, R), (0.0, R)]
    et = [(), ('HOT_GAS', 'INNER_PRESSURE'), ('MATING_L05',),
          ('INNER_PRESSURE',), ('INNER_PRESSURE',), ('INNER_PRESSURE',),
          ('MATING_L05',), ('INNER_PRESSURE',)]
    from hrma.analysis.part_injector_film import groove_profile
    nokta, yuz = groove_profile(t, R, y)        # film oluğu (yoksa boş)
    p[3:3], et[3:3] = nokta, yuz
    for i, (a, b) in enumerate(y['grooves'][1:], 1):
        ad = (f'MATING_L01-cover-{i}',)
        p += [(0.0, b), (x_k, b), (x_t, b), (x_t, a), (x_k, a), (0.0, a)]
        et += [ad, ('INNER_PRESSURE',), ('INNER_PRESSURE',),
               ('INNER_PRESSURE',), ad, ('INNER_PRESSURE',)]
    return p, et


def passage_holes(y, t=None):
    """Radyal geçitlerin delik kayıtları (duvar başına bir takım).

    ``t`` (plaka eti) verilirse film ve besleme delikleri de eklenir."""
    from hrma.analysis.part_injector_film import film_records
    out = [] if t is None else film_records(y, t)
    for (a, _b), (_c, d), g in zip(y['grooves'], y['grooves'][1:],
                                   y['passages']):
        out.append({
            # ``bore``: arkadan havşa kuralı orifislere aittir, geçide değil.
            'circuit': 'bore', 'purpose': 'fuel_gallery_passage',
            'n': g['n'], 'd_mm': g['d_mm'], 'ring_r_mm': 0.5 * (a + d),
            'phase_deg': g['phase_deg'], 'incline_deg': 90.0,
            'x_mm': y['passage_x_mm']})
    return out


def cover_parts(ps, y, material, sf_target, load_pa, allowable_pa):
    """Halka kanalların kaynaklı kapatma halkaları ``L01-cover-i``."""
    out = []
    for i, ((a, b), gerek) in enumerate(zip(y['grooves'][1:],
                                            y['cover_required_mm']), 1):
        t = y['cover_mm']
        sf = sf_target * (t / gerek) ** 2
        out.append(ps.part(
            'L01', [(0.0, a), (t, a), (t, b), (0.0, b)],
            {'thickness_mm': ps.calc(
                t, _M + 'cover_required_mm', 'sp8089_seal',
                f'simply supported strip across the {b - a:.4g} mm groove '
                f'needs {gerek:.4g} mm at {load_pa / 1e5:.4g} bar; the metal '
                'between the propellants is not less than 0.100 in'),
             'inner_diameter_mm': ps.rule(2.0 * a, 'FUEL_GALLERY_LAYOUT_RULE',
                                          ASSUMED_RULES),
             'outer_diameter_mm': ps.rule(2.0 * b, 'FUEL_GALLERY_LAYOUT_RULE',
                                          ASSUMED_RULES)},
            dict(material, note='same material as the plate it is welded to'),
            suffix=f'-cover-{i}', name=f'fuel_gallery_cover_{i}',
            tags=[('MATING_L01',), ('INNER_PRESSURE',), ('MATING_L01',),
                  ('INNER_PRESSURE',)],
            cites=('sp8089_seal',),
            safety={'safety_factor': sf, 'target_safety_factor': sf_target,
                    'ok': sf >= sf_target * (1 - 1e-9)},
            interfaces=[{'kind': 'full_penetration_weld', 'with': 'L01'}],
            declared=('closes a turned fuel groove on the oxidizer side of '
                      'the plate; seam-welded on both edges, the weld root '
                      'stress is not modelled',)))
    return out
