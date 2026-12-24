"""Bir ve iki değişkenli parametrik tarama: katı, sıvı ve hibrit motor.

İLKE. Her nokta gerçek motordur: noktanın gövdesi hesap ucuna
(``/calculate_solid``, ``/calculate_liquid``, ``/calculate``) aynen verilir ve
çıktı o yanıttan OKUNUR. Burada itki, basınç ya da Isp formülü yazılmaz.
``point['request_changes']`` taban gövdeye uygulanınca aynı motor aynı
``result_id`` ile yeniden bulunur.

ÇÖZÜCÜNÜN ÇIKTISI OLAN İKİ DEĞİŞKEN. Katı çözücü boğaz çapını oda
basıncından, genişleme oranını ortam basıncından KENDİSİ boyutlandırır
(yanıtta ``unwired_inputs.computed_by_solver``); gövdede gönderilen değer
okunmaz. Bu yüzden ikisi ters çözülür:

- boğaz çapı: istenen çapı veren oda basıncı bulunur (motorun kendi
  ``_estimate_throat_diameter`` işleviyle) ve gövdeye oda basıncı yazılır;
- genişleme oranı: istenen orana tam genişleyen ortam basıncı bulunur
  (``_estimate_expansion_ratio``). İtki, Isp ve toplam itki kullanıcının KENDİ
  ortamında, aynı nozulla değerlendirilir (motorun ``_thrust_coefficient_state``
  işlevi; motorun deniz seviyesi Isp'sini kurduğu yolun aynısı).

Parçalı yanma yasasında (KNDX, KNSB) çap-basınç eğrisi rejim sınırında
sıçrar: sıçramanın içindeki çapı veren tasarım basıncı yoktur, nokta nedeniyle
düşer. Birden çok kök varsa EN DÜŞÜK basınçlı olan alınır: ateşlemede basınç
aşağıdan yükselir ve ilk dengede durur.

DONANIM SABİT / YENİDEN TASARIM (``hold``). ``design_pressure``: her noktada
tasarım basıncı aynı kalır, motor boğazı ve kasayı yeniden boyutlandırır.
``hardware``: boğaz çapı ve kasa eti taban motorunkidir, basınç serbesttir.
Tane sıcaklığında (soğuk/sıcak gün, aynı motor) ve boğaz çapında (aynı kasaya
başka boğaz) varsayılan ``hardware``dir. Boğaz taranırken ``design_pressure``
kasanın her noktada yeni basınca göre boyutlandırılması demektir.

ÇİZİLMEYEN NOKTA. ``drawable`` yalnız hesap geçerliyse (``result_validity``)
VE nokta sınırların içindeyse doğrudur. Geçersiz noktanın çıktısı ``None``dır;
emniyetsiz noktanın çıktısı durur (sınır çizgisi onunla bulunur) ama çizilmez.
Emniyet hükmü programın kendi imalat kapısından
(``cad_visualization.manufacturing_safety_refusals``), kritik uyarılardan ve
tasarım emniyet katsayısından gelir; burada yeni eşik yazılmaz.

BELİRLENİMCİLİK. Sonuç gövdesinde süre ve saat yoktur; aynı istek aynı gövdeyi
verir.
"""

import contextlib
import io
import json
import math

SWEEP_SCHEMA = 'hrma-sweep/1'

#: Nokta sayısı sınırları. Tek eksen: eski parametrik uçla aynı sınır
#: (``app.PARAMETRIC_MAX_STEPS`` = 100) artı uçlar dâhil 101. İki eksen: 21 x 21.
MAX_POINTS_PER_AXIS = 101
MAX_POINTS_TOTAL = 441
MIN_POINTS_PER_AXIS = 2

HOLD_PRESSURE = 'design_pressure'
HOLD_HARDWARE = 'hardware'
HOLDS = (HOLD_PRESSURE, HOLD_HARDWARE)

STATE_OK = 'ok'
STATE_UNSAFE = 'unsafe'
STATE_REJECTED = 'rejected'
STATE_NOT_CONVERGED = 'not_converged'
STATE_NOT_EVALUATED = 'not_evaluated'

#: Ters çözümün bağıl adımı ve gövdeye yazılan anlamlı basamak sayısı.
_ROOT_RTOL = 1e-14
_REQUEST_DIGITS = 12
#: Değerin gerçekten uygulandığını sınayan okuma toleransı (bağıl).
_READBACK_RTOL = 1e-9
#: Ters çözülen boğaz/genişleme oranının kabul payı (bağıl).
_TARGET_RTOL = 1e-10
#: Emniyet katsayısı karşılaştırmasında yuvarlama payı: boyutlandırılan cidar
#: hedefi son bitte 2.4999999999999996 diye geri okuyor.
_SF_RTOL = 1e-9


class SweepRequestError(ValueError):
    """İstek taramaya çevrilemedi; ``field`` hatalı alanın adıdır."""

    def __init__(self, code, message, field=None, **values):
        super().__init__(message)
        self.code = code
        self.field = field
        self.values = values

    def body(self):
        return dict({'status': 'error', 'error': self.code,
                     'field': self.field, 'message': str(self)}, **self.values)


# ---------------------------------------------------------------------------
# Değişken ve çıktı tabloları
# ---------------------------------------------------------------------------
#: NASA CEA tek duyarlıklı (float32) hesaplar; yayımlanan genişleme oranı bu
#: mertebede basamaklıdır (ölçüldü: ε = 6 çevresinde 7e-8).
_CEA_RTOL = 1e-6


def _dig(node, path):
    for key in path.split('.'):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


#: Değişken -> tanım. ``readback``: yanıtta değerin geri okunduğu yol; yoksa
#: değerin uygulandığı ``rejected_inputs`` boşluğundan anlaşılır. ``limits``:
#: ``FORM_LIMITS`` satırı ya da çözücünün okuduğu bant (yer adıyla).
_SOLID_VARIABLES = {
    'grain_length': {'unit': 'mm', 'kind': 'number',
                     'readback': 'grain_length', 'form': 'grain_length'},
    'core_diameter': {'unit': 'mm', 'kind': 'number',
                      'readback': 'core_diameter'},
    'outer_diameter': {'unit': 'mm', 'kind': 'number',
                       'readback': 'grain_design.outer_diameter_mm',
                       'engine': 'SOLID_OUTER_DIAMETER_RANGE_MM'},
    'grain_count': {'unit': '', 'kind': 'integer',
                    'readback': 'grain_design.number_of_segments',
                    'design_point': (1, 'max_segments'),
                    'grain_types': ('bates',)},
    'throat_diameter': {'unit': 'mm', 'kind': 'number', 'solved_with':
                        'chamber_pressure', 'readback': 'throat_diameter',
                        'default_hold': HOLD_HARDWARE},
    'expansion_ratio': {'unit': '', 'kind': 'number', 'solved_with':
                        'atm_pressure', 'readback': 'expansion_ratio',
                        'readback_rtol': _CEA_RTOL},
    'initial_temp': {'unit': 'K', 'kind': 'number',
                     'default_hold': HOLD_HARDWARE},
    'propellant_type': {'unit': '', 'kind': 'catalog',
                        'readback': 'propellant_type'},
    'case_thickness': {'unit': 'mm', 'kind': 'number',
                       'readback': 'case_geometry.wall_thickness_mm'},
    'chamber_pressure': {'unit': 'bar', 'kind': 'number',
                         'readback': 'chamber_pressure',
                         'form': 'chamber_pressure'},
}

_LIQUID_VARIABLES = {
    'thrust': {'unit': 'N', 'kind': 'number', 'readback': 'thrust',
               'form': 'thrust'},
    'chamber_pressure': {'unit': 'bar', 'kind': 'number',
                         'readback': 'chamber_pressure',
                         'form': 'chamber_pressure'},
    'mixture_ratio': {'unit': '', 'kind': 'number',
                      'readback': 'mixture_ratio', 'form': 'mixture_ratio'},
    'nozzle_expansion_ratio': {'unit': '', 'kind': 'number',
                               'readback': 'expansion_ratio'},
}

_HYBRID_VARIABLES = {
    'thrust': {'unit': 'N', 'kind': 'number', 'readback': 'motor.thrust'},
    'chamber_pressure': {'unit': 'bar', 'kind': 'number',
                         'readback': 'motor.chamber_pressure'},
    'of_ratio': {'unit': '', 'kind': 'number', 'readback': 'motor.of_ratio'},
    'expansion_ratio': {'unit': '', 'kind': 'number',
                        'readback': 'motor.expansion_ratio'},
}

#: Çıktı -> (birim, yanıttaki yol, çarpan). Yol ``None`` ise ``_derived``
#: işlevinden gelir (yanıttaki dizilerin en büyüğü/en küçüğü, oranı).
_SOLID_OUTPUTS = {
    'average_thrust_n': ('N', 'average_thrust', 1),
    'peak_thrust_n': ('N', 'max_thrust', 1),
    'total_impulse_ns': ('N·s', 'total_impulse', 1),
    'isp_s': ('s', 'specific_impulse', 1),
    'isp_vacuum_s': ('s', 'isp_vacuum', 1),
    'peak_pressure_bar': (
        'bar', 'safety_analysis.pressure_safety.max_operating_pressure_bar',
        1),
    'allowable_pressure_bar': ('bar', None, 1),
    'burn_time_s': ('s', 'burn_time', 1),
    'kn_initial': ('', 'grain_design.Kn_initial', 1),
    'kn_max': ('', None, 1),
    'kn_min': ('', None, 1),
    'case_safety_factor': (
        '', 'structural_analysis.case_analysis.safety_factor', 1),
    'case_thickness_mm': (
        'mm', 'structural_analysis.case_analysis.wall_thickness_mm', 1),
    'throat_heat_flux_w_m2': (
        'W/m²', 'heat_transfer_analysis.gas_side_analysis.throat_heat_flux',
        1),
    'throat_mass_flux_kg_m2_s': ('kg/m²·s', None, 1),
    'propellant_mass_kg': ('kg', 'propellant_mass', 1),
    'loaded_mass_kg': ('kg', 'design_summary.masses.total_mass_kg', 1),
    'throat_diameter_mm': ('mm', 'throat_diameter', 1),
    'exit_diameter_mm': ('mm', 'exit_diameter', 1),
    'expansion_ratio': ('', 'expansion_ratio', 1),
}
_SOLID_TEXT_OUTPUTS = {'impulse_class': 'openrocket.motor_summary.motor_class'}

_LIQUID_OUTPUTS = {
    'thrust_n': ('N', 'thrust', 1),
    'thrust_vacuum_n': ('N', 'thrust_vacuum', 1),
    'isp_s': ('s', 'isp_design_ambient', 1),
    'isp_vacuum_s': ('s', 'isp_vacuum', 1),
    'c_star_m_s': ('m/s', 'c_star', 1),
    'chamber_temperature_k': ('K', 'chamber_temperature', 1),
    'total_mass_flow_kg_s': ('kg/s', 'total_mass_flow', 1),
    'throat_diameter_mm': ('mm', 'throat_diameter_mm', 1),
    'exit_diameter_mm': ('mm', 'exit_diameter_mm', 1),
    'engine_mass_kg': ('kg', 'engine_mass_estimate', 1),
    'wall_temperature_k': ('K', 'cooling_system.wall_temperature_solved_K', 1),
    'chamber_safety_factor': (
        '', 'structural_analysis.chamber_structure.wall_stack_safety_factor',
        1),
}

_HYBRID_OUTPUTS = {
    'thrust_n': ('N', 'motor.thrust', 1),
    'isp_s': ('s', 'motor.isp', 1),
    'isp_vacuum_s': ('s', 'motor.vacuum_isp', 1),
    'total_impulse_ns': ('N·s', 'motor.total_impulse', 1),
    'burn_time_s': ('s', 'motor.burn_time', 1),
    'c_star_m_s': ('m/s', 'motor.c_star', 1),
    'thrust_coefficient': ('', 'motor.cf', 1),
    'throat_diameter_mm': ('mm', 'motor.throat_diameter', 1000),
    'exit_diameter_mm': ('mm', 'motor.exit_diameter', 1000),
    'expansion_ratio': ('', 'motor.expansion_ratio', 1),
    'propellant_mass_kg': ('kg', 'motor.propellant_mass_total', 1),
}

SWEEP_MOTORS = {
    'solid': {'endpoint': '/calculate_solid', 'variables': _SOLID_VARIABLES,
              'outputs': _SOLID_OUTPUTS, 'text_outputs': _SOLID_TEXT_OUTPUTS,
              'form': 'solid'},
    'liquid': {'endpoint': '/calculate_liquid',
               'variables': _LIQUID_VARIABLES, 'outputs': _LIQUID_OUTPUTS,
               'text_outputs': {}, 'form': 'liquid'},
    'hybrid': {'endpoint': '/calculate', 'variables': _HYBRID_VARIABLES,
               'outputs': _HYBRID_OUTPUTS, 'text_outputs': {}, 'form': None},
}

#: Barut değişince gövdeden çıkan alanlar: eski barutun katalog değerleridir,
#: yeni barutla birlikte kalırsa hesap karışık bir itici olurdu. Çıkınca motor
#: hepsini yeni kaydın kendi satırından okur.
PROPELLANT_BOUND_FIELDS = (
    'propellant_name', 'density', 'burn_rate_a', 'burn_rate_n',
    'burn_rate_preset', 'burn_rate_law', 'flame_temp', 'molecular_weight',
    'gamma', 'char_velocity', 'erosive_k', 'temp_coeff', 'heat_value',
    'c_star', 'chamber_temperature', 'temp_coeff_override',
    'erosive_k_override')


def variable_limits(motor_type, name):
    """Kabul edilen aralık ``(alt, üst)`` ya da ``None`` (bant noktaya bağlı).

    Sayılar programın kendi tablolarından okunur; burada bant yazılmaz.
    """
    spec = SWEEP_MOTORS[motor_type]
    row = spec['variables'][name]
    if row.get('form') and spec['form']:
        from hrma.validation.motor_validation import FORM_LIMITS
        low, high = FORM_LIMITS[spec['form']][row['form']][:2]
        return float(low), float(high)
    if row.get('engine'):
        from hrma.engines import solid_rocket_engine
        low, high = getattr(solid_rocket_engine, row['engine'])
        return float(low), float(high)
    if row.get('design_point'):
        from hrma.engines.solid_rocket_engine import SOLID_DESIGN_POINT
        low, high = row['design_point']
        return float(low), float(SOLID_DESIGN_POINT[high])
    return None


def catalog_values():
    """Taranabilir barut anahtarları, katalog sırasıyla."""
    from hrma.data.propellants_db import PROPELLANTS
    return list(PROPELLANTS)


def describe():
    """Uç için yetenek tablosu: değişkenler, çıktılar, birimler, sınırlar."""
    out = {}
    for motor_type, spec in SWEEP_MOTORS.items():
        variables = []
        for name, row in spec['variables'].items():
            limits = variable_limits(motor_type, name)
            entry = {
                'field': name, 'unit': row['unit'], 'kind': row['kind'],
                'accepted_range': list(limits) if limits else None,
                'solved_with': row.get('solved_with'),
                'grain_types': list(row['grain_types'])
                if row.get('grain_types') else None,
                'default_hold': (row.get('default_hold', HOLD_PRESSURE)
                                 if motor_type == 'solid' else None)}
            if row['kind'] == 'catalog':
                entry['choices'] = catalog_values()
            variables.append(entry)
        out[motor_type] = {
            'endpoint': spec['endpoint'], 'variables': variables,
            'outputs': [{'field': k, 'unit': v[0]}
                        for k, v in spec['outputs'].items()]
            + [{'field': k, 'unit': '', 'text': True}
               for k in spec['text_outputs']]}
    return out


# ---------------------------------------------------------------------------
# İstek -> eksenler
# ---------------------------------------------------------------------------
def _axis_values(motor_type, axis, position):
    where = f'axes[{position}]'
    if not isinstance(axis, dict):
        raise SweepRequestError('invalid_sweep_axis',
                                f'{where} must be an object.', where)
    name = axis.get('field')
    variables = SWEEP_MOTORS[motor_type]['variables']
    if name not in variables:
        raise SweepRequestError(
            'unknown_sweep_variable',
            f"'{name}' cannot be swept for a {motor_type} motor.",
            where + '.field', accepted=sorted(variables))
    kind = variables[name]['kind']
    values = axis.get('values')
    if values is None and kind == 'catalog':
        values = catalog_values()
    if values is None:
        ends = [_number(axis.get(k)) for k in ('start', 'end')]
        steps = axis.get('steps')
        if None in ends:
            raise SweepRequestError(
                'sweep_interval_not_supplied',
                "The sweep needs two finite end points ('start', 'end'); no "
                'interval is assumed on your behalf.', where)
        if isinstance(steps, bool) or not isinstance(steps, int):
            raise SweepRequestError('invalid_sweep_steps',
                                    "'steps' must be a whole number.",
                                    where + '.steps')
        if not MIN_POINTS_PER_AXIS <= steps <= MAX_POINTS_PER_AXIS:
            raise SweepRequestError(
                'invalid_sweep_steps',
                f"'steps' must be between {MIN_POINTS_PER_AXIS} and "
                f'{MAX_POINTS_PER_AXIS}.', where + '.steps')
        if ends[0] == ends[1]:
            raise SweepRequestError('degenerate_sweep_interval',
                                    'The two end points are the same value.',
                                    where)
        import numpy as np
        values = [float(v) for v in np.linspace(ends[0], ends[1], steps)]
        if kind == 'integer':
            values = list(dict.fromkeys(int(round(v)) for v in values))
    if not isinstance(values, list) or not (
            MIN_POINTS_PER_AXIS <= len(values) <= MAX_POINTS_PER_AXIS):
        raise SweepRequestError(
            'invalid_sweep_values',
            f'An axis needs {MIN_POINTS_PER_AXIS} to {MAX_POINTS_PER_AXIS} '
            'values.', where + '.values')
    clean = []
    for value in values:
        if kind == 'catalog':
            if not isinstance(value, str) or not value or len(value) > 80:
                raise SweepRequestError('invalid_sweep_values',
                                        'A catalogue key must be text.',
                                        where + '.values')
            clean.append(value)
            continue
        number = _number(value)
        if number is None or (kind == 'integer' and number != int(number)):
            raise SweepRequestError(
                'invalid_sweep_values',
                'Every value must be a finite '
                + ('whole number.' if kind == 'integer' else 'number.'),
                where + '.values')
        clean.append(int(number) if kind == 'integer' else number)
    if len(set(clean)) != len(clean):
        raise SweepRequestError('invalid_sweep_values',
                                'The same value appears twice on one axis.',
                                where + '.values')
    return {'field': name, 'unit': variables[name]['unit'], 'kind': kind,
            'values': clean}


def parse_request(body):
    """İstek gövdesi -> doğrulanmış tanım; hatada ``SweepRequestError``."""
    if not isinstance(body, dict):
        raise SweepRequestError('invalid_sweep_request',
                                'The request body must be an object.')
    motor_type = body.get('motor_type')
    if motor_type not in SWEEP_MOTORS:
        raise SweepRequestError(
            'invalid_motor_type',
            f"'motor_type' must be one of {list(SWEEP_MOTORS)}.",
            'motor_type')
    base = body.get('request')
    if not isinstance(base, dict) or not base:
        raise SweepRequestError(
            'invalid_base_request',
            "'request' must be the motor's own calculation body.", 'request')
    axes = body.get('axes')
    if not isinstance(axes, list) or len(axes) not in (1, 2):
        raise SweepRequestError('invalid_sweep_axes',
                                "'axes' must hold one or two axes.", 'axes')
    axes = [_axis_values(motor_type, a, i) for i, a in enumerate(axes)]
    names = [a['field'] for a in axes]
    if len(set(names)) != len(names):
        raise SweepRequestError('invalid_sweep_axes',
                                'The two axes must be different variables.',
                                'axes')
    variables = SWEEP_MOTORS[motor_type]['variables']
    if 'throat_diameter' in names and 'chamber_pressure' in names:
        raise SweepRequestError(
            'conflicting_sweep_axes',
            'The solid solver sizes the throat from the chamber pressure; for '
            'a given grain the two are one variable, not two.', 'axes')
    total = math.prod(len(a['values']) for a in axes)
    if total > MAX_POINTS_TOTAL:
        raise SweepRequestError(
            'too_many_sweep_points',
            f'{total} points were requested; the limit is '
            f'{MAX_POINTS_TOTAL}.', 'axes', limit=MAX_POINTS_TOTAL)
    hold = body.get('hold')
    if motor_type != 'solid':
        if hold is not None:
            raise SweepRequestError('invalid_hold',
                                    "'hold' applies to solid motors only.",
                                    'hold')
    elif hold is None:
        hold = (HOLD_HARDWARE if any(
            variables[n].get('default_hold') == HOLD_HARDWARE for n in names)
            else HOLD_PRESSURE)
    elif hold not in HOLDS:
        raise SweepRequestError('invalid_hold',
                                f"'hold' must be one of {list(HOLDS)}.",
                                'hold')
    if hold == HOLD_HARDWARE and 'chamber_pressure' in names:
        raise SweepRequestError(
            'invalid_hold',
            'With the hardware held fixed the chamber pressure is a result, '
            "not an input; use hold = 'design_pressure'.", 'hold')
    limits = body.get('limits')
    limits = {} if limits is None else limits
    if not isinstance(limits, dict):
        raise SweepRequestError('invalid_limits',
                                "'limits' must be an object.", 'limits')
    clean = {}
    for key in ('max_pressure_bar', 'min_safety_factor'):
        value = limits.get(key)
        if value in (None, ''):
            clean[key] = None
            continue
        number = _number(value)
        if number is None or number <= 0:
            raise SweepRequestError('invalid_limits',
                                    f"'{key}' must be a positive number.",
                                    'limits.' + key)
        clean[key] = number
    return {'motor_type': motor_type, 'request': base, 'axes': axes,
            'hold': hold, 'limits': clean}


# ---------------------------------------------------------------------------
# Çözücüye erişim
# ---------------------------------------------------------------------------
class _Built(BaseException):
    """Motor kurulurken ucu durdurur. ``Exception`` değildir: uç yutmasın."""


def _reason(code, fallback, severity='critical', **params):
    return {'code': code, 'severity': severity, 'params': params,
            'fallback': fallback}


class _Endpoint:
    """Hesap ucunu aynı süreçte çağırır; katıda kurulan motoru görür.

    ``_build_solid_engine`` yalnız İZLENİR: motor nesnesi aynen geçer. ``probe``
    ucun girdi kapılarını koşturur ve motor kurulunca hesabı başlatmadan döner;
    ters çözüm o kurulumun aynısını başka oda basıncıyla tekrarlar.
    """

    def __init__(self, motor_type):
        import hrma.app as application
        self.spec = SWEEP_MOTORS[motor_type]
        self.client = application.app.test_client()
        self.calls = 0
        self.motor = None
        self._stop = False
        self._recipe = None
        if motor_type == 'solid':
            self._application = application
            self._build = application._build_solid_engine
            application._build_solid_engine = self._watched

    def close(self):
        if self.spec['form'] == 'solid':
            self._application._build_solid_engine = self._build

    def _watched(self, data, **kwargs):
        if self._stop:
            self._recipe = (dict(data), dict(kwargs))
            raise _Built()
        motor, sources = self._build(data, **kwargs)
        self.motor = motor
        return motor, sources

    def _post(self, body):
        # Uçlar olay satırlarını stdout'a yazar; iş süreci onu günlüğe
        # toplar, her nokta için gürültü istenmez.
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return self.client.post(
                self.spec['endpoint'],
                data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                content_type='application/json')

    def solve(self, body):
        self.calls += 1
        self.motor = None
        answer = self._post(body)
        return answer.status_code, answer.get_json(silent=True)

    def probe(self, body):
        """Girdi kapılarından geçen kurulum ya da ``(kod, ret gövdesi)``."""
        self._stop, self._recipe = True, None
        try:
            answer = self._post(body)
        except _Built:
            return None
        finally:
            self._stop = False
        return answer.status_code, answer.get_json(silent=True)

    def rebuilt(self, **changes):
        """Son ``probe`` kurulumu, verilen alanlar değişmiş."""
        data, kwargs = self._recipe
        data = dict(data, **changes)
        kwargs = dict(kwargs, **{k: v for k, v in changes.items()
                                 if k in kwargs})
        with contextlib.redirect_stdout(io.StringIO()):
            return self._build(data, **kwargs)[0]


def _short(value):
    """Gövdeye yazılan kök: 12 anlamlı basamak (formda okunur kalsın)."""
    return float(f'{value:.{_REQUEST_DIGITS}g}')


def _bracketed_root(function, low, high, target):
    from scipy.optimize import brentq
    return brentq(lambda x: function(x) - target, low, high,
                  xtol=1e-13 * high, rtol=_ROOT_RTOL, maxiter=200)


def _pressure_intervals(motor, low, high):
    """Yanma yasasının kesintisiz olduğu basınç aralıkları [bar], artan."""
    key = getattr(motor, 'burn_rate_law_key', None)
    if not key:
        return [(low, high)]
    from hrma.data.burn_rate_db import BURN_RATE_LAWS
    edges = sorted({r['p_min_mpa'] * 10.0
                    for r in BURN_RATE_LAWS[key]['regimes'][1:]})
    edges = [low] + [e for e in edges if low < e < high] + [high]
    # Sınırın kendisi iki rejimden yalnız birinindir: uçlar bir adım içeride.
    return [(math.nextafter(a, high) if a != low else a,
             math.nextafter(b, low) if b != high else b)
            for a, b in zip(edges, edges[1:])]


def pressure_for_throat(endpoint, body, target_mm):
    """İstenen boğaz çapını veren oda basıncı [bar].

    Dönüş ``(basınç, None)`` ya da ``(None, neden)``.
    """
    refused = endpoint.probe(body)
    if refused is not None:
        return None, _refusal_reasons(*refused)

    def throat(pressure):
        motor = endpoint.rebuilt(chamber_pressure=pressure)
        return float(motor._estimate_throat_diameter()) * 1000.0

    start = _number(body.get('chamber_pressure'))
    if start is not None and abs(throat(start) / target_mm - 1.0) \
            <= _TARGET_RTOL:
        return start, None
    low, high = variable_limits('solid', 'chamber_pressure')
    spans = []
    for a, b in _pressure_intervals(endpoint.rebuilt(), low, high):
        at_a, at_b = throat(a), throat(b)
        spans.append((a, b, at_a, at_b))
        if (at_a - target_mm) * (at_b - target_mm) <= 0.0:
            return _short(_bracketed_root(throat, a, b, target_mm)), None
    sizes = [s for span in spans for s in span[2:]]
    if min(sizes) <= target_mm <= max(sizes):
        for left, right in zip(spans, spans[1:]):
            if min(left[3], right[2]) < target_mm < max(left[3], right[2]):
                return None, [_reason(
                    'sweep.throat_in_burn_law_gap',
                    'No design pressure gives a {target_mm} mm throat: the '
                    'burn-rate law of this propellant jumps at '
                    '{boundary_bar} bar and the sized throat jumps with it '
                    'from {below_mm} to {above_mm} mm.',
                    target_mm=target_mm, boundary_bar=round(right[0], 6),
                    below_mm=left[3], above_mm=right[2])]
    return None, [_reason(
        'sweep.throat_not_reachable',
        'A {target_mm} mm throat is not reached between {low_bar} and '
        '{high_bar} bar: the grain needs {min_mm} to {max_mm} mm there.',
        target_mm=target_mm, low_bar=low, high_bar=high,
        min_mm=min(sizes), max_mm=max(sizes))]


def ambient_for_expansion(endpoint, body, target):
    """İstenen orana tam genişleyen ortam basıncı [kPa]; dönüş yukarıdaki gibi."""
    refused = endpoint.probe(body)
    if refused is not None:
        return None, _refusal_reasons(*refused)
    pressure = endpoint._recipe[0].get('chamber_pressure')

    def ratio(ambient_kpa):
        motor = endpoint.rebuilt(atm_pressure=ambient_kpa, test_altitude=None)
        return float(motor._estimate_expansion_ratio())

    start = _number(body.get('atm_pressure'))
    if start is not None and abs(ratio(start) / target - 1.0) <= _TARGET_RTOL:
        return start, None
    low, high = AMBIENT_RANGE_KPA
    at_low, at_high = ratio(low), ratio(high)
    if not min(at_low, at_high) < target < max(at_low, at_high):
        return None, [_reason(
            'sweep.expansion_not_reachable',
            'An expansion ratio of {target} is not reached: at {pressure_bar} '
            'bar the fully expanded nozzle covers {min} to {max} for the '
            'ambient pressures the solver accepts ({low_kpa} to {high_kpa} '
            'kPa).', target=target, pressure_bar=pressure, min=at_high,
            max=at_low, low_kpa=low, high_kpa=high)]
    return _short(_bracketed_root(ratio, low, high, target)), None


#: Motorun ``atm_pressure`` için okuduğu bant [kPa]
#: (``solid_rocket_engine._apply_overrides`` 7. blok, satır içi sayı).
AMBIENT_RANGE_KPA = (1.0, 200.0)


# ---------------------------------------------------------------------------
# Yanıt -> nokta
# ---------------------------------------------------------------------------
def _text(value):
    return value if isinstance(value, str) and value.strip() else None


def _refusal_reasons(code, body):
    """Ucun ret gövdesi -> neden kayıtları (metin ucun kendi metnidir)."""
    body = body if isinstance(body, dict) else {}
    out = []
    for row in body.get('invalid_fields') or []:
        if not isinstance(row, dict):
            continue
        band = row.get('accepted_range')
        out.append(_reason(
            'sweep.input_refused',
            _text(row.get('message')) or _text(body.get('message'))
            or _text(body.get('error')) or f'HTTP {code}',
            field=row.get('field'), reason=row.get('reason'),
            value=row.get('value', row.get('submitted')),
            accepted_range=band if isinstance(band, (list, tuple)) else None))
    if not out:
        translated = body.get('error_i18n')
        if isinstance(translated, dict) and translated.get('code'):
            out.append(dict(_reason(
                translated['code'],
                translated.get('fallback') or _text(body.get('error'))),
                params=translated.get('params') or {}))
        else:
            out.append(_reason(
                'sweep.calculation_refused',
                _text(body.get('message')) or _text(body.get('error'))
                or f'HTTP {code}', http_status=code,
                reason=_text(body.get('error')) if _text(
                    body.get('message')) else None))
    unique = []
    for row in out:
        if row not in unique:
            unique.append(row)
    return unique


def _derived(motor_type, answer, limits):
    if motor_type != 'solid':
        return {}
    curve = answer.get('thrust_curve') or {}
    throat = _number(_dig(answer, 'throat_sizing.throat_area_effective_m2'))
    burning = [v for v in map(_number, curve.get('burn_area') or [])
               if v is not None]
    flow = [v for v in map(_number, curve.get('mass_flow') or [])
            if v is not None]
    factor = _number(_dig(answer,
                          'structural_analysis.case_analysis.safety_factor'))
    pressure = _number(answer.get('chamber_pressure'))
    out = {'kn_max': None, 'kn_min': None, 'throat_mass_flux_kg_m2_s': None,
           'allowable_pressure_bar': None}
    if throat and burning:
        # Kn(t) = A_yanma(t) / A_boğaz,etkin: yanıttaki Kn_initial'ın tanımı.
        out['kn_max'] = max(burning) / throat
        out['kn_min'] = min(burning) / throat
    if throat and flow:
        out['throat_mass_flux_kg_m2_s'] = max(flow) / throat
    wanted = limits.get('min_safety_factor')
    if factor and pressure and wanted:
        # Çember gerilmesi basınçla doğrusal (Barlow): SF·P bu cidarda sabit.
        out['allowable_pressure_bar'] = pressure * factor / wanted
    return out


def _at_ambient(motor, answer, ambient_bar):
    """Aynı nozulun başka ortamdaki itkisi: motorun kendi itki katsayısıyla.

    ``calculate_performance``ın deniz seviyesi Isp'sini kurduğu işlemin
    aynısı (aynı P(t), aynı boğaz alanı, aynı ayrılma ölçütü). Yayımlanan eğri
    seyreltilmişse (400 noktadan uzun koşu) toplam itki o örneklerle alınır.
    """
    import numpy as np
    curve = answer.get('thrust_curve') or {}
    pressure = np.asarray(curve.get('pressure') or [], dtype=float)
    time = np.asarray(curve.get('time') or [], dtype=float)
    throat = _number(_dig(answer, 'throat_sizing.throat_area_effective_m2'))
    burn = _number(answer.get('burn_time'))
    mass = _number(answer.get('propellant_mass'))
    if not throat or not burn or not mass or pressure.size < 2 \
            or pressure.size != time.size:
        return None
    states = [motor._thrust_coefficient_state(float(p), ambient_bar)
              for p in pressure]
    thrust = np.array([s['cf'] * float(p) * 1e5 * throat
                       for s, p in zip(states, pressure)])
    from hrma.utils.numeric_compat import trapezoid as integrate
    impulse = float(integrate(thrust, time))
    return {'average_thrust_n': impulse / burn,
            'peak_thrust_n': float(thrust.max()),
            'total_impulse_ns': impulse,
            'isp_s': impulse / (mass * motor.g0),
            'separated': any(bool(s['separated']) for s in states)}


def _impulse_class(total_impulse):
    """İtki sınıfı: OpenRocket dışa aktarımının kendi işlevi."""
    from hrma.app import openrocket_exporter
    value = openrocket_exporter._get_motor_class(total_impulse)
    return value if isinstance(value, str) else None


#: Uyarı listelerinin adları: katı ``warnings``, sıvı ``input_warnings``,
#: hibrit ``motor.warnings``; ``design_warnings`` ikisinde de alt kümedir.
_WARNING_LISTS = ('warnings', 'input_warnings', 'design_warnings')


def _critical_warnings(body):
    rows = []
    for name in _WARNING_LISTS if isinstance(body, dict) else ():
        listed = body.get(name)
        rows += [w for w in listed if isinstance(w, dict)
                 and w.get('severity') == 'critical'] \
            if isinstance(listed, list) else []
    return rows


def _safety_reasons(motor_type, answer, outputs, limits):
    from hrma.export.cad_visualization import manufacturing_safety_refusals
    body = answer.get('motor') if motor_type == 'hybrid' else answer
    out = []
    for row in manufacturing_safety_refusals(body or {}):
        out.append(_reason(
            'sweep.safety_gate',
            'The manufacturing safety gate refuses this motor: {part}, '
            '{reason}.', part=row.get('part'), reason=row.get('reason'),
            safety_factor=row.get('safety_factor')))
    for row in _critical_warnings(answer) + _critical_warnings(
            answer.get('motor')):
        record = {'code': row.get('code'), 'severity': 'critical',
                  'params': row.get('params') or {},
                  'fallback': row.get('fallback') or str(row.get('code'))}
        if record not in out:
            out.append(record)
    head = _dig(answer, 'structural_analysis.end_cap_analysis.'
                        'safety_factor_verdict')
    if head == 'FAIL':
        out.append(_reason('sweep.end_cap_fails',
                           'The forward closure does not carry the pressure '
                           'with the required safety factor.'))
    factor = outputs.get('case_safety_factor',
                         outputs.get('chamber_safety_factor'))
    wanted = limits.get('min_safety_factor')
    if wanted and factor is not None and factor < wanted * (1 - _SF_RTOL):
        out.append(_reason(
            'sweep.safety_factor_below_limit',
            'Case safety factor {value} is below the limit {limit}.',
            value=factor, limit=wanted))
    peak, ceiling = outputs.get('peak_pressure_bar'), limits.get(
        'max_pressure_bar')
    if peak is None:
        peak = _number(_dig(answer, 'motor.chamber_pressure')
                       or answer.get('chamber_pressure'))
    if ceiling and peak is not None and peak > ceiling * (1 + _SF_RTOL):
        out.append(_reason(
            'sweep.pressure_above_limit',
            'Peak dynamic pressure {value} bar is above the limit {limit} bar.',
            value=peak, limit=ceiling))
    return out


def _outputs(motor_type, answer, limits):
    spec = SWEEP_MOTORS[motor_type]
    derived = _derived(motor_type, answer, limits)
    out = {}
    for name, (_unit, path, factor) in spec['outputs'].items():
        value = derived.get(name) if path is None else _number(
            _dig(answer, path))
        out[name] = (value * factor if value is not None and factor != 1
                     else value)
    for name, path in spec['text_outputs'].items():
        out[name] = _text(_dig(answer, path))
    return out


def _evaluate(motor_type, code, answer, limits):
    """``(durum, nedenler, çıktılar)``: yanıtın kendisinden."""
    from hrma.utils import result_validity
    if not isinstance(answer, dict):
        return STATE_NOT_EVALUATED, [_reason(
            'sweep.calculation_refused', f'HTTP {code}',
            http_status=code)], None
    record = result_validity.assess(answer, 'motor')
    if code != 200:
        state = (STATE_NOT_CONVERGED
                 if record['status'] == STATE_NOT_CONVERGED
                 else STATE_REJECTED)
        return state, _refusal_reasons(code, answer), None
    decision = result_validity.sweep_point(answer, True, 'motor')
    if decision['value'] is None:
        return decision['status'], [_reason(
            'sweep.' + decision['status'], decision['basis'])], None
    outputs = _outputs(motor_type, answer, limits)
    reasons = _safety_reasons(motor_type, answer, outputs, limits)
    return (STATE_UNSAFE if reasons else STATE_OK), reasons, outputs


# ---------------------------------------------------------------------------
# Tarama
# ---------------------------------------------------------------------------
class _Sweep:
    def __init__(self, definition, endpoint):
        self.motor_type = definition['motor_type']
        self.variables = SWEEP_MOTORS[self.motor_type]['variables']
        self.definition = definition
        self.endpoint = endpoint
        self.base = definition['request']
        self.limits = dict(definition['limits'])
        self.base_outputs = None
        self.base_ambient_bar = None

    # -- taban motor --------------------------------------------------------
    def solve_base(self):
        code, answer = self.endpoint.solve(self.base)
        if self.limits['min_safety_factor'] is None and isinstance(
                answer, dict):
            # Kullanıcı sınır vermediyse motorun kendi tasarım katsayısı.
            path = ('structural_analysis.case_analysis.design_safety_factor'
                    if self.motor_type == 'solid' else
                    'structural_analysis.end_cap_analysis.'
                    'design_safety_factor_target')
            self.limits['min_safety_factor'] = _number(_dig(answer, path))
        state, reasons, outputs = _evaluate(self.motor_type, code, answer,
                                            self.limits)
        self.base_outputs = outputs
        if self.motor_type == 'solid' and isinstance(answer, dict):
            self.base_ambient_bar = _number(
                _dig(answer, 'design_ambient.pressure_bar'))
        return {'state': state, 'drawable': state == STATE_OK,
                'reasons': reasons, 'outputs': outputs,
                'values': self._base_values(answer),
                'result_id': _dig(answer or {}, 'identity.result_id')}

    def _base_values(self, answer):
        values = {}
        for axis in self.definition['axes']:
            name = axis['field']
            path = self.variables[name].get('readback')
            value = _dig(answer or {}, path) if path else self.base.get(name)
            values[name] = value
        return values

    # -- nokta --------------------------------------------------------------
    def _changes(self, values):
        """Taban gövdeye uygulanacak değişiklik; ``None`` = alan çıkar."""
        changes, targets = {}, {}
        hardware = self.definition['hold'] == HOLD_HARDWARE
        for name, value in values.items():
            row = self.variables[name]
            if row.get('solved_with'):
                targets[name] = value
            elif row['kind'] == 'catalog':
                if value != self.base.get(name):
                    changes.update({f: None for f in PROPELLANT_BOUND_FIELDS
                                    if self.base.get(f) not in (None, '')})
                changes[name] = value
            else:
                changes[name] = value
        if hardware:
            if self.base_outputs is None:
                return None, None, [_reason(
                    'sweep.base_motor_invalid',
                    'The hardware cannot be held fixed: the base motor has no '
                    'valid result to take it from.')]
            targets.setdefault('throat_diameter',
                               self.base_outputs['throat_diameter_mm'])
            if 'case_thickness' not in values:
                changes['case_thickness'] = \
                    self.base_outputs['case_thickness_mm']
        return changes, targets, None

    def _body(self, changes):
        body = {k: v for k, v in self.base.items()
                if not (k in changes and changes[k] is None)}
        body.update({k: v for k, v in changes.items() if v is not None})
        return body

    def _not_applied(self, values, answer):
        out = []
        for name, value in values.items():
            row = self.variables[name]
            if not row.get('readback'):
                continue
            used = _dig(answer, row['readback'])
            same = (used == value if isinstance(value, str) else
                    _number(used) is not None and abs(used - value)
                    <= row.get('readback_rtol', _READBACK_RTOL)
                    * max(abs(value), 1e-30))
            if not same:
                out.append(_reason(
                    'sweep.input_not_applied',
                    'The solver used {used} for {field} instead of the '
                    'requested {value}; the point does not belong on this '
                    'axis.', field=name, value=value, used=used))
        return out

    def point(self, index, values):
        out = {'index': index, 'values': values, 'state': STATE_REJECTED,
               'drawable': False, 'reasons': [], 'cautions': [],
               'outputs': None, 'request_changes': None, 'result_id': None}
        changes, targets, reasons = self._changes(values)
        if reasons is None and 'grain_count' in values:
            allowed = self.variables['grain_count']['grain_types']
            grain = str(self.base.get('grain_type') or 'bates').lower()
            if grain not in allowed:
                reasons = [_reason(
                    'sweep.segments_not_applicable',
                    'Only a BATES grain is cut into segments; this grain is '
                    '{grain_type}.', grain_type=grain)]
        if reasons is None and 'throat_diameter' in targets:
            pressure, reasons = pressure_for_throat(
                self.endpoint, self._body(changes), targets['throat_diameter'])
            if pressure is not None:
                changes['chamber_pressure'] = pressure
        if reasons is None and 'expansion_ratio' in targets:
            ambient, reasons = ambient_for_expansion(
                self.endpoint, self._body(changes), targets['expansion_ratio'])
            if ambient is not None:
                changes['atm_pressure'] = ambient
                if self.base.get('test_altitude') not in (None, ''):
                    changes['test_altitude'] = None
        if reasons is not None:
            out['reasons'] = reasons
            return out
        out['request_changes'] = {
            k: v for k, v in changes.items()
            if v != self.base.get(k) or type(v) is not type(self.base.get(k))}
        code, answer = self.endpoint.solve(self._body(changes))
        state, reasons, outputs = _evaluate(self.motor_type, code, answer,
                                            self.limits)
        out['result_id'] = _dig(answer or {}, 'identity.result_id')
        if outputs is not None:
            wrong = self._not_applied(values, answer)
            if wrong:
                state, reasons, outputs = STATE_REJECTED, wrong, None
        if (outputs is not None and self.motor_type == 'solid'
                and 'expansion_ratio' in values):
            state, reasons, outputs = self._user_ambient(
                answer, state, reasons, outputs, out['cautions'])
        out.update(state=state, reasons=reasons, outputs=outputs,
                   drawable=state == STATE_OK)
        return out

    def _user_ambient(self, answer, state, reasons, outputs, cautions):
        """Genişleme oranı taraması: itki kullanıcının ortamında okunur."""
        here = _at_ambient(self.endpoint.motor, answer, self.base_ambient_bar)
        if here is None:
            return STATE_NOT_EVALUATED, [_reason(
                'sweep.ambient_thrust_not_evaluated',
                'The thrust of this nozzle at your ambient pressure could not '
                'be evaluated.')], None
        separated = here.pop('separated')
        outputs = dict(outputs, **here)
        outputs['impulse_class'] = _impulse_class(here['total_impulse_ns'])
        if separated:
            cautions.append(_reason(
                'sweep.flow_separated',
                'The flow separates from this nozzle at your ambient '
                'pressure; the thrust includes the loss.', 'warning'))
        return state, reasons, outputs


def run_sweep(definition, progress=None):
    """Taramayı koşar. ``progress(stage, done, total, detail)`` gerçek sayaçtır."""
    report = progress or (lambda *a, **k: None)
    axes = definition['axes']
    report('load')
    endpoint = _Endpoint(definition['motor_type'])
    try:
        sweep = _Sweep(definition, endpoint)
        report('base')
        base = sweep.solve_base()
        shape = [len(a['values']) for a in axes]
        total = math.prod(shape)
        points, drawable = [], 0
        report('points', 0, total, {'drawable': 0})
        for flat in range(total):
            index = ([flat] if len(shape) == 1
                     else list(divmod(flat, shape[1])))
            values = {a['field']: a['values'][i]
                      for a, i in zip(axes, index)}
            points.append(sweep.point(index, values))
            drawable += points[-1]['drawable']
            report('points', flat + 1, total, {'drawable': drawable})
    finally:
        endpoint.close()
    states = {}
    for p in points:
        states[p['state']] = states.get(p['state'], 0) + 1
    spec = SWEEP_MOTORS[definition['motor_type']]
    return {
        'schema': SWEEP_SCHEMA,
        'status': 'ok' if drawable else 'rejected',
        'basis': (f'{drawable} of {total} points are valid and inside the '
                  'limits; every point is a full '
                  f"{spec['endpoint']} solution"),
        'warnings': [],
        'motor_type': definition['motor_type'],
        'axes': axes, 'hold': definition['hold'], 'limits': sweep.limits,
        'outputs': [{'field': k, 'unit': v[0]}
                    for k, v in spec['outputs'].items()]
        + [{'field': k, 'unit': '', 'text': True}
           for k in spec['text_outputs']],
        'ambient_pressure_bar': sweep.base_ambient_bar,
        'base': base, 'points': points, 'states': states,
        'points_requested': total, 'points_drawable': drawable,
    }


def run_job(body, source_identity=None, progress=None):
    """İŞ SÜRECİNDE (``hrma.utils.job_process``): istek gövdesi -> sonuç."""
    result = run_sweep(parse_request(body), progress)
    result['source_identity'] = source_identity
    # Ekrandaki motor bu gövdenin motoru mu: kimlikler karşılaştırılır.
    result['base_matches_source'] = (
        None if not source_identity else
        result['base']['result_id'] == source_identity.get('result_id'))
    return result
