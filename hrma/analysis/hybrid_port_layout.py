"""Motorun kullandığı port düzeni: istek → boyutlandırılmış tane → motor alanları.

V310 G3 (24 Ara 2026). ``/calculate`` isteğe bağlı ``port_layout`` alır; tane
``hybrid_grain_sizing`` ile (şekil portları ``hybrid_port_geometry``) kurulur ve
motorun çözücüsü çevreyi, alanı ve hidrolik çapı buradan okur. Port düzeni
karşılaştırması ile motor AYNI boyutlandırmayı çağırır.

ŞEKLİ DAİRE OLMAYAN TANENİN ZAMANDA YÜRÜMESİ
--------------------------------------------
Boşalan tankla (``transient_ballistics``) oksitleyici debisi tasarımınkinden
ayrılır. Portların gerilemesi yine tek bir eğri üstünde ilerler: akı paylaşımı
geometriden gelir, ``ṙ = a·G^n`` olduğundan debi yalnız eğri üstündeki HIZI
değiştirir, biçimi değil. Eğrinin ölçüsü ``s`` = toplam akıyla gerileyen
kalınlık [m]; ``PortPath`` akış alanını ``A(s)``, yakıt veren çevreyi ``S(s)``
ve her portun kalınlığını ``w_k(s)`` taşır. Eş portlu düzende bu tamdır;
farklı çaplı merkez portunda paylaşımın debiyle değişimi (sürtünme ∝ G^-0,2)
ihmal edilir.
"""

import math
from dataclasses import dataclass, replace

import numpy as np

from hrma.analysis import hybrid_port_geometry as hpg

#: Düzenler ve istedikleri ölçüler (karşılaştırma ucu da buradan okur).
SHAPES = {
    'single_circular': (),
    'circular_ring': ('count', 'center_port_ratio'),
    'wagon_wheel': ('count', 'center_port_ratio', 'fillet_radius_mm'),
    'double_d': ('fillet_radius_mm',),
    'star': ('points', 'valley_ratio', 'fillet_radius_mm'),
}
#: Karşılaştırma ucundaki düzenler; yıldız formdan seçilir.
COMPARED_SHAPES = ('single_circular', 'circular_ring', 'wagon_wheel',
                   'double_d')
#: Girdi sınırları (en az, en çok). Fizik sınırı değildir: formun kapısıdır;
#: kurulamayan kesiti çözücü kendi adıyla reddeder.
LIMITS = {'count': (2, 12), 'center_port_ratio': (0.0, 3.0),
          'points': (3, 12), 'valley_ratio': (0.05, 0.95),
          'fillet_radius_mm': (0.1, 50.0), 'residual_web_mm': (0.0, 40.0)}
OF_BASES = ('initial', 'average')
REQUEST_FIELDS = ('shape', 'count', 'center_port_ratio', 'fillet_radius_mm',
                  'residual_web_mm', 'of_basis', 'points', 'valley_ratio')
#: Hibrit formunun alan adları → düzenin alanları.
FORM_FIELDS = {'grain_shape': 'shape', 'grain_count': 'count',
               'grain_center_port_ratio': 'center_port_ratio',
               'grain_fillet_radius_mm': 'fillet_radius_mm',
               'grain_points': 'points', 'grain_valley_ratio': 'valley_ratio',
               'residual_web_thickness': 'residual_web_mm'}
#: Yanma sonunda bu kalınlığın altındaki duvar "bitti" sayılır [m] (yuvarlama).
WEB_GONE_M = 1e-7


class PortLayoutError(ValueError):
    """Adlı ret: ``code``, hangi alan ve kullanıcı cümlesi."""

    def __init__(self, code, message, field=None, **extra):
        super().__init__(message)
        self.code, self.extra = code, extra
        self.field = 'port_layout' + (f'.{field}' if field else '')

    def record(self):
        return dict(self.extra, field=self.field, reason=self.code,
                    message=str(self))


def from_request(data):
    """``/calculate`` gövdesi → motorun ``port_layout`` girdisi.

    ``port_layout`` nesnesi verilmişse odur; yoksa formun düz alanları
    (``grain_shape`` ve ölçüleri, artık et ``residual_web_thickness``)
    okunur. Şekil yoksa ``None``: motor eski yoldan yürür. Bozuk alan burada
    yükselmez, ret nesnesi olarak döner; motor onu ``calculate()`` başında
    formun alan adıyla yükseltir."""
    if not isinstance(data, dict):
        return None
    if data.get('port_layout') not in (None, ''):
        return data['port_layout']
    shape = data.get('grain_shape')
    if shape in (None, ''):
        return None
    try:
        raw = {'shape': shape}
        if isinstance(shape, str) and shape in SHAPES:
            for form, name in FORM_FIELDS.items():
                if name in SHAPES[shape] or name == 'residual_web_mm':
                    value = data.get(form)
                    raw[name] = None if value == '' else value
        return parse(raw)
    except PortLayoutError as exc:
        name = exc.field.rsplit('.', 1)[-1]
        exc.field = next((f for f, n in FORM_FIELDS.items() if n == name),
                         'grain_shape')
        return exc


@dataclass(frozen=True)
class LayoutRequest:
    """Süzülmüş istek; uzunluklar metre."""

    shape: str
    parameters: dict
    residual_web_m: float
    of_basis: str = 'initial'

    def echo(self):
        """İsteğin formdaki hâli (projeye yazılan ve geri okunan alanlar)."""
        return dict({(k[:-2] + '_mm' if k.endswith('_m') else k):
                     (v * 1e3 if k.endswith('_m') else v)
                     for k, v in self.parameters.items()}, shape=self.shape,
                    residual_web_mm=None if self.residual_web_m is None
                    else self.residual_web_m * 1e3,
                    of_basis=self.of_basis)


def _number(raw, name, integer=False):
    value = raw.get(name)
    if value is None:
        raise PortLayoutError('port_layout_field_missing',
                              f'The fuel port layout needs {name}.', name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or (integer and value != int(value)):
        raise PortLayoutError(
            'port_layout_field_invalid', f'{name} of the fuel port layout '
            'must be a ' + ('whole ' if integer else '') + 'number.', name)
    low, high = LIMITS[name]
    if not low <= value <= high:
        raise PortLayoutError(
            'port_layout_field_out_of_range', f'{name} of the fuel port '
            f'layout must be between {low:g} and {high:g}.', name,
            band=[low, high])
    return int(value) if integer else float(value)


def parse(raw):
    """``port_layout`` alanı → :class:`LayoutRequest`; boşsa ``None``."""
    if raw is None or raw == '':
        return None
    if isinstance(raw, PortLayoutError):
        raise raw
    if isinstance(raw, LayoutRequest):
        return raw
    if not isinstance(raw, dict):
        raise PortLayoutError('port_layout_invalid', 'port_layout must be an '
                              'object with the port shape and its sizes.')
    unknown = sorted(set(map(str, raw)) - set(REQUEST_FIELDS))
    if unknown:
        raise PortLayoutError(
            'port_layout_field_unknown', 'port_layout has fields that are not '
            'read: ' + ', '.join(k[:40] for k in unknown[:6]) + '.')
    shape = raw.get('shape')
    if not isinstance(shape, str) or shape not in SHAPES:
        raise PortLayoutError('port_layout_shape_unknown', 'The port shape '
                              'must be one of ' + ', '.join(SHAPES) + '.',
                              'shape')
    parameters = {}
    for name in SHAPES[shape]:
        value = _number(raw, name, integer=name in ('count', 'points'))
        parameters[name[:-3] + '_m' if name.endswith('_mm') else name] = (
            value * 1e-3 if name.endswith('_mm') else value)
    if raw.get('residual_web_mm') is None:
        if shape != 'single_circular':
            raise PortLayoutError(
                'residual_web_required', 'Enter the fuel web left at the end '
                'of the burn (mm): with 0 mm the walls between the ports burn '
                'through; 0 is accepted only when you type it.',
                'residual_web_mm')
        web = None              # tek port: formun artık eti geçerli
    else:
        web = 1e-3 * _number(raw, 'residual_web_mm')
    basis = raw.get('of_basis', 'initial')
    if basis not in OF_BASES:
        raise PortLayoutError('port_layout_field_invalid', 'of_basis must be '
                              'initial or average.', 'of_basis')
    return LayoutRequest(shape, parameters, web, basis)


# ---------------------------------------------------------------------------
# Yanma eğrisi: A(s), S(s), w_k(s)
# ---------------------------------------------------------------------------
class PortPath:
    """Tane kesitinin yanma eğrisi. Koordinat ``D = D_h0 + 2·s`` [m].

    ``s`` toplam oksitleyici akısıyla (``ṁ_ox/A``) gerileyen kalınlıktır; bu
    yüzden dairesel yürüyüşün adımı (``D += 2·ṙ·dt``, ``ṙ = a·G^n``) aynen
    geçerlidir. Tek türde port varsa ``s`` portun kendi kalınlığıdır."""

    def __init__(self, sizing, bulk_rate, fuel_density):
        h, ps = sizing.history, sizing.port_set
        t = np.asarray(h['time_s'])
        webs = {p.name: np.maximum(h['web_m'][p.name], 0.0) for p in ps.ports}
        self.flow_area = sum(p.count * np.array(
            [p.free_area_m2(float(w)) for w in webs[p.name]])
            for p in ps.ports)
        self.burning = sum(p.count * np.array(
            [p.free_perimeter_m(float(w)) for w in webs[p.name]])
            for p in ps.ports)
        rate = np.asarray(bulk_rate)
        if len(ps.ports) == 1:
            self.s = webs[ps.ports[0].name]
            effective = self.burning
        else:
            self.s = np.concatenate([[0.0], np.cumsum(
                0.5 * (rate[1:] + rate[:-1]) * np.diff(t))])
            effective = sum(p.count * np.array(
                [p.free_perimeter_m(float(w)) for w in webs[p.name]])
                * h['regression_rate_m_s'][p.name] for p in ps.ports) / rate
        #: Yakıt veren çevre: ``ṁ_f = ρ_f·S·L·ṙ(G_toplam)``.
        self.effective = effective
        self.webs = webs
        self.hydraulic = 4.0 * self.flow_area / self.burning
        self.d0 = float(self.hydraulic[0])
        self.d_max = self.d0 + 2.0 * float(self.s[-1])
        self.length_m = sizing.length_m
        self.fuel_kg = float(fuel_density * sizing.length_m
                             * (self.flow_area[-1] - self.flow_area[0]))

    def _at(self, D, table):
        s = np.clip(0.5 * (np.asarray(D, float) - self.d0), 0.0, self.s[-1])
        out = np.interp(s, self.s, table)
        return out if np.ndim(D) else float(out)

    def flow_area_m2(self, D):
        return self._at(D, self.flow_area)

    def fuel_perimeter_m(self, D):
        return self._at(D, self.effective)

    def hydraulic_diameter_m(self, D):
        return self._at(D, self.hydraulic)

    def webs_m(self, D):
        return {n: self._at(D, w) for n, w in self.webs.items()}

    def fuel_flow_kg_s(self, D, rate_m_s, fuel_density):
        return fuel_density * self.fuel_perimeter_m(D) * self.length_m \
            * rate_m_s


# ---------------------------------------------------------------------------
# Boyutlandırma
# ---------------------------------------------------------------------------
class PortGrain:
    """Motorun portlu tanesi: kesit, boy, yanma geçmişi ve kütleler."""

    def __init__(self, request, sizing, path, fuel_density, outer_diameter_m,
                 split_basis):
        self.request, self.sizing, self.path = request, sizing, path
        self.fuel_density = fuel_density
        self.split_basis = split_basis
        self.length_m = sizing.length_m
        self.webs_m = dict(sizing.webs_m)
        self.port_set = self._in_case(outer_diameter_m)

    def _in_case(self, outer_diameter_m):
        """Kullanıcının daha geniş kamarasında tane cidara kadar dolar."""
        ps = self.sizing.port_set
        D = outer_diameter_m or ps.outer_diameter_m
        if D <= ps.outer_diameter_m * (1.0 + 1e-12):
            return ps
        dims = {k: v for k, v in ps.parameters.items() if k != 'inner_arc'}
        genis = hpg.SHAPES[ps.shape](grain_diameter_m=D, **dims)
        genis.set_webs(self.webs_m)
        return genis

    @property
    def required_outer_diameter_m(self):
        return self.sizing.port_set.outer_diameter_m

    @property
    def outer_diameter_m(self):
        return self.port_set.outer_diameter_m

    @property
    def port_count(self):
        return sum(p.count for p in self.port_set.ports)

    def _sum(self, method, webs):
        return float(sum(p.count * getattr(p, method)(webs[p.name])
                         for p in self.port_set.ports))

    def flow_area_m2(self, share=0.0):
        """Toplam akış alanı; ``share`` = yanan kalınlık payı (0 … 1)."""
        return self._sum('free_area_m2',
                         {n: share * w for n, w in self.webs_m.items()})

    def burning_perimeter_m(self, share=0.0):
        return self._sum('free_perimeter_m',
                         {n: share * w for n, w in self.webs_m.items()})

    def hydraulic_diameter_m(self, share=0.0):
        return 4.0 * self.flow_area_m2(share) / self.burning_perimeter_m(share)

    # -- kütleler ----------------------------------------------------------
    def fuel_loaded_kg(self):
        return self.fuel_density * self.length_m \
            * self.port_set.initial_fuel_area_m2()

    def fuel_burned_kg(self):
        return self.fuel_density * self.length_m * (
            self.flow_area_m2(1.0) - self.flow_area_m2(0.0))

    def fuel_residual_kg(self):
        """Yanma sonunda kalan kesit (birleşme ve cidar dahil, ``state``)."""
        return self.fuel_density * self.length_m \
            * self.port_set.residual_area_m2()

    def unsupported_fuel_kg(self):
        """Yanma sonunda dış cidara bağı kalmayan yakıt."""
        out = 0.0
        for f in (1.0, 1.0 + 1e-6):     # web sıfıra tam inerken ada ince bağlı
            state = self.port_set.state({n: w * f
                                         for n, w in self.webs_m.items()})
            out = sum(state.detached_fuel_areas_m2) or out
        return self.fuel_density * self.length_m * float(out)

    # -- kalan duvarlar ----------------------------------------------------
    def _walls(self, to_case):
        """Kalan duvarlar; yuvarlama artığı kadar olanı 0 sayılır."""
        walls = [g - self.webs_m[b] - (0.0 if a == 'wall' else self.webs_m[a])
                 for a, b, g in self.port_set.gaps if (a == 'wall') == to_case]
        return [w if w > WEB_GONE_M else 0.0 for w in walls]

    def wall_to_case_m(self):
        return min(self._walls(True))

    def wall_between_ports_m(self):
        """Portlar arasında kalan en ince duvar; tek portta ``None``."""
        walls = self._walls(False)
        return min(walls) if walls else None

    # -- yanıt -------------------------------------------------------------
    def block(self):
        """``grain_design.port_layout``."""
        b, ps = self.sizing.block, self.port_set
        between = self.wall_between_ports_m()
        return {
            'status': 'ok', 'request': self.request.echo(),
            'shape': ps.shape,
            'dimensions': b['dimensions'],
            'outer_diameter_mm': ps.outer_diameter_m * 1e3,
            'required_outer_diameter_mm':
                self.required_outer_diameter_m * 1e3,
            'length_mm': self.length_m * 1e3,
            'port_count': self.port_count,
            'ports': b['ports'],
            'flow_area_initial_m2': self.flow_area_m2(0.0),
            'flow_area_final_m2': self.flow_area_m2(1.0),
            'burning_perimeter_initial_m': self.burning_perimeter_m(0.0),
            'burning_perimeter_final_m': self.burning_perimeter_m(1.0),
            'burning_area_initial_m2':
                self.burning_perimeter_m(0.0) * self.length_m,
            'hydraulic_diameter_initial_mm':
                self.hydraulic_diameter_m(0.0) * 1e3,
            'hydraulic_diameter_final_mm':
                self.hydraulic_diameter_m(1.0) * 1e3,
            'residual_web_mm': (self.request.residual_web_m or 0.0) * 1e3,
            'wall_between_ports_final_mm':
                None if between is None else between * 1e3,
            'wall_to_case_final_mm': self.wall_to_case_m() * 1e3,
            'unsupported_fuel_at_burnout_kg': self.unsupported_fuel_kg(),
            'of_basis': self.request.of_basis,
            'of_ratio_average': b['of_ratio_average'],
            'port_split_basis': self.split_basis,
            'web_strength_status': 'not_evaluated',
            'basis': b['basis'],
            'source': b['source'],
        }


def port_gas_viscosity(fuel, oxidizer, pressure_pa):
    """``(μ [Pa·s], dayanak)``: karşılaştırma ucunun kullandığı alev gazı."""
    from hrma.analysis import hybrid_regression_models as hrm
    from hrma.analysis.hybrid_combustion_efficiency import (
        DEFAULT_VISCOSITY_PA_S)
    try:
        first = hrm.flame_state(fuel, oxidizer, pressure_pa, 1000.0)
        gas = hrm.flame_state(fuel, oxidizer, pressure_pa,
                              first.temperature_k - 1.0)
        return gas.viscosity_pa_s, gas.basis
    except (ValueError, LookupError, RuntimeError, ArithmeticError):
        return DEFAULT_VISCOSITY_PA_S, 'default combustion gas viscosity'


def size_for_motor(request, *, oxidizer_flow_kg_s, of_ratio, burn_time_s,
                   initial_flux_kg_m2_s, fuel_density_kg_m3, regression_a,
                   regression_n, regression_source, flux_mode='ox',
                   chamber_diameter_m=None, viscosity=None, thrust_n=None,
                   cstar_of=None, l_over_d_max=1e3):
    """İstek + motorun debisi → :class:`PortGrain`.

    Akı kapısı burada YOKTUR: motorun kendi taşma hükmü akıyı ayrıca
    denetler. Kurulamayan kesit çözücünün adıyla reddedilir."""
    from hrma.analysis import hybrid_grain_sizing as hgs
    mixed = request.parameters.get('center_port_ratio', 0) > 0
    mu, gas_basis = (viscosity() if mixed and viscosity else (None, None))
    if mu is None:
        from hrma.analysis.hybrid_combustion_efficiency import (
            DEFAULT_VISCOSITY_PA_S)
        mu = DEFAULT_VISCOSITY_PA_S
    req = hgs.GrainRequirement(
        oxidizer_flow_kg_s=oxidizer_flow_kg_s, of_ratio=of_ratio,
        burn_time_s=burn_time_s, initial_flux_kg_m2_s=initial_flux_kg_m2_s,
        flux_limit_kg_m2_s=1e3 * initial_flux_kg_m2_s,
        fuel_density_kg_m3=fuel_density_kg_m3, l_over_d_max=l_over_d_max,
        of_basis=request.of_basis,
        residual_web_m=request.residual_web_m or 0.0, thrust_n=thrust_n)
    law = hgs.RegressionLaw(regression_a, regression_n, 'motor',
                            regression_source)
    flow = hgs.PortFlow(mu, flux_mode)
    try:
        sizing = hgs.size_grain(request.shape, request.parameters, req, law,
                                cstar_of, flow=flow)
    except (hgs.GrainSizingError, hpg.PortGeometryError) as exc:
        raise PortLayoutError(exc.code, 'The selected fuel port layout cannot '
                              'be built for this motor: ' + str(exc).split(
                                  ': ', 1)[-1] + '.') from None
    need = sizing.port_set.outer_diameter_m
    if chamber_diameter_m and chamber_diameter_m < need * (1.0 - 1e-12):
        need_mm = math.ceil(need * 1e4 - 1e-9) / 10.0
        raise PortLayoutError(
            'grain_envelope_too_small_for_final_ports',
            f'No design was published: the chamber diameter '
            f'{chamber_diameter_m * 1e3:.1f} mm is below the {need_mm:.1f} mm '
            f'that the selected fuel port layout needs for this burn. Enter '
            f'at least {need_mm:.1f} mm, or leave the field at 0.',
            submitted=chamber_diameter_m * 1e3, required_min=need_mm,
            unit='mm')
    area = sum(p.count * np.array([p.free_area_m2(max(float(w), 0.0)) for w in
                                   sizing.history['web_m'][p.name]])
               for p in sizing.port_set.ports)
    if flux_mode == 'ox':
        bulk = np.array([law.rate_m_s(oxidizer_flow_kg_s / a) for a in area])
    else:       # tek yığın akış: aynı akı tabanı, düzenin hidrolik çapıyla
        rate = hgs._rate_fn(law, replace(
            flow, fuel_density_kg_m3=fuel_density_kg_m3,
            length_m=sizing.length_m))
        per = sum(p.count * np.array(
            [p.free_perimeter_m(max(float(w), 0.0)) for w in
             sizing.history['web_m'][p.name]]) for p in sizing.port_set.ports)
        bulk = np.array([rate(oxidizer_flow_kg_s / a, 4.0 * a / q)
                         for a, q in zip(area, per)])
    path = PortPath(sizing, bulk, fuel_density_kg_m3)
    return PortGrain(
        request, sizing, path, fuel_density_kg_m3, chamber_diameter_m,
        'one port type: equal split' if len(sizing.port_set.ports) == 1 else
        'equal pressure drop: inlet, fuel addition, wall friction'
        + (f' ({gas_basis})' if gas_basis else ''))


# ---------------------------------------------------------------------------
# Zamana bağlı yürüyüş (boşalan tank)
# ---------------------------------------------------------------------------
class _PortPathView:
    """Motorun, dairesel yürüyüşün okuduğu dört alanı düzenden gelen hâli.

    ``transient_ballistics.web_limit`` tek portlu motorda sınırı ``D_ch`` ve
    ``m_fuel``den okur; burada ikisi yanma eğrisinin sonudur. Başka her alan ve
    yazma işlemi asıl motora gider."""

    _OWN = {'D_port_initial', 'port_count', 'D_ch', 'residual_web', 'm_fuel'}

    def __init__(self, engine, path):
        object.__setattr__(self, '_engine', engine)
        object.__setattr__(self, 'path', path)
        object.__setattr__(self, '_values', {
            'D_port_initial': path.d0, 'port_count': 1, 'D_ch': path.d_max,
            'residual_web': 0.0, 'm_fuel': path.fuel_kg})

    def __getattr__(self, name):
        if name in _PortPathView._OWN:
            return object.__getattribute__(self, '_values')[name]
        return getattr(object.__getattribute__(self, '_engine'), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, '_engine'), name, value)


def transient_solver(engine, **options):
    """``TransientBallistics``; motorun port düzeni varsa onun kesitiyle."""
    from hrma.analysis import transient_ballistics as tbm
    grain = getattr(engine, 'port_grain', None)
    if grain is None:
        return tbm.TransientBallistics(engine, **options)
    path = grain.path

    class LayoutBallistics(tbm.TransientBallistics):
        def _port_state(self, D, _count):
            """``(akış alanı, hidrolik çap, daire sayısı eşdeğeri)``: yakıt
            debisi ``ρ_f·S·L·ṙ`` dairesel bağıntıdan tam çıksın diye sayı
            ``S/(π·D_h)``dir (tam sayı olması gerekmez)."""
            dh = path.hydraulic_diameter_m(D)
            return (path.flow_area_m2(D), dh,
                    path.fuel_perimeter_m(D) / (math.pi * dh))

        def _blowdown_kapanisi(self, D, _area, count, At, Pc_guess):
            """Aynı kapanış; akış alanı ve yakıt çevresi yanma eğrisinden."""
            area, dh, count = self._port_state(D, count)
            return super()._blowdown_kapanisi(dh, area, count, At, Pc_guess)

        def solve(self, *args, **kwargs):
            if self.feed_mode != 'blowdown' and not hasattr(
                    tbm.TransientBallistics, '_port_state'):
                raise PortLayoutError(
                    'port_layout_transient_regulated', 'With a selected port '
                    'layout the regulated time history is the thrust curve of '
                    'the motor result; it is not solved a second time here.')
            sol = super().solve(*args, **kwargs)
            D = np.asarray(sol['port_diameter'], float)
            sol['port_diameter'] = path.hydraulic_diameter_m(D)
            sol['port_web_m'] = path.webs_m(D)
            return sol

    return LayoutBallistics(_PortPathView(engine, path), **options)


def layout_chamber(engine, chamber):
    """``nitrous_feed_coupling.HybridChamber``in, motorun port düzeniyle hâli.

    Oda alanları aynı kalır; yakıt debisi düzenin akış alanından ve yakıt
    veren çevresinden gelir. Koordinat yine ``D = D_h0 + 2·s``."""
    grain = getattr(engine, 'port_grain', None)
    if grain is None:
        return chamber
    path = grain.path

    class LayoutChamber(type(chamber)):
        def fuel_flow(self, mdot_ox, D):
            if mdot_ox <= 0.0 or D >= self.max_port_diameter_m:
                return 0.0, 0.0
            r = self.a * (mdot_ox / path.flow_area_m2(D)) ** self.n
            return path.fuel_flow_kg_s(D, r, self.fuel_density_kg_m3), r

    return LayoutChamber(**{f: getattr(chamber, f)
                            for f in chamber.__dataclass_fields__})
