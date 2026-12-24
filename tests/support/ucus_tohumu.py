"""Uçuş kütle tohumunun ORTAK düzeneği: gerçek JS, sahte sayfa.

``flight_handoff.js`` (``seedVehicleMass``) ile sayfanın kendi tohum işlevleri
node'da çalışır; sayfa yalnız adı geçen alanlardan oluşur. Testler şablonun
metnine değil alanlara yazılan kütleye bakar.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
NODE = shutil.which('node')
HANDOFF = KOK / 'hrma' / 'static' / 'js' / 'flight_handoff.js'
SABLON = KOK / 'hrma' / 'templates'
#: Sayfada bulunan alanlar (kütle toplamları, girdiler, 6-DOF paneli).
ALANLAR = ('traj_final_mass', 'traj_initial_mass', 'traj_ref_area',
           'airframe_mass', 'payload_mass', 'sd_dry_m', 'sd_prop_m',
           'sd_payload_m')

_SAYFA = r"""
const DURUM = %(durum)s;
const ogeler = {};
function ogeKur(id) {
  return { id: id, value: '', dataset: {}, readOnly: false, style: {}, textContent: '',
    className: '', innerHTML: '', classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    insertAdjacentElement() {}, appendChild() {}, addEventListener() {}, remove() {},
    setAttribute() {}, getAttribute() { return null; }, dispatchEvent() { return true; },
    querySelector() { return null; }, querySelectorAll() { return []; } };
}
%(alanlar)s.forEach(id => { ogeler[id] = ogeKur(id); });
global.window = global;
global.location = { pathname: '/liquid' };
global.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.addEventListener = function () {}; global.dispatchEvent = function () { return true; };
global.document = { getElementById: id => ogeler[id] || null, createElement: ogeKur,
  createTextNode: ogeKur, addEventListener() {}, dispatchEvent() { return true; },
  querySelector() { return null; }, querySelectorAll() { return []; }, documentElement: { lang: 'en' } };
global._liqYorungeCizimSonucu = null;
"""


def islev(kaynak, ad):
    """Şablondaki ``function ad(...) {...}`` metni (ayraç sayarak)."""
    m = re.search(r'(?:async\s+)?function\s+%s\s*\(' % re.escape(ad), kaynak)
    assert m, ad
    derinlik, i = 0, kaynak.index('{', m.start())
    while True:
        if kaynak[i] == '{':
            derinlik += 1
        elif kaynak[i] == '}':
            derinlik -= 1
            if derinlik == 0:
                return kaynak[m.start():i + 1]
        i += 1


def _kos(govde, arac, alanlar, elle, handoff):
    js = handoff if handoff is not None else HANDOFF.read_text(encoding='utf-8')
    durum = {'arac': arac, 'alanlar': dict(alanlar or {}), 'elle': dict(elle or {})}
    betik = '\n'.join([
        _SAYFA % {'durum': json.dumps(durum), 'alanlar': json.dumps(ALANLAR)},
        js, r"""
window.FlightHandoff.vehicleFor = function () { return DURUM.arac; };
Object.entries(DURUM.alanlar).forEach(([k, v]) => { ogeler[k].value = String(v); });
Object.entries(DURUM.elle).forEach(([k, v]) => { ogeler[k].value = String(v); ogeler[k].dataset.userOverride = 'true'; });
""", govde, r"""
process.stdout.write(JSON.stringify(Object.fromEntries(Object.keys(ogeler).map(k => [k, ogeler[k].value]))));
"""])
    c = subprocess.run([NODE], input=betik, capture_output=True, text=True,
                       timeout=60)
    assert c.returncode == 0, c.stderr[-1500:]
    return json.loads(c.stdout)


def sivi_tohumu(arac, alanlar=None, elle=None, sayfa=None, handoff=None):
    """Sıvı sayfasının tohumu: alan adı → yazılan metin.

    ``arac``: uçuş aracı (``None``: araç yok). ``alanlar``: kullanıcının boş
    bırakmadığı alanlar. ``elle``: 'elle yazıldı' damgalı alanlar. ``sayfa``
    ve ``handoff``: bozma denemesi için kaynak metinleri.
    """
    html = sayfa if sayfa is not None else (
        SABLON / 'liquid.html').read_text(encoding='utf-8')
    return _kos('\n'.join([
        islev(html, 'liquidTrajectorySeed'), islev(html, 'liquidSixDofSeed'),
        'liquidTrajectorySeed({ propellant_mass: 1 });']),
        arac, alanlar, elle, handoff)


def kati_tohumu(arac, alanlar=None, elle=None, sayfa=None, handoff=None):
    """Katı sayfasının tohumu, hesaptan sonraki sırayla.

    Hesap: ``prefillTrajectoryInputs``ın kütle adımı (seedVehicleMass) ve
    ``prefillSixDofInputs``; araç yayımlanınca ``aracKutlesiniYaz``; panel
    yeniden kurulunca yine ``prefillSixDofInputs``.
    """
    html = sayfa if sayfa is not None else (
        SABLON / 'solid.html').read_text(encoding='utf-8')
    sonuc = {'design_summary': {'masses': {
        'dry_mass_kg': arac['engine_inert_mass']}},
        'propellant_mass': arac['propellant_mass']}
    return _kos('\n'.join([
        'var _sixDofAutoWrite = false; function ucusHesapFormunuKaydet() {}',
        'global.Event = global.Event || function () {};',
        islev(html, 'aracKutlesiniYaz'), islev(html, 'prefillSixDofInputs'),
        'window.currentResults = %s;' % json.dumps(sonuc),
        'aracKutlesiniYaz(); prefillSixDofInputs(window.currentResults);',
        'aracKutlesiniYaz(); prefillSixDofInputs(window.currentResults);']),
        arac, alanlar, elle, handoff)
