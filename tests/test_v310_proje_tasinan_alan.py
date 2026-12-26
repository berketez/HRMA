"""Eski sayfada kaydetmek, yeni ekranda girileni projeden silmez.

Ölçülen kusur (26 Ara 2026): yeni sıvı ekranında yüklenen tank
(``tank_geometries``) eski sayfada karşılığı olmadığı için açılışta atlanıyor,
"Kaydet" dosyayı yalnız sayfadaki alanlardan kurduğu için kalıcı siliniyordu.
"""
import json
import pathlib
import subprocess

KOK = pathlib.Path(__file__).resolve().parents[1]
KOSUCU = r"""
const fs = require('fs'), vm = require('vm');
function oge(id, value) { return { id, value, tagName: 'INPUT', type: 'text', dataset: {},
  getAttribute: () => 'text', closest: () => null, dispatchEvent() {} }; }
const sayfa = { thrust: oge('thrust', '1') };
const sb = { console, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {},
  JSON, Object, Array, Math, RegExp, String, Number, Boolean, Date, Error, Promise, parseFloat,
  parseInt, isNaN, isFinite, encodeURIComponent, Event: class {}, CustomEvent: class {},
  location: { pathname: '/liquid', search: '', href: '' }, history: { replaceState() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, addEventListener() {} };
sb.window = sb; sb.self = sb;
const yazili = () => Object.values(sayfa);
sb.document = { readyState: 'loading', addEventListener() {}, dispatchEvent() {}, querySelector: () => null,
  querySelectorAll: q => /input|select|textarea/.test(q) && !/traj_|sixdof|\[id\^=/.test(q) ? yazili() : [],
  getElementById: id => sayfa[id] || null,
  createElement: () => ({ style: {}, dataset: {}, classList: { add() {}, remove() {} }, append() {}, appendChild() {},
    setAttribute() {}, addEventListener() {}, remove() {} }),
  body: { appendChild() {}, append() {} }, documentElement: { lang: 'en' } };
vm.createContext(sb);
vm.runInContext(fs.readFileSync('hrma/static/js/project_bar.js', 'utf8'), sb);
const P = sb.HRMAProjectBar, once = P._buildPayload('x').inputs;
P._applyProject({ motor_type: 'liquid', name: 'x', inputs: JSON.parse(process.argv[1]) });
const sonra = P._buildPayload('x').inputs;
P._applyProject({ motor_type: 'liquid', name: 'y', inputs: { fields: { thrust: '7' } } });
process.stdout.write(JSON.stringify({ once, sonra, baska: P._buildPayload('y').inputs }));
"""


def _kos(inputs):
    r = subprocess.run(['node', '-e', KOSUCU, json.dumps(inputs)], cwd=KOK,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def test_sayfada_olmayan_alan_kayitta_kalir():
    tank = '{"oksitleyici": {"dosya_adi": "tank.csv"}}'
    s = _kos({'fields': {'thrust': '25000', 'tank_geometries': tank},
              'dynamic': {'flight': {'format': 1, 'yuk': {'g': 5},
                                     'launch_site_altitude_m': 1200}}})
    assert s['sonra']['fields'] == {'thrust': '25000', 'tank_geometries': tank}
    ucus = s['sonra']['dynamic']['flight']
    assert ucus['yuk'] == {'g': 5} and ucus['launch_site_altitude_m'] == 1200
    # hiçbir proje açılmamışken ve başka proje açılınca eskisi taşınmaz
    assert set(s['once']['fields']) == {'thrust'}
    assert s['baska']['fields'] == {'thrust': '7'}
    assert 'yuk' not in (s['baska'].get('dynamic') or {}).get('flight', {})


# --- 6-DOF paneli: kütle kipinden dönüş ------------------------------------
KIP_KOSUCU = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync('hrma/static/js/sixdof_panel.js', 'utf8');
function govde(ad) {
  const m = new RegExp('function\\s+' + ad + '\\s*\\(').exec(src); let d = 0;
  const j = src.indexOf('{', m.index + m[0].length - 1);
  for (let k = j; k < src.length; k++) {
    if (src[k] === '{') d++; else if (src[k] === '}' && !--d) return src.slice(m.index, k + 1);
  }
}
const kos = cfg => {
  const kutu = { sd_dry_m: { value: '51.19', style: {} }, sd_prop_m: { value: '13.3', style: {} } };
  const sb = { cfg, kutu, $: id => kutu[id] || null, massMode: 'simple', MODE_KEY: 'k',
    basitKipKutulari: null, localStorage: { setItem() {} }, document: { querySelectorAll: () => [] },
    bilesenTablosunuTohumla() {}, yukKoprusunuGuncelle() {},
    updateLive() { if (sb.massMode === 'component') { kutu.sd_dry_m.value = '57.884'; kutu.sd_prop_m.value = '13.307'; } } };
  vm.createContext(sb); vm.runInContext(govde('setMode'), sb);
  const oku = () => [kutu.sd_dry_m.value, kutu.sd_prop_m.value], out = [];
  for (const k of ['component', 'component', 'simple', 'simple']) { sb.setMode(k, false); out.push(oku()); }
  return out;
};
process.stdout.write(JSON.stringify([kos({}), kos({ hostWritesTotals: true })]));
"""


def test_bilesen_kipinden_donunce_kuru_kutle_geri_gelir():
    """Tablo toplamı (yük ve kalan itici dahil) kuru kütle sanılmaz.

    Ölçülen kusur (26 Ara 2026): örnek sıvıda 176,2 kg'lık alan dönüşte
    296,2 kg kalıyor, 120 kg yük uçuşta ikinci kez ekleniyordu."""
    r = subprocess.run(['node', '-e', KIP_KOSUCU], cwd=KOK, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    eski, yeni = json.loads(r.stdout)
    tablo, elle = ['57.884', '13.307'], ['51.19', '13.3']
    assert eski == [tablo, tablo, elle, elle]
    # yeni uçuş ekranı dönüşü kendisi yazar (ucus/kose.js kutleKipi)
    assert yeni == [tablo] * 4
    kose = (KOK / 'hrma/static/ui/js/ucus/kose.js').read_text('utf-8')
    assert 'hostWritesTotals: true' in kose
