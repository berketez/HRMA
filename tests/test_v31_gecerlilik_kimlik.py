"""result_identity: kanonik özet, model sürümü, bayat sonuç, birim/çerçeve.

Ölçüt: docs/scofield/raw/OH/V310/gecerlilik/OLCUT.md, bölüm K.
"""

import copy
import json
import math
import pathlib
import random
import shutil
import struct
import subprocess
import time

import pytest

from hrma.utils import result_identity as ri

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / 'examples').glob('*.hrma'))

#: RFC 8785 Ek B, "Number Serialization Samples" (IEEE 754 onaltılık -> JSON).
RFC8785_NUMBERS = [
    ('0000000000000000', '0'),
    ('8000000000000000', '0'),
    ('0000000000000001', '5e-324'),
    ('8000000000000001', '-5e-324'),
    ('7fefffffffffffff', '1.7976931348623157e+308'),
    ('ffefffffffffffff', '-1.7976931348623157e+308'),
    ('4340000000000000', '9007199254740992'),
    ('c340000000000000', '-9007199254740992'),
    ('4430000000000000', '295147905179352830000'),
    ('44b52d02c7e14af5', '9.999999999999997e+22'),
    ('44b52d02c7e14af6', '1e+23'),
    ('44b52d02c7e14af7', '1.0000000000000001e+23'),
    ('444b1ae4d6e2ef4e', '999999999999999700000'),
    ('444b1ae4d6e2ef4f', '999999999999999900000'),
    ('444b1ae4d6e2ef50', '1e+21'),
    ('3eb0c6f7a0b5ed8c', '9.999999999999997e-7'),
    ('3eb0c6f7a0b5ed8d', '0.000001'),
    ('41b3de4355555553', '333333333.3333332'),
    ('41b3de4355555554', '333333333.33333325'),
    ('41b3de4355555555', '333333333.3333333'),
    ('41b3de4355555556', '333333333.3333334'),
    ('41b3de4355555557', '333333333.33333343'),
    ('becbf647612f3696', '-0.0000033333333333333333'),
    ('43143ff3c1cb0959', '1424953923781206.2'),
]


def _double(text):
    return struct.unpack('>d', bytes.fromhex(text))[0]


def _random_doubles(rng, count):
    found = []
    while len(found) < count:
        value = struct.unpack('>d', rng.randbytes(8))[0]
        if math.isfinite(value):
            found.append(value)
    return found


def _shuffled(node, rng):
    if isinstance(node, dict):
        keys = list(node)
        rng.shuffle(keys)
        return {k: _shuffled(node[k], rng) for k in keys}
    if isinstance(node, list):
        return [_shuffled(v, rng) for v in node]
    return node


def _form(path):
    return json.loads(path.read_text(encoding='utf-8'))['inputs']


# --------------------------------------------------------------- kanonik biçim
@pytest.mark.parametrize('bits,text', RFC8785_NUMBERS)
def test_rfc8785_sayi_vektorleri(bits, text):
    assert ri.canonical_number(_double(bits)) == text


def test_rfc8785_sirasi_utf16_kod_birimidir():
    # RFC 8785 §3.2.3 örneğindeki adlar; U+1F600 iki vekil birimle yazılır ve
    # U+FB33'ten ÖNCE gelir (kod noktasına göre sıralama ters verirdi).
    names = ['\u20ac', '\r', '\ufb33', '1', '\U0001f600', '\u0080', '\u00f6']
    ordered = ['\r', '1', '\u0080', '\u00f6', '\u20ac', '\U0001f600', '\ufb33']
    text = ri.canonical_json({n: 0 for n in names})
    assert list(json.loads(text)) == ordered


@pytest.mark.skipif(shutil.which('node') is None, reason='node kurulu değil')
def test_sayi_bicimi_tarayicininkiyle_ayni():
    values = _random_doubles(random.Random(8785), 10000)
    bits = [struct.pack('>d', v).hex() for v in values]
    script = (
        'const h=JSON.parse(require("fs").readFileSync(0,"utf8"));'
        'const b=Buffer.alloc(8);'
        'console.log(JSON.stringify(h.map(x=>{b.write(x,"hex");'
        'return JSON.stringify(b.readDoubleBE(0));})));')
    out = subprocess.run(['node', '-e', script], input=json.dumps(bits),
                         capture_output=True, text=True, check=True,
                         timeout=60)
    differing = [(b, a, ri.canonical_number(v)) for b, a, v in
                 zip(bits, json.loads(out.stdout), values)
                 if a != ri.canonical_number(v)]
    assert differing == []


@pytest.mark.parametrize('path', EXAMPLES, ids=lambda p: p.stem)
def test_ozet_alan_sirasindan_bagimsiz(path):
    form, rng = _form(path), random.Random(1)
    assert {ri.canonical_digest(_shuffled(form, rng))
            for _ in range(200)} == {ri.canonical_digest(form)}


@pytest.mark.parametrize('texts', [
    ('1', '1.0', '1e0', '10e-1', '1.000'),
    ('0', '-0', '0.0', '-0.0', '0e5'),
    ('1200', '1.2e3', '1200.0'),
    ('0.1', '1e-1', '0.10'),
    ('9007199254740992', '9007199254740992.0', '9.007199254740992e15'),
])
def test_ozet_sayi_yazimindan_bagimsiz(texts):
    assert len({ri.canonical_digest(json.loads('{"x":[%s]}' % t))
                for t in texts}) == 1


def test_numpy_degeri_duz_degerle_ayni():
    numpy = pytest.importorskip('numpy')
    plain = {'a': [1.0, 2.5], 'b': 3, 'c': 0.1, 'd': True}
    assert ri.canonical_digest(
        {'a': numpy.array([1.0, 2.5]), 'b': numpy.int64(3),
         'c': numpy.float64(0.1), 'd': numpy.bool_(True)}
    ) == ri.canonical_digest(plain)


def test_ayri_olmasi_gerekenler_ayri():
    base = {'x': 1}
    others = [{'x': '1'}, {'x': True}, {'x': None}, {}, {'x': [1]}, {'X': 1},
              {'x': 1, 'y': None}]
    digests = [ri.canonical_digest(v) for v in [base] + others]
    assert len(set(digests)) == len(digests)


def test_tek_ulp_degisimi_ozeti_degistirir():
    rng = random.Random(2)
    for value in _random_doubles(rng, 200):
        neighbour = math.nextafter(value, 0.0)
        assert (ri.canonical_digest({'x': value})
                != ri.canonical_digest({'x': neighbour})), value


@pytest.mark.parametrize('value,code', [
    (float('nan'), 'non_finite_number'),
    (float('inf'), 'non_finite_number'),
    (-float('inf'), 'non_finite_number'),
    (2 ** 53 + 1, 'integer_not_exact'),
    (10 ** 400, 'integer_not_exact'),
    ({1: 'a'}, 'non_string_key'),
    ('\ud800', 'lone_surrogate'),
    (object(), 'unsupported_type'),
])
def test_ozet_alinamayan_deger_yoluyla_reddedilir(value, code):
    with pytest.raises(ri.IdentityError) as caught:
        ri.canonical_digest({'geometri': [0, value]})
    assert caught.value.code == code
    assert caught.value.path.startswith('geometri[1]')


# ------------------------------------------------------------- kod parmak izi
def test_kod_parmak_izi_satir_sonundan_bagimsiz_icerige_bagli(
        tmp_path, monkeypatch):
    def _package(name, body, sub='x = 1\n'):
        folder = tmp_path / name
        (folder / 'alt').mkdir(parents=True)
        (folder / 'static').mkdir()
        (folder / '__init__.py').write_bytes(b'')
        (folder / 'a.py').write_bytes(body.encode())
        (folder / 'alt' / 'b.py').write_bytes(sub.encode())
        return ri._read_code_fingerprint(name)
    monkeypatch.syspath_prepend(str(tmp_path))
    unix = _package('kod_bir', 'a = 1\nb = 2\n')
    assert _package('kod_iki', 'a = 1\r\nb = 2\r\n') == unix
    assert _package('kod_uc', 'a = 1\nb = 3\n') != unix
    assert _package('kod_dort', 'a = 1\nb = 2\n', 'x = 2\n') != unix
    (tmp_path / 'kod_bir' / 'static' / 'c.py').write_bytes(b'y = 1\n')
    assert ri._read_code_fingerprint('kod_bir') == unix


def test_isitma_ve_ilk_hesap_ozeti_bir_kez_okur(monkeypatch):
    calls = []

    def _slow(package):
        calls.append(package)
        time.sleep(0.2)
        return 'a' * 16
    monkeypatch.setattr(ri, '_read_code_fingerprint', _slow)
    monkeypatch.setattr(ri, '_code_cache', {})
    worker = ri.warm_up()
    assert ri.code_fingerprint() == 'a' * 16
    worker.join(5)
    assert calls == ['hrma']


def test_kaynagi_olmayan_paket_uydurma_ozet_almaz():
    assert ri._read_code_fingerprint('yok_boyle_paket') == 'not_available'
    assert ri.package_versions(('yok-boyle-paket',)) == {
        'yok-boyle-paket': 'not_available'}


# ------------------------------------------------------------- bayat sonuç
@pytest.fixture
def motors():
    form = _form(EXAMPLES[-1])
    changed = copy.deepcopy(form)
    changed['fields']['core_diameter'] += 1
    return (ri.attach_identity({'motor_geometry': {}}, 'solid', form),
            ri.attach_identity({'motor_geometry': {}}, 'solid', changed))


def _derived(motor, **options):
    options.setdefault('frame_name', 'motor_axis_si')
    return ri.attach_identity({}, 'cfd', {'n_axial': 200}, parent=motor,
                              **options)


def _codes(problems):
    return [p['code'] for p in problems]


def test_ayni_motorun_sonucu_baglanir(motors):
    first, _ = motors
    assert ri.check_binding(_derived(first), first, 'motor_axis_si') == []
    # Aynı girdiyle yeniden hesap aynı kimliği alır.
    again = ri.attach_identity({}, 'solid', _form(EXAMPLES[-1]))
    assert again['identity'] == first['identity']
    assert ri.check_binding(_derived(first), again) == []


def test_baska_motorun_sonucu_baglanmaz(motors):
    first, second = motors
    assert _codes(ri.check_binding(_derived(first), second)) == ['stale_inputs']


def test_baska_tur_motora_baglanmaz(motors):
    liquid = ri.attach_identity({}, 'liquid', _form(EXAMPLES[1]))
    assert _codes(ri.check_binding(_derived(motors[0]), liquid)) == [
        'source_kind_mismatch']


@pytest.mark.parametrize('changed', ['version', 'code'])
def test_surum_ya_da_model_kodu_degisince_bayat(motors, monkeypatch, changed):
    derived = _derived(motors[0])
    if changed == 'version':
        monkeypatch.setattr(ri, '_app_version', lambda: '9.9.9')
    else:
        monkeypatch.setitem(ri._code_cache, 'hrma', 'f' * 16)
    again = ri.attach_identity({}, 'solid', _form(EXAMPLES[-1]))
    assert _codes(ri.check_binding(derived, again)) == ['stale_model']


def test_motor_adi_degisince_sonuc_bayatlamaz():
    form = _form(EXAMPLES[0])
    renamed = copy.deepcopy(form)
    renamed['fields']['motor_name'] = 'Başka ad'
    first = ri.attach_identity({}, 'hybrid', form)
    second = ri.attach_identity({}, 'hybrid', renamed)
    assert first['identity'] == second['identity']


def test_kimliksiz_taraf_adiyla_reddedilir(motors):
    assert _codes(ri.check_binding({}, motors[0])) == [
        'derived_without_identity']
    assert _codes(ri.check_binding(_derived(motors[0]), {})) == [
        'motor_without_identity']
    orphan = ri.attach_identity({}, 'cfd', {'n': 1})
    assert _codes(ri.check_binding(orphan, motors[0])) == [
        'derived_without_source']


def test_elle_degistirilmis_kimlik_kimlik_sayilmaz(motors):
    first, second = motors
    forged = copy.deepcopy(_derived(first))
    forged['identity'][ri.PARENT_FIELD]['inputs_sha256'] = (
        second['identity']['inputs_sha256'])
    assert _codes(ri.check_binding(forged, second)) == [
        'derived_without_identity']


def test_kimlik_json_gidis_donusunden_gecer(motors):
    first, _ = motors
    travelled = json.loads(json.dumps(_derived(first)))
    # Tarayıcı yalnız motor_geometry gönderse de kimlik okunur.
    geometry = json.loads(json.dumps(first['motor_geometry']))
    assert ri.check_binding(travelled, geometry) == []


def test_ozet_alinamazsa_sonuc_yayimlanir_kimlik_bos_kalir():
    out = ri.attach_identity({'thrust': 1.0}, 'solid', {'x': float('nan')})
    assert out['thrust'] == 1.0 and out['identity'] is None
    assert out['identity_status']['status'] == 'not_evaluated'
    assert out['identity_status']['code'] == 'non_finite_number'


# ----------------------------------------------------------- birim ve çerçeve
def test_birim_uyusmazligi_adiyla_yakalanir(motors):
    derived = _derived(motors[0], frame_name='motor_axis_cad')
    problems = ri.check_binding(derived, motors[0], 'motor_axis_si')
    assert _codes(problems) == ['frame_mismatch']
    assert 'length_unit (mm instead of m)' in problems[0]['message']


def test_eksen_kokeni_uyusmazligi_adiyla_yakalanir(motors):
    derived = _derived(motors[0])
    derived['identity']['frame']['origin'] = 'nozzle throat'
    problems = ri.check_frame(derived['identity'], 'motor_axis_si')
    assert _codes(problems) == ['frame_mismatch']
    assert 'origin (nozzle throat instead of injector face)' in (
        problems[0]['message'])


def test_cercevesiz_kimlik_uyumlu_sayilmaz():
    assert _codes(ri.check_frame({}, 'motor_axis_si')) == ['frame_mismatch']
    with pytest.raises(ValueError):
        ri.frame('yok')


def test_bos_birakilan_alan_girilmemis_sayilir():
    """Alan yok, ``null`` ve boş dize aynı hesabı verir; kimlik de aynıdır.
    Sıfır bir değerdir: ayrı kimlik alır."""
    from hrma.utils.result_identity import build_identity
    taban = {'thrust': 1000.0, 'fields': {'of_ratio': 7}}
    ilk = build_identity('hybrid', taban)['result_id']
    for bos in (None, '', '  '):
        assert build_identity('hybrid', dict(taban, mdot_ox=bos))['result_id'] == ilk
        assert build_identity('hybrid', dict(taban, fields={
            'of_ratio': 7, 'cd': bos}))['result_id'] == ilk
    assert build_identity('hybrid', dict(taban, mdot_ox=0))['result_id'] != ilk
