"""Oksitleyici kubbesi (H04, L02) ve yakıt halka manifoldu (L03) hesabı.

V308 / PARÇA-KAFA (22 Ara 2026). Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md``
§2.3 (parça kaydı), §2.5 (D1-D6), §3.1 (enjektör kafası + dom). Kanıt:
``docs/scofield/raw/OH/V308/parca-kafa/``.

Bu dosya KAFA kulvarının ortak çekirdeğini de taşır (``Body``, ``PartSet``,
malzeme ve yük çözümü, ağız güçlendirmesi); ``part_injector_plate``,
``part_inlets``, ``part_cooling_jacket`` ve ``part_igniter`` buradan ithal eder.

Fizik
-----
* **Manifold basıncı** ``P_m = P_c + dP_inj`` (NASA SP-125 Denk. 4-44, s. 129).
* **Hidrolik koç:** vana hızla açılırsa boş manifoldda ``P_m = 4 P_p``
  (SP-125 Denk. 4-45, ampirik; ``P_p`` = vana açılırken itici basıncı). Geçici
  yük: akmaya SF >= 1 istenir, hedef SF ile çarpılmaz.
* **Kubbe:** 2:1 elipsoidal başlık, ASME VIII-1 UG-32(d); bağıntı kopyalanmaz,
  ``pressure_vessel.PressureVesselAnalyzer._head_thicknesses`` çağrılır.
* **Kubbe içi hız** <= 10 ft/s (SP-8089 §3.1.3.3, s. 88): girişten yayılan radyal
  akış ``v = mdot_ağız / (rho 2 pi r_ağız h)``. Aşılırsa kubbenin altına silindirik
  etek eklenir (yükseklik hesaptan).
* **Halka manifold (torus):** ince cidarlı torusun meridyen zar gerilmesi iç
  ekvatorda en büyüktür: ``sigma = P b (2a - b) / (2 t (a - b))`` (kuvvet dengesi;
  türetim kanıt dizininde ``turetim.py``). ``b`` dış yarıçap alınır (Barlow
  biçimi, çözücünün dış kabuk hesabıyla aynı temkinli seçim).
* **Ağız güçlendirmesi:** ASME VIII-1 UG-37 alan yerine koyma (aynı malzeme,
  kaynak alanı sayılmaz: temkinli).

Eksik girdi hata değildir: parça ``not_modelled`` listesine eksik alanın ADIYLA
girer. Kullanıcıya görünen metinler İngilizcedir; yorumlar Türkçedir.
"""

import bisect
import functools
import math

__all__ = ['size_parts', 'design_head', 'design_ring', 'Body', 'PartSet']

# ---------------------------------------------------------------------------
# Künyeler — TEK SÖZLÜK (KAFA kulvarının bütün modülleri)
# ---------------------------------------------------------------------------
#: ``confidence``: ``page_verified`` = yerel metinde sayfasıyla okundu;
#: ``source_not_verified`` = yerel kopya yok, bağıntı standart bilgidir.
CITATIONS = {
    'sp125_4_44': {
        'text': 'manifold pressure load P_m = (P_c)_i + injector pressure drop',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Eq. 4-44',
        'page': 'p. 129', 'confidence': 'page_verified'},
    'sp125_4_45': {
        'text': 'start hydraulic ram estimated empirically as P_m = 4 P_p, '
                'P_p = propellant pressure at the time of valve opening',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Eq. 4-45',
        'page': 'p. 129', 'confidence': 'page_verified'},
    'sp8089_dome': {
        'text': 'keep propellant inlet velocities to the dome and velocities '
                'in the dome low (<= 10 ft/s)',
        'citation': 'NASA SP-8089 (1976) sec. 3.1.3.3',
        'page': 'p. 88', 'confidence': 'page_verified'},
    'sp8089_ring': {
        'text': 'ring manifold: maintain low velocities; feed regenerative '
                'coolant passage flow directly into the ring manifold',
        'citation': 'NASA SP-8089 (1976) sec. 3.1.3.4',
        'page': 'p. 89', 'confidence': 'page_verified'},
    'sp8089_upstream': {
        'text': 'keep the pressure drop within the injector upstream of the '
                'orifices below about 25 % of the orifice pressure drop',
        'citation': 'NASA SP-8089 (1976) sec. 3.1.3.6',
        'page': 'p. 90', 'confidence': 'page_verified'},
    'sp8089_ld': {
        'text': 'keep the orifice L/d at 4 or more so that the orifice '
                'flows full',
        'citation': 'NASA SP-8089 (1976) sec. 3.1.2.2',
        'page': 'p. 85', 'confidence': 'page_verified'},
    'sp8089_seal': {
        'text': 'maintain at least 0.100 in. of parent metal between '
                'propellants in the finished injector',
        'citation': 'NASA SP-8089 (1976) sec. 3.2.2.5',
        'page': 'p. 98', 'confidence': 'page_verified'},
    'sp8089_body': {
        'text': 'injector body: corrosion-resistant steel, aluminum, copper '
                'or nickel alloys; heat-treated 4130 steel may be used for '
                'liquid-oxygen service',
        'citation': 'NASA SP-8089 (1976) sec. 3.2.1.1',
        'page': 'p. 91', 'confidence': 'page_verified'},
    'sp8089_taper': {
        'text': 'a tapered passage is effective only up to a total taper '
                'angle of about 15 deg; the stream separates above it',
        'citation': 'NASA SP-8089 (1976) sec. 2.1.3.2 and 3.1.3.2',
        'page': 'p. 48, 88', 'confidence': 'page_verified'},
    'sp8087_manifold': {
        'text': 'an annular (toroidal) inlet manifold is recommended for '
                'fluid-cooled chambers; the outlet manifold is integral with '
                'the forward flange and feeds the injector',
        'citation': 'NASA SP-8087 (1972) sec. 2.1.2 and 3.1.2.1',
        'page': 'p. 19-20, 62-63', 'confidence': 'page_verified'},
    'sp125_shell': {
        'text': 'the outer shell of a coaxial-shell chamber carries only the '
                'hoop stress induced by the coolant pressure',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Coaxial Shell design',
        'page': 'p. 109', 'confidence': 'page_verified'},
    'sp125_asi': {
        'text': 'about one-half percent of the main propellant flow has been '
                'found adequate for augmented spark igniters; the igniter is '
                'made of 4130 steel, sits at the injector end and keeps '
                'operating through main stage',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Augmented Spark '
                    'Igniters', 'page': 'p. 140',
        'confidence': 'page_verified'},
    'sp8051_volume': {
        'text': 'charge sized to raise the motor free volume, taken as a '
                'closed vessel, to the ignition pressure',
        'citation': 'NASA SP-8051 (1971) sec. 3.2.1.1.3',
        'page': 'p. 60', 'confidence': 'page_verified'},
    'sp8051_basket': {
        'text': 'small-pellet igniter chamber: pressure usually below 250 '
                'psi, vent area at least 40 % of the basket area, perforated '
                'steel recommended',
        'citation': 'NASA SP-8051 (1971) sec. 3.3.2.2.1.1',
        'page': 'p. 76', 'confidence': 'page_verified'},
    'sp8051_adapter': {
        'text': 'the igniter adapter in the motor case withstands the motor '
                'operating pressure; high-strength steel such as 4130 is the '
                'most desirable material; threaded closures are common for '
                'small and medium igniters, sealed with an O-ring',
        'citation': 'NASA SP-8051 (1971) sec. 2.3.2.1 and 3.3.2.1',
        'page': 'p. 38, 74-75', 'confidence': 'page_verified'},
    'sp8123_wall': {
        'text': 'line wall from thin-shell theory at the maximum operating '
                'pressure; minimum factors 1.1 on yield and 1.5 on ultimate '
                'for pressure loading',
        'citation': 'NASA SP-8123 (1977) sec. 2.1.2.2',
        'page': 'p. 23', 'confidence': 'page_verified'},
    'sp8109_ti': {
        'text': 'titanium should not be used for service with liquid oxygen',
        'citation': 'NASA SP-8109 (1973)', 'page': None,
        'confidence': 'page_not_recorded'},
    'asme_ug32d': {
        'text': '2:1 ellipsoidal head t = P D / (2 S E - 0.2 P)',
        'citation': 'ASME BPVC VIII-1 UG-32(d) '
                    '(pressure_vessel.PressureVesselAnalyzer)',
        'page': None, 'confidence': 'source_not_verified'},
    'asme_ug37': {
        'text': 'opening reinforcement by area replacement: d t_r <= excess '
                'shell area + excess nozzle area',
        'citation': 'ASME BPVC VIII-1 UG-37', 'page': None,
        'confidence': 'source_not_verified'},
    'asme_ug39': {
        'text': 'a flat head with a single central opening not larger than '
                'half its diameter: use 2C in place of C (thickness x '
                'sqrt(2)) or replace the area',
        'citation': 'ASME BPVC VIII-1 UG-39', 'page': None,
        'confidence': 'source_not_verified'},
    'torus_membrane': {
        'text': 'thin torus meridional membrane stress at the inner equator '
                'sigma = P b (2a - b) / (2 t (a - b)), from axial force '
                'balance (derived in the evidence folder; same form as Roark '
                'Table 13.1)',
        'citation': 'force balance; Roark Table 13.1', 'page': None,
        'confidence': 'derived'},
    'roark_plate': {
        'text': 'clamped circular plate under uniform pressure (Roark Table '
                '11.2 case 10b); a central opening is solved with the '
                'axisymmetric plate equation, free inner edge',
        'citation': 'Roark Table 11.2 case 10b '
                    '(injector_design.injector_plate_structural)',
        'page': None, 'confidence': 'derived'},
    'pg52': {
        'text': 'ligament efficiency (p - d) / p of the smallest pitch found '
                'in the actual hole pattern',
        'citation': 'ASME BPVC I PG-52', 'page': None,
        'confidence': 'source_not_verified'},
    'nasa5012c': {
        'text': 'ultimate factor 1.5 on pressure for liquid engine hardware',
        'citation': 'NASA-STD-5012C Table 1 '
                    '(pressure_vessel.CODE_PRESSURE_FACTORS)',
        'page': 'p. 19', 'confidence': 'as_cited_in_code'},
    'scott_packing': {
        'text': 'random loose packing of equal spheres fills 0.60 of the '
                'volume (dense packing 0.64)',
        'citation': 'G. D. Scott, Nature 188 (1960) 908', 'page': 'p. 908',
        'confidence': 'secondary_sources_agree'},
    'thread_shear': {
        'text': 'thread shear area taken as 0.5 pi d_2 L_e (the usual nut '
                'estimate is 0.75 pi d L_e, so this is conservative)',
        'citation': 'FED-STD-H28 / Shigley Ch. 8 practice', 'page': None,
        'confidence': 'source_not_verified'},
    'iso261': {
        'text': 'ISO metric thread, fine pitch 1.5 mm series',
        'citation': 'ISO 261', 'page': None,
        'confidence': 'source_not_verified'},
    'std_plate': {
        'text': 'next standard plate of the HRMA chamber wall table '
                '(STANDARD_WALL_THICKNESS_MM) at or above the requirement',
        'citation': 'liquid_rocket_engine._next_standard_plate_m',
        'page': None, 'confidence': 'code_table'},
}

# ---------------------------------------------------------------------------
# Tasarım sabitleri (tek yer; kaynak satırı CITATIONS'ta)
# ---------------------------------------------------------------------------
#: Kubbe ağzı ve kubbe içi hız sınırı [m/s] = 10 ft/s (SP-8089 s. 88).
DOME_VELOCITY_LIMIT_M_S = 10.0 * 0.3048
#: Vana açılışında manifold basıncı çarpanı (SP-125 Denk. 4-45).
START_RAM_FACTOR = 4.0
#: Koç durumunda akmaya istenen en küçük SF: kalıcı şekil değişimi olmasın.
START_RAM_MIN_YIELD_SF = 1.0
#: UG-37(a): 2:1 elipsoidal başlıkta merkez bölge ağızları için eşdeğer küre
#: yarıçapı = 0,90 D; merkez bölge = D'nin %80'i çaplı daire.
UG37_SPHERE_K1 = 0.90
UG37_CENTRE_ZONE_FRACTION = 0.80
#: Orifis öncesi kayıp payının üst sınırı (SP-8089 s. 90).
UPSTREAM_LOSS_FRACTION_MAX = 0.25
#: İticiler arası en az ana metal [mm] = 0,100 in (SP-8089 s. 98).
INTERPROPELLANT_METAL_MM = 0.100 * 25.4
#: Eğri yüzey örneklemesi: yay başına nokta sayısı (K10 ölçütü sınar).
ARC_SAMPLES = 64

# --- Yerleşim / şekil kuralları (``assumed``; kalınlık DEĞİL) ---------------
#: Halka manifoldun kamaraya açılan ağzının yarı açısı [derece].
RING_OPENING_HALF_ANGLE_DEG = 45.0
#: Kanal penceresi eksenel boyu = oran x kanal yüksekliği.
CHANNEL_WINDOW_LENGTH_RATIO = 2.0
#: Yakıt besleme deliklerinin plaka çevresinde kapladığı en büyük pay.
FEED_PASSAGE_RIM_FRACTION = 0.5
#: Halkanın ön ucunun plaka arka yüzünden (x = 0) uzaklığı [mm].
RING_FRONT_OFFSET_MM = 0.0
#: Kubbe üstündeki eksenden kaçık ağızların bağ payı (ağız çapına oran).
PORT_EDGE_GAP_RATIO = 0.25

#: ``motor_assembly.ASSUMED_RULES`` tablosuna eklenecek satırlar (birleştirme
#: kartı ekler; biçim aynıdır, sayı ``constant`` yolundan okunur).
ASSUMED_RULES = {
    'RING_MANIFOLD_OPENING_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_manifold.RING_OPENING_HALF_ANGLE_DEG',
        'text': ('assumed: ring manifold open toward the chamber over a half '
                 'angle of 45 deg; the flow area is that of the remaining '
                 'circular segment, solved from the velocity limit'),
        'parts': ('L03', 'L08'), 'replaced_by': None},
    'RING_MANIFOLD_POSITION_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_manifold.RING_FRONT_OFFSET_MM',
        'text': ('assumed: ring manifold starts at the injector plate back '
                 'face, or behind the head flange when that part is in '
                 'the context'),
        'parts': ('L03',), 'replaced_by': None},
    'DOME_PORT_POSITION_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_manifold.PORT_EDGE_GAP_RATIO',
        'text': ('assumed: one oxidizer inlet sits on the dome axis; several '
                 'inlets, or an igniter on the axis, move them to a common '
                 'circle with a gap of 0.25 port diameters'),
        'parts': ('L02', 'H04', 'L04', 'H05'), 'replaced_by': None},
}


# ---------------------------------------------------------------------------
# Gövde okuma
# ---------------------------------------------------------------------------
class Body:
    """Motor sonucunu gövdeye göreli yollarla okur (kök, ``motor_geometry``).

    Hibrit yanıtta motor ``motor`` anahtarı altındadır; ikisi de kabul edilir.
    Sayı kapısı ``motor_assembly``in merkezî kapısıdır (NaN, sonsuz, bool,
    metin sayı sayılmaz).
    """

    def __init__(self, motor_data, motor_type, context=None):
        from hrma.export import motor_assembly
        self.ma = motor_assembly
        self.motor_type = str(motor_type).strip().lower() \
            if isinstance(motor_type, str) else motor_type
        if self.motor_type not in motor_assembly.PART_CATALOG:
            raise motor_assembly.AssemblyPlanError(
                f'motor_type must be one of '
                f'{sorted(motor_assembly.PART_CATALOG)}')
        md = motor_data if isinstance(motor_data, dict) else {}
        if self.motor_type == 'hybrid' and isinstance(md.get('motor'), dict):
            ic = dict(md['motor'])
            if isinstance(md.get('injector'), dict):
                ic.setdefault('injector', md['injector'])
            md = ic
        # Sözlük olması gereken blok sözlük değilse yok sayılır (alan eksik).
        self.md = {k: v for k, v in md.items() if isinstance(v, dict) or
                   k not in ('structural_analysis', 'motor_geometry')}
        self.context = context_records(context)
        self._memo = {}

    def num(self, *paths):
        """İlk pozitif sonlu alan: ``(değer, tam yol)`` ya da ``(None, None)``."""
        return self.ma._ilk_alan(self.md, paths)

    def text(self, *paths):
        for kok in self.ma.FIELD_ROOTS:
            d = self.md if not kok else self.md.get(kok)
            if not isinstance(d, dict):
                continue
            for y in paths:
                var, v = self.ma._yol(d, y)
                if var and isinstance(v, str) and v.strip():
                    return v.strip(), (f'{kok}.{y}' if kok else y)
        return None, None

    def block(self, *paths):
        """İlk sözlük blok: ``(blok, yol)``."""
        for kok in self.ma.FIELD_ROOTS:
            d = self.md if not kok else self.md.get(kok)
            if not isinstance(d, dict):
                continue
            for y in paths:
                var, v = self.ma._yol(d, y)
                if var and isinstance(v, dict):
                    return v, (f'{kok}.{y}' if kok else y)
        return None, None

    def length_mm(self, key):
        """``(mm, {'field','raw','unit'})``; birim kuralı planınkiyle aynı."""
        return self.ma._uzunluk_mm(self.md, key)


def per_body(fn):
    """Tasarım fonksiyonunu gövde başına BİR kez koşar (``Missing`` dahil).

    Kubbe, plaka ve ateşleyici birbirini okur; aynı gövdede aynı sayı yeniden
    hesaplanmaz. Dönen sözlük değiştirilmez."""
    @functools.wraps(fn)
    def sarili(body):
        if fn not in body._memo:
            try:
                body._memo[fn] = (fn(body), None)
            except Missing as e:
                body._memo[fn] = (None, e)
        deger, hata = body._memo[fn]
        if hata is not None:
            raise hata
        return deger
    return sarili


def context_records(context):
    """``context``i ``{kimlik: kayıt}`` biçimine getirir.

    Kabul: ``None``, ``{'parts': [...]}``, ``[kayıt, ...]`` ya da doğrudan
    ``{kimlik: kayıt}``. Tanınmayan biçim boş sayılır (yüz bugünkü plandan).
    """
    if isinstance(context, dict):
        ham = context['parts'] if isinstance(context.get('parts'), (
            list, tuple)) else list(context.values())
    elif isinstance(context, (list, tuple)):
        ham = context
    else:
        return {}
    return {p['id']: p for p in ham if isinstance(p, dict)
            and isinstance(p.get('id'), str) and isinstance(
                p.get('bbox_mm'), dict)}


# ---------------------------------------------------------------------------
# Kayıt toplayıcı
# ---------------------------------------------------------------------------
class PartSet:
    """B1 §2.3 kayıtlarını, çizilmeyenleri, denetimleri ve künyeleri toplar."""

    def __init__(self, body, module):
        self.b = body
        self.module = module
        self.parts, self.not_modelled, self.checks = [], [], {}
        self._used = {}
        self._cat = {k[0]: k for k in
                     body.ma.PART_CATALOG[body.motor_type]}

    # -- ölçü kayıtları -----------------------------------------------------
    def _cite(self, kid, rec):
        self._used.setdefault(kid, rec)
        return kid

    def calc(self, value, function, cite, basis, inputs=None):
        """Bu kulvarın hesapladığı ölçü (``solver``; fonksiyon adıyla)."""
        c = CITATIONS[cite]
        src = {'kind': 'solver',
               'function': f'{self.module}.{function}' if '.' not in function
               else function,
               'basis': f"{basis} [{c['citation']}"
                        + (f", {c['page']}]" if c['page'] else ']'),
               'kunye_id': self._cite(cite, c), 'load_bearing': True}
        if inputs:
            src['inputs'] = inputs
        return {'value': float(value), 'source': src}

    def field(self, value, path, kind='solver', raw=None, unit='mm',
              basis=None):
        """Yanıtta yayımlanan ölçü. ``raw``/``unit`` D6 çevrimi içindir."""
        kid = f'{kind}:{path}'
        self._cite(kid, {'text': f'response field {path}', 'citation': path,
                         'page': None, 'confidence': 'published_field'})
        src = {'kind': kind, 'field': path,
               'raw': float(value if raw is None else raw), 'raw_unit': unit,
               'kunye_id': kid}
        if basis:
            src['basis'] = basis
        return {'value': float(value), 'source': src}

    def rule(self, value, rule, table, basis=None):
        """Yerleşim / şekil kuralı (``assumed``); kalınlıkta KULLANILMAZ."""
        kid = f'rule:{rule}'
        self._cite(kid, {'text': table[rule]['text'],
                         'citation': table[rule]['constant'], 'page': None,
                         'confidence': 'declared_rule'})
        src = {'kind': 'assumed', 'rule': rule, 'kunye_id': kid}
        if basis:
            src['basis'] = basis
        return {'value': float(value), 'source': src}

    def standard(self, value, table, cite, selected_by):
        """Hesapla seçilen standart parçanın tablo ölçüsü."""
        self._cite(cite, CITATIONS[cite])
        return {'value': float(value), 'source': {
            'kind': 'standard', 'table': table, 'standard':
                CITATIONS[cite]['citation'],
            'selected_by': f'{self.module}.{selected_by}', 'kunye_id': cite}}

    # -- parçalar -----------------------------------------------------------
    def part(self, pid, profile, dims, material, *, suffix='', name=None,
             tags=None, declared=(), kind='revolve', placement=None,
             features=None, curve=None, safety=None, cites=(), **extra):
        """Bir parça kaydı kurar. ``suffix`` ör. ``'-ox-1'``."""
        ma = self.b.ma
        _i, ad, grup, rol, sinif = self._cat[pid]
        prof = [[float(x), float(r)] for x, r in ma._kapali_degil(profile)]
        geo = {'kind': kind, 'profile_axes': list(ma.PROFILE_AXES),
               'profile_rz_mm': prof}
        if curve:
            # Gerçek eğri kenarlar; ``profile_rz_mm`` kesit çokgenidir
            # (girişim, hacim ve temas OCC'siz ondan okunur).
            geo['kind'] = 'revolve_curve'
            geo['segments'] = [{'type': c['type'], 'points': [
                [float(x), float(r)] for x, r in c['points']]}
                for c in curve]
            tags = [c.get('tags', ()) for c in curve]
            # Kesit çokgeni kenarların kendisinden okunur (plan kuralı).
            prof = geo['profile_rz_mm'] = ma.section_polygon(geo['segments'])[0]
        geo['edge_tags'] = [sorted(t) for t in (tags or [()] * len(prof))]
        if placement:
            geo['placement'] = placement
        if features:
            geo['features'] = features
        rec = {'id': pid + suffix, 'catalog_id': pid, 'name': name or ad,
               'group': grup, 'role': rol, 'class': sinif,
               'load_bearing': sinif not in ma.NON_LOAD_BEARING_CLASSES,
               'material': material, 'color': ma.ROLE_COLORS[rol],
               'drawn': True, 'geometry': geo, 'dims': dims,
               'declared': [str(d) for d in declared]}
        rec['bbox_mm'] = ma._kutu(prof)
        yuz = {}
        for i, t in enumerate(geo['edge_tags']):
            for e in t:
                yuz.setdefault(e, []).append(i)
        rec['face_tags'] = {e: yuz[e] for e in sorted(yuz)}
        rec['volume_mm3'] = ma.profile_volume_mm3(prof)
        if features:
            rec['volume_basis'] = ('revolved profile before the bores listed '
                                   'in geometry.features are cut')
        if safety is not None:
            rec['safety'] = safety
        if cites:
            rec['kunye_ids'] = [self._cite(c, CITATIONS[c]) for c in cites]
        rec.update({k: v for k, v in extra.items() if v is not None})
        self.parts.append(rec)
        return rec

    def skip(self, pid, code, reason, fields=(), replaced_by=None,
             suffix='', **extra):
        """Çizilmeyen parça: neden + aranan alan ADLARI (D3)."""
        ma = self.b.ma
        if code not in ma.REASON_CODES:
            raise ValueError(f'unknown reason code {code!r}')
        if code == 'field_missing' and any(
                ma._alan_mevcut(self.b.md, a) for a in fields):
            code = 'field_not_positive'
        _i, ad, grup, rol, sinif = self._cat[pid]
        rec = {'id': pid + suffix, 'catalog_id': pid, 'name': ad,
               'group': grup, 'role': rol,
               'class': sinif, 'kind': 'not_modelled', 'reason_code': code,
               'reason': reason, 'fields_looked_for': list(fields)}
        if replaced_by:
            rec['replaced_by'] = replaced_by
        rec.update(extra)
        self.not_modelled.append(rec)
        return rec

    def check(self, name, ok, **data):
        self.checks[name] = dict(ok=None if ok is None else bool(ok), **data)

    def result(self):
        return {'parts': self.parts, 'not_modelled': self.not_modelled,
                'sources': {k: self._used[k] for k in sorted(self._used)},
                'checks': self.checks}


class Missing(Exception):
    """Hesap için bir girdi eksik: ``code``, ``reason``, ``fields``."""

    def __init__(self, reason, fields=(), code='field_missing', **extra):
        super().__init__(reason)
        self.code, self.reason, self.fields = code, reason, list(fields)
        self.extra = extra


# ---------------------------------------------------------------------------
# Malzeme, dayanım, emniyet hedefi
# ---------------------------------------------------------------------------
#: Kafa parçalarının malzemesi: önce enjektör malzemesi girdisi, yoksa aynı
#: çözümün ÖN KAPAK malzemesi, o da yoksa kamara malzemesi (B1 §5.2 H9-b1).
HEAD_MATERIAL_FIELDS = (
    'injector_design.plate_material_key',
    'injector_plate_structural.material_key', 'injector_material',
    'structural_analysis.end_cap_analysis.material_key',
    'structural_analysis.end_cap_analysis.case_material',
    'structural_analysis.case_analysis.case_material',
    'structural_analysis.design_parameters.material',
    'structural_analysis.chamber_structure.material_key', 'chamber_material')
#: Hedef emniyet katsayısı alanları (kullanıcının SF'si; çözücü yankılar).
SAFETY_TARGET_FIELDS = (
    'structural_analysis.end_cap_analysis.design_safety_factor_target',
    'structural_analysis.chamber_structure.safety_factor',
    'structural_analysis.chamber_analysis.design_safety_factor_target',
    'structural_analysis.case_analysis.design_safety_factor')
#: Oda sıcaklığı [K]: dayanım kaydının tanım noktası (20 C).
ROOM_TEMPERATURE_K = 293.15
CRYOGENIC_OXIDIZERS = ('lox', 'lo2', 'liquid oxygen', 'oxygen')


def head_material(body):
    """Kafa malzemesi: ``(anahtar, kayıt, B1 malzeme bloğu)``."""
    from hrma.data.materials_db import get_material_safe
    ad, yol = body.text(*HEAD_MATERIAL_FIELDS)
    if ad is None:
        raise Missing('no head-end material is published',
                      HEAD_MATERIAL_FIELDS)
    try:
        kayit, anahtar = get_material_safe(ad)
    except KeyError:
        raise Missing(f'the material named in {yol} is not in the material '
                      'database', [yol], code='field_not_positive')
    blok = {'key': anahtar, 'field': yol}
    if 'injector' not in yol:
        blok['note'] = ('inherited from the head-end / chamber material of '
                        'this solution; enter injector_material to choose '
                        'another one')
    return anahtar, kayit, blok


def named_material(key, cite, note):
    """Kaynağın önerdiği malzeme (ör. ateşleyicide 4130 çeliği)."""
    from hrma.data.materials_db import get_material
    return get_material(key), {
        'key': key, 'field': None, 'kunye_id': cite, 'note': note}


def strength(record, temperature_K):
    """``(akma, kopma)`` [Pa], sıcaklık düşümüyle (tek tanım:
    ``PressureVesselAnalyzer._derate_strength``)."""
    from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
    d = PressureVesselAnalyzer()._derate_strength(record, temperature_K)
    return d['derated_yield_strength_Pa'], d['derated_ultimate_strength_Pa']


def safety_target(body):
    sf, yol = body.num(*SAFETY_TARGET_FIELDS)
    if sf is None:
        raise Missing('no target safety factor is published',
                      SAFETY_TARGET_FIELDS)
    return sf, yol


def standard_thickness_mm(required_mm, floor=True):
    """Gereksinimin üstündeki ilk standart levha; imalat tabanı uygulanır.

    Döner ``(kalınlık, standart mı, taban mı yönetti)``. Tablo ve taban
    çözücününkidir (``STANDARD_WALL_THICKNESS_MM``,
    ``WALL_THICKNESS_MANUFACTURING_MIN_M``).
    """
    from hrma.engines.injector_design import _next_standard_plate_m
    from hrma.engines.liquid_rocket_engine import \
        WALL_THICKNESS_MANUFACTURING_MIN_M
    if not (math.isfinite(required_mm) and required_mm > 0.0):
        raise Missing('the pressure exceeds what this material can carry at '
                      'any thickness', HEAD_MATERIAL_FIELDS,
                      code='fit_failed')
    taban = WALL_THICKNESS_MANUFACTURING_MIN_M * 1e3 if floor else 0.0
    t_m, std = _next_standard_plate_m(max(required_mm, taban) / 1e3)
    return t_m * 1e3, std, required_mm < taban


# ---------------------------------------------------------------------------
# Yükler
# ---------------------------------------------------------------------------
def circuit(body, side):
    """Enjektör devresi: debi, yoğunluk, dP, manifold hızı ve çapı.

    Yoğunluk devrenin kendi süreklilik özdeşliğinden okunur
    (``rho = mdot / (v_man A_man)``): ikinci bir yoğunluk kaynağı açılmaz.
    """
    kok = 'injection_system.injector_design_detail' \
        if body.motor_type == 'liquid' else 'injector_design_detail'
    ad = {'ox': 'ox_circuit', 'fuel': 'fuel_circuit'}[side]
    c, yol = body.block(f'{kok}.{ad}', f'injector_design_detail.{ad}')
    alanlar = [f'{kok}.{ad}.{a}' for a in (
        'mdot_kg_s', 'delta_p_bar', 'manifold.d_mm', 'manifold.velocity_m_s')]
    if c is None:
        raise Missing(f'the injector circuit model publishes no {ad}',
                      alanlar)
    poz = body.ma._pozitif
    man = c.get('manifold') if isinstance(c.get('manifold'), dict) else {}
    out = {'path': yol, 'mdot': poz(c.get('mdot_kg_s')),
           'dp_bar': poz(c.get('delta_p_bar')),
           'd_man_mm': poz(man.get('d_mm')),
           'v_man': poz(man.get('velocity_m_s')),
           'd_orifice_mm': poz(c.get('orifice_d_mm')),
           'n_orifices': poz(c.get('n_orifices')),
           'v_orifice': poz(c.get('velocity_m_s'))}
    eksik = [a for a, k in zip(alanlar, ('mdot', 'dp_bar', 'd_man_mm',
                                         'v_man')) if out[k] is None]
    if eksik:
        raise Missing(f'{ad} does not publish everything the manifold needs',
                      eksik)
    out['rho'] = out['mdot'] / (
        out['v_man'] * math.pi / 4.0 * (out['d_man_mm'] * 1e-3) ** 2)
    return out


def chamber_pressure_bar(body):
    pc, yol = body.num('chamber_pressure', 'chamber_pressure_bar')
    if pc is None:
        raise Missing('chamber pressure is not published',
                      ['chamber_pressure'])
    return pc, yol


def manifold_loads(body, side):
    """Manifold yük durumları [Pa]: sürekli ``P_c + dP`` ve koç ``4 P_p``."""
    pc, _y = chamber_pressure_bar(body)
    c = circuit(body, side)
    p_m = (pc + c['dp_bar']) * 1e5
    besleme, by = body.num('injector_design.feed_pressure_bar',
                           'feed_system.tank_pressure_bar')
    return {'steady_Pa': p_m, 'supply_field': by,
            'supply_bar': besleme,
            'ram_Pa': (START_RAM_FACTOR * besleme * 1e5
                       if besleme is not None else None)}


def yield_verdict(stress_per_pa, loads, sy, su, sf_target):
    """Çizilen kalınlıkta yük durumlarının SF'leri.

    ``stress_per_pa``: birim basınca düşen gerilme. Döner SF bloğu; ``ok``
    hedef SF (sürekli), koçta akma ve kopma çarpanı (NASA-STD-5012C) birlikte.
    """
    from hrma.analysis.pressure_vessel import CODE_PRESSURE_FACTORS
    kopma = CODE_PRESSURE_FACTORS['nasa_std_5012c']['burst']
    s = stress_per_pa * loads['steady_Pa']
    out = {'load_cases': {'steady': {
        'pressure_bar': loads['steady_Pa'] / 1e5, 'stress_MPa': s / 1e6,
        'yield_safety_factor': sy / s, 'target': sf_target,
        'ultimate_safety_factor': su / s, 'ultimate_target': kopma}},
        'safety_factor': sy / s, 'target_safety_factor': sf_target,
        'yield_strength_MPa': sy / 1e6}
    ok = sy / s >= sf_target * (1 - 1e-9) and su / s >= kopma * (1 - 1e-9)
    if loads.get('ram_Pa'):
        sr = stress_per_pa * loads['ram_Pa']
        out['load_cases']['start_ram'] = {
            'pressure_bar': loads['ram_Pa'] / 1e5, 'stress_MPa': sr / 1e6,
            'yield_safety_factor': sy / sr, 'target': START_RAM_MIN_YIELD_SF}
        ok = ok and sy / sr >= START_RAM_MIN_YIELD_SF * (1 - 1e-9)
    else:
        out['load_cases']['start_ram'] = {
            'status': 'not_evaluated',
            'reason': 'no supply pressure is published'}
    out['ok'] = ok
    return out


def design_pressure(loads, sf_target):
    """Tek boyutlandırma basıncı: ``max(P_sürekli, P_koç / SF_hedef)``.

    ``S = sigma_y / SF_hedef`` ile boyutlandırınca koç terimi akmaya tam
    SF = 1 verir. Döner ``(P [Pa], yöneten durum)``.
    """
    koc = (loads.get('ram_Pa') or 0.0) * START_RAM_MIN_YIELD_SF / sf_target
    return (koc, 'start_ram') if koc > loads['steady_Pa'] \
        else (loads['steady_Pa'], 'steady')


# ---------------------------------------------------------------------------
# Kubbe
# ---------------------------------------------------------------------------
def head_required_mm(p_pa, d_mm, s_pa):
    """2:1 elipsoidal başlık gereksinimi [mm] (UG-32(d); tek tanım)."""
    from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
    return PressureVesselAnalyzer._head_thicknesses(
        p_pa, d_mm / 1e3, s_pa, 1.0)['ellipsoidal_2_1'] * 1e3


def head_stress_per_pa(d_mm, t_mm):
    """UG-32(d)'nin tersi: ``sigma / P = (D + 0,2 t) / (2 t)``."""
    return (d_mm + 0.2 * t_mm) / (2.0 * t_mm)


def opening_ledger(p_pa, s_pa, d_mm, t_mm, tr_mm, tn_mm, half_gap_mm=None):
    """UG-37 alan defteri: gereken ⟷ var olan alan [mm²].

    ``d``: ağız iç çapı, ``t``/``tr``: kabuğun çizilen/gereken eti, ``tn``:
    ağız borusu eti. ``half_gap``: komşu ağza kalan yarı bağ; üst üste binen
    güçlendirme bölgesi iki kez sayılmasın diye kabuk payı onunla kırpılır.
    Kaynak alanı sayılmaz (temkinli).
    """
    trn = p_pa * d_mm / 2.0 / (s_pa - 0.6 * p_pa) if s_pa > 0.6 * p_pa \
        else math.inf
    pay = max(d_mm, d_mm / 2.0 + t_mm + tn_mm) - d_mm / 2.0
    if half_gap_mm is not None:
        pay = min(pay, max(half_gap_mm, 0.0))
    kabuk = 2.0 * pay * max(t_mm - tr_mm, 0.0)
    boru = max(5.0 * (tn_mm - trn) * min(t_mm, tn_mm), 0.0) \
        if math.isfinite(trn) else 0.0
    gereken = d_mm * tr_mm
    return {'required_mm2': gereken, 'shell_mm2': kabuk, 'nozzle_mm2': boru,
            'available_mm2': kabuk + boru, 'nozzle_required_wall_mm': trn,
            'ok': kabuk + boru >= gereken * (1 - 1e-12) and tn_mm >= trn}


def standard_series(start_mm):
    """``start``tan başlayan standart kalınlık dizisi (sınırlı)."""
    t, _s, _f = standard_thickness_mm(start_mm, floor=False)
    for _ in range(40):
        yield t
        yeni, _s, _f = standard_thickness_mm(t * (1 + 1e-9), floor=False)
        t = yeni if yeni > t * (1 + 1e-6) else t * 1.25


def dome_height_at(r_mm, radius_mm, skirt_mm):
    """Kubbe iç yüksekliği [mm] ``r``de: 2:1 elips + silindirik etek."""
    k = 1.0 - (r_mm / radius_mm) ** 2
    return skirt_mm + radius_mm / 2.0 * math.sqrt(max(k, 0.0))


def head_layout(body):
    """Kubbe eksenindeki ağızlar: oksitleyici girişleri ve torç borusu."""
    from hrma.analysis.part_igniter import torch_port
    from hrma.analysis.part_inlets import oxidizer_ports
    agiz = oxidizer_ports(body)
    try:
        torc = torch_port(body) if body.motor_type == 'liquid' else None
    except Missing:
        torc = None
    return agiz, torc


@per_body
def design_head(body):
    """Kubbe + oksitleyici ağızları (tek tasarım; kubbe ve giriş parçaları
    aynı sayıları buradan okur). Eksik girdide ``Missing`` yükselir."""
    D, Dk = body.length_mm('chamber_diameter')
    if D is None:
        raise Missing('chamber bore could not be resolved',
                      ['chamber_diameter'])
    anahtar, kayit, malz = head_material(body)
    sf, sfy = safety_target(body)
    c = circuit(body, 'ox')
    yuk = manifold_loads(body, 'ox')
    # Kubbeyi oksitleyici ıslatır: dayanım oda sıcaklığı kaydından (kriyojenik
    # tarafta eğri zarfının alt ucu; dayanım açısından temkinli).
    sy, su = strength(kayit, ROOM_TEMPERATURE_K)
    S = sy / sf
    P, yoneten = design_pressure(yuk, sf)
    gerek = head_required_mm(P, D, S)
    agiz, torc = head_layout(body)
    R = D / 2.0
    n, bore = agiz['count'], agiz['bore_mm']
    d_torc = torc['outer_diameter_mm'] if torc else 0.0
    tr_kure = P * UG37_SPHERE_K1 * D / (2.0 * S - 0.2 * P)
    secim = None
    for t in standard_series(max(gerek, standard_thickness_mm(gerek)[0])):
        for tn in standard_series(agiz['wall_required_mm']):
            if tn > t * (1 + 1e-9):
                break  # boru kabuktan kalın olmaz (kaynaklanabilirlik)
            od = bore + 2.0 * tn
            if n == 1 and not torc:
                r_p, bosluk, kenar = 0.0, None, od / 2.0
            else:
                g = PORT_EDGE_GAP_RATIO * bore
                r_p = d_torc / 2.0 + g + od / 2.0
                if n > 1:
                    r_p = max(r_p, (od + g) / (2.0 * math.sin(math.pi / n)))
                bosluk, kenar = g / 2.0, r_p + od / 2.0
            if kenar >= R:
                continue
            merkez = kenar <= UG37_CENTRE_ZONE_FRACTION * R
            d_a = opening_ledger(P, S, bore, t, tr_kure if merkez else gerek,
                                 tn, bosluk)
            d_t = (opening_ledger(P, S, torc['bore_mm'], t, tr_kure,
                                  torc['wall_mm'], bosluk) if torc else None)
            if d_a['ok'] and (d_t is None or d_t['ok']):
                secim = (t, tn, od, r_p, kenar, d_a, d_t, merkez)
                break
        if secim or t > R:
            break
    if secim is None:
        raise Missing(
            f'{n} oxidizer inlet(s) of {bore:.4g} mm do not fit the '
            f'{D:.4g} mm dome with a reinforced edge',
            ['feed_system.pressure_drops.oxidizer_line.n_parallel_lines',
             'chamber_diameter'], code='fit_failed')
    t, tn, od, r_p, kenar, d_a, d_t, merkez = secim
    # Kubbe içi hız: ağız kenarından radyal yayılma; aşılırsa etek uzar.
    q = c['mdot'] / c['rho'] / n                       # m3/s, ağız başına
    cevre = math.pi * bore * 1e-3
    h_gerek = q / (DOME_VELOCITY_LIMIT_M_S * cevre) * 1e3
    h0 = dome_height_at(kenar if r_p else bore / 2.0, R, 0.0)
    etek = max(0.0, h_gerek - h0)
    h = h0 + etek
    return {
        'bore_mm': D, 'bore_key': Dk, 'radius_mm': R, 'thickness_mm': t,
        'required_mm': gerek, 'governing': yoneten, 'loads': yuk,
        'material_key': anahtar, 'material': malz, 'record': kayit,
        'allowable_Pa': S, 'sf_target': sf, 'sf_field': sfy,
        'skirt_mm': etek, 'height_mm': R / 2.0 + etek,
        'verdict': yield_verdict(head_stress_per_pa(D, t), yuk, sy, su, sf),
        'port': {'count': n, 'bore_mm': bore, 'wall_mm': tn, 'od_mm': od,
                 'circle_radius_mm': r_p, 'ledger': d_a,
                 'in_centre_zone': merkez, 'design': agiz},
        'torch': torc, 'torch_ledger': d_t, 'circuit': c,
        'spread_velocity_m_s': q / (cevre * h * 1e-3),
        'port_velocity_m_s': q / (math.pi / 4.0 * (bore * 1e-3) ** 2)}


def dome_profile(radius, t, skirt, r_open, samples=ARC_SAMPLES):
    """Kubbe kabuğunun kapalı [x, r] profili ve kenar etiketleri.

    Taban ``x = 0``da, tepe ``-X`` yönünde. Dış yüz iç elipsin PARALEL
    eğrisidir: ``(a + t, b + t)`` elipsi et kalınlığını arada %5,7 inceltirdi.
    ``r_open``: eksendeki ağzın yarıçapı (0 = kapalı tepe). Döner
    ``(profil, etiketler, eğri kenarlar)``.
    """
    b = radius / 2.0

    def ic(f):
        return (-skirt - b * math.sin(f), radius * math.cos(f))

    def dis(f):
        nx, nr = radius * math.sin(f), b * math.cos(f)
        boy = math.hypot(nx, nr)
        x, r = ic(f)
        return (x - t * nx / boy, r + t * nr / boy)

    def aci(g):
        """``g(f)`` yarıçapının ``r_open``a indiği parametre açısı."""
        if r_open <= 0.0:
            return math.pi / 2.0
        lo, hi = 0.0, math.pi / 2.0
        for _ in range(80):
            o = (lo + hi) / 2.0
            lo, hi = (o, hi) if g(o)[1] > r_open else (lo, o)
        return lo
    f_i, f_d = aci(ic), aci(dis)
    ic_n = [ic(f_i * k / samples) for k in range(samples + 1)]
    dis_n = [dis(f_d * k / samples) for k in range(samples + 1)]
    son = r_open if r_open > 0.0 else 0.0
    ic_n[-1], dis_n[-1] = (ic_n[-1][0], son), (dis_n[-1][0], son)
    p = ([(0.0, radius)] if skirt > 0.0 else []) + ic_n
    ic_kenar = len(p) - 1
    p += list(reversed(dis_n))
    if skirt > 0.0:
        p.append((0.0, radius + t))
    et = [('INNER_PRESSURE',) if i < ic_kenar else () for i in range(len(p))]
    bas = ('INNER_PRESSURE',)
    dis_t = list(reversed(dis_n))
    egri = [{'type': 'bspline_interp', 'points': ic_n, 'tags': bas},
            {'type': 'line', 'points': [ic_n[-1], dis_t[0]]},
            {'type': 'bspline_interp', 'points': dis_t}]
    if skirt > 0.0:
        egri = [{'type': 'line', 'points': [(0.0, radius), ic_n[0]],
                 'tags': bas}] + egri + [
            {'type': 'line', 'points': [dis_t[-1], (0.0, radius + t)]}]
    egri.append({'type': 'line', 'points': [egri[-1]['points'][-1],
                                            egri[0]['points'][0]]})
    return p, et, egri


def dome_free_volume_mm3(radius, skirt):
    """Kubbe iç hacmi: yarım elipsoid ``(2/3) pi R² (R/2)`` + etek."""
    return math.pi * radius ** 2 * (radius / 3.0 + skirt)


# ---------------------------------------------------------------------------
# Halka manifold (torus)
# ---------------------------------------------------------------------------
def torus_stress_per_pa(a_mm, r_flow_mm, t_mm):
    """İç ekvatorda ``sigma / P``; ``b`` = dış yarıçap (temkinli)."""
    b = r_flow_mm + t_mm
    if b >= a_mm:
        return math.inf
    return b * (2.0 * a_mm - b) / (2.0 * t_mm * (a_mm - b))


def torus_required_mm(p_pa, a_mm, r_flow_mm, s_pa):
    """Torus et gereksinimi [mm]: ``sigma(t) = S`` kökü (ikiye bölme)."""
    lo, hi = 0.0, (a_mm - r_flow_mm) * (1 - 1e-12)
    if hi <= 0.0:
        return math.inf

    def f(t):
        return torus_stress_per_pa(a_mm, r_flow_mm, t) * p_pa - s_pa
    # sigma(t) önce azalır, a - b küçülünce yeniden artar: azalan kolda ara.
    en = min((f(hi * k / 400.0), hi * k / 400.0) for k in range(1, 400))
    if en[0] > 0.0:
        return math.inf
    hi = en[1]
    for _ in range(200):
        o = (lo + hi) / 2.0
        lo, hi = (o, hi) if f(o) > 0.0 else (lo, o)
    return hi


def segment_area_factor():
    """Ağzı ``beta`` yarı açıyla açık dairenin alanı / ``r²``."""
    b = math.radians(RING_OPENING_HALF_ANGLE_DEG)
    return math.pi - b + math.sin(b) * math.cos(b)


def _seat_radius(seat, x):
    """Oturma yüzeyi yarıçapı (çoklu doğru; uçlarda sabit)."""
    if x <= seat[0][0]:
        return seat[0][1]
    if x > seat[-1][0]:
        return seat[-1][1]
    i = bisect.bisect_left(seat, (x,))      # ilk nokta: x_i >= x
    (xa, ra), (xb, rb) = seat[i - 1], seat[i]
    return rb if xb == xa else ra + (rb - ra) * (x - xa) / (xb - xa)


def _seat_slope(seat, x, w):
    return math.atan2(_seat_radius(seat, x + w) - _seat_radius(seat, x - w),
                      2.0 * w)


def ring_profile(seat, x_seat, r_flow, t, samples=ARC_SAMPLES):
    """Oturma yüzeyine kaynaklı C kesitli halkanın profili.

    Merkez, yüzey normali boyunca ``r_flow cos(beta)`` uzaktadır; daireler
    yüzeyi kestiği yerde biter. Döner ``{'profile','tags','curve','centre',
    'feet_mm','opening_mm'}``.
    """
    beta = math.radians(RING_OPENING_HALF_ANGLE_DEG)
    egim = _seat_slope(seat, x_seat, r_flow * math.sin(beta))
    d = r_flow * math.cos(beta)
    cx = x_seat - d * math.sin(egim)
    cr = _seat_radius(seat, x_seat) + d * math.cos(egim)

    def ayak(rho, yon):
        """Dairenin yüzeyi kestiği nokta (``yon`` = -1 ön, +1 arka)."""
        def g(u):  # u: aşağı yönden ölçülen açı
            x = cx + yon * rho * math.sin(u)
            return cr - rho * math.cos(u) - _seat_radius(seat, x), x
        lo, hi = 0.0, math.pi / 2.0
        if g(lo)[0] >= 0.0 or g(hi)[0] <= 0.0:
            raise Missing('the ring manifold does not close on the chamber '
                          'surface', ['chamber_diameter'], code='fit_failed')
        for _ in range(80):
            o = (lo + hi) / 2.0
            lo, hi = (o, hi) if g(o)[0] < 0.0 else (lo, o)
        return hi

    def yay(rho):
        """Ön ayaktan tepe üzerinden arka ayağa."""
        u1, u2 = ayak(rho, -1), ayak(rho, 1)
        a0, a1 = -u1, -(2.0 * math.pi - u2)
        n = []
        for k in range(samples + 1):
            u = a0 + (a1 - a0) * k / samples
            n.append((cx + rho * math.sin(u), cr - rho * math.cos(u)))
        for i in (0, -1):  # ayaklar tam yüzeyde
            n[i] = (n[i][0], _seat_radius(seat, n[i][0]))
        return n
    ic, dis = yay(r_flow), yay(r_flow + t)

    def ara(x0, x1):
        """İki ayak arasındaki yüzey köşeleri (x0 -> x1 sırasıyla)."""
        s = [p for p in seat if min(x0, x1) + 1e-9 < p[0]
             < max(x0, x1) - 1e-9]
        return s if x0 < x1 else list(reversed(s))
    arka = ara(dis[-1][0], ic[-1][0])
    on = ara(ic[0][0], dis[0][0])
    p = dis + arka + list(reversed(ic)) + on
    n_d, n_a = len(dis), len(arka)
    et = []
    for i in range(len(p)):
        icte = n_d + n_a <= i < n_d + n_a + len(ic) - 1
        et.append(('INNER_PRESSURE', 'COOLANT') if icte else ())
    ic_t = list(reversed(ic))

    def dogru(noktalar):
        return [{'type': 'line', 'points': [a, b]}
                for a, b in zip(noktalar, noktalar[1:])]
    # Yaylar kubbedeki gibi 65 noktalı eğri kenardır: ``arc`` türü kesit
    # çokgenine yalnız üç noktasını verir, C halkasının alanını anlatmaz ve
    # ürün kurucusu katıyı reddeder.
    egri = ([{'type': 'bspline_interp', 'points': dis}]
            + dogru([dis[-1]] + arka + [ic_t[0]])
            + [{'type': 'bspline_interp', 'points': ic_t,
                'tags': ('COOLANT', 'INNER_PRESSURE')}]
            + dogru([ic_t[-1]] + on + [dis[0]]))
    return {'profile': p, 'tags': et, 'curve': egri, 'centre': (cx, cr),
            'feet_mm': (dis[0][0], dis[-1][0]),
            'opening_mm': (ic[0][0], ic[-1][0]), 'slope_rad': egim}


def design_ring(*, seat, x_from, x_to, mdot, rho, v_limit, branches, loads,
                record, temperature_K, sf_target, port_bore_mm,
                min_opening_mm=0.0):
    """Halka manifold: kesit (hız), et (torus zarı), ağız güçlendirmesi.

    ``x_from``: halkanın (şişkin kısmı dahil) en ileri konumu; ``x_to``: en
    geri konumu (biri ``None``). ``branches``: debiyi bölen kol sayısı (her giriş
    iki yöne ayrılır).
    """
    beta = math.radians(RING_OPENING_HALF_ANGLE_DEG)
    alan = mdot / (rho * v_limit * branches) * 1e6
    r_hiz = math.sqrt(alan / segment_area_factor())
    r_f = max(r_hiz, min_opening_mm / (2.0 * math.sin(beta)),
              (port_bore_mm or 0.0) / 2.0)
    sy, su = strength(record, temperature_K)
    S = sy / sf_target
    P, yoneten = design_pressure(loads, sf_target)

    def yerlestir(t):
        """Halka istenen düzleme değene kadar konumu düzeltir."""
        x = x_from + r_f + t if x_from is not None else x_to - r_f - t
        for _ in range(60):
            h = ring_profile(seat, x, r_f, t)
            cx = h['centre'][0]
            fark = (x_from - min(h['feet_mm'][0], cx - r_f - t)) \
                if x_from is not None \
                else (x_to - max(h['feet_mm'][1], cx + r_f + t))
            x += fark
            if abs(fark) < 1e-9:
                break
        return ring_profile(seat, x, r_f, t), x
    t = standard_thickness_mm(1e-6)[0]
    for _ in range(20):
        h, x = yerlestir(t)
        a = h['centre'][1]
        gerek = torus_required_mm(P, a, r_f, S)
        yeni = standard_thickness_mm(gerek)[0]
        if yeni <= t:
            break
        t = yeni
    agiz = None
    if port_bore_mm:
        for t2 in standard_series(t):
            h, x = yerlestir(t2)
            a = h['centre'][1]
            gerek = torus_required_mm(P, a, r_f, S)
            for tn in standard_series(1e-6):
                if tn > t2 * (1 + 1e-9):
                    break
                od = port_bore_mm + 2.0 * tn
                if od / 2.0 >= r_f + t2:
                    break
                d = opening_ledger(P, S, port_bore_mm, t2, gerek, tn)
                if d['ok']:
                    agiz = {'bore_mm': port_bore_mm, 'wall_mm': tn,
                            'od_mm': od, 'ledger': d}
                    break
            if agiz or t2 > r_f:
                break
        if agiz is None:
            raise Missing('the manifold inlet cannot be reinforced within '
                          'the ring', ['feed_system.pressure_drops.fuel_line'
                                       '.line_diameter_mm'],
                          code='fit_failed')
        t = t2
    v = mdot / (rho * branches * segment_area_factor() * (r_f * 1e-3) ** 2)
    return {'r_flow_mm': r_f, 'r_flow_velocity_mm': r_hiz, 'thickness_mm': t,
            'required_mm': gerek, 'centre_x_mm': h['centre'][0],
            'centre_r_mm': a, 'ring': h, 'velocity_m_s': v,
            'velocity_limit_m_s': v_limit, 'branches': branches,
            'governing': yoneten, 'loads': loads, 'port': agiz,
            'sf_target': sf_target,
            'verdict': yield_verdict(torus_stress_per_pa(a, r_f, t), loads,
                                     sy, su, sf_target)}


# ---------------------------------------------------------------------------
# Yakıt manifoldu (L03)
# ---------------------------------------------------------------------------
def chamber_outer_radius_mm(body):
    """Kamara dış yarıçapı: bağlam (L05/L07) ya da bugünkü planın cidarı."""
    for pid in ('L07', 'L05'):
        if pid in body.context:
            return max(p[1] for p in body.context[pid]['geometry'][
                'profile_rz_mm'] if p[0] <= body.context[pid]['bbox_mm'][
                    'x_mm'][0] + 1e-6), f'context {pid}'
    D, _k = body.length_mm('chamber_diameter')
    cidar, kabul, _t = body.ma._cidar(body.md, None)
    if D is None or cidar is None:
        raise Missing('chamber bore and wall are needed for the manifold '
                      'seat', ['chamber_diameter'] + list(kabul or ()))
    return D / 2.0 + cidar['value'], cidar['source'].get('field')


def is_regenerative(body):
    tip, _y = body.text('cooling_type')
    return tip == 'regenerative'


def line_count(body, side):
    ad = {'ox': 'oxidizer', 'fuel': 'fuel'}[side]
    n, _y = body.num(f'feed_system.pressure_drops.{ad}_line.n_parallel_lines')
    return int(n) if n is not None and n >= 1 else 1


@per_body
def design_fuel_ring(body):
    """Yakıt manifoldu + plakaya giden besleme delikleri."""
    c = circuit(body, 'fuel')
    # Film kendi deliklerine aynı halkadan ve çevre galerisinden gider
    # (``part_injector_film``): halka ve delikler toplam debiyi taşır.
    film, _y = body.block('injection_system.film_holes')
    mdot = c['mdot'] + (body.ma._pozitif((film or {}).get(
        'mass_flow_kg_s')) or 0.0)
    rejen = is_regenerative(body)
    r_o, seat_kaynak = chamber_outer_radius_mm(body)
    D, _k = body.length_mm('chamber_diameter')
    sf, _y = safety_target(body)
    # Manifold kamaranın DIŞ katmanına kaynaklanır: onun malzemesi.
    if rejen:
        from hrma.analysis.part_cooling_jacket import closeout
        kat = closeout(body)
        from hrma.data.materials_db import get_material
        kayit, T = get_material(kat['material_key']), kat['temperature_K']
        malz = {'key': kat['material_key'], 'field': kat['material_field'],
                'note': 'same material as the closeout it is welded to'}
    else:
        _a, kayit, malz = head_material(body)
        T = ROOM_TEMPERATURE_K
    n_giris = line_count(body, 'fuel')
    A_top = math.pi / 4.0 * c['d_man_mm'] ** 2 * mdot / c['mdot']
    # Besleme delikleri: toplam kesit = manifold kesiti; çevrenin en çok
    # yarısını kaplar -> d = 4 A / (pi · pay · pi D) (tam mm'ye yukarı).
    d_b = math.ceil(4.0 * A_top / (math.pi ** 2 * FEED_PASSAGE_RIM_FRACTION
                                   * D) - 1e-9)
    n_b = math.ceil(A_top / (math.pi / 4.0 * d_b ** 2) - 1e-9)
    pencere = 0.0
    if rejen:
        h_k, _y = body.num('cooling_system.channel_height_mm')
        pencere = CHANNEL_WINDOW_LENGTH_RATIO * (h_k or 0.0) \
            + INTERPROPELLANT_METAL_MM
    acik = d_b + pencere + INTERPROPELLANT_METAL_MM
    x0 = flange_clearance_mm(body, r_o)
    flansli = 'L12' in body.context
    if flansli:
        # Halka flanşın arkasında: besleme pencereleri halkanın altında
        # değil, plakanın hizasındadır; halka yalnız kanal penceresini alır.
        acik = CHANNEL_WINDOW_LENGTH_RATIO * (h_k or 0.0) \
            + INTERPROPELLANT_METAL_MM if rejen else acik
    seat = [(x0 - 10.0 * r_o, r_o), (x0 + 10.0 * r_o, r_o)]
    if 'L07' in body.context:
        pr = body.context['L07']['geometry'].get('outer_contour_mm')
        if pr:
            seat = [tuple(p) for p in pr]
    port = None
    if not rejen:
        from hrma.analysis.part_inlets import fuel_port
        port = fuel_port(body)['bore_mm']
    h = design_ring(
        seat=seat, x_from=x0, x_to=None, mdot=mdot, rho=c['rho'],
        v_limit=c['v_man'], branches=2 * n_giris,
        loads=manifold_loads(body, 'fuel'), record=kayit, temperature_K=T,
        sf_target=sf, port_bore_mm=port, min_opening_mm=acik)
    x_b = h['ring']['opening_mm'][0] + INTERPROPELLANT_METAL_MM / 2.0 \
        + d_b / 2.0
    A_b = n_b * math.pi / 4.0 * d_b ** 2
    dogrudan = None
    if flansli and rejen:
        dogrudan = direct_feed(body)
        n_b, x_b = dogrudan['count'], dogrudan['x_mm']
        A_b = n_b * dogrudan['width_mm'] * dogrudan['length_mm']
    v_b = mdot / (c['rho'] * A_b * 1e-6)
    h.update({'circuit': c, 'material': malz, 'seat_source': seat_kaynak,
              'seat_radius_mm': r_o, 'inlets': n_giris,
              'regenerative': rejen,
              'behind_flange': flansli,
              'feed': {'count': n_b, 'diameter_mm': d_b, 'x_mm': x_b,
                       'direct': dogrudan,
                       'velocity_m_s': v_b,
                       # Giriş 0,5 + çıkış 1,0 hız yükü (keskin kenar).
                       'loss_fraction': 1.5 * 0.5 * c['rho'] * v_b ** 2
                       / (c['dp_bar'] * 1e5)},
              'channel_x_start_mm': (
                  sum(h['ring']['opening_mm']) / 2.0 if dogrudan else
                  x_b + d_b / 2.0 + INTERPROPELLANT_METAL_MM
                  if rejen else None)})
    return h


def flange_clearance_mm(body, r_o):
    """Halkanın en ileri konumu: baş flanşı varsa cıvata kutusunun arkası.

    Kutu ``L12.keep_out_mm`` (cıvata ucu + anahtar payı); somun cıvata ucuna
    eksenel geçtiği için kutunun ardında bir somun yüksekliği daha boş
    kalır (``L15-nuts`` kaydı, ISO 4032)."""
    x0 = RING_FRONT_OFFSET_MM
    f = body.context.get('L12')
    if f is None:
        return x0
    kutu = (f.get('keep_out_mm') or f['bbox_mm'])['x_mm']
    x0 = max(x0, kutu[1])
    somun = body.context.get('L15-nuts')
    if somun is not None:
        a, b = somun['bbox_mm']['x_mm']
        x0 += b - a
    return x0


def direct_feed(body):
    """Kanal -> plaka geçişi: her kanalın ucunda, astarın sıcak cidarında ve
    plakanın çevresinde aynı genişlikte bir pencere.

    Flanşın altından halkaya giden yol yoktur (cıvata daireleri geçer);
    soğutucu plakaya kanalın kendi ucundan girer. Genişlik ve adet kanalın
    kendisidir, boy ``CHANNEL_WINDOW_LENGTH_RATIO`` kuralı, arka yüze kalan
    metal SP-8089 s. 98 (0,100 in)."""
    h_k, _y = body.num('cooling_system.channel_height_mm')
    w, _y = body.num('cooling_system.channel_width_mm')
    n, _y = body.num('cooling_system.cooling_channels')
    eksik = [a for a, v in (('cooling_system.channel_height_mm', h_k),
                            ('cooling_system.channel_width_mm', w),
                            ('cooling_system.cooling_channels', n))
             if v is None]
    if eksik:
        raise Missing('the channels must be published to feed the injector '
                      'plate from their ends', eksik)
    boy = CHANNEL_WINDOW_LENGTH_RATIO * h_k
    dip = None
    for d in ((body.context.get('L01') or {}).get('geometry') or {}).get(
            'holes') or ():
        if d.get('circuit') == 'fuel':
            dip = max(dip or 0.0, float(d['ring_r_mm']))
    return {'count': int(n), 'width_mm': w, 'length_mm': boy,
            'x_mm': INTERPROPELLANT_METAL_MM + boy / 2.0, 'r_to_mm': dip}


# ---------------------------------------------------------------------------
# Kayıtlar
# ---------------------------------------------------------------------------
def material_checks(ps, name, key, record, cryogenic, oxidizer):
    """Kriyojenik süneklik ve LOX uyumu denetimi."""
    sunek = record.get('cryogenic_ductility')
    lox = str(oxidizer or '').strip().lower() in CRYOGENIC_OXIDIZERS
    ti = 'titan' in str(record.get('name', '')).lower() \
        or key.startswith('ti')
    ok = (sunek == 'cryo_ductile' or not cryogenic) and not (lox and ti)
    ps.check(f'{name}_material', ok, material=key,
             kunye_id=(ps._cite('sp8109_ti', CITATIONS['sp8109_ti'])
                       if lox and ti else None),
             cryogenic_service=bool(cryogenic), cryogenic_ductility=sunek,
             oxygen_service=lox, reason=(
                 CITATIONS['sp8109_ti']['text'] if lox and ti else
                 'cryogenic ductility of this material is not established'
                 if not ok else 'acceptable'))


def dome_part(ps, pid):
    """L02 / H04 kaydı."""
    b = ps.b
    k = design_head(b)
    n, a = k['port']['count'], k['port']
    eksen = a['circle_radius_mm'] == 0.0
    if eksen:
        r_open = a['od_mm'] / 2.0
    else:
        r_open = (k['torch']['outer_diameter_mm'] / 2.0
                  if k['torch'] else 0.0)
    prof, et, egri = dome_profile(k['radius_mm'], k['thickness_mm'],
                                  k['skirt_mm'], r_open)
    delik = None
    if not eksen:
        delik = [{'op': 'bore', 'appearance': False, 'for_part':
                  inlet_id(b, 'ox', i, n), 'd_mm': a['od_mm'],
                  'axis': [1.0, 0.0, 0.0],
                  'ring_r_mm': a['circle_radius_mm'],
                  'angle_deg': 360.0 * i / n} for i in range(n)]
    dims = {
        'thickness_mm': ps.calc(
            k['thickness_mm'], 'design_head', 'asme_ug32d',
            f"required {k['required_mm']:.4g} mm at "
            f"{k['loads']['steady_Pa'] / 1e5:.4g} bar "
            f"({k['governing']} case governs), next standard plate, raised "
            'until every opening is reinforced',
            {'bore_mm': k['bore_mm'], 'allowable_MPa':
                k['allowable_Pa'] / 1e6, 'required_mm': k['required_mm']}),
        'inner_diameter_mm': ps.field(
            k['bore_mm'], k['bore_key']['field'], raw=k['bore_key']['raw'],
            unit=k['bore_key']['unit']),
        'inner_height_mm': ps.calc(
            k['height_mm'], 'design_head', 'sp8089_dome',
            '2:1 ellipse (quarter of the bore)' + (
                f" plus a {k['skirt_mm']:.4g} mm cylindrical skirt that keeps "
                'the spreading velocity at the limit' if k['skirt_mm'] else
                '; the spreading velocity is below the limit'))}
    if not eksen:
        dims['port_circle_radius_mm'] = ps.rule(
            a['circle_radius_mm'], 'DOME_PORT_POSITION_RULE', ASSUMED_RULES)
    rec = ps.part(
        pid, prof, dims, k['material'], tags=et, curve=egri, features=delik,
        cites=LOAD_CITES + ('asme_ug37',),
        safety=k['verdict'], supersedes=['L16' if pid == 'L02' else 'H02'],
        free_volume_mm3=dome_free_volume_mm3(k['radius_mm'], k['skirt_mm']),
        interfaces=[{'kind': 'butt_weld', 'with': (
            'L05' if pid == 'L02' else 'H01'), 'x_mm': 0.0,
            'r_mm': [k['radius_mm'], k['radius_mm'] + k['thickness_mm']],
            'note': 'full-penetration weld, or the head flange of F-CAD-2'}],
        declared=(
            'outer face is the parallel curve of the inner 2:1 ellipse, so '
            'the drawn wall is the calculated wall everywhere',
            'this dome is the forward pressure boundary: the flat closure is '
            'not drawn with it',
            'joint efficiency 1.0 (seamless or fully radiographed); bending '
            'at the dome-to-chamber junction is not modelled'))
    material_checks(ps, pid, k['material_key'], k['record'],
                    str(b.text('oxidizer_type')[0]).lower()
                    in CRYOGENIC_OXIDIZERS, b.text('oxidizer_type')[0])
    ps.check(f'{pid}_strength', k['verdict']['ok'], **{
        x: y for x, y in k['verdict'].items() if x != 'ok'})
    ps.check(f'{pid}_velocity',
             max(k['spread_velocity_m_s'], k['port_velocity_m_s'])
             <= DOME_VELOCITY_LIMIT_M_S * (1 + 1e-9),
             port_velocity_m_s=k['port_velocity_m_s'],
             spread_velocity_m_s=k['spread_velocity_m_s'],
             limit_m_s=DOME_VELOCITY_LIMIT_M_S)
    ps.check(f'{pid}_openings', a['ledger']['ok'] and (
        k['torch_ledger'] is None or k['torch_ledger']['ok']),
        inlet=a['ledger'], igniter=k['torch_ledger'],
        in_centre_zone=a['in_centre_zone'])
    return rec


def inlet_id(body, side, i, n):
    """Giriş ağzı parça kimliği (``L04-ox-1`` ...)."""
    if body.motor_type == 'hybrid':
        return 'H05' if n == 1 else f'H05-{i + 1}'
    return f'L04-{side}-{i + 1}'


#: Manifold yük ve kopma çarpanı künyeleri (kubbe, halka, ağız ortak).
LOAD_CITES = ('sp125_4_44', 'sp125_4_45', 'nasa5012c')


def ring_cites(h):
    return LOAD_CITES + (('asme_ug37',) if h['port'] else ()) + (
        ('sp8087_manifold',) if h.get('regenerative') else ())


def ring_dims(ps, h, pid, module_fn, velocity_text):
    """L03 ve L08'in ortak ölçü künyeleri."""
    return {
        'wall_thickness_mm': ps.calc(
            h['thickness_mm'], module_fn, 'torus_membrane',
            f"required {h['required_mm']:.4g} mm at "
            f"{h['loads']['steady_Pa'] / 1e5:.4g} bar ({h['governing']} case "
            'governs); manufacturing floor and next standard plate applied',
            {'required_mm': h['required_mm']}),
        'flow_radius_mm': ps.calc(
            h['r_flow_mm'], module_fn,
            'sp8089_ring' if pid == 'L03' else 'sp8087_manifold',
            velocity_text),
        'ring_centre_radius_mm': ps.rule(
            h['centre_r_mm'], 'RING_MANIFOLD_OPENING_RULE', ASSUMED_RULES)}


def fuel_ring_part(ps):
    """L03 kaydı."""
    h = design_fuel_ring(ps.b)
    f = h['feed']
    dims = ring_dims(
        ps, h, 'L03', 'design_fuel_ring',
        f"section velocity {h['velocity_m_s']:.4g} m/s against the "
        f"{h['velocity_limit_m_s']:.4g} m/s the injector circuit allows; "
        f"{h['branches']} branches")
    dims['axial_position_mm'] = ps.rule(
        h['centre_x_mm'], 'RING_MANIFOLD_POSITION_RULE', ASSUMED_RULES)
    g = f['direct']
    if g:
        dims['feed_passage_length_mm'] = ps.calc(
            g['length_mm'], 'direct_feed', 'sp8089_upstream',
            f"{g['count']} windows {g['width_mm']:.4g} mm wide, one per "
            'cooling channel, carry the coolant into the plate; loss '
            f"{100 * f['loss_fraction']:.2g} % of the orifice drop")
    else:
        dims['feed_passage_diameter_mm'] = ps.calc(
            f['diameter_mm'], 'design_fuel_ring', 'sp8089_upstream',
            f"{f['count']} radial passages carry the manifold area into the "
            f"plate; loss {100 * f['loss_fraction']:.2g} % of the orifice "
            'drop')
    r = h['ring']
    arayuz = [{'kind': 'fillet_or_full_penetration_weld', 'with':
               'L07' if h['regenerative'] else 'L05',
               'x_mm': list(r['feet_mm'])}]
    if g:
        ortak = {'kind': 'channel_windows', 'count': g['count'],
                 'width_mm': g['width_mm'], 'length_mm': g['length_mm'],
                 'x_mm': g['x_mm']}
        arayuz.append(dict(ortak, in_parts=['L05']))
        if g['r_to_mm'] is not None:
            arayuz.append(dict(ortak, in_parts=['L01'],
                               r_to_mm=g['r_to_mm']))
    else:
        arayuz.append({'kind': 'radial_bores', 'in_parts': (
            ['L07', 'L05', 'L01'] if h['regenerative']
            else ['L05', 'L01']), 'count': f['count'],
            'd_mm': f['diameter_mm'], 'x_mm': f['x_mm']})
    if h['regenerative']:
        ch, _y = ps.b.num('cooling_system.channel_height_mm')
        cw, _y = ps.b.num('cooling_system.channel_width_mm')
        nk, _y = ps.b.num('cooling_system.cooling_channels')
        arayuz.append({'kind': 'channel_windows', 'in_parts': ['L07'],
                       'count': int(nk) if nk else None, 'width_mm': cw,
                       'length_mm': CHANNEL_WINDOW_LENGTH_RATIO * (ch or 0.0),
                       'x_mm': h['channel_x_start_mm']})
    rec = ps.part(
        'L03', r['profile'], dims, h['material'], tags=r['tags'],
        curve=r['curve'], safety=h['verdict'], interfaces=arayuz,
        cites=ring_cites(h),
        features=[{'op': 'bore', 'appearance': False,
                   'for_part': inlet_id(ps.b, 'fuel', i, h['inlets']),
                   'd_mm': h['port']['od_mm'], 'axis': 'radial',
                   'x_mm': h['centre_x_mm'],
                   'angle_deg': 90.0 + 360.0 * i / h['inlets']}
                  for i in range(h['inlets'])] if h['port'] else None,
        torus_ring={'R_center_mm': h['centre_r_mm'],
                    'r_flow_mm': h['r_flow_mm'],
                    'wall_mm': h['thickness_mm'], 'x_mm': h['centre_x_mm']},
        declared=(
            'open C section welded to the outside of the chamber wall',
            ('the ring sits behind the head flange and joins the channels '
             '(pressure equalising collector); the plate is fed from the '
             'channel ends' if g else
             'on a regeneratively cooled chamber this ring is also the '
             'coolant outlet manifold: the channels discharge straight into '
             'it' if h['regenerative'] else
             'fed by the fuel inlet(s) on its crown'),
            'weld discontinuity stress is not modelled'))
    if g:
        ps.skip('L01', 'calc_not_available',
                'fuel galleries inside the injector plate, between the '
                f"{g['count']} feed windows on its rim and the inner fuel "
                'orifice circles, are not sized by any module; the windows '
                'reach the outermost fuel circle only',
                ['injector_design.fuel_gallery_width_mm'],
                suffix='-fuel-gallery')
    ps.check('L03_strength', h['verdict']['ok'], **{
        x: y for x, y in h['verdict'].items() if x != 'ok'})
    ps.check('L03_velocity', h['velocity_m_s']
             <= h['velocity_limit_m_s'] * (1 + 1e-9),
             velocity_m_s=h['velocity_m_s'],
             limit_m_s=h['velocity_limit_m_s'])
    ps.check('L03_feed_loss',
             f['loss_fraction'] <= UPSTREAM_LOSS_FRACTION_MAX,
             loss_fraction=f['loss_fraction'],
             limit=UPSTREAM_LOSS_FRACTION_MAX)
    if h['port']:
        ps.check('L03_opening', h['port']['ledger']['ok'],
                 inlet=h['port']['ledger'])
    return rec


def run_part(ps, pid, builder, suffix=''):
    """Parçayı kurar; eksik girdi adlı ``not_modelled`` kaydına döner."""
    try:
        return builder()
    except Missing as e:
        ps.skip(pid, e.code, e.reason, e.fields, suffix=suffix, **e.extra)
        return None


def size_parts(motor_data, motor_type, context=None):
    """L02 + L03 (sıvı) ya da H04 (hibrit). Katıda bu parçalar yoktur."""
    ps = PartSet(Body(motor_data, motor_type, context),
                 'hrma.analysis.part_manifold')
    if ps.b.motor_type == 'hybrid':
        run_part(ps, 'H04', lambda: dome_part(ps, 'H04'))
    elif ps.b.motor_type == 'liquid':
        run_part(ps, 'L02', lambda: dome_part(ps, 'L02'))
        run_part(ps, 'L03', lambda: fuel_ring_part(ps))
    return ps.result()
