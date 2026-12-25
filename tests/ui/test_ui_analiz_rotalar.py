"""Yeni analiz sayfasının rotası, dosyaları, sözlüğü ve istek uçları."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from hrma.app import app

KOK = Path(__file__).resolve().parents[2]
STATIK = KOK / 'hrma' / 'static'
JS = STATIK / 'ui' / 'js' / 'analiz'
#: Sayfanın yüklediği bütün kart sözlükleri (elle liste tutulmaz).
SOZLUK = [STATIK / 'ui' / 'i18n' / ad for ad in re.findall(
    r'/static/ui/i18n/(i18n_ui_\w+\.js)',
    (KOK / 'hrma/templates/ui/analiz.html').read_text(encoding='utf-8'))]
#: Menüdeki kartlar; adları ``ui.az.<alan>.<kart>`` anahtarlarını kurar.
KARTLAR = re.search(r'const AN = \[([^\]]+)\]', (JS / 'analiz.js').read_text(
    encoding='utf-8')).group(1).replace(' ', '').split(',')
KAYNAK = ''.join(p.read_text(encoding='utf-8') for p in sorted(JS.glob('*.js')))


@pytest.fixture(scope='module')
def istemci():
    return app.test_client()


@pytest.fixture(scope='module')
def sozluk():
    if not shutil.which('node'):
        pytest.skip('node kurulu değil')
    betik = ('global.window=global;const D={en:{},tr:{}};global.I18N={register:d=>{'
             'for(const l in d)for(const k in d[l]){if(k in D[l])throw Error(k);'
             'D[l][k]=d[l][k]}}};'
             + ''.join(f'require({json.dumps(str(y))});' for y in SOZLUK) +
             'process.stdout.write(JSON.stringify(D))')
    c = subprocess.run(['node'], input=betik, capture_output=True, text=True,
                       timeout=30, check=True)
    return json.loads(c.stdout)


def test_sayfa_acilir_ve_dosyalari_yereldir(istemci):
    y = istemci.get('/yeni/analiz')
    assert y.status_code == 200
    html = y.get_data(as_text=True)
    adresler = re.findall(r'(?:src|href)="([^"]+)"', html)
    assert len(adresler) > 20
    for a in adresler:
        assert a.startswith('/static/'), a
        assert istemci.get(a).status_code == 200, a


def test_modul_ice_aktarmalari_vardir():
    for p in JS.glob('*.js'):
        for a in re.findall(r"from '([^'$]+)'", p.read_text(encoding='utf-8')):
            assert (p.parent / a).resolve().is_file(), (p.name, a)


@pytest.mark.parametrize('yol', ['/hybrid', '/solid', '/liquid', '/yeni',
                                 '/yeni/sivi', '/yeni/hibrit', '/yeni/kati'])
def test_obur_sayfalar_yerinde(istemci, yol):
    assert istemci.get(yol).status_code == 200


def test_kullanilan_uclar_urunun_mevcut_uclaridir():
    """Ekranın çağırdığı her adres üründe tanımlıdır; CFD ve FEA eski
    uçlarına iş yolundan (``/api/analysis-jobs``) gider."""
    kurallar = {re.sub(r'<[^>]+>', '*', r.rule) for r in app.url_map.iter_rules()
                if r.endpoint != 'static' and r.endpoint != 'ui_analiz.yeni_analiz'}
    uclar = {re.sub(r'\$\{[^}]+\}', '*', u) for u in re.findall(
        r"['`](/(?:api|parametric)[^'`?]*)['`]", KAYNAK)}
    assert {'/api/analysis-jobs', '/api/slosh-analysis', '/api/uncertainty-analysis',
            '/api/analysis/wall-profile', '/api/fea/thermal',
            '/parametric-analysis'} <= uclar
    assert uclar <= kurallar


def test_sozluk_iki_dilde_tam(sozluk):
    en, tr = sozluk['en'], sozluk['tr']
    assert set(en) == set(tr)
    assert all(str(v).strip() for d in (en, tr) for v in d.values())
    for k in en:                     # yer tutucular iki dilde aynı
        assert set(re.findall(r'\{(\w+)\}', en[k])) == \
            set(re.findall(r'\{(\w+)\}', tr[k])), k
    assert not [k for k, v in tr.items() if re.search(r'l[üu]le', v, re.I)]


def test_kullanilan_anahtarlar_sozlukte(sozluk):
    # Kart sözlüklerinin aileleri (``ui.az``, ``ui.tp`` …) sözlükten okunur.
    aile = '|'.join(sorted({k.split('.')[1] for k in sozluk['en']}))
    adlar = set(re.findall(
        rf"['`](ui\.(?:{aile})\.[A-Za-z0-9_.]*[A-Za-z0-9])['`]", KAYNAK))
    assert len(adlar) > 100
    assert adlar <= set(sozluk['en'])
    # değişkenle tamamlanan anahtarlar: kökün en az bir üyesi vardır
    kokler = set(re.findall(
        rf"['`](ui\.(?:{aile})\.[A-Za-z0-9_.]*[._])(?:'|\$\{{)", KAYNAK))
    for k in kokler:
        assert any(a.startswith(k) for a in sozluk['en']), k
    # hiçbir yerde okunmayan anahtar kalmaz; tam ada ek takılarak da okunur
    # (``T('ui.az.gr.sinirNot' + '.solid')``, ``'ui.az.j.alt' + (n > 1 ? …)``)
    ekli = {k for k in adlar if f"'{k}' + (" in KAYNAK}
    # Çevrim şeması anahtarı sunucunun düğüm, akış ve mil adından kurar
    # (``S(ad)`` = ``T('ui.cs.' + ad)``): ad şemanın ya da çizicinin kaynağındadır
    cevrim = (KOK / 'hrma/analysis/cycle_graph.py').read_text('utf-8') + (
        KOK / 'hrma/static/ui/js/analiz/cevrim_sema.js').read_text('utf-8')
    adlar |= {a for a in sozluk['en'] if a.startswith('ui.cs.')
              and re.search(rf"['\"]{re.escape(a[6:].removeprefix('r.'))}['\"]",
                            cevrim)}
    yetim = [a for a in sozluk['en'] if a not in adlar
             and not any(a.startswith(k) for k in kokler if k != 'ui.az.')
             and not any(a.startswith(k + '.') for k in adlar)
             and not any(a.startswith(k) for k in ekli)
             and a.split('.')[-1] not in KARTLAR]
    assert not yetim


def test_sahte_ilerleme_ve_rastgele_sayi_yok():
    assert 'Math.random' not in KAYNAK
    # çubuk yalnız sunucu sayacından beslenir: tek yazım yeri durumYaz
    assert KAYNAK.count('<progress') == 1
    assert KAYNAK.count("$('progress', k)") == 1
    assert 'p.max = d.top; p.value = d.yap;' in KAYNAK
