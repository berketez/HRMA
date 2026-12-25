"""Film soğutma halkası enjektör plakasında (L01; V310/Y3, T3-B04).

Çözüm filmin debisini, delik sayısını ve çapını veriyordu
(``injection_system.film_holes``); plakaya hiçbir delik çizilmiyor ve bu
hiçbir listede yazmıyordu. Plakayı STEP'ten işleyen kişi filmi olmayan bir
enjektör yapardı.

ŞEKİL
-----
Film delikleri yüzden 30° dışa, cidara eğiktir. Yakıtı çevre galerisinden
alırlar; ama galeri tabanı ile sıcak yüz arasında ana yakıt orifislerinin
havşaları durur ve film deliklerinin adedi onların katı değildir: tek tek
delinen uzun kanallar havşalara girerdi. Bu yüzden sıcak yüzün hemen arkasında
kenardan bir **film oluğu** tornalanır (ağzını oda cidarı kapatır, çevre
galerisi gibi)::

    çevre galerisi -> iki yakıt orifisi arasında eksenel besleme deliği
                   -> film oluğu -> eğik film delikleri -> cidar

* **Açı:** 25–35° (NASA SP-8124 §3.5.3, s. 88); ortası 30°.
* **Boy:** film deliği en az 4 çap (ana orifisle aynı kural, SP-8089 s. 85):
  çözümün akış katsayısı bu boyundur.
* **Akış:** besleme deliği keskin giriş 0,5 + çıkış 1,0 hız yükü + sürtünme;
  olukta iki besleme arası yarı yol. Film debisindeki eksilme
  ``FILM_SHORTFALL_MAX``ı aşmayan en kısa oluk ve en küçük delik seçilir.
* **Yer:** en dış eleman halkası, yakıt orifisi oluğa girecekse içeri çekilir
  (``outer_ring_limit``); galeri yine kurulamıyorsa eski yerinde kalır.
* **Dayanım:** besleme delikleri desenin bağ verimine girer. Oluğun hizasında
  eğilmeyi yalnız galeri tabanı ile oluk arasındaki et taşır; orada ankastre
  kenar momentinin tamamı alınır (``RIM_COEFFICIENT``). Oluk dudağı konsoldur.

Sığmazsa film ``L01-film-holes`` adıyla, nedeniyle eksik listesine yazılır.
"""

import itertools
import math

from hrma.analysis.part_manifold import (INTERPROPELLANT_METAL_MM,
                                         is_regenerative)

__all__ = ['add_film_ring', 'lower_to_groove_section', 'write_record', 'publish', 'film_plan',
           'film_records', 'film_volume_mm3']

#: Film deliğinin eksene açısı [°], cidara doğru: SP-8124 §3.5.3 bandı
#: 25–35°.
FILM_ANGLE_DEG = 30.0
FILM_ANGLE_BAND_DEG = (25.0, 35.0)
#: Besleme deliği ile oluğun iç duvarı arası ve deliğin/oluk ağzının plaka
#: kenarına en az eti [mm] (torna ve matkap payı; yerleşim kuralı).
GROOVE_INSET_MM = 0.1
RIM_METAL_MM = 1.0
#: Oluğun bulunduğu kenarda eğilme katsayısı, ``sigma = k q a²/t²``: ankastre
#: kenar momenti ``q a²/8`` (Roark 11.2/10b). Kenarı dönebilen plakada kenarda
#: yalnız teğetsel eğilme kalır (10a, ``3 (1 - nu)/4`` < 0,75): iki kabulün de
#: üst sınırıdır. Ortadaki tepe (ağız kenarı) oluktan uzaktadır.
RIM_COEFFICIENT = 0.75
#: Oluk ile ana yakıt orifisi arası en az et [mm] (aynı yakıt; işleme payı).
SAME_FUEL_METAL_MM = 0.5
#: Oluğun eksenel boyu ve besleme deliği için sıra [mm]: kater eni ve matkap
#: basamağı; üst uçlar arama sınırıdır.
GROOVE_WIDTHS_MM = (1.5, 2.0, 2.5, 3.0, 4.0)
FEED_DIAMETERS_MM = tuple(0.5 * k for k in range(2, 13))
#: İki dış yakıt orifisi arasındaki besleme deliği adedi (sırayla denenir).
FEEDS_PER_GAP = (1, 2, 3)
#: Oluğa kadarki kaybın film debisinden götürebileceği en büyük pay.
FILM_SHORTFALL_MAX = 0.02

_M = 'hrma.analysis.part_injector_film.'
ASSUMED_RULES = {
    'FILM_RING_LAYOUT_RULE': {
        'class': 'layout',
        'constant': (_M + 'RIM_METAL_MM', _M + 'GROOVE_INSET_MM',
                     _M + 'SAME_FUEL_METAL_MM', _M + 'GROOVE_WIDTHS_MM',
                     _M + 'FEED_DIAMETERS_MM', _M + 'FEEDS_PER_GAP',
                     _M + 'FILM_SHORTFALL_MAX'),
        'text': ('assumed: the film holes start from a groove turned into '
                 'the plate rim behind the hot face and closed by the '
                 'chamber wall; axial holes between the outer fuel orifices '
                 'feed it from the rim gallery; the shortest groove and '
                 'smallest feed hole that keep the film flow within 2 % are '
                 'taken'),
        'parts': ('L01',), 'replaced_by': None}}
SP8124 = {
    'text': 'liquid film coolant injected axially should impinge on the '
            'chamber wall at 25 to 35 deg; hole spacing at most 0.3 in, '
            'hole diameter about 0.015 in or more',
    'citation': 'NASA SP-8124 (1977) sec. 3.5.3', 'page': 'p. 88',
    'confidence': 'page_verified'}


JACKET_FUEL_NOTE = (
    'the rim gallery receives the fuel after the cooling jacket, but the film '
    'calculation uses the jacket inlet temperature: the real film starts '
    'warmer than calculated')


class _NoFit(Exception):
    def __init__(self, reason, fields=(), code='fit_failed'):
        super().__init__(reason)
        self.reason, self.fields, self.code = reason, tuple(fields), code


def film_plan(body):
    """Çözümün film delikleri; film yoksa ``None``."""
    f, yol = body.block('injection_system.film_holes')
    return None if f is None else dict(f, field=yol)


def _holes_at(ring, z, bore_mm, counterbore):
    """Ana orifis takımının ``z`` derinliğindeki yarıçapı ve delik çapı."""
    r = ring['ring_r_mm'] + min(z, bore_mm) * math.tan(
        math.radians(ring['incline_deg']))
    return r, ring['d_mm'] * (counterbore if z >= bore_mm else 1.0)


def _nearest(na, ra, fa, nb, rb, fb):
    """İki eşit aralıklı takımın en yakın iki deliğinin uzaklığı [mm]."""
    adim = 360.0 / math.lcm(na, nb)
    fark = abs(math.remainder(fa - fb, adim))
    return math.sqrt(max(0.0, ra * ra + rb * rb - 2.0 * ra * rb
                         * math.cos(math.radians(fark))))


def _flow(film, n_f, d_f, L_f, g, h, R, fuel, mu):
    """Besleme deliği ve oluktan sonra film debisinin eksilen payı."""
    from hrma.analysis.part_injector_gallery import (PASSAGE_LOSS_HEADS,
                                                     _friction)
    m, rho = film['mass_flow_kg_s'], fuel['rho']
    v, q, dp, _Re = _friction(m / n_f, math.pi / 4.0 * (d_f * 1e-3) ** 2,
                              d_f * 1e-3, L_f * 1e-3, rho, mu)
    dp += PASSAGE_LOSS_HEADS * q
    A = g * h * 1e-6
    _v2, q2, dp2, _Re = _friction(
        m / (2 * n_f), A, 2.0 * A / ((g + h) * 1e-3),
        math.pi * (R - g / 2.0) * 1e-3 / n_f, rho, mu)
    pay = (dp + dp2 + q2) / (film['pressure_drop_bar'] * 1e5)
    return (1.0 - math.sqrt(1.0 - pay) if pay < 1.0 else 1.0), v, pay


def _hole_geometry(d, lip, h):
    """Eğik film deliğinin plaka kenarından içeri ölçüleri [mm]: sıcak
    yüzdeki ve oluk tabanındaki daireye uzaklık, oluğun en az derinliği.

    Eğik matkap oluğun yarısına kadar taşar; iç duvara değmez."""
    th = math.radians(FILM_ANGLE_DEG)
    yari, kay = d / 2.0 / math.cos(th), lip * math.tan(th)
    cikis = max(RIM_METAL_MM / 2.0 + yari, d / 2.0 + kay + 1e-3)
    return cikis, cikis + kay, cikis + kay + yari + GROOVE_INSET_MM \
        + 0.5 * h * math.tan(th)


def _first_lip(d):
    """Dudağın dayanımdan önceki boyu: 4 çaplık delik ya da imalat tabanı."""
    from hrma.analysis.part_injector_plate import ORIFICE_MIN_L_OVER_D
    from hrma.engines.liquid_rocket_engine import \
        WALL_THICKNESS_MANUFACTURING_MIN_M
    return max(ORIFICE_MIN_L_OVER_D * d * math.cos(math.radians(
        FILM_ANGLE_DEG)), WALL_THICKNESS_MANUFACTURING_MIN_M * 1e3)


def outer_ring_limit(body, member, R):
    """En dış eleman halkasının merkezi en çok nerede olabilir ki yakıt
    orifisi film oluğuna girmesin [mm]; film yoksa sonsuz."""
    film = film_plan(body)
    if film is None or film.get('status') != 'ok':
        return math.inf
    d, h = float(film['diameter_mm']), GROOVE_WIDTHS_MM[0]
    lip = _first_lip(d)
    g = math.ceil(10.0 * _hole_geometry(d, lip, h)[2]) / 10.0
    return min(R - g - SAME_FUEL_METAL_MM - kac - d_o / 2.0 / math.cos(
        math.radians(eg)) - (lip + h) * math.tan(math.radians(eg))
        for ad, kac, eg, d_o in member if ad == 'fuel')


def _fit(film, y, R, fuel, cases):
    """Oluk, besleme ve film deliklerinin ölçüleri; sığmazsa ``_NoFit``."""
    from hrma.analysis.part_injector_gallery import cover_required_mm
    from hrma.analysis.part_injector_plate import (COUNTERBORE_RATIO,
                                                   _required_mm)
    from hrma.engines.injector_design import INJECTOR_PLATE_MIN_LIGAMENT
    n, d = int(film['count']), float(film['diameter_mm'])
    th = math.radians(FILM_ANGLE_DEG)
    layer, bore = y['layer_mm'], y['bore_axial_mm']
    dis = max((h for h in y['rings'] if h['circuit'] == 'fuel'),
              key=lambda h: h['ring_r_mm'])
    a0 = y['grooves'][0][0]
    neden = 'no groove and feed hole fit between the outer fuel orifices ' \
        'and the plate rim'
    for h, kat in itertools.product(GROOVE_WIDTHS_MM, FEEDS_PER_GAP):
        # Besleme takımı yakıt orifislerine göre hep yarım adım kaçıktır.
        n_f = kat * dis['n']
        faz = dis['phase_deg'] + 180.0 / n_f
        for D in FEED_DIAMETERS_MM:
            # Dudak: orifis boyu, imalat tabanı ve konsol dayanımı.
            lip = _first_lip(d)
            for _ in range(8):
                e_c, e_s, g_f = _hole_geometry(d, lip, h)
                r_e, r_s = R - e_c, R - e_s
                g = math.ceil(10.0 * max(
                    D + GROOVE_INSET_MM + RIM_METAL_MM, g_f) - 1e-9) / 10.0
                eta_o = 1.0 - d / math.cos(th) * n / (2.0 * math.pi * r_s)
                gerek = max(cover_required_mm(4.0 * q / eta_o, g, s / sf)
                            for q, s, sf, _T in cases.values())
                if gerek <= lip * (1.0 + 1e-12):
                    break
                lip = math.ceil(10.0 * gerek) / 10.0
            # Besleme deliği hem galerinin tabanına hem oluğa bütünüyle açılır.
            r_f = max(a0, R - g) + GROOVE_INSET_MM + D / 2.0
            if r_f + D / 2.0 > R - RIM_METAL_MM + 1e-9:
                neden = (f'the rim gallery ({R - a0:.1f} mm wide) is too '
                         'narrow for feed holes that carry the film flow')
                continue
            # Bağlar: besleme deliği ⟷ ana orifisler, bütün derinlikte.
            eta_f, metal_f, metal_o = 1.0, math.inf, math.inf
            sira = [bore * i / 16.0 for i in range(17)]
            for z in [q for q in sira if q >= lip] + [bore]:
                for q in y['rings']:
                    r, dq = _holes_at(q, z, bore, COUNTERBORE_RATIO)
                    p = _nearest(n_f, r_f, faz, q['n'], r, q['phase_deg'])
                    eta_f = min(eta_f, 1.0 - (D + dq) / (2.0 * p))
                    m = p - (D + dq) / 2.0
                    if z <= lip + h:            # oluk dönel boşluktur
                        m = min(m, R - g - r - dq / 2.0 / math.cos(
                            math.radians(q['incline_deg'])))
                    if q['circuit'] == 'fuel':
                        metal_f = min(metal_f, m)
                    else:
                        metal_o = min(metal_o, m)
            eta_f = min(eta_f, 1.0 - D * n_f / (2.0 * math.pi * r_f))
            if metal_f < SAME_FUEL_METAL_MM or \
                    metal_o < INTERPROPELLANT_METAL_MM or \
                    eta_f <= INJECTOR_PLATE_MIN_LIGAMENT:
                neden = (f'the feed groove and holes would leave {metal_f:.2f}'
                         f' mm to the fuel orifices (at least '
                         f'{SAME_FUEL_METAL_MM:g} mm) and {metal_o:.2f} mm '
                         'to the oxidizer orifices (at least '
                         f'{INTERPROPELLANT_METAL_MM:g} mm)')
                continue
            hal = {ad: _required_mm(q, R, RIM_COEFFICIENT, eta_f, s, sf)
                   for ad, (q, s, sf, _T) in cases.items()}
            kenar_eti = max(hal.values())
            taban = layer + kenar_eti + h + lip
            eksik, v, pay = _flow(film, n_f, D, taban - layer - h - lip, g, h,
                                  R, fuel, y['viscosity_Pa_s'])
            if eksik > FILM_SHORTFALL_MAX:
                neden = (f'the widest feed holes lose {100 * eksik:.3g} % of '
                         'the film flow (limit '
                         f'{100 * FILM_SHORTFALL_MAX:g} %)')
                continue
            return {
                'count': n, 'diameter_mm': d, 'angle_deg': FILM_ANGLE_DEG,
                'exit_radius_mm': r_e, 'groove_radius_mm': r_s,
                'lip_mm': lip, 'lip_required_mm': gerek,
                'length_mm': lip / math.cos(th), 'groove_depth_mm': g,
                'groove_width_mm': h, 'feed_count': n_f, 'feed_d_mm': D,
                'feed_radius_mm': r_f, 'feed_phase_deg': faz,
                'feed_velocity_m_s': v, 'loss_fraction': pay,
                'flow_shortfall': eksik, 'feed_ligament_efficiency': eta_f,
                'hole_ligament_efficiency': eta_o,
                'edge_required_mm': kenar_eti, 'edge_required_by_case': hal,
                'floor_mm': taban,
                'metal_to_fuel_mm': metal_f, 'metal_to_oxidizer_mm': metal_o,
                'pitch_mm': 2.0 * math.pi * r_e / n}
    raise _NoFit(neden, ['injection_system.number_of_elements',
                         'chamber_diameter'])


def add_film_ring(body, y, R, eta, taban, fuel, cases, user_t):
    """Filmi galerili desene ekler (``y`` yerinde değişir).

    Döner ``(bağ verimi, geometrik taban)``: besleme delikleri verimi
    düşürebilir, oluk plakaya boy ister. Film yoksa ikisi de aynen döner."""
    film = film_plan(body)
    if film is None or y is None:
        return eta, taban
    try:
        if film.get('status') != 'ok':
            raise _NoFit(str(film.get('reason') or 'the film holes are not '
                             'solved'), [film['field']], 'field_missing')
        if 'grooves' not in y:
            raise _NoFit(
                'the plate has no fuel gallery at its rim, so nothing can '
                'feed the film holes', ['injection_system.'
                                        'number_of_elements'])
        f = _fit(film, y, R, fuel, cases)
        if user_t is not None and user_t < f['floor_mm']:
            raise _NoFit(
                f'the entered plate thickness ({user_t:g} mm) leaves no room '
                f"for the film groove; it needs {f['floor_mm']:.1f} mm",
                ['injector_design.plate_thickness_mm'])
    except _NoFit as e:
        y['film_missing'] = {'reason': e.reason, 'fields': e.fields,
                             'code': e.code}
        return eta, taban
    y['film'] = f
    y['efficiency'] = min(eta, f['feed_ligament_efficiency'])
    return y['efficiency'], max(taban, f['floor_mm'])


def lower_to_groove_section(cases, y, solid_mm):
    """Yük durumlarının emniyetini oluk kesitininkine indirir.

    ``solid_mm``: galeri katmanının altındaki dolu et. Oluğun hizasında onun
    oluk ve dudak kadarı eğilme taşımaz; emniyet iki kesitin küçüğüdür."""
    f = (y or {}).get('film')
    if f is None:
        return
    bos = f['groove_width_mm'] + f['lip_mm']
    for ad, v in cases.items():
        gerek = f['edge_required_by_case'][ad]
        v['groove_section_safety_factor'] = v['target'] * (
            max(solid_mm - bos, 0.0) / gerek) ** 2
        v['safety_factor'] = min(v['safety_factor'],
                                 v['groove_section_safety_factor'])
        v['required_mm'] = max(v['required_mm'], gerek + bos)
        v['ok'] = v['safety_factor'] >= v['target'] * (1.0 - 1e-9)


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
def groove_profile(t, R, y):
    """Plaka kesitinin kenarındaki film oluğu: ``(noktalar, etiketler)``;
    film yoksa boş. Sıra sıcak yüzden arkaya doğrudur."""
    f = y.get('film')
    if f is None:
        return [], []
    x1 = t - f['lip_mm']
    x0, r = x1 - f['groove_width_mm'], R - f['groove_depth_mm']
    return ([(x1, R), (x1, r), (x0, r), (x0, R)],
            [('INNER_PRESSURE',)] * 3 + [('MATING_L05',)])


def film_records(y, t):
    """Film ve besleme deliklerinin kayıtları (plakanın ``holes`` biçimi).

    ``circuit: bore``: arkadan havşa kuralı ve çekirdek akışın halkaları
    bunları görmez; ne oldukları ``purpose``tadır."""
    f = y.get('film')
    if f is None:
        return []
    x1 = t - f['lip_mm']
    x0 = x1 - f['groove_width_mm']
    return [
        {'circuit': 'bore', 'purpose': 'film_cooling_hole', 'n': f['count'],
         'd_mm': f['diameter_mm'], 'ring_r_mm': f['exit_radius_mm'],
         'phase_deg': 0.0, 'incline_deg': -f['angle_deg'], 'x_mm': t,
         'depth': f['lip_mm'], 'direction': '-x'},
        {'circuit': 'bore', 'purpose': 'film_feed_passage',
         'n': f['feed_count'], 'd_mm': f['feed_d_mm'],
         'ring_r_mm': f['feed_radius_mm'], 'phase_deg': f['feed_phase_deg'],
         'incline_deg': 0.0, 'x_mm': x0, 'depth': x0 - y['layer_mm'],
         'direction': '-x'}]


def film_volume_mm3(k):
    """Film oluğu ve deliklerinin plakadan aldığı metal [mm³]."""
    y = k['gallery'] or {}
    f = y.get('film')
    if f is None:
        return 0.0
    R, t = k['bore_mm'] / 2.0, k['thickness_mm']
    besleme = t - f['lip_mm'] - f['groove_width_mm'] - y['layer_mm']
    return math.pi * (R ** 2 - (R - f['groove_depth_mm']) ** 2) \
        * f['groove_width_mm'] + math.pi / 4.0 * (
            f['count'] * f['diameter_mm'] ** 2 * f['length_mm']
            + f['feed_count'] * f['feed_d_mm'] ** 2 * besleme)


def _missing(body, k):
    """Film istenip çizilmediyse nedeni; film yoksa ya da çizildiyse
    ``None``."""
    film = film_plan(body)
    y = k['layout'] or {}
    if film is None or 'film' in y:
        return None
    return y.get('film_missing') or {
        'reason': f"the film ring is not laid out for {k['element_type']} "
                  'injectors', 'fields': ('injector_type',),
        'code': 'calc_not_available'}


def write_record(ps, k, rec):
    """Ölçüler, denetim ve (çizilemediyse) adlı eksik parça."""
    eksik = _missing(ps.b, k)
    if eksik is not None:
        skip_film(ps, eksik['reason'], eksik['fields'], eksik['code'])
        return
    f = (k['layout'] or {}).get('film')
    if f is None:
        return
    kid = ps._cite('sp8124_film', SP8124)
    rec['kunye_ids'].append(kid)
    kural = ('FILM_RING_LAYOUT_RULE', ASSUMED_RULES)
    alan = 'injection_system.film_holes'
    rec['dims'].update({
        'film_hole_count': ps.field(f['count'], f'{alan}.count', unit='1'),
        'film_hole_diameter_mm': ps.field(f['diameter_mm'],
                                          f'{alan}.diameter_mm'),
        'film_groove_width_mm': ps.rule(f['groove_width_mm'], *kural),
        'film_groove_depth_mm': ps.rule(f['groove_depth_mm'], *kural),
        'film_groove_lip_mm': ps.rule(f['lip_mm'], *kural, basis=(
            f"at least 4 hole diameters along the hole; the rim lip needs "
            f"{f['lip_required_mm']:.3g} mm")),
        'film_feed_diameter_mm': ps.rule(f['feed_d_mm'], *kural)})
    for h in rec['geometry']['holes']:
        if str(h.get('purpose')).startswith('film_'):
            h['ring_source'] = {'kind': 'assumed', 'rule': kural[0],
                                'kunye_id': f'rule:{kural[0]}'}
    rec['declared'].append(
        'film holes: count and diameter from the engine solution; they start '
        'from a groove at the plate rim that the chamber wall closes')
    if is_regenerative(ps.b):
        # Marş filmi ceketin GİRİŞ sıcaklığında sayar (``_film_march_spec``);
        # galeriye gelen yakıt ceketten geçmiştir.
        rec['declared'].append(JACKET_FUEL_NOTE)
    ps.check('L01_film_holes', True, drawn=f['count'],
             requested=int(film_plan(ps.b)['count']),
             **{a: v for a, v in f.items() if a != 'count'},
             flow_shortfall_limit=FILM_SHORTFALL_MAX,
             angle_band_deg=list(FILM_ANGLE_BAND_DEG),
             warmer_than_calculated=is_regenerative(ps.b),
             source='NASA SP-8124 (1977) sec. 3.5.3, p. 88')


def skip_film(ps, reason, fields, code):
    """``L01-film-holes``: çizilmeyen film delikleri, nedeniyle."""
    ps.skip('L01', code, 'film cooling holes: ' + reason
            + '. The solution counts on the film at the wall; without these '
            'holes the plate gives none', fields, suffix='-film-holes',
            name='film_cooling_holes')
    ps.check('L01_film_holes', False, drawn=0, reason=reason)


def plate_not_drawn(ps):
    """Plaka hiç çizilemediyse film delikleri de adıyla eksiktir."""
    if film_plan(ps.b) is not None:
        skip_film(ps, 'the injector plate itself is not drawn',
                  ['injection_system.number_of_elements'], 'fit_failed')


def publish(body, k, out):
    """Yayım bloğuna film: çizilen adet ya da neden. Film yoksa blok
    değişmez."""
    if film_plan(body) is None:
        return out
    f, eksik = (k['layout'] or {}).get('film'), _missing(body, k)
    out['film_holes'] = {
        'status': 'not_drawn', 'drawn': 0, 'reason': eksik['reason'],
        'missing_fields': list(eksik['fields'])} if f is None else dict(
            f, status='drawn', drawn=f['count'])
    return out
