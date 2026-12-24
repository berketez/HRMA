"""``tools/app_bol`` (app.py bölücü) ve ``tests/support/uygulama_kaynagi`` sınaması.

Bölünmemiş ağaçta da bölünmüş ağaçta da geçer: gerçek dosya üzerindeki
denetimler birleşik metinden (``uygulama_kaynagi.metin``) koşar.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import sys
import types
from pathlib import Path

import pytest

from tests.support import uygulama_kaynagi as UK

KOK = Path(__file__).resolve().parents[1]
ARAC = KOK / 'tools' / 'app_bol'


def _yukle(ad):
    spec = importlib.util.spec_from_file_location(f'sinama_app_bol_{ad}',
                                                  ARAC / f'{ad}.py')
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


BOL = _yukle('bol')
GOC = _yukle('goc')
KAYIT = _yukle('kayit_kaynagi')

ORNEK = '''\
"""Örnek uygulama."""
import os
import json as _json
from flask import Flask, jsonify

app = Flask(__name__)
app.config['X'] = 1


@app.before_request
def _kanca():
    return _ortak_kapi() and None


# --- ortak ---
def _ortak_kapi():
    return SINIR


SINIR = 3   # satır sonu yorumu

#: yalnız changelog okur
_TABLO = {'a': 1}
_TABLO['b'] = 2


@app.route('/')
def index():
    return jsonify(kapi=_ortak_kapi(), x=app.config['X'])


# iki rota arasındaki bölüm başlığı

@app.route('/api/changelog')
def changelog():
    return _json.dumps([_TABLO, os.path.basename(__file__)])


def _sahipsiz():
    return 1


if __name__ == '__main__':
    app.run()
'''


def _agac(tmp_path, metin=ORNEK):
    (tmp_path / 'hrma').mkdir(parents=True)
    (tmp_path / 'hrma' / '__init__.py').write_text('', encoding='utf-8')
    (tmp_path / 'hrma' / 'app.py').write_text(metin, encoding='utf-8')
    return tmp_path


def _iz(kok):
    return {y.relative_to(kok).as_posix(): hashlib.sha256(y.read_bytes()).hexdigest()
            for y in sorted(kok.rglob('*')) if y.is_file()}


# ---------------------------------------------------------------- gerçek dosya

def test_gercek_dosya_parcalari_kaplar():
    m = UK.metin()
    parcalar = UK.parcala(m)
    assert ''.join(p.metin for p in parcalar) == m
    assert [p.bas for p in parcalar[1:]] == [p.son + 1 for p in parcalar[:-1]]
    assert len({p.anahtar for p in parcalar}) == len(parcalar)


def test_gercek_dosya_bolunur_ve_bayt_bayt_geri_kurulur():
    dosyalar, rapor = BOL.bol(KOK, calistirma=False)
    assert rapor['duragan']['geri_kurma_sha256'] == rapor['girdi_sha256']
    assert rapor['girdi_sha256'] == hashlib.sha256(
        UK.metin().encode('utf-8')).hexdigest()
    assert all(set(v) <= {'ortak'} for v in rapor['ithal_grafi'].values())
    # Her rota tam bir uç modülünde; app.py'de rota kalmaz.
    rota = {y: len(UK._ROTA_DEK.findall(m)) for y, m in dosyalar.items()}
    assert rota['hrma/app.py'] == 0
    assert sum(rota.values()) == rapor['rota_kurali'] == UK.rota_sayisi()


def test_ayni_girdi_ayni_cikti():
    _, a = BOL.bol(KOK, calistirma=False)
    _, b = BOL.bol(KOK, calistirma=False)
    assert a['dosya_sha256'] == b['dosya_sha256']


def test_kaynak_okuyan_testler_cevrilebilir_bolunmuste_hepsi_cevrilmis():
    """Bölünmemiş ağaçta göç betiği her okuyucuyu çevirebilmeli; bölünmüş
    ağaçta doğrudan okuyan hiçbir test kalmamalı (sessizce boşa düşerdi)."""
    kalan, okuyan = [], 0
    for y in sorted((KOK / 'tests').rglob('*.py')):
        gor = y.relative_to(KOK).as_posix()
        if gor in GOC.HARIC:
            continue
        eski = y.read_text(encoding='utf-8')
        yeni, bilgi = GOC.cevir(eski)          # sonuç ayrıştırılamazsa hata
        okuyan += bilgi is not None
        if yeni != eski:
            kalan.append(gor)
    assert okuyan > 0
    if UK.bolunmus_mu():
        assert not kalan, f'tools/app_bol/goc.py --uygula koşulmalı: {kalan}'


@pytest.mark.parametrize('islev', ['calculate', 'flow_analysis', 'six_dof_analysis'])
def test_uygulama_yamasi_ucun_kendi_ad_alanina_ulasir(monkeypatch, islev):
    import hrma.app as A
    alan = getattr(A, islev).__globals__
    eski = alan['sanitize_json_values']
    with monkeypatch.context() as m:
        m.setattr(A, 'sanitize_json_values', 'isaret')
        assert alan['sanitize_json_values'] == 'isaret'
    assert alan['sanitize_json_values'] is eski is A.sanitize_json_values


# ---------------------------------------------------------------- örnek ağaç

def test_ornek_bolunur_calisir_ve_ayni_yaniti_verir(tmp_path):
    kok = _agac(tmp_path / 'k')
    dosyalar, _ = BOL.bol(kok, calistirma=False)
    BOL.yaz(kok, dosyalar)
    assert UK.birlestir(kok) == ORNEK
    sayfa = (kok / 'hrma/uclar/sayfalar.py').read_text(encoding='utf-8')
    uyg = (kok / 'hrma/uclar/uygulama.py').read_text(encoding='utf-8')
    assert "_TABLO['b'] = 2" in uyg and '#: yalnız changelog okur' in uyg
    assert '# iki rota arasındaki bölüm başlığı' in uyg
    assert 'basename(_APP_DOSYASI)' in uyg and '_json' not in sayfa
    app = (kok / 'hrma/app.py').read_text(encoding='utf-8')
    assert '_sahipsiz' in app and '@app.route' not in app


def test_bolunmus_agacta_yeniden_kosmak_ayni_ciktiyi_verir(tmp_path):
    kok = _agac(tmp_path)
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    ilk = _iz(kok)
    dosyalar, rapor = BOL.bol(kok, calistirma=False)
    BOL.yaz(kok, dosyalar)
    assert rapor['girdi_bolunmustu'] and _iz(kok) == ilk


def test_harita_degisince_eski_uc_dosyasi_kalkar_metin_kaybolmaz(tmp_path, monkeypatch):
    kok = _agac(tmp_path)
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    yeni = dict(BOL.AILELER)
    yeni['belge'] = yeni.pop('uygulama')
    monkeypatch.setattr(BOL, 'AILELER', yeni)
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    adlar = {y.name for y in (kok / 'hrma/uclar').glob('*.py')}
    assert 'belge.py' in adlar and 'uygulama.py' not in adlar
    assert UK.birlestir(kok) == ORNEK


def test_geri_donus_tek_dosyayi_ve_agaci_aynen_verir(tmp_path):
    kok = _agac(tmp_path)
    once = _iz(kok)
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    assert BOL.main(['--kok', str(kok), '--geri']) == 0
    assert _iz(kok) == once
    assert BOL.main(['--kok', str(kok), '--geri']) == 1     # bölünmüş değil


def test_lint_defteri_satiri_yeni_dosyasina_tasinir(tmp_path):
    kok = _agac(tmp_path)
    (kok / 'tools').mkdir()
    (kok / 'tools/iddia_lint.py').write_text(
        'def _line_hash(m):\n    return m.strip()\n', encoding='utf-8')
    defter = ('# başlık\nhrma/app.py | k | return SINIR | neden\n'
              'hrma/app.py | k | artık yok | eski\nhrma/b.py | k | return SINIR | n\n')
    (kok / 'tools/iddia_lint_baseline.txt').write_text(defter, encoding='utf-8')
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    assert (kok / 'tools/iddia_lint_baseline.txt').read_text(encoding='utf-8') == (
        defter.replace('hrma/app.py | k | return', 'hrma/uclar/ortak.py | k | return'))
    assert BOL.main(['--kok', str(kok), '--geri']) == 0
    assert (kok / 'tools/iddia_lint_baseline.txt').read_text(encoding='utf-8') == defter


def test_sonradan_eklenen_deyim_oncekinin_ardina_girer(tmp_path):
    kok = _agac(tmp_path)
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    y = kok / 'hrma/uclar/ortak.py'
    y.write_text(y.read_text(encoding='utf-8').replace(
        '    return SINIR\n', '    return SINIR + 0\n\n\ndef _yeni():\n    return 0\n'),
        encoding='utf-8')
    m = UK.birlestir(kok)
    assert m == ORNEK.replace(
        '    return SINIR\n', '    return SINIR + 0\n\n\ndef _yeni():\n    return 0\n')


def test_ayni_ad_iki_dosyada_adiyla_reddedilir(tmp_path):
    kok = _agac(tmp_path)
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    with (kok / 'hrma/uclar/uygulama.py').open('a', encoding='utf-8') as f:
        f.write('\nSINIR = 4\n')
    with pytest.raises(UK.UygulamaKaynagiHatasi, match='SINIR'):
        UK.birlestir(kok)


@pytest.mark.parametrize('eski,yeni,ileti', [
    ("def index():", "def bilinmeyen_uc():", 'bilinmeyen_uc'),
    ("    return SINIR\n", "    global SINIR\n    SINIR = 4\n    return SINIR\n",
     'global SINIR'),
    ("x=app.config['X']", 'x=str(app)', 'çıplak'),
    ("x=app.config['X']", "x=globals()['SINIR']", 'globals'),
    ("import os\n", "from os import *\n", r'import \*'),
], ids=['haritada_yok', 'global', 'ciplak_app', 'globals', 'import_yildiz'])
def test_guvenli_olmayan_kalip_durdurur_ve_hicbir_sey_yazilmaz(
        tmp_path, eski, yeni, ileti, capsys):
    assert eski in ORNEK
    kok = _agac(tmp_path, ORNEK.replace(eski, yeni))
    once = _iz(kok)
    assert BOL.main(['--kok', str(kok), '--uygula']) == 1
    assert _iz(kok) == once
    import re
    assert re.search(ileti, capsys.readouterr().err)


def test_atama_bayragi_yeni_ucu_aileye_koyar():
    m = ORNEK.replace('def index():', 'def bilinmeyen_uc():')
    c = BOL.cozumle(m, {'bilinmeyen_uc': 'ucus'})
    assert c.sahip['bilinmeyen_uc'] == 'ucus'
    with pytest.raises(BOL.BolmeHatasi, match='böyle bir aile yok'):
        BOL.cozumle(m, {'bilinmeyen_uc': 'yok'})


def test_yazma_yarida_kalirsa_eski_hal_geri_gelir(tmp_path, monkeypatch):
    kok = _agac(tmp_path)
    dosyalar, _ = BOL.bol(kok, calistirma=False)
    once, asil, sayac = _iz(kok), BOL.os.replace, []

    def bozuk(a, b):
        sayac.append(b)
        if len(sayac) == 3:
            raise OSError('disk doldu')
        return asil(a, b)

    monkeypatch.setattr(BOL.os, 'replace', bozuk)
    with pytest.raises(OSError, match='disk doldu'):
        BOL.yaz(kok, dosyalar)
    monkeypatch.undo()
    assert _iz(kok) == once


# ---------------------------------------------------------------- kayıt + köprü

def test_uc_kaydi_flask_ile_ayni_kural_ve_uc_adini_verir():
    from flask import Flask, jsonify
    asil, vekil = Flask('a'), Flask('b')
    kayit = KAYIT.UcKaydi('deneme')

    def kur(uyg):
        @uyg.route('/x/<int:n>', methods=['POST'], defaults={'k': 1})
        def bir(n, k):
            return jsonify(n + k)

        @uyg.route('/y', endpoint='baska')
        def iki():
            return 'y'

    kur(asil)
    kur(kayit)
    with pytest.raises(AttributeError, match='deneme'):
        kayit.config
    kayit.kaydet(vekil)

    def tablo(u):
        return sorted((r.rule, sorted(r.methods), r.endpoint, r.defaults)
                      for r in u.url_map.iter_rules())
    assert tablo(asil) == tablo(vekil)
    assert kayit.config is vekil.config
    assert vekil.test_client().post('/x/2').get_json() == 3


def test_yama_koprusu_yansitir_ve_geri_alir(monkeypatch):
    from unittest import mock
    ana, uc1, uc2 = (types.ModuleType(a) for a in ('sinama_ana', 'u1', 'u2'))
    eski = object()
    ana.X = uc1.X = uc2.X = eski
    uc1.app = KAYIT.UcKaydi('u1')
    monkeypatch.setitem(sys.modules, 'sinama_ana', ana)
    KAYIT.uclari_bagla('sinama_ana', types.SimpleNamespace(), (uc1, uc2))
    with mock.patch('sinama_ana.X', 5):
        assert (ana.X, uc1.X, uc2.X) == (5, 5, 5)
    assert ana.X is uc1.X is uc2.X is eski
    with monkeypatch.context() as m:
        m.setattr(ana, 'X', 6)
        assert uc2.X == 6
        m.delattr(ana, 'X')
        assert not hasattr(uc1, 'X')
    assert uc1.X is eski
    ana.app = 'yeni'                        # kayıt nesnesi ezilmez
    assert isinstance(uc1.app, KAYIT.UcKaydi)


# ---------------------------------------------------------------- test göçü

GOC_ORNEK = '''\
"""app.py belge dizesi iz sayılmaz."""
import inspect, io, os
from pathlib import Path
import hrma.app as app_mod
KOK = Path('.')
APP = KOK / 'hrma' / 'app.py'
JS = KOK / 'a.js'
a = (KOK / 'hrma' / 'app.py').read_text(encoding='utf-8')
b = APP.read_text()
c = JS.read_text()
with open(os.path.join('hrma', 'app.py'), encoding='utf-8') as f:
    d = f.read()
e = inspect.getsource(app_mod)
g = io.open(app_mod.__file__, encoding='utf-8').read()
h = open(APP, 'w')
for y in KOK.rglob('*.py'):
    y.read_bytes()
for y in KOK.glob('*.html'):
    pass
for _ in os.walk(KOK):
    pass
'''


def test_goc_okuma_cagrilarini_cevirir_baskasina_dokunmaz():
    m, bilgi = GOC.cevir(GOC_ORNEK)
    for beklenen in (
            "a = uygulama_kaynagi.oku((KOK / 'hrma' / 'app.py'), encoding='utf-8')",
            'b = uygulama_kaynagi.oku(APP)', 'c = JS.read_text()',
            "with uygulama_kaynagi.ac(os.path.join('hrma', 'app.py'), encoding='utf-8')",
            'e = uygulama_kaynagi.kaynak(app_mod)',
            "g = uygulama_kaynagi.ac(app_mod.__file__, encoding='utf-8').read()",
            "h = open(APP, 'w')", "in uygulama_kaynagi.tara(KOK, '*.py'):",
            'uygulama_kaynagi.oku_bayt(y)', "in KOK.glob('*.html'):",
            'in uygulama_kaynagi.yuru(KOK):'):
        assert beklenen in m, beklenen
    assert m.count(GOC.ITHAL) == 1
    ast.parse(m)
    assert GOC.cevir(m)[0] == m            # ikinci koşu değişiklik yapmaz


def test_goc_parametreyi_baska_dosya_sanmaz():
    """Dosyada aynı ad başka yerde bir JS yoluna atanmış olabilir; işlev
    parametresinin değeri metinden bilinmez, çağrı çevrilmelidir."""
    m = ("APP = K / 'hrma' / 'app.py'\n\ndef oku(yol):\n    return yol.read_text()\n"
         "\ndef f():\n    yol = K / 'a.js'\n    return yol\n")
    assert 'return uygulama_kaynagi.oku(yol)' in GOC.cevir(m)[0]


def test_okuyucu_disi_dosyaya_dokunulmaz():
    m = '"""app.py"""\nx = open("a.txt").read()\n'
    assert GOC.cevir(m) == (m, None)


def test_yardimci_app_disinda_asil_okumadir(tmp_path):
    kok = _agac(tmp_path / 'k')
    y = kok / 'hrma/app.py'
    assert UK.oku(y) == ORNEK
    BOL.yaz(kok, BOL.bol(kok, calistirma=False)[0])
    assert UK.oku(y, encoding='utf-8') == ORNEK != y.read_text(encoding='utf-8')
    assert UK.oku_bayt(y) == ORNEK.encode('utf-8')
    assert UK.ac(y, encoding='utf-8').read() == ORNEK
    assert UK.ac(y, 'rb').read() == ORNEK.encode('utf-8')
    with pytest.raises(UK.UygulamaKaynagiHatasi, match='yazma'):
        UK.ac(y, 'w')
    uc = kok / 'hrma/uclar/ortak.py'
    assert UK.oku(uc, encoding='utf-8') == uc.read_text(encoding='utf-8')
    assert sorted(p.name for p in UK.tara(kok, '*.py')) == ['__init__.py', 'app.py']
    assert all('uclar' not in Path(k).parts for k, _, _ in UK.yuru(kok))
    assert UK.mantiksal('hrma/uclar/ortak.py') == 'hrma/app.py'
    assert UK.mantiksal('hrma/x.py') == 'hrma/x.py'
