"""Kapanış zinciri (tools/kapanis.sh): koşucu, küçük adımlar, örnek araç.

Adımların kendisi (tarayıcı, analiz, xelatex) burada koşmaz; koşucunun kuralı
taklit adımlarla sınanır: düşen adım adıyla yazılır, ona bağlı olanlar atlanır,
ötekiler sürer, çıkış kodu 1 olur, ``--yalniz`` ve ``--basla`` kaldığı yerden
sürer.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / 'tools'))

import kapanis_yardimci as Y                                     # noqa: E402
import ui_adlari as U                                            # noqa: E402

BETIK = (KOK / 'tools/kapanis.sh').read_text(encoding='utf-8')
ADIMLAR = [s.split('|') for s in
           re.search(r"ADIMLAR='(.*?)'", BETIK, re.S).group(1).splitlines()]


def _bagli(n):
    """``n``'e doğrudan ya da dolaylı bağlı adımlar (tablodan, elle değil)."""
    kume, yeni = set(), {n}
    while yeni:
        yeni = {a[0] for a in ADIMLAR if set(a[2].split()) & (kume | {n})} - kume
        kume |= yeni
    return kume


@pytest.fixture(scope='module')
def kosucu(tmp_path_factory):
    d = tmp_path_factory.mktemp('kapanis')

    def kos(dusen=(), *secenek):
        s = BETIK
        for no, *_ in ADIMLAR:
            govde = 'echo adim %s; %s' % (
                no, 'echo bozuk-%s; return 7' % no if no in dusen else 'true')
            s, n = re.subn(r'(?m)^adim_%s\(\) *\{.*\}$' % no,
                           'adim_%s() { %s; }' % (no, govde), s)
            assert n == 1, 'adim_%s tanımı yok' % no
        s = s.replace('"$PY" tools/kapanis_yardimci.py on || exit 2', 'true')
        s = s.replace('"$PY" tools/kapanis_yardimci.py degisen', 'true')
        assert s.count('  sleep 1\ndone') == 1
        s = s.replace('  sleep 1\ndone', '  sleep 0.1\ndone')
        yol = d / 'taklit.sh'
        yol.write_text(s, encoding='utf-8')
        r = subprocess.run(['bash', str(yol), str(KOK), *secenek],
                           capture_output=True, text=True, encoding='utf-8',
                           timeout=120, env={
                               'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
                               'LC_ALL': 'en_US.UTF-8', 'TMPDIR': str(d),
                               'KAPANIS_PYTHON': sys.executable,
                               'KAPANIS_GUNLUK': str(d / 'gunluk')})
        hal = {}
        for x in r.stdout.splitlines():
            m = re.match(r'\d\d:\d\d:\d\d +(\d+)/\d+ .*?(tamam|DÜŞTÜ|atlandı)', x)
            if m:
                hal[m.group(1)] = m.group(2)
        return r.returncode, hal, r.stdout
    return kos


def test_adim_tablosu_tutarli():
    assert [a[0] for a in ADIMLAR] == [str(i + 1) for i in range(len(ADIMLAR))]
    for no, ad, bag, dosya in ADIMLAR:
        assert ad and dosya.split(), no
        assert all(int(b) < int(no) for b in bag.split()), (no, bag)


def test_hepsi_tamamsa_cikis_sifir(kosucu):
    kod, hal, cikti = kosucu()
    assert kod == 0, cikti
    assert hal == {a[0]: 'tamam' for a in ADIMLAR}


@pytest.mark.parametrize('dusen', ['1', '3', '7'])
def test_dusen_adim_baglilari_atlar_otekiler_surer(kosucu, dusen):
    kod, hal, cikti = kosucu((dusen,))
    bagli = _bagli(dusen)
    assert kod == 1, cikti
    assert hal[dusen] == 'DÜŞTÜ' and 'bozuk-' + dusen in cikti
    assert {n for n, h in hal.items() if h == 'atlandı'} == bagli
    assert {n for n, h in hal.items() if h == 'tamam'} == {
        a[0] for a in ADIMLAR} - bagli - {dusen}
    # son satır kaldığı yerden süren komuttur
    kalan = sorted(bagli | {dusen}, key=int)
    assert '--yalniz ' + ','.join(kalan) in cikti


def test_yalniz_ve_basla(kosucu):
    kod, hal, _ = kosucu((), '--yalniz', '3,5')
    assert (kod, set(hal)) == (0, {'3', '5'})
    kod, hal, _ = kosucu((), '--basla', '9')
    assert (kod, set(hal)) == (0, {a[0] for a in ADIMLAR[8:]})
    assert kosucu((), '--basla', '99')[0] == 2
    assert kosucu((), '--yalniz', '3,x')[0] == 2


def test_govde_kopyalari_hasatla_ayni(tmp_path):
    """Kopyalar hasattan yazılır; biçimleri (tek satır / girintili) korunur."""
    yukler = {'hybrid': {'a': 1.5, 'ad': 'yakıt'}, 'solid': {'b': None},
              'liquid': {'c': [1, 2]}}
    for y in ('tests/support', 'tests/ui/veri', 'hrma/olcum'):
        (tmp_path / y).mkdir(parents=True)
    (tmp_path / 'tests/support/kabul_sayfa_yukleri.py').write_text(
        'SAYFA_YUKLERI = %r\n' % yukler, encoding='utf-8')
    for tur in yukler:
        (tmp_path / ('tests/ui/veri/govde_%s.json' % tur)).write_text('{"eski":0}')
    olcum = tmp_path / 'hrma/olcum/govdeler.json'
    olcum.write_text('{\n "eski": 0\n}\n')
    Y.govde(tmp_path)
    for tur, g in yukler.items():
        m = (tmp_path / ('tests/ui/veri/govde_%s.json' % tur)).read_text('utf-8')
        assert json.loads(m) == g and '\n' not in m
    assert json.loads(olcum.read_text('utf-8')) == yukler
    assert olcum.read_text('utf-8').startswith('{\n "hybrid"')


def test_isaretler_silinir_gerisi_kalir(tmp_path):
    for f in Y.SOZLUKLER:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(
            "  a: 'x',\n            /* kulvar G1 */\n            /* kulvar T12 */\n"
            "  /* açıklama */\n  b: 'y'\n", encoding='utf-8')
    Y.isaret(tmp_path)
    for f in Y.SOZLUKLER:
        assert (tmp_path / f).read_text('utf-8') == (
            "  a: 'x',\n  /* açıklama */\n  b: 'y'\n")


def test_ekran_adlari_ikinci_kosuda_da_calisir(tmp_path):
    yol = [tmp_path / 'tr.tex', tmp_path / 'en.tex']
    for i, y in enumerate(yol):
        y.write_text('\n'.join("x ``%s'' y" % c[i].replace(' ', '\n', 1)
                               for c in U.AD), encoding='utf-8')
    assert U.calistir(yol, lambda ad: True, yaz=True) == (2 * len(U.AD), [])
    ilk = [y.read_text('utf-8') for y in yol]
    assert all('``' not in m and m.count('\\ui{') == len(U.AD) for m in ilk)
    assert U.calistir(yol, lambda ad: True, yaz=True) == (0, [])
    assert [y.read_text('utf-8') for y in yol] == ilk


def test_ekran_adi_sozlukte_yoksa_hicbir_sey_yazilmaz(tmp_path):
    yol = [tmp_path / 'tr.tex', tmp_path / 'en.tex']
    for i, y in enumerate(yol):
        y.write_text(' '.join("``%s''" % c[i] for c in U.AD), encoding='utf-8')
    once = [y.read_text('utf-8') for y in yol]
    n, sorun = U.calistir(yol, lambda ad: ad != U.AD[0][0], yaz=True)
    assert sorun == ['sözlükte yok: ' + U.AD[0][0]]
    assert [y.read_text('utf-8') for y in yol] == once


# --- örnek araç: çap, boy, kanat ve gövde kütlesi motordan --------------------

class _Yanit:
    def __init__(self, govde, durum=200):
        self.govde, self.status_code = govde, durum

    def get_json(self):
        return self.govde

    def get_data(self, as_text=False):
        return json.dumps(self.govde)


@pytest.fixture
def arac(monkeypatch):
    """Kanat kuralı yerine kütleye bağlı elle yazılmış açıklık verilir."""
    from examples import generate_examples as ge
    from hrma.analysis import flight_vehicle as fv
    import tests.test_v310_arac_kutlesi as t
    monkeypatch.setattr(fv, 'mass_layout', lambda *a: ({}, None))
    monkeypatch.setattr(fv, 'vehicle_mass_budget', lambda v, g: {
        'dry_mass_kg': g['airframe_mass_kg'] + g['payload_mass_kg']})
    monkeypatch.setattr(t, '_altidof', lambda v, dry, yuk, **ek: dict(
        ek, dry_mass=dry, fin_root_chord=0, fin_tip_chord=0, fin_span=0,
        fin_sweep=0))
    monkeypatch.setitem(ge.ORNEK_ARAC, 'solid', dict(ge.ORNEK_ARAC['solid']))

    def olc(aciklik, ret=None):
        class Istemci:
            def post(self, uc, json, headers=None):
                if uc == '/api/flight-vehicle':
                    return _Yanit({'vehicle': {
                        'airframe_resolved': {'body_diameter_m': 0.1201},
                        'engine_length_m': 0.51234}})
                assert json['fin_geometry_rule'] == 'static_margin'
                assert 'fin_span' not in json
                if ret:
                    return _Yanit(ret)
                return _Yanit({'status': 'success', 'fin_geometry': {'fields': {
                    'fin_root_chord': {'value': 0.16},
                    'fin_tip_chord': {'value': 0.08},
                    'fin_span': {'value': aciklik(json['dry_mass'])}}}})
        return ge.ornek_arac_olc(Istemci(), 'solid', {})
    return ge, olc


def test_ornek_arac_govdesi_kendi_kanadinin_kutlesidir(arac):
    ge, olc = arac
    a = olc(lambda m: 0.2)
    assert (a['cap_m'], a['motor_boyu_m']) == (0.121, 0.5123)
    assert a['kanat_m'] == [0.16, 0.08, 0.2]
    # govde = ρ·(boru + burun kabuğu + 4 kanat), 0,1 kg'a yuvarlı
    tam = dict(ge.ORNEK_ARAC['solid'], **a)
    assert a['govde_kg'] == round(ge.ornek_govde_kutlesi_kg(tam), 1)


def test_ornek_arac_iki_deger_arasinda_kalirsa_buyuk_aciklik(arac):
    """Hafif gövde büyük, ağır gövde küçük kanat ister: ikisi arasında gidip
    gelen çözümde statik payı büyük olan ve onun kütlesi seçilir."""
    ge, olc = arac
    esik = olc(lambda m: 0.25)['govde_kg'] - 0.05
    a = olc(lambda m: 0.20 if m > esik else 0.25)
    assert a['kanat_m'][2] == 0.25
    assert a['govde_kg'] == round(ge.ornek_govde_kutlesi_kg(
        dict(ge.ORNEK_ARAC['solid'], **a)), 1)


def test_ornek_arac_ucmuyorsa_ornek_uretilmez(arac):
    ge, olc = arac
    with pytest.raises(SystemExit, match='fin_rule_not_met'):
        olc(None, {'status': 'error', 'error': 'fin_rule_not_met',
                   'message': 'x'})


def test_elle_yazilmis_arac_alani_varsayilana_donerse_durur():
    from examples import generate_examples as ge
    alanlar, dinamik = ge._arac_tohumu('hybrid')
    belge = {'inputs': {'fields': dict(alanlar), 'dynamic': json.loads(
        json.dumps(dinamik))}}
    ge._elle_yazilan_denetle('hybrid', belge)
    for boz in (lambda b: b['inputs']['fields'].update(payload_mass=''),
                lambda b: b['inputs']['dynamic']['flight']['sixdof'][
                    'fields'].update(sd_payload_m='0'),
                lambda b: b['inputs']['dynamic']['flight']['sixdof'].update(
                    user_typed=[])):
        kopya = json.loads(json.dumps(belge))
        boz(kopya)
        with pytest.raises(SystemExit, match='elle yazılmış araç alanı'):
            ge._elle_yazilan_denetle('hybrid', kopya)
