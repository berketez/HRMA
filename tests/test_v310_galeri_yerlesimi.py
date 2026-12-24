"""E6 · enjektör galerisi yerleşimi: süre ve eski aramayla birebirlik.

Kusur (C13, 23 Ara 2026): ``gallery_layout`` adet × faz bileşimlerini tek tek
deniyordu; halka ve eleman arttıkça aday sayısı çarpılarak büyüyor, 100 kN,
20 bar basınç beslemeli LOX/RP-1 motorda (120 eleman) arama 48 s sürüyordu
(bugün 0,06 s; ölçüm: kanıt dizini ``uc-kusur/galeri_sure.md``). Yeni arama aynı
adayları aynı sırada, kapalı biçimli delik uzaklığıyla eler.

Süre duvar saatiyle değil iş sayısıyla sınanır (``_evaluate`` çağrısı): sonuç
makine yükünden bağımsızdır.
"""
import math

import pytest

from hrma.analysis import part_injector_gallery as g

#: LOX/RP-1, 20 bar, 100 kN (motorun kendi çıktısı):
#: 120 eleman, plaka yarıçapı 173,1 mm. Eski arama 4 s'de bitmiyordu.
YUZ_KN = ((('oxidizer', -10.524690665866144, -30.0, 3.5082302219553823),
           ('fuel', 10.524690665866144, 30.0, 2.516649680109582)), 120,
          150.80465403004345, 173.11236020183054, 11.29, 12.152865978150723,
          1.5, 3.532704)


@pytest.fixture
def sayac(monkeypatch):
    """``_evaluate`` çağrısını sayar; tavanı aşınca testi hemen düşürür."""
    kayit = {'n': 0}
    asil = g._evaluate

    def sayan(*a, **k):
        kayit['n'] += 1
        if kayit['n'] > 5000:
            pytest.fail('gallery_layout adayları tek tek deniyor: 5000 '
                        'değerlendirmede bitmedi')
        return asil(*a, **k)
    monkeypatch.setattr(g, '_evaluate', sayan)
    return kayit


def _sina(y, a):
    """Yerleşimin fizik şartları, yerleşimin kendi kaydından bağımsız."""
    member, N, _dis, R, r_i, z, cb, _oran = a
    assert sum(h['n'] for h in y['rings'] if h['circuit'] == 'fuel') == N
    delik = []
    for h in y['rings']:
        r = h['ring_r_mm'] + z * math.tan(math.radians(h['incline_deg']))
        delik += [(h['circuit'], r, math.radians(h['phase_deg'] + 360.0 * i
                                                 / h['n']), cb * h['d_mm'] / 2)
                  for i in range(h['n'])]
    for devre, r, _f, rh in delik:
        assert r_i <= r - rh and r + rh <= R
        if devre == 'fuel':
            assert any(p <= r - rh and r + rh <= q for p, q in y['grooves'])
        else:
            assert all(r <= p - rh - g.INTERPROPELLANT_METAL_MM + 1e-9
                       or r >= q + rh + g.INTERPROPELLANT_METAL_MM - 1e-9
                       for p, q in y['grooves'])
    en = min(1.0 - (a_[3] + b[3]) / math.sqrt(
        a_[1] ** 2 + b[1] ** 2 - 2 * a_[1] * b[1] * math.cos(a_[2] - b[2]))
        for i, a_ in enumerate(delik) for b in delik[:i])
    assert y['efficiency'] <= en + 1e-9


def test_yuz_kn_yerlesimi_az_iste_bitiyor(sayac):
    y = g.gallery_layout.__wrapped__(*YUZ_KN)
    assert y is not None and y['ring_count'] == 3
    _sina(y, YUZ_KN)


@pytest.mark.parametrize('N,R', [(200, 150.0), (500, 250.0), (1000, 350.0)])
def test_cok_elemanli_plakada_da_bitiyor(sayac, N, R):
    a = (YUZ_KN[0], N, R - 22.0, R, 11.29, 12.15, 1.5, 3.53)
    y = g.gallery_layout.__wrapped__(*a)
    # Bağımsız ölçüt: oksitleyici halkasında komşu iki deliğin merkez aralığı
    # delik çapından küçükse hiçbir desen yoktur (500 ve 1000 eleman böyledir).
    _ad, kayma, _aci, cap = YUZ_KN[0][0]
    sigar = 2.0 * math.pi * (R - 22.0 + kayma) / N > cap
    assert (y is not None) == sigar
    if sigar:
        _sina(y, a)


def test_sigmayan_desen_adiyla_reddediliyor(sayac):
    """Eleman halkası 80 mm plakada 60 mm'lik deliğin kenarına taşıyor: hiçbir
    yerleşim yoktur; arama uzamaz, ``design_gallery`` adıyla reddeder."""
    from hrma.analysis.part_manifold import Missing
    member, r_i = YUZ_KN[0], 60.0
    assert g.gallery_layout.__wrapped__(member, 1000, 65.0, 80.0, r_i, 12.15,
                                        1.5, 3.53) is None

    class Govde:
        @staticmethod
        def num(*_yol):
            return 7.5e-4, 'viscosity'
    with pytest.raises(Missing) as e:
        g.design_gallery(Govde, member, 1000, 65.0, 80.0, r_i, 12.15,
                         1.5, {'rho': 810.0, 'mdot': 10.0, 'dp_bar': 4.0},
                         3.0, 3e6, 1e8)
    assert e.value.code == 'fit_failed' and '1000 elements' in e.value.reason


# ---------------------------------------------------------------------------
# Eski arama (tek tek deneme): yalnız küçük desenlerde, başvuru olarak
# ---------------------------------------------------------------------------
def _eski_bolusum(N, alan, bagli, tavan):
    K = len(alan)
    grup, ait = [], {}
    for a, b in bagli:
        grup.append([a, b])
        ait[a] = ait[b] = True
    grup += [[k] for k in range(K) if k not in ait]

    def gez(i, kalan, secim):
        g_, w = grup[i], len(grup[i])
        ust = min(tavan[k] for k in g_)
        if i == len(grup) - 1:
            if kalan % w == 0 and 1 <= kalan // w <= ust:
                yield dict(secim, **{str(k): kalan // w for k in g_})
            return
        ideal = N * sum(alan[k] for k in g_) / sum(alan) / w
        for n in range(min(ust, int(ideal * (1 + g.FLUX_DEVIATION_MAX)) + 1),
                       max(1, int(ideal * (1 - g.FLUX_DEVIATION_MAX))) - 1,
                       -1):
            if kalan - n * w > 0:
                yield from gez(i + 1, kalan - n * w,
                               dict(secim, **{str(k): n for k in g_}))
    for s in gez(0, N, {}):
        yield [s[str(k)] for k in range(K)]


def _eski_arama(member, N, centre_out, R, r_i, z, cb, oran):
    genis = max(abs(q[0]) + q[1] for q in g._rows(member, 0.0, 1, z, cb))
    duz = ((0.0, 1.0), (z, cb))
    en = None

    def dene(merkez, yon):
        nonlocal en
        K, alan = len(merkez), g._shares(merkez, R, r_i)
        if min(alan) <= 0.0:
            return
        s = [r_i] + [0.5 * (a + b) for a, b in zip(merkez, merkez[1:])] + [R]
        if any(abs(2.0 * c * c - a * a - b * b) > g.RING_OFFSET_MAX
               * (b * b - a * a) for c, a, b in zip(merkez, s, s[1:])):
            return
        bagli = [(k - 1, k) for k in range(K - 1, 0, -1)
                 if yon[k] == 1 and yon[k - 1] == -1]
        for sayi in _eski_bolusum(N, alan, bagli, [N] * K):
            sap = max(abs(n / a * sum(alan) / N - 1.0)
                      for n, a in zip(sayi, alan))
            if sap > g.FLUX_DEVIATION_MAX:
                continue
            for bit in range(2 ** max(0, K - 1 - len(bagli))):
                faz, q = [0.0] * K, bit
                for k in range(K - 2, -1, -1):
                    if (k, k + 1) in bagli:
                        faz[k] = faz[k + 1]
                    else:
                        faz[k], q = 180.0 / sayi[k] * (q & 1), q >> 1
                a = g._evaluate(member, merkez, yon, sayi, faz, R, r_i, z, cb,
                                oran)
                if a is None:
                    continue
                v = g._spacing(a['rings'], duz)
                if en is None or v > en['efficiency'] + 1e-9:
                    en = dict(a, efficiency=v, flux_deviation=sap,
                              centres=list(merkez), flips=list(yon),
                              ring_count=K)

    def tara(K, adimlar, ilk=None):
        def gez(k, merkez, yon):
            if k == 0:
                dene(merkez, yon)
                return
            for s in adimlar(k):
                if merkez[0] - s <= r_i and merkez[0] - s < r_i:
                    continue
                gez(k - 1, [merkez[0] - s] + merkez, yon)
        yonler = [[1 if (K - 1 - k) % 2 == 0 else -1 for k in range(K)]]
        if K > 1:
            yonler.append([1] * K)
        for yon in yonler:
            if ilk is None or ilk['flips'] == yon:
                gez(K - 1, [centre_out], yon)
    for K in range(1, g.MAX_RINGS + 1):
        adim = 1.5 if K <= 3 else 3.0
        tara(K, lambda _k, a=adim: [a * i for i in range(
            int(4.0 / a) + 1, int(26.0 / a) + 1)])
        if en is not None and K >= 3:
            break
    if en is None:
        return None
    ilk = en
    fark = [b - a for a, b in zip(ilk['centres'], ilk['centres'][1:])]
    tara(ilk['ring_count'], lambda k: [fark[k - 1] + 0.25 * i
                                       for i in range(-3, 4)], ilk)
    return en


@pytest.mark.parametrize('N,R,d,beklenen_yon', [
    (14, 55.4, 2.46, None), (23, 66.8, 2.48, None), (34, 78.6, 2.5, None),
    (18, 60.0, 1.2, None), (26, 70.0, 1.5, None)])
def test_eski_aramayla_birebir_ayni(N, R, d, beklenen_yon):
    a = ((('oxidizer', -3.0 * d, -30.0, d), ('fuel', 3.0 * d, 30.0, d)), N,
         R - 16.0, R, 5.5, 8.64, 1.5, 3.532704)
    yeni, eski = g.gallery_layout.__wrapped__(*a), _eski_arama(*a)
    assert yeni == eski and yeni is not None


#: Eski aramanın (86e7ec23e) KAYITLI sonuçları, üç halkalı desenler: çap
#: (oksitleyici, yakıt), eleman, dış halka merkezi, plaka yarıçapı, iç
#: açıklık, geçit alanı oranı → adetler, merkezler, yönler, fazlar, verim.
ESKI_KAYIT = [
    ((2.11, 2.24, 31, 111.2, 122.1, 6.0, 0.0),
     [17, 7, 7], [75.95, 93.95, 111.2], [1, -1, 1],
     [180.0 / 17, 0.0, 0.0], 0.3422834270927505),
    ((1.2, 1.17, 53, 112.7, 125.4, 6.0, 2.0),
     [20, 12, 21], [60.2, 86.45, 112.7], [1, 1, 1], [0.0, 15.0, 0.0],
     0.8195267333159915),
    ((1.71, 1.3, 55, 75.1, 87.3, 0.0, 2.0),
     [11, 11, 33], [39.1, 48.85, 75.1], [1, 1, 1], [0.0, 180.0 / 11, 0.0],
     0.7328713099519563),
    ((2.13, 1.55, 40, 85.6, 97.2, 6.0, 0.0),
     [15, 10, 15], [56.6, 71.35, 85.6], [1, 1, 1], [12.0, 18.0, 0.0],
     0.7344635847557544),
]


@pytest.mark.parametrize('g_,adet,merkez,yon,faz,verim', ESKI_KAYIT)
def test_uc_halkali_desenler_eski_kayitla_ayni(g_, adet, merkez, yon, faz,
                                               verim):
    dox, df, N, dis, R, r_i, oran = g_
    a = ((('oxidizer', -3.0 * dox, -30.0, dox), ('fuel', 3.0 * dox, 30.0,
                                                 df)), N, dis, R, r_i, 8.6,
         1.5, oran)
    y = g.gallery_layout.__wrapped__(*a)
    f = [h for h in y['rings'] if h['circuit'] == 'fuel']
    assert [h['n'] for h in f] == adet and y['flips'] == yon
    assert y['centres'] == pytest.approx(merkez, abs=1e-9)
    assert [h['phase_deg'] for h in f] == pytest.approx(faz, abs=1e-9)
    assert y['efficiency'] == pytest.approx(verim, rel=1e-12)
