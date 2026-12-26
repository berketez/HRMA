"""İş uçlarının ortak gövde kapısı (``hrma/api_*.py`` görünümlerinin hepsi).

Kapı ``hrma/app.py::_reject_malformed_json_body``den, görünüm çağrılmadan
koşar; uç başına kayıt istemez. Görünümü ``hrma.api_…`` modülünde tanımlı her
uç kapsamdadır, yeni uç da kendiliğinden girer.

Neden: seçim alanları (``motor_type``, ``level``, ``part`` …) uçlarda sözlük
anahtarı olarak aranır (``if level not in LEVELS``). İstemci oraya liste ya da
nesne yazınca Python ``TypeError: unhashable type`` atar ve yanıt HTML 500
olurdu. 23 Ara 2026 ölçümü: 8 uçta 10 alan (kanıt:
docs/scofield/raw/OH/V310/kirmizi-kapi). Tek değer bekleyen alana tek değer
gelmişse karar ucundur: listede olmayan metin, sayı ya da mantıksal değer
bugünkü adlı reddini alır.

Flask'a bağımlı değildir: ``(gövde, kod)`` döner, çağıran ``jsonify`` eder.
"""

from hrma.security.field_types import (FIELD_TYPE_HTTP_STATUS,
                                       TYPE_NAME_MAX_CHARS)

#: Görünümü bu önekle başlayan modülde olan her uç kapıdan geçer.
JOB_MODULE_PREFIX = 'hrma.api_'

#: Tek değer taşıyan seçim alanları. Aynı ad bütün iş uçlarında aynı anlamda.
CHOICE_FIELDS = frozenset((
    'analysis', 'candidate_id', 'case', 'domain', 'duration', 'fuel',
    'fuel_type', 'hold', 'kind', 'level', 'model', 'motor_type', 'oxidizer', 'oxidizer_type',
    'part', 'plan_signature', 'propellant_type', 'stage', 'time_point'))

#: Öğeleri tek biçimde olan listeler: (öğe tipi, neden kodu, iletideki tanım).
LIST_ITEMS = {
    'architectures': (str, 'item_not_a_string', 'text values'),
    'objectives': (str, 'item_not_a_string', 'text values'),
    'start_points': (dict, 'item_not_an_object', 'JSON objects'),
}

#: Seçim alanı taşıyan alt nesneler (``request.level``, ``motor.motor_type``).
NESTED_OBJECTS = ('request', 'motor')

#: Motor yanıtının gövdede geldiği yerler; hibritte motor bir düzey içeridedir.
RESULT_PATHS = (('results',), ('motor_data',), ('motor', 'results'))

#: Motor yanıtının iş uçlarının içine girdiği blokları: ürün bunları hep
#: nesne yayımlar. Bozuk kopyada metin ya da liste gelirse kontur ve CAD
#: planı ``'str' object has no attribute 'get'`` ile düşüyordu (ölçüm: iki
#: uçta 5 alan).
RESULT_OBJECTS = ('design_summary', 'injector_design', 'nozzle_contour',
                  'port_history', 'structural_analysis')


def _refusal(field, reason, expected, value):
    received = type(value).__name__[:TYPE_NAME_MAX_CHARS]
    return ({
        'status': 'error', 'error': 'invalid_input', 'field': field,
        'message': (f"'{field}' must be {expected}; received {received}. "
                    'No analysis was attempted and no value was assumed.'),
        'invalid_fields': [{'field': field, 'reason': reason,
                            'received_type': received}],
    }, FIELD_TYPE_HTTP_STATUS)


def _results_error(body):
    """Gövdedeki motor yanıtının biçimi bozuk ilk bloğu; yoksa ``None``."""
    for path in RESULT_PATHS:
        node = body
        for name in path:
            node = node.get(name) if isinstance(node, dict) else None
        while isinstance(node, dict):
            prefix = '.'.join(path) + '.'
            for name in RESULT_OBJECTS:
                if not isinstance(node.get(name), (dict, type(None))):
                    return _refusal(prefix + name, 'not_an_object',
                                    'a JSON object', node[name])
            count = node.get('port_count')
            if isinstance(count, (dict, list, str)):
                return _refusal(prefix + 'port_count', 'not_a_json_number',
                                'a JSON number', count)
            node, path = node.get('motor'), path + ('motor',)
    return None


#: Adı seçim alanlarından biriyle aynı olup nesne taşıyan alanlar, modülüyle:
#: yörünge ucunda ``stage`` üst kademenin kütleleridir (turbopompa kademesi
#: değil).
OBJECT_FIELDS = {'hrma.api_yorunge': ('stage',)}


def shape_error(body, objects=()):
    """Biçimi tutmayan ilk alanın ``(gövde, 400)`` reddi; yoksa ``None``."""
    groups = [('', body)] + [
        (name + '.', body[name]) for name in NESTED_OBJECTS
        if isinstance(body.get(name), dict)]
    for prefix, group in groups:
        for name in sorted(CHOICE_FIELDS.intersection(group)):
            if not prefix and name in objects \
                    and isinstance(group[name], dict):
                continue
            if isinstance(group[name], (dict, list)):
                return _refusal(prefix + name, 'not_a_single_value',
                                'a single value', group[name])
    for name, (kind, reason, text) in LIST_ITEMS.items():
        items = body.get(name)
        if isinstance(items, list):
            for i, item in enumerate(items):
                if not isinstance(item, kind):
                    return _refusal(f'{name}[{i}]', reason,
                                    f'a list of {text}', item)
    return _results_error(body)


def job_body_refusal(view, body):
    """``view`` iş ucuysa gövdenin reddi; başka uçlarda her zaman ``None``."""
    module = getattr(view, '__module__', None) or ''
    if not module.startswith(JOB_MODULE_PREFIX):
        return None
    return shape_error(body, OBJECT_FIELDS.get(module, ()))
