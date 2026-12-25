"""3.1.0 akşam incelemesinin küçük ileti kusurları (KIR-06, SAHA-03)."""

import json
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
SAYFA = (KOK / 'hrma/templates/launch_site.html').read_text(encoding='utf-8')
SOZLUK = (KOK / 'hrma/static/js/i18n_launch_site.js').read_text(encoding='utf-8')


# --- KIR-06: "0,405 bar çıkış basıncı, 0,405 bar ayrılma basıncının altında" --
@pytest.mark.parametrize('ek, cikis, esik', [
    ({}, 0.40488, 0.4053),
    ({'design_ambient_mode': 'altitude', 'ambient_pressure_bar': 0.26436},
     0.105741, 0.105744),
])
@pytest.mark.parametrize('eps_max', [9.87, None])
def test_ayrilma_iletisinde_iki_basinc_farkli_yazilir(ek, cikis, esik, eps_max):
    from hrma.app import _sivi_ayrilan_lule_reddi, app
    kayit = dict(code='fixed_nozzle_separated_at_design_ambient',
                 expansion_ratio=9.88, max_attached_expansion_ratio_2dp=eps_max,
                 exit_pressure_bar=cikis, separation_pressure_bar=esik,
                 separation_pressure_ratio=0.4, chamber_pressure_bar=40.0, **ek)
    with app.app_context():
        yanit, durum = _sivi_ayrilan_lule_reddi(kayit)
        govde = json.loads(yanit.get_data(as_text=True))
    p = govde['message_params']
    assert durum == 422
    assert p['pe_bar'] < p['sep_bar'], p
    assert p['pe_bar'] == pytest.approx(cikis, rel=2e-3)
    assert p['sep_bar'] == pytest.approx(esik, rel=2e-3)
    # İngilizce yedek cümle de aynı iki sayıyı taşır.
    assert '%.10g bar' % p['pe_bar'] in govde['message']
    assert '%.10g bar' % p['sep_bar'] in govde['message']


def test_uzak_basinclarda_basamak_artmaz():
    from hrma.app import _farki_gorunen_basinclar
    assert _farki_gorunen_basinclar(0.31234567, 0.4053, round, 3) == (0.312, 0.405)


# --- SAHA-03: aralık dışı enlem ve boylamda gerçek neden -----------------------
def _islev(ad):
    bas = SAYFA.index('function %s(' % ad)
    i, derinlik = SAYFA.index('{', bas), 0
    for j in range(i, len(SAYFA)):
        derinlik += {'{': 1, '}': -1}.get(SAYFA[j], 0)
        if derinlik == 0:
            return SAYFA[bas:j + 1]
    raise AssertionError(ad)


def _dugme(ad, enlem, boylam):
    """Sayfanın kendi işlevi; yalnız çevresindeki yardımcılar vekildir."""
    betik = '''
const iz = {durum: [], isaret: [], istek: 0};
const alan = {'ls-lat': {value: '%s'}, 'ls-lon': {value: '%s'}, 'ls-online': {checked: false}, 'ls-fly': {}};
const el = k => alan[k] || {style: {}}, t = (k, yedek) => k;
let currentVehicle = {}, surenCozum = null, cozumSirasi = 0;
const alanIsaretle = k => iz.isaret.push(k), alanIsaretleriniTemizle = () => {};
const kisayolCozulmedi = () => false, ucusReddi = () => null, sahaRakimi = () => null;
const setFlightControlsEnabled = () => {}, ucusSonucunuGecersizKil = () => {};
const setStatus = m => iz.durum.push(m), fetch = () => { iz.istek++; return new Promise(() => {}); };
%s
%s();
process.stdout.write(JSON.stringify(iz));
''' % (enlem, boylam, _islev(ad), ad)
    r = subprocess.run(['node', '-'], input=betik, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


@pytest.mark.parametrize('enlem, boylam, neden, alan', [
    ('95', '30', 'site.latitudeRange', 'ls-lat'),
    ('-90.5', '30', 'site.latitudeRange', 'ls-lat'),
    ('40', '200', 'site.longitudeRange', 'ls-lon'),
    ('40', '30', 'site.siteElevationUnknown', 'ls-lat'),
])
def test_ucur_gecersiz_koordinatin_nedenini_yazar(enlem, boylam, neden, alan):
    iz = _dugme('ucur', enlem, boylam)
    assert iz['durum'] == [neden] and iz['isaret'] == [alan] and iz['istek'] == 0


def test_sahayi_coz_gecersiz_koordinati_sunucuya_gondermez():
    iz = _dugme('sahayiCoz', '95', '30')
    assert iz['durum'] == ['site.latitudeRange'] and iz['istek'] == 0
    iz = _dugme('sahayiCoz', '40', '-181')
    assert iz['durum'] == ['site.longitudeRange'] and iz['istek'] == 0
    assert _dugme('sahayiCoz', '90', '180')['istek'] == 1      # sınırlar geçerli


def test_koordinat_iletileri_iki_dilde():
    en, tr = SOZLUK.split('\n        tr: {', 1)
    for k in ('site.latitudeRange', 'site.longitudeRange'):
        assert en.count("'%s':" % k) == 1 and tr.count("'%s':" % k) == 1, k
