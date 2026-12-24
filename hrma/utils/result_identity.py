"""Sonucun kimliği: hangi girdi, hangi sürüm, hangi model, hangi birim (H1-d).

NEDEN. CFD, FEA, uçuş ve CAD sonuçları bir MOTOR sonucundan türer; bugün
türev sonuç hangi motordan geldiğini söylemiyor. Kullanıcı girdiyi değiştirip
yeniden hesapladığında ekrandaki eski CFD alanı yeni motorun yanında durmaya
devam edebilir. Kimlik bunu yakalar: türev sonuç ana motorun kimliğini taşır,
tüketici bağlamadan önce ``check_binding`` ile karşılaştırır.

ÖZET NASIL ALINIR. Girdiler RFC 8785 (JSON Canonicalization Scheme, JCS)
biçimine çevrilir ve SHA-256 alınır:

- alan sırası önemsiz: adlar UTF-16 kod birimine göre sıralanır (RFC 8785
  §3.2.3);
- sayılar binary64 değeriyle okunur ve ECMAScript ``Number::toString``
  biçiminde yazılır (§3.2.2.3): ``1``, ``1.0`` ve ``1e0`` aynıdır, ``-0`` ile
  ``0`` aynıdır, biçim işletim sistemine ve yerel ayara bağlı değildir;
  tarayıcıda ``JSON.stringify`` aynı sayı metnini üretir;
- NaN, ±Inf ve binary64'te tam gösterilemeyen tamsayı REDDEDİLİR
  (``IdentityError``); sessiz yuvarlama iki ayrı girdiyi eşitlerdi.

Sayı ile sayı GİBİ yazılmış metin (``"40"`` ⟷ ``40``) ayrı tutulur: metni
sayıya çevirmek ucun işidir, burada tahmin edilmez. Yanlış yönde hata yapılırsa
sonuç gereksiz yere bayat görünür, yanlış motora bağlanmaz.

Modül yalnız standart kitaplığa dayanır; ağır ithalat yapmaz.
"""

import hashlib
import importlib.metadata
import importlib.util
import math
import os
import threading

IDENTITY_SCHEMA = 'hrma-identity/1'

#: Türev sonucun ana motor kimliğini taşıdığı alan adı.
PARENT_FIELD = 'source_identity'

#: Hesaba girmeyen etiketler: motorun adını değiştirmek CFD sonucunu
#: bayatlatmaz. Yalnız sayıya etkisi olmadığı bilinen alanlar yazılır; hangi
#: alanların dışarıda bırakıldığı kimlikte (``ignored_inputs``) durur.
LABEL_INPUTS = ('motor_name', 'motor_description')

_MAX_EXACT_INT = 2 ** 53


class IdentityError(ValueError):
    """Kanonik özet alınamadı; ``code`` makine-okur neden, ``path`` alan yolu."""

    def __init__(self, code, path, message):
        super().__init__(f'{path or "<root>"}: {message}')
        self.code = code
        self.path = path


# ---------------------------------------------------------------------------
# RFC 8785 kanonik JSON
# ---------------------------------------------------------------------------
_ESCAPES = {'"': '\\"', '\\': '\\\\', '\b': '\\b', '\t': '\\t', '\n': '\\n',
            '\f': '\\f', '\r': '\\r'}


def canonical_number(value, path=''):
    """binary64 değerini ECMAScript ``Number::toString`` biçiminde yazar.

    Basamaklar CPython ``repr`` ile bulunur (en kısa, gidiş-dönüş tam;
    platformdan bağımsız), üs biçimi ECMA-262 kuralıyla kurulur.
    """
    if isinstance(value, int):
        if abs(value) <= _MAX_EXACT_INT:
            return str(value)
        try:
            as_float = float(value)
        except OverflowError:
            as_float = math.inf
        if math.isinf(as_float) or int(as_float) != value:
            raise IdentityError(
                'integer_not_exact', path,
                f'integer {value} has no exact binary64 value')
        value = as_float
    if not math.isfinite(value):
        raise IdentityError('non_finite_number', path,
                            f'{value!r} has no JSON form')
    if value == 0.0:
        return '0'
    sign = '-' if value < 0 else ''
    mantissa, _, exponent = repr(abs(value)).partition('e')
    whole, _, fraction = mantissa.partition('.')
    if fraction == '0':
        fraction = ''
    digits = whole + fraction
    # ``point``: ondalık noktanın basamak dizisindeki yeri (ECMA-262'nin n'i).
    point = len(whole) + (int(exponent) if exponent else 0)
    stripped = digits.lstrip('0')
    point -= len(digits) - len(stripped)
    digits = stripped.rstrip('0')
    count = len(digits)
    if count <= point <= 21:
        text = digits + '0' * (point - count)
    elif 0 < point <= 21:
        text = digits[:point] + '.' + digits[point:]
    elif -6 < point <= 0:
        text = '0.' + '0' * -point + digits
    else:
        power = point - 1
        text = digits[0] + ('.' + digits[1:] if count > 1 else '')
        text += 'e' + ('+' if power > 0 else '-') + str(abs(power))
    return sign + text


def _canonical_string(text, path):
    out = ['"']
    for ch in text:
        code = ord(ch)
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif code < 0x20:
            out.append(f'\\u{code:04x}')
        elif 0xD800 <= code <= 0xDFFF:
            raise IdentityError('lone_surrogate', path,
                                'the text holds an unpaired surrogate')
        else:
            out.append(ch)
    out.append('"')
    return ''.join(out)


def _write(node, path, out):
    if node is None:
        out.append('null')
    elif node is True:
        out.append('true')
    elif node is False:
        out.append('false')
    elif isinstance(node, str):
        out.append(_canonical_string(node, path))
    elif isinstance(node, (int, float)):
        # numpy.float64 bir float alt sınıfıdır; repr'i 'np.float64(..)'
        # olabildiği için düz türe indirgenir.
        out.append(canonical_number(
            float(node) if isinstance(node, float) else int(node), path))
    elif isinstance(node, dict):
        for key in node:
            if not isinstance(key, str):
                raise IdentityError('non_string_key', path,
                                    f'object key {key!r} is not text')
        out.append('{')
        ordered = sorted(node, key=lambda k: k.encode('utf-16-be',
                                                      'surrogatepass'))
        for i, key in enumerate(ordered):
            if i:
                out.append(',')
            out.append(_canonical_string(key, path))
            out.append(':')
            _write(node[key], f'{path}.{key}' if path else key, out)
        out.append('}')
    elif isinstance(node, (list, tuple)):
        out.append('[')
        for i, item in enumerate(node):
            if i:
                out.append(',')
            _write(item, f'{path}[{i}]', out)
        out.append(']')
    elif hasattr(node, 'tolist'):        # numpy dizi ve skalerleri
        _write(node.tolist(), path, out)
    else:
        raise IdentityError('unsupported_type', path,
                            f'{type(node).__name__} has no JSON form')


def canonical_json(value):
    """RFC 8785 kanonik JSON metni (``str``)."""
    out = []
    _write(value, '', out)
    return ''.join(out)


def canonical_digest(value):
    """Kanonik JSON'un SHA-256'sı (64 onaltılık basamak)."""
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()


# ---------------------------------------------------------------------------
# Model sürümü
# ---------------------------------------------------------------------------
#: Termokimya ve özellik kitaplıkları: sürümü değişince sayılar değişir.
MODEL_PACKAGES = ('cantera', 'CoolProp', 'rocketcea', 'numpy', 'scipy')

_NOT_AVAILABLE = 'not_available'

#: Kod özetine giren uzantılar: hesap kodu ve onunla gelen veri tabloları.
_CODE_SUFFIXES = ('.py', '.json')
#: Sonucun sayılarını belirlemeyen dizinler (arayüz ve harita verisi).
_CODE_SKIP_DIRS = frozenset(('static', 'templates', '__pycache__'))
#: Sonucun sayılarını belirlemeyen tek tek dosyalar.
_CODE_SKIP_FILES = frozenset(('changelog.json',))
_code_cache = {}
_code_lock = threading.Lock()


def warm_up():
    """Kod özetini arka planda hesaplatır; ilk hesap onu beklemesin.

    İşlemci bedeli küçüktür (ölçülen 0,08 s), ama ~390 dosya okunur: diski
    soğuk ve yüklü makinede 14 s sürdüğü ölçüldü. Uygulama açılışında çağrılır.
    """
    worker = threading.Thread(target=code_fingerprint,
                              name='hrma-code-fingerprint', daemon=True)
    worker.start()
    return worker


def code_fingerprint(package='hrma'):
    """Paketin hesap kodunun SHA-256'sı (ilk 16 basamak).

    Sürüm numarası geliştirme sırasında sabit kalır; aynı girdinin sonucu kod
    değişince değişebilir. Motor başına modül listesi TUTULMAZ: motorlar
    ``hrma.data``, ``hrma.stability``, ``hrma.flow`` ve ``hrma.export``
    altından onlarca modül yüklüyor, elle yazılan liste eksik kalır ve bayat
    sonucu taze gösterirdi. Satır sonları LF'ye indirgenir (Windows'ta git
    CRLF yazabilir), dosyalar göreli yola göre sıralanır.

    Kaynak bulunamazsa (dondurulmuş uygulama yalnız bayt kodu taşıyabilir)
    ``'not_available'``: kimlik o zaman sürüm numarasına dayanır. Süreç
    başına bir kez hesaplanır.

    Pakette özet DERLEMEDE hesaplanıp ``BUILD_INFO.json``a yazılmıştır ve
    oradan okunur (hrma/utils/build_info.py): ~390 dosya okunmaz. Kayıt
    yoksa, başka sürümünse ya da yöntemi farklıysa dosyalar okunur.
    """
    with _code_lock:
        if package not in _code_cache:
            stored = None
            if package == 'hrma':
                from hrma.utils.build_info import embedded_code_fingerprint
                stored = embedded_code_fingerprint(_app_version())
            _code_cache[package] = stored or _read_code_fingerprint(package)
        return _code_cache[package]


def _read_code_fingerprint(package):
    # Yöntem değişirse build_info.FINGERPRINT_METHOD sayısı da artırılır.
    try:
        spec = importlib.util.find_spec(package)
        roots = list(spec.submodule_search_locations or ())
    except (ImportError, AttributeError, ValueError):
        return _NOT_AVAILABLE
    digest, count = hashlib.sha256(), 0
    for root in roots:
        found = []
        for folder, subfolders, names in os.walk(root):
            subfolders[:] = [d for d in subfolders if d not in _CODE_SKIP_DIRS]
            found += [os.path.join(folder, n) for n in names
                      if n.endswith(_CODE_SUFFIXES)
                      and n not in _CODE_SKIP_FILES]
        relative = {os.path.relpath(p, root).replace(os.sep, '/'): p
                    for p in found}
        for name in sorted(relative):
            try:
                with open(relative[name], 'rb') as handle:
                    data = handle.read().replace(b'\r\n', b'\n')
            except OSError:
                return _NOT_AVAILABLE
            digest.update(f'{name}\0{len(data)}\0'.encode('utf-8'))
            digest.update(data)
            count += name.endswith('.py')
    return digest.hexdigest()[:16] if count else _NOT_AVAILABLE


_version_cache = {}


def package_versions(names=MODEL_PACKAGES):
    """Kurulu paket sürümleri; kurulu değilse ``'not_available'``."""
    for name in names:
        if name not in _version_cache:
            try:
                _version_cache[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                _version_cache[name] = _NOT_AVAILABLE
    return {name: _version_cache[name] for name in names}


# ---------------------------------------------------------------------------
# Birim ve çerçeve etiketleri
# ---------------------------------------------------------------------------
#: Çerçeveler. Bağlantı sözleşmesi v1: "x ekseni enjektör yüzünden çıkışa
#: doğru, mm (CAD) ya da m (hesap)".
FRAMES = {
    'motor_axis_si': {'axis': '+x toward nozzle exit',
                      'origin': 'injector face', 'length_unit': 'm'},
    'motor_axis_cad': {'axis': '+x toward nozzle exit',
                       'origin': 'injector face', 'length_unit': 'mm'},
    'launch_enu': {'axis': 'east, north, up', 'origin': 'launch pad',
                   'length_unit': 'm'},
}


def frame(name):
    """Çerçeve etiketi: ``{'name', 'axis', 'origin', 'length_unit'}``."""
    if name not in FRAMES:
        raise ValueError(f'unknown frame: {name!r}')
    return dict(FRAMES[name], name=name)


# ---------------------------------------------------------------------------
# Kimlik
# ---------------------------------------------------------------------------
def _app_version():
    from hrma import __version__
    return __version__


def _supplied(key, value):
    """Hesaba giren alan mı? Boş bırakılan (``null``, ``''``) alan girilmemiş
    sayılır: uçlar üçünü aynı hesaplar, kimlik de aynı çıkmalı (yoksa ekran
    aynı sonuca "eskidi" der)."""
    empty = value is None or (isinstance(value, str) and not value.strip())
    return key not in LABEL_INPUTS and not empty


def _without_labels(inputs):
    """Etiketler üst düzeyde ya da form sarmalayıcısında (``fields``) durur."""
    if not isinstance(inputs, dict):
        return inputs
    kept = {k: v for k, v in inputs.items() if _supplied(k, v)}
    if isinstance(kept.get('fields'), dict):
        kept['fields'] = {k: v for k, v in kept['fields'].items()
                          if _supplied(k, v)}
    return kept


def build_identity(kind, inputs, *, packages=MODEL_PACKAGES,
                   frame_name='motor_axis_si', parent=None):
    """Sonucun kimlik bloğu.

    ``kind``: sonuç türü ('solid', 'hybrid', 'liquid', 'cfd', 'fea', ...).
    ``inputs``: hesaba giren istek gövdesi. ``parent``: türev sonuçta ana
    motorun kimliği (motor sonucunun kendisi de verilebilir).

    ``result_id`` tür, girdi özeti, sürüm, modeller, çerçeve ve ana kimlikten
    türer; aynı hesabın tekrarı aynı kimliği alır (zaman damgası girmez).
    """
    model = {'app_version': _app_version(),
             'code': code_fingerprint(),
             'packages': package_versions(packages)}
    identity = {
        'schema': IDENTITY_SCHEMA,
        'kind': kind,
        'inputs_sha256': canonical_digest(_without_labels(inputs)),
        'ignored_inputs': list(LABEL_INPUTS),
        'model': model,
        'frame': frame(frame_name),
    }
    if parent is not None:
        source = identity_of(parent)
        if source is None:
            raise IdentityError('parent_without_identity', PARENT_FIELD,
                                'the source motor result has no identity')
        identity[PARENT_FIELD] = {
            k: source[k] for k in ('kind', 'result_id', 'inputs_sha256')}
    identity['result_id'] = canonical_digest(identity)
    return identity


def attach_identity(result, kind, inputs, **options):
    """``result['identity']`` yazar (yerinde) ve sonucu döndürür.

    Özet alınamazsa sonuç YİNE yayımlanır, kimlik boş kalır ve nedeni
    ``identity_status`` alanında durur; bağlama denetimi böyle bir sonucu
    kabul etmez. Kimlik ``motor`` ve ``motor_geometry`` bloklarına da yazılır:
    sayfalar dışa aktarıma yalnız onları gönderiyor.
    """
    try:
        identity = build_identity(kind, inputs, **options)
        status = {'status': 'ok', 'basis': 'RFC 8785 canonical JSON, SHA-256'}
    except IdentityError as exc:
        identity = None
        status = {'status': 'not_evaluated', 'basis': str(exc),
                  'code': exc.code}
    nodes = [result]
    if isinstance(result.get('motor'), dict):
        nodes.append(result['motor'])
    for node in list(nodes):
        if isinstance(node.get('motor_geometry'), dict):
            nodes.append(node['motor_geometry'])
    for node in nodes:
        node['identity'] = identity
        node['identity_status'] = status
    return result


def identity_of(result):
    """Gövdedeki (ya da doğrudan verilen) geçerli kimlik; yoksa ``None``."""
    if not isinstance(result, dict):
        return None
    if result.get('schema') == IDENTITY_SCHEMA:
        candidate = result
    else:
        candidate = result.get('identity')
        if candidate is None:
            for name in ('motor', 'motor_geometry'):
                child = result.get(name)
                if isinstance(child, dict) and child.get('identity'):
                    candidate = child['identity']
                    break
    if (not isinstance(candidate, dict)
            or candidate.get('schema') != IDENTITY_SCHEMA):
        return None
    # Kimlik kendi içinde tutarlı mı: elle değiştirilmiş ya da yarım
    # kopyalanmış bir blok kimlik sayılmaz.
    body = {k: v for k, v in candidate.items() if k != 'result_id'}
    try:
        if canonical_digest(body) != candidate.get('result_id'):
            return None
    except IdentityError:
        return None
    return candidate


def _problem(code, message, **values):
    return dict(code=code, message=message, **values)


def check_binding(derived, motor, expect_frame=None):
    """Türev sonuç bu motora bağlanabilir mi. Boş liste = bağlanabilir.

    Kodlar: ``derived_without_identity``, ``motor_without_identity``,
    ``derived_without_source``, ``source_kind_mismatch``,
    ``stale_inputs`` (motorun girdileri değişmiş), ``stale_model`` (girdiler
    aynı, sürüm ya da model kodu değişmiş), ``frame_mismatch``.
    """
    problems = []
    child, parent = identity_of(derived), identity_of(motor)
    if child is None:
        problems.append(_problem('derived_without_identity',
                                 'the derived result has no valid identity'))
    if parent is None:
        problems.append(_problem('motor_without_identity',
                                 'the motor result has no valid identity'))
    if child is not None and expect_frame is not None:
        problems.extend(check_frame(child, expect_frame))
    if child is None or parent is None:
        return problems
    source = child.get(PARENT_FIELD)
    if not isinstance(source, dict):
        problems.append(_problem(
            'derived_without_source',
            'the derived result does not say which motor it was computed for'))
        return problems
    if source.get('kind') != parent['kind']:
        problems.append(_problem(
            'source_kind_mismatch',
            f"computed for a {source.get('kind')} motor, "
            f"offered to a {parent['kind']} motor"))
    elif source.get('inputs_sha256') != parent['inputs_sha256']:
        problems.append(_problem(
            'stale_inputs',
            'the motor inputs changed after this result was computed'))
    elif source.get('result_id') != parent['result_id']:
        problems.append(_problem(
            'stale_model',
            'the same inputs were computed with another program version or '
            'model code'))
    return problems


def check_frame(identity, expected_name):
    """Çerçeve ve uzunluk birimi beklenen mi. Boş liste = uyumlu."""
    expected = frame(expected_name)
    found = identity.get('frame') if isinstance(identity, dict) else None
    if not isinstance(found, dict):
        return [_problem('frame_mismatch', 'the result declares no frame',
                         expected=expected, found=None)]
    differing = [k for k in ('axis', 'origin', 'length_unit')
                 if found.get(k) != expected[k]]
    if not differing:
        return []
    return [_problem(
        'frame_mismatch',
        'differs in ' + ', '.join(
            f'{k} ({found.get(k)} instead of {expected[k]})'
            for k in differing),
        expected=expected, found=found)]
