"""Rejeneratif kanalın cidar sınırına göre seçimi (derinlik, genişlik, sayı).

3.1.0'a kadar HRMA kendi kanalını yalnız hız hedefinden (40 m/s) ve soğutucu
basıncının kritiğin üstünde kalmasından seçiyordu; cidar sıcaklığına bakmıyordu.
Ölçülen metan motorlarının hepsinde kanal 10 mm'ye derinleşiyor, soğutma
zayıflıyor ve cidar eriyordu (50 bar, 50 kN: 1792 K).

Kural: bugünkü kanal bütün hedefleri tutuyorsa değişmez. Tutmuyorsa genişlikler
genişten dara denenir; her genişlikte sayı sığma ölçütünden gelir ve derinlik
derinden sığa inilerek hedefleri tutan EN DERİN kanal bulunur (sığ kanal hızlı
akıtır, cidarı soğutur, basınç düşümünü büyütür). Tutanların içinden basınç
düşümü en küçük olan seçilir. Hiçbiri tutmazsa hidrolik sınırların içinde
hedeflere en yakın kanal seçilir; eksik kalan nicelikler adıyla döner.

Hedefler: sıcak yüz ve (RP-1'de) soğutucu yüzü sıcaklığı, astarın basınca
dayanımı. Hidrolik sınırlar: soğutucu hızı (sıvı)
ya da Mach sayısı (gaz), ceket çıkışında kalması gereken basınç, düşüm tavanı.

Motoru tanımaz: ``evaluate(width_m, height_m, n)`` verilen kanalın çözümüdür.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

__all__ = ['ChannelLimits', 'size_channel', 'shortfalls', 'WIDTHS_M',
           'LANDS_M', 'HEIGHT_MIN_M', 'ASPECT_MAX', 'DP_FRACTION_MAX',
           'LIQUID_VELOCITY_MAX_M_S', 'GAS_MACH_MAX', 'SEARCH_BASIS',
           'fit_to_budget']

#: Denenen genişlikler. Alt sınır 0,889 mm: NASA NAS8-98042 (1999), s. 6.
WIDTHS_M = (3.0e-3, 2.0e-3, 1.5e-3, 1.0e-3)
#: Kaburga: önce HRMA'nın tutucu 1,5 mm'si, yetmezse 1,0 mm (aynı kaynağın
#: 0,889 mm alt sınırının üstünde; DLR LUMEN odası da en az 1 mm kullanır).
LANDS_M = (1.5e-3, 1.0e-3)
HEIGHT_MIN_M = 0.889e-3
#: Derinlik/genişlik üst sınırı: DLR LUMEN odasının ölçüsü 8,2 mm x 1 mm
#: (Haemisch ve ark. 2021, Tablo 4). NASA SP-8087 (1972, s. 58-59) 4 üstünde
#: akış ayrılmasının incelenmesini ister: "aspect ratios greater than about four
#: should be examined for flow separations".
ASPECT_MAX = 8.2
#: HRMA'nın KENDİLİĞİNDEN seçeceği en büyük ceket düşümü / oda basıncı.
#: Oran HRMA'nın seçimidir: A-2 tasarımı, 325 psi / 800 psia (NASA SP-125,
#: 1967, Tablo 3-3, s. 69). Yayımlanan en büyük oran bu DEĞİLDİR: hidrojenli
#: genişletme çevrimi RL10A-3-3A'da ceket 242,1 psid, oda 475 psia, 0,51
#: (NASA TM-107318, 1997, Tablo 2.4.1). O çevrimde türbini ceketin ısısı
#: sürer; sıvı yakıtla soğutulan motorda seçim düşük oranda bırakıldı.
DP_FRACTION_MAX = 325.0 / 800.0
#: NASA SP-8087 (1972) s. 62: sıvı soğutucu 200 ft/s altında; gaz soğutucuda
#: Mach 0,3 önerilir, 0,5 mutlak sınırdır.
LIQUID_VELOCITY_MAX_M_S = 61.0
GAS_MACH_MAX = 0.5
#: Arama payı (HRMA seçimi): seçim kaba ağda yapılır, yayımlanan marş tam ağda.
WALL_MARGIN_K = 5.0
SF_MARGIN = 0.02
#: Bütçe payı (HRMA seçimi): tank basıncının bıraktığı düşümün bu kesri boş
#: kalır; tam ağdaki derinlik ayarı onun içine oturur.
BUDGET_MARGIN = 0.005
BUDGET_FIT_PASSES = 8
_DEPTH_RATIO = 0.8
_BISECTIONS = 4

SEARCH_BASIS = (
    'the channel is chosen for the wall, not only for the coolant velocity: '
    'the velocity-sized channel stays when it meets every target; otherwise '
    'widths of 3, 2, 1.5 and 1 mm are tried with the channel count that fits '
    'at the throat, and for each width the deepest channel that meets the '
    'targets is found (depth at most 8.2 x width, the deepest published one '
    'found, DLR LUMEN; above 4 x width NASA SP-8087 p. 59 asks for a flow '
    'separation check). Among them the one with the smallest jacket pressure drop is taken. Targets: '
    'hot-wall temperature against the material allowable or your lower limit, '
    'RP-1 side of the wall against 728 K, and the pressure strength of the '
    'liner. Limits: 61 m/s '
    'for a liquid coolant, Mach 0.5 for a gas (NASA SP-8087 p. 62), and a '
    'jacket pressure drop of at most 0.41 x chamber pressure (HRMA choice: '
    'the design ratio of the A-2 engine, NASA SP-125 Table 3-3; the hydrogen '
    'expander engine RL10A-3-3A runs at 0.51, NASA TM-107318 Table 2.4.1)')


@dataclass(frozen=True)
class ChannelLimits:
    hot_wall_K: float
    liner_safety_factor: float
    dp_max_bar: float
    coolant_wall_K: Optional[float] = None
    velocity_m_s: Optional[float] = None
    mach: Optional[float] = None


#: ad -> (sınır alanı, yön: +1 aşmamalı, -1 altına inmemeli, birim)
_WALL = {'hot_wall_K': ('hot_wall_K', 1, 'K'),
         'coolant_wall_K': ('coolant_wall_K', 1, 'K'),
         'liner_safety_factor': ('liner_safety_factor', -1, '-')}
_FLOW = {'dp_bar': ('dp_max_bar', 1, 'bar'),
         'velocity_m_s': ('velocity_m_s', 1, 'm/s'),
         'mach': ('mach', 1, '-')}


def shortfalls(e: Dict, lim: ChannelLimits, margins=False) -> List[Dict]:
    """Tutmayan nicelikler: ad, değer, sınır, eksik (birimiyle), bağıl eksik."""
    out = []
    for tablo, grup in ((_WALL, 'wall'), (_FLOW, 'coolant')):
        for ad, (alan, yon, birim) in tablo.items():
            s, v = getattr(lim, alan), e.get(ad)
            if s is None or v is None:
                continue
            pay = 0.0
            if margins and grup == 'wall':
                pay = WALL_MARGIN_K if birim == 'K' else SF_MARGIN * s
            eksik = (v - (s - pay)) if yon > 0 else ((s + pay) - v)
            if eksik > 1e-9 * abs(s):
                out.append({'item': ad, 'group': grup, 'value': float(v),
                            'limit': float(s), 'missing': float(eksik),
                            'unit': birim, 'relative': float(eksik / s)})
    return out


def _score(e, lim):
    if not e or e.get('error'):
        return float('inf'), float('inf')
    s = shortfalls(e, lim, margins=True)
    return (max([q['relative'] for q in s if q['group'] == 'coolant'] or [0.0]),
            max([q['relative'] for q in s if q['group'] == 'wall'] or [0.0]))


def _one_width(evaluate, w, n, lim, h_max):
    """(tutan | None, hidrolik içinde en yakın | None, tavansız tutan | None).

    Derinden sığa iner. Cidar hedefi ya da hidrolik sınır iki basamak
    arasında yön değiştirirse arası ikiye bölünür; tutan kanalların içinden
    düşümü en küçük olan döner.
    """
    denenen = []

    def dene(h):
        e = dict(evaluate(w, h, n), width_m=w, height_m=h, n_channels=n)
        a, c = _score(e, lim)
        denenen.append((a, c, e))
        return a, c

    def ikiye_bol(h_iyi, h_kotu, kabul):
        for _ in range(_BISECTIONS):
            o = 0.5 * (h_iyi + h_kotu)
            if kabul(*dene(o)):
                h_iyi = o
            else:
                h_kotu = o
    h, once = min(h_max, ASPECT_MAX * w), None
    while h >= HEIGHT_MIN_M:
        a, c = dene(h)
        if c <= 0.0:                # cidar tutuyor: en derinini ara
            if once is not None:
                ikiye_bol(h, once[0], lambda x, y: y <= 0.0)
            break
        if a > 0.0 and once is not None and once[1] <= 0.0:
            # Hidrolik sınır bu aralıkta aşıldı: sınırdaki kanal.
            ikiye_bol(once[0], h, lambda x, y: x <= 0.0)
        if a > 1.5:                 # düşüm tavanın 2,5 katını geçti
            break
        once = (h, a)
        h *= _DEPTH_RATIO
    tutan = [e for a, c, e in denenen if a <= 0.0 and c <= 0.0]
    yakin = [(c, e['dp_bar'], e) for a, c, e in denenen
             if a <= 0.0 and c < float('inf')]
    serbest = [e for a, c, e in denenen if c <= 0.0]
    en = lambda k: min(k, key=lambda e: e['dp_bar']) if k else None  # noqa: E731,E501
    return (en(tutan), min(yakin, key=lambda q: q[:2])[2] if yakin else None,
            en(serbest))


def size_channel(evaluate: Callable[[float, float, int], Dict],
                 options: Sequence[Sequence[Tuple[float, int, float]]],
                 lim: ChannelLimits, height_max_m: float) -> Dict:
    """Kanalı seçer. ``options``: sırayla denenecek (genişlik, sayı, kaburga)
    kümeleri; bir küme hedefi tutan kanal verirse sonraki denenmez.

    Döner: ``{'status': 'meets_targets' | 'closest' | 'none', 'channel',
    'land_m', 'needs', 'evaluations'}``. ``needs``: düşüm tavanı olmasa
    hedefleri tutan kanalın düşümü [bar] (yoksa None).
    """
    sayac = [0]

    def ev(w, h, n):
        sayac[0] += 1
        return evaluate(w, h, n)
    yakin, tavansiz = [], []
    for kume in options:
        tutan = []
        for w, n, s in kume:
            iyi, y, t = _one_width(ev, w, n, lim, height_max_m)
            if iyi is not None:
                tutan.append((iyi['dp_bar'], iyi, s))
            if y is not None:
                yakin.append((_score(y, lim)[1], y['dp_bar'], y, s))
            if t is not None:
                tavansiz.append(t['dp_bar'])
        if tutan:
            _dp, e, s = min(tutan, key=lambda q: q[0])
            return {'status': 'meets_targets', 'channel': e, 'land_m': s,
                    'needs': None, 'evaluations': sayac[0]}
    if yakin:
        _c, _dp, e, s = min(yakin, key=lambda q: (round(q[0], 4), q[1]))
        return {'status': 'closest', 'channel': e, 'land_m': s,
                'needs': min(tavansiz) if tavansiz else None,
                'evaluations': sayac[0]}
    return {'status': 'none', 'channel': None, 'land_m': None, 'needs': None,
            'evaluations': sayac[0]}


def fit_to_budget(evaluate: Callable[[float, float, int], Dict],
                  channel: Dict, dp_max_bar: float, height_max_m: float
                  ) -> Optional[Dict]:
    """Seçilen kanalı YAYIMLANAN ağda basınç bütçesine sığdırır.

    Arama kaba ağda yapılır ve bütçenin sınırındaki kanalı seçebilir; tam
    ağda düşüm birkaç yüzde büyük çıkınca kullanıcının tankı gereken basıncın
    altında kalıyor, hesaplanabilen motor reddediliyordu (metan, 10 kN /
    50 bar, tank 75 bar: gereken 75,27 bar). Genişlik ve sayı sabit kalır;
    derinlik düşümü bütçeye indirene kadar büyütülür (düşüm ~ derinlik^-3:
    hız derinlikle ters, düşüm hızın karesi, hidrolik çap derinlikle artar).

    Düşüm zaten bütçedeyse ``channel`` AYNEN döner; ``height_max_m`` ve
    ``ASPECT_MAX`` içinde sığmıyorsa ``None``.
    """
    w, h, n = channel['width_m'], channel['height_m'], channel['n_channels']
    tavan = min(height_max_m, ASPECT_MAX * w)
    e = evaluate(w, h, n)
    if not e.get('error') and e['dp_bar'] <= dp_max_bar:
        return channel
    hedef = (1.0 - BUDGET_MARGIN) * dp_max_bar
    for _ in range(BUDGET_FIT_PASSES):
        if h >= tavan:
            return None
        oran = (1.0 / _DEPTH_RATIO if e.get('error')
                else (e['dp_bar'] / max(hedef, 1e-9)) ** (1.0 / 3.0))
        h = min(h * max(oran, 1.0 + 1e-4), tavan)
        e = evaluate(w, h, n)
        if not e.get('error') and e['dp_bar'] <= dp_max_bar:
            return dict(e, width_m=w, height_m=h, n_channels=n)
    return None
