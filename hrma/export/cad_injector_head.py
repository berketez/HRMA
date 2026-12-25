"""Enjektör yüz plakasının gerçek delik deseni (CV-4) — OCC'siz saf veri.

CAD dalga 2 (22 Ara 2026). Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md``
§3.1; kart B3 CV-4. Kanıt: ``docs/scofield/raw/OH/V308/cad-dalga2/``.

NE YAPAR
--------
Çözücünün yayımladığı eleman sayısı, orifis çapları, çarpma yarım açısı ve
serbest jet boyundan ``revolve.holes`` kayıtlarını (halka yarıçapı, sayı, faz,
eğim) kurar. Katıyı ``cad_solids`` deler; burada OCC yoktur.

NE HESAPTAN, NE YERLEŞİMDEN
---------------------------
* Hesaptan (``solver``): eleman/orifis sayısı, çap, ``half_angle_deg``,
  ``free_jet_length_mm``, ``element_spacing_mm``, plaka kalınlığı. Bir
  elemanın iki jet ekseni yüzeyden tam serbest jet boyu ötede kesişir; iki
  orifisin yüzdeki aralığı bundan ÇIKAR (``2·L_j·sin θ``).
* Yerleşim (``assumed``, kural metni
  ``motor_assembly.ASSUMED_RULES['INJECTOR_ELEMENT_LAYOUT_RULE']``): hiçbir çözücü eleman
  konumu yayımlamıyor. Elemanlar eşit alanlı halkalara eşit sayıda dağıtılır;
  halka sayısı ve halka fazı, plaka içindeki EN KÜÇÜK bağ (iki deliğin
  yüzeyleri arasındaki uzaklık) en büyük olacak biçimde seçilir. Dayanak:
  NASA SP-8089 tek biçimli püskürtme kütle dağılımı (sayfa doğrulanmadı).
* Yakıt orifisi elemanın dış tarafındadır (cidar tarafı yakıtça zengin
  kalsın diye yaygın uygulama; kaynak doğrulanmadı, ``assumed``).

KALIN PLAKA (V310): düz geçen eğik delik ancak ince plakada olur; 3.0.7'nin
standart plakasında (20 mm) 100 çiftin eğik delikleri plaka içinde kesişir ve
``element_layout`` ``fit_failed`` verir. Gerçek plakanın TEK deseni
``hrma.analysis.part_injector_plate``dir: 4 çaplık kısa orifis + arkadan havşa
+ iç yakıt galerisi (``face_plate``). Plan kurucusu sığmayan desende eski iki
halkalı zarfa düşmez (``yama_plan_tek_yol.patch``).

Çizilemeyen eleman türü (koaksiyel, pintle, girdap, üçlü) için eleman iç
geometrisi uydurulmaz: ``InjectorHeadError``.
"""

import math

#: Denenecek en büyük halka sayısı. Ölçü değil, arama sınırıdır; aşağıdaki
#: kural en iyi halka sayısını bu aralıkta arar (200 delikli örnekte en iyi
#: değer sınırın içindedir; sınıra dayanırsa ``layout`` kaydı bunu söyler).
MAX_ELEMENT_RINGS = 12
#: Denenecek faz adımları: k. halkanın fazı ``(k mod m)/m`` adım.
RING_PHASE_CYCLES = (1, 2, 3, 4)

#: Çizilebilen eleman türleri -> desen.
DRAWABLE_ELEMENTS = {
    'impinging_doublet': 'unlike_doublet',
    'unlike_impinging': 'unlike_doublet',
    'showerhead': 'axial',
}
DETAIL_FIELDS = ('injection_system.injector_design_detail',
                 'injector_design_detail')
PLATE_CHECK_FIELD = 'injector_plate_structural'


class InjectorHeadError(ValueError):
    """Delik deseni kurulamıyor — adlı neden (plan ``reason_code``)."""

    def __init__(self, reason_code, message, fields=()):
        super().__init__(message)
        self.reason_code = reason_code
        self.fields = tuple(fields)


def _yol(d, yol):
    for parca in yol.split('.'):
        if not isinstance(d, dict) or parca not in d:
            return None
        d = d[parca]
    return d


def _pozitif(v):
    from hrma.utils.input_guard import finite_positive
    return finite_positive(v)


def published_plate(md):
    """Sıvı motorun yayımladığı plaka: ``{'t', 'field', 'material',
    'ligament_efficiency', 'status'}`` ya da ``None``.

    CAD'in bugünkü okuma yolu (``cad_visualization._injector_plate_design``)
    ile aynı alanlar: denetlenen kalınlık, yoksa boyutlandırılan kalınlık."""
    blok = md.get(PLATE_CHECK_FIELD) if isinstance(md, dict) else None
    if not isinstance(blok, dict) or blok.get('status') not in ('sized',
                                                                'analyzed'):
        return None
    for alan in ('plate_thickness_mm', 'required_thickness_mm'):
        t = _pozitif(blok.get(alan))
        if t is not None:
            return {'t': float(t), 'field': f'{PLATE_CHECK_FIELD}.{alan}',
                    'material': blok.get('material_key'),
                    'ligament_efficiency': _pozitif(
                        blok.get('ligament_efficiency')),
                    'status': blok['status']}
    return None


def read_elements(md, devreler, tip=None):
    """Eleman geometrisi: tür, sayı, çarpma açısı, jet boyu, aralık."""
    detay = detay_yol = None
    for y in DETAIL_FIELDS:
        v = _yol(md, y)
        if isinstance(v, dict):
            detay, detay_yol = v, y
            break
    if tip is None:
        tip = (detay or {}).get('injector_type') or _yol(
            md, 'injector_design.injector_type')
    desen = DRAWABLE_ELEMENTS.get(tip)
    if desen is None:
        raise InjectorHeadError(
            'gate_refused',
            'the element type of this injector has no drawable pattern: '
            'only unlike impinging doublets and axial showerhead orifices '
            'are drawn; the inner geometry of other elements is not '
            'published', ['injector_design.injector_type'])
    if desen == 'axial':
        if len(devreler) != 1:
            raise InjectorHeadError(
                'gate_refused', 'an axial pattern needs exactly one orifice '
                'circuit', ['injector_design'])
        return {'pattern': desen, 'n': devreler[0]['n'], 'half_angle': 0.0,
                'free_jet': None, 'spacing': None, 'path': detay_yol}
    adlar = {c['name']: c for c in devreler}
    if set(adlar) != {'oxidizer', 'fuel'} or \
            adlar['oxidizer']['n'] != adlar['fuel']['n']:
        raise InjectorHeadError(
            'gate_refused', 'an unlike doublet needs one oxidizer and one '
            'fuel orifice per element; the published counts are not equal',
            [c['count_field'] for c in devreler])
    carpma = _yol(detay or {}, 'pattern.impingement')
    alanlar = [f'{DETAIL_FIELDS[0]}.pattern.impingement.{a}' for a in
               ('half_angle_deg', 'free_jet_length_mm',
                'element_spacing_mm')]
    deger = [_pozitif((carpma or {}).get(a.rsplit('.', 1)[1]))
             for a in alanlar]
    if any(v is None for v in deger) or deger[0] >= 90.0:
        raise InjectorHeadError(
            'field_missing' if carpma is None else 'field_not_positive',
            'the impingement geometry (half angle, free jet length, element '
            'spacing) is not published', alanlar)
    return {'pattern': desen, 'n': adlar['oxidizer']['n'],
            'half_angle': float(deger[0]), 'free_jet': float(deger[1]),
            'spacing': float(deger[2]),
            'path': f'{detay_yol}.pattern.impingement'}


# ---------------------------------------------------------------------------
# Delik eksenleri ve en küçük bağ
# ---------------------------------------------------------------------------
def _eksenler(halkalar, t):
    """Halka kayıtlarından delik eksen parçaları (plaka içi) ve yarıçaplar.

    Parça, eğik silindirin ağız elipsini de kapsasın diye iki yüzden
    ``(d/2)·tan|θ|`` taşırılır (temkinli)."""
    import numpy as np
    a, b, r = [], [], []
    for h in halkalar:
        tan = math.tan(math.radians(h['incline_deg']))
        ek = 0.5 * h['d_mm'] * abs(tan)
        aci = np.radians(h['phase_deg']
                         + 360.0 * np.arange(h['n']) / h['n'])
        birim = np.column_stack([np.cos(aci), np.sin(aci)])
        for liste, s in ((a, -ek), (b, t + ek)):
            liste.append(np.column_stack(
                [np.full(h['n'], s),
                 (h['ring_r_mm'] + s * tan) * birim]))
        r.append(np.full(h['n'], 0.5 * h['d_mm']))
    return np.vstack(a), np.vstack(b), np.concatenate(r)


def _parca_uzakliklari(a, b):
    """Bütün parça çiftleri arasındaki en kısa uzaklık (n(n−1)/2)."""
    import numpy as np
    i, j = np.triu_indices(len(a), 1)
    p, q = a[i], a[j]
    u, v = b[i] - p, b[j] - q
    w = p - q
    A = np.einsum('ij,ij->i', u, u)
    B = np.einsum('ij,ij->i', u, v)
    C = np.einsum('ij,ij->i', v, v)
    D = np.einsum('ij,ij->i', u, w)
    E = np.einsum('ij,ij->i', v, w)
    payda = A * C - B * B
    paralel = payda <= 1e-12 * A * C
    s = np.where(paralel, 0.0, np.clip(
        (B * E - C * D) / np.where(paralel, 1.0, payda), 0.0, 1.0))
    k = np.clip((B * s + E) / C, 0.0, 1.0)
    s = np.clip((B * k - D) / A, 0.0, 1.0)
    fark = w + s[:, None] * u - k[:, None] * v
    return i, j, np.sqrt(np.einsum('ij,ij->i', fark, fark))


def smallest_ligament(halkalar, t):
    """``(en küçük bağ mm, o çiftin eksen aralığı mm)``; tek delikte
    ``(inf, inf)``. Kesişen delikte bağ negatiftir."""
    import numpy as np
    a, b, r = _eksenler(halkalar, t)
    if len(r) < 2:
        return math.inf, math.inf
    i, j, u = _parca_uzakliklari(a, b)
    bag = u - r[i] - r[j]
    k = int(np.argmin(bag))
    return bag[k].item(), u[k].item()


def _dagit(n, K):
    """n elemanı K halkaya eşit; artan eleman DIŞ halkalara."""
    taban, artan = divmod(n, K)
    return [taban + (1 if k >= K - artan else 0) for k in range(K)]


def element_layout(elemanlar, devreler, R, t):
    """Eleman halkalarını yerleştirir (modül başlığındaki kural).

    Döner ``{'holes': [...], 'rings', 'phase_cycle', 'element_rings_mm',
    'ligament_mm', 'pitch_at_ligament_mm', 'element_pitch_mm',
    'wall_margin_mm', 'search_limit_hit'}``. Uygun yerleşim yoksa
    ``fit_failed``.
    """
    n = int(elemanlar['n'])
    teta = float(elemanlar['half_angle'])
    adlar = {c['name']: c for c in devreler}
    if elemanlar['pattern'] == 'axial':
        c = devreler[0]
        jetler = [(c, 0.0, 0.0)]
        dis_uzanim, aralik = 0.5 * c['d_mm'], None
    else:
        a = elemanlar['free_jet'] * math.sin(math.radians(teta))
        jetler = [(adlar['oxidizer'], -a, -teta), (adlar['fuel'], a, teta)]
        dis_uzanim = (a + t * math.tan(math.radians(teta))
                      + 0.5 * adlar['fuel']['d_mm']
                      / math.cos(math.radians(teta)))
        aralik = elemanlar['spacing']
    en_iyi = None
    for K in range(1, min(MAX_ELEMENT_RINGS, n) + 1):
        if aralik is None:
            r_dis = R * math.sqrt((K - 0.5) / K)
        else:
            r_dis = R - aralik - dis_uzanim
        if r_dis <= 0.0:
            break
        yaricap = [r_dis * math.sqrt((k + 0.5) / (K - 0.5))
                   for k in range(K)]
        sayi = _dagit(n, K)
        # İç taraftaki jet arka yüzde ekseni aşarsa halka kurulamaz.
        ic_uzanim = max(-of - t * math.tan(math.radians(eg))
                        for _c, of, eg in jetler)
        if yaricap[0] - ic_uzanim <= 0.0 and sayi[0] > 1:
            continue
        adim = min([2.0 * r * math.sin(math.pi / m) if m > 1 else math.inf
                    for r, m in zip(yaricap, sayi)]
                   + [b - a for a, b in zip(yaricap, yaricap[1:])])
        if aralik is not None and min(
                2.0 * r * math.sin(math.pi / m) if m > 1 else math.inf
                for r, m in zip(yaricap, sayi)) < aralik:
            continue
        for m in RING_PHASE_CYCLES:
            if m > K:
                break
            delikler = []
            for k in range(K):
                faz = (k % m) / m * 360.0 / sayi[k]
                for c, of, eg in jetler:
                    delikler.append({
                        'circuit': c['name'], 'n': sayi[k],
                        'd_mm': float(c['d_mm']),
                        'ring_r_mm': yaricap[k] + of,
                        'phase_deg': faz, 'incline_deg': eg,
                        'count_field': c['count_field'],
                        'diameter_field': c['diameter_field']})
            bag, eksen = smallest_ligament(delikler, t)
            cidar = R - yaricap[-1] - dis_uzanim
            olcut = min(bag, cidar)
            if en_iyi is None or olcut > en_iyi['_olcut'] + 1e-9:
                en_iyi = {'_olcut': olcut, 'holes': delikler, 'rings': K,
                          'phase_cycle': m, 'element_rings_mm': yaricap,
                          'ligament_mm': bag, 'pitch_at_ligament_mm': eksen,
                          'element_pitch_mm': adim, 'wall_margin_mm': cidar,
                          'search_limit_hit': K == MAX_ELEMENT_RINGS}
    if en_iyi is None or en_iyi['_olcut'] <= 0.0:
        raise InjectorHeadError(
            'fit_failed',
            f'{n} elements do not fit the {2.0 * R:.4g} mm face with their '
            'published element spacing and jet angle without two orifices '
            f'meeting inside the {t:.4g} mm plate', ['injector_design'])
    del en_iyi['_olcut']
    return en_iyi


# ---------------------------------------------------------------------------
# Tek yol: kısa orifis + arkadan havşa + yakıt galerisi
# ---------------------------------------------------------------------------
def face_plate(md):
    """Sıvı motorun gerçek plakası (``part_injector_plate.size_parts``).

    Döner ``{'part', 'covers', 'checks', 'published'}``. Desen burada yeniden
    KURULMAZ. Plaka boyutlanamıyorsa hesap modülünün kendi gerekçesiyle
    ``InjectorHeadError``."""
    from hrma.analysis import part_injector_plate as pp
    r = pp.size_parts(md, 'liquid', {'parts': []})
    p = next((q for q in r['parts'] if q['id'] == 'L01'), None)
    if p is None:
        n = next(q for q in r['not_modelled'] if q['id'] == 'L01')
        raise InjectorHeadError(n['reason_code'], n['reason'],
                                n.get('fields_looked_for') or ())
    return {'part': p, 'checks': r['checks'],
            'covers': [q for q in r['parts']
                       if q['id'].startswith('L01-cover-')],
            'published': published_plate(md)}
