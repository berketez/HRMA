/* İmalat ve maliyet: motor türünden bağımsız ortak bileşen.
   Girdi: hesap yanıtının manufacturing_analysis ve cost_analysis blokları
   (bağlantı sözleşmesi). Yanıtta olmayan blok kurulmaz, yayımlanmayan satır
   yazılmaz, "tanımlı değil" beyanı sayı yerine geçmez. Kendi sözlüğünü getirir.

   Kullanım:
     import { imalatVar, maliyetVar, imalatKur, maliyetKur } from './kati/imalat.js';
     if (imalatVar(y)) imalatKur(kap, y);
     if (maliyetVar(y)) maliyetKur(kap, y);  */
import { T, TF, SRV, say, nf, duz } from '../cekirdek.js';

const SOZLUK = {
  en: {
    'ui.im.imalat': 'Manufacturing', 'ui.im.maliyet': 'Cost', 'ui.im.karisim': 'Mixture by mass', 'ui.im.kur': 'Cure', 'ui.im.sicaklik': 'Temperature', 'ui.im.sure': 'Time', 'ui.im.saat': '{v} h', 'ui.im.basinc': 'Pressure', 'ui.im.nem': 'Humidity control',
    'ui.im.kalite': 'Quality limits', 'ui.im.yogTol': 'Density tolerance', 'ui.im.bosluk': 'Void content, at most', 'ui.im.hizTol': 'Burn rate tolerance', 'ui.im.kasa': 'Case', 'ui.im.malzeme': 'Material', 'ui.im.isil': 'Heat treatment', 'ui.im.yuzey': 'Surface finish Ra', 'ui.im.montaj': 'Assembly', 'ui.im.yerlesim': 'Grain installation', 'ui.im.inhibitor': 'Inhibitor application', 'ui.im.denetim': 'Quality checks',
    'ui.im.dokumGozetim': 'Cooling and solidification watch', 'ui.im.tanimsiz': 'not defined by HRMA', 'ui.im.parcalar': 'Parts', 'ui.im.parca': 'Part', 'ui.im.kutle': 'Mass', 'ui.im.stok': 'Stock', 'ui.im.islem': 'Operations', 'ui.im.saatB': 'Hours', 'ui.im.tutar': 'Cost',
    'ui.im.karisimBas': 'The recipe is {liste}', 'ui.im.receteYok': 'No published recipe for this propellant', 'ui.im.genel': 'Generic production recipe', 'ui.im.dayanak': 'Basis',
    'ui.im.ucusBas': 'About {v} USD per motor', 'ui.im.gelistirme': 'Plus {v} USD development.', 'ui.im.nsBasi': '{v} USD per N·s.', 'ui.im.malzemeG': 'Material', 'ui.im.iscilikG': 'Manufacturing', 'ui.im.gelistirmeG': 'Development (once)', 'ui.im.toplam': 'Total', 'ui.im.fiyatsiz': 'Not priced: {liste}', 'ui.im.tahmin': 'Parametric estimate, not a quotation.',
    'ui.im.k.propellant': 'Propellant', 'ui.im.k.oxidizer': 'Oxidizer', 'ui.im.k.fuel': 'Fuel', 'ui.im.k.case_materials': 'Case', 'ui.im.k.nozzle': 'Nozzle', 'ui.im.k.injector': 'Injector', 'ui.im.k.chamber': 'Chamber', 'ui.im.k.tank': 'Tank', 'ui.im.k.insulation': 'Insulation', 'ui.im.k.hardware': 'Fasteners and seals', 'ui.im.k.propellant_mixing': 'Mixing', 'ui.im.k.casting': 'Casting', 'ui.im.k.curing': 'Curing', 'ui.im.k.machining': 'Machining', 'ui.im.k.assembly': 'Assembly', 'ui.im.k.testing': 'Test', 'ui.im.k.design': 'Design', 'ui.im.k.certification': 'Certification', 'ui.im.r.oxidizer': 'Oxidizer', 'ui.im.r.fuel': 'Fuel', 'ui.im.r.binder': 'Binder', 'ui.im.r.additive': 'Additive',
    'ui.im.adet': 'Qty', 'ui.im.toplamSaat': '{n} parts, {h} h of shop work with a known rate', 'ui.im.parcaSay': '{n} parts', 'ui.im.eksikParca': 'Not drawn, so not planned: {liste}', 'ui.im.eksikHiz': 'No published rate: {liste}', 'ui.im.kismi': '{v} USD of the motor is priced',
    'ui.im.kismiAlt': 'Total withheld: some lines have no published price.', 'ui.im.bant': 'Range {a}–{b} USD', 'ui.im.iscilikT': 'Work, USD', 'ui.im.malzemeT': 'Material, USD', 'ui.im.toplamT': 'Total, USD', 'ui.im.kismiYildiz': 'at least {v}',
    'ui.im.saatBilinmez': 'at least {v}', 'ui.im.yontem': 'Method', 'ui.im.adim': 'Steps', 'ui.im.takim': 'Tooling', 'ui.im.k.welding': 'Welding', 'ui.im.k.cleaning': 'Oxidizer cleaning',
    'ui.im.k.tooling': 'Tooling', 'ui.im.v.Required': 'required', 'ui.im.v.Cast in the case, bonded to the liner': 'cast in the case, bonded to the liner', 'ui.im.v.Cartridge inserted into the case': 'cartridge, inserted into the case', 'ui.im.v.Spray coating': 'spray coating', 'ui.im.v.Pressure test': 'pressure test', 'ui.im.v.X-ray inspection': 'X-ray',
    'ui.im.v.Dimensional check': 'dimensional check', 'ui.im.v.Potassium nitrate (KNO3)': 'potassium nitrate', 'ui.im.v.Dextrose (C6H12O6)': 'dextrose', 'ui.im.v.Sorbitol (C6H14O6)': 'sorbitol', 'ui.im.v.Sucrose (C12H22O11)': 'sucrose', 'ui.im.v.cast_and_cure': 'cast and cure', 'ui.im.v.a few days': 'a few days',
    'ui.im.o.autoclave_cure': 'autoclave cure', 'ui.im.o.deburr_and_flow_check': 'deburr and flow check', 'ui.im.o.drill_core': 'core drilling', 'ui.im.o.drill_holes': 'drilling', 'ui.im.o.face_after_weld': 'facing after weld', 'ui.im.o.hydroclave_cure': 'hydroclave cure',
    'ui.im.o.mix_deaerate_cast': 'mix, de-aerate, cast', 'ui.im.o.oven_cure': 'oven cure', 'ui.im.o.penetrant_test': 'penetrant test', 'ui.im.o.saw_to_length': 'sawing', 'ui.im.o.tape_wrap_and_debulk': 'tape wrap', 'ui.im.o.tig_weld': 'TIG weld',
    'ui.im.o.trim_ends': 'trim ends', 'ui.im.o.turn_finish': 'finish turning', 'ui.im.o.turn_rough': 'rough turning', 'ui.im.o.turn_seal_groove': 'seal groove', 'ui.im.o.waterjet_blank': 'waterjet', 'ui.im.o.weld_not_sized': 'weld not sized'
  },
  tr: {
    'ui.im.imalat': 'İmalat', 'ui.im.maliyet': 'Maliyet', 'ui.im.karisim': 'Kütlece karışım', 'ui.im.kur': 'Kür', 'ui.im.sicaklik': 'Sıcaklık', 'ui.im.sure': 'Süre', 'ui.im.saat': '{v} saat', 'ui.im.basinc': 'Basınç', 'ui.im.nem': 'Nem denetimi',
    'ui.im.kalite': 'Kalite sınırları', 'ui.im.yogTol': 'Yoğunluk toleransı', 'ui.im.bosluk': 'Boşluk oranı, en çok', 'ui.im.hizTol': 'Yanma hızı toleransı', 'ui.im.kasa': 'Kasa', 'ui.im.malzeme': 'Malzeme', 'ui.im.isil': 'Isıl işlem', 'ui.im.yuzey': 'Yüzey pürüzü Ra', 'ui.im.montaj': 'Montaj', 'ui.im.yerlesim': 'Tane yerleşimi', 'ui.im.inhibitor': 'İnhibitör uygulaması', 'ui.im.denetim': 'Kalite denetimleri',
    'ui.im.dokumGozetim': 'Soğuma ve katılaşma gözetimi', 'ui.im.tanimsiz': 'HRMA tanımlamaz', 'ui.im.parcalar': 'Parçalar', 'ui.im.parca': 'Parça', 'ui.im.kutle': 'Kütle', 'ui.im.stok': 'Stok', 'ui.im.islem': 'İşlemler', 'ui.im.saatB': 'Saat', 'ui.im.tutar': 'Tutar',
    'ui.im.karisimBas': 'Karışım: {liste}', 'ui.im.receteYok': 'Bu itici için yayımlanmış karışım yok', 'ui.im.genel': 'Genel üretim reçetesi', 'ui.im.dayanak': 'Dayanak',
    'ui.im.ucusBas': 'Motor başına yaklaşık {v} USD', 'ui.im.gelistirme': 'Ayrıca {v} USD geliştirme.', 'ui.im.nsBasi': 'N·s başına {v} USD.', 'ui.im.malzemeG': 'Malzeme', 'ui.im.iscilikG': 'İmalat', 'ui.im.gelistirmeG': 'Geliştirme (bir kez)', 'ui.im.toplam': 'Toplam', 'ui.im.fiyatsiz': 'Fiyatlanmadı: {liste}', 'ui.im.tahmin': 'Parametrik tahmindir, fiyat teklifi değildir.',
    'ui.im.k.propellant': 'İtici', 'ui.im.k.oxidizer': 'Oksitleyici', 'ui.im.k.fuel': 'Yakıt', 'ui.im.k.case_materials': 'Kasa', 'ui.im.k.nozzle': 'Nozul', 'ui.im.k.injector': 'Enjektör', 'ui.im.k.chamber': 'Oda', 'ui.im.k.tank': 'Tank', 'ui.im.k.insulation': 'Yalıtım', 'ui.im.k.hardware': 'Bağlantı ve sızdırmazlık', 'ui.im.k.propellant_mixing': 'Karıştırma', 'ui.im.k.casting': 'Döküm', 'ui.im.k.curing': 'Kür', 'ui.im.k.machining': 'Talaşlı imalat', 'ui.im.k.assembly': 'Montaj', 'ui.im.k.testing': 'Test', 'ui.im.k.design': 'Tasarım', 'ui.im.k.certification': 'Belgelendirme', 'ui.im.r.oxidizer': 'Oksitleyici', 'ui.im.r.fuel': 'Yakıt', 'ui.im.r.binder': 'Bağlayıcı', 'ui.im.r.additive': 'Katkı',
    'ui.im.adet': 'Adet', 'ui.im.toplamSaat': '{n} parça, hızı bilinen {h} saat atölye işi', 'ui.im.parcaSay': '{n} parça', 'ui.im.eksikParca': 'Çizilmediği için planlanmadı: {liste}', 'ui.im.eksikHiz': 'Yayımlanmış hızı yok: {liste}', 'ui.im.kismi': 'Motorun {v} USD’lik bölümü fiyatlandı',
    'ui.im.kismiAlt': 'Toplam verilmedi: bazı kalemlerin yayımlanmış fiyatı yok.', 'ui.im.bant': 'Aralık {a}–{b} USD', 'ui.im.iscilikT': 'İşçilik, USD', 'ui.im.malzemeT': 'Malzeme, USD', 'ui.im.toplamT': 'Toplam, USD', 'ui.im.kismiYildiz': 'en az {v}',
    'ui.im.saatBilinmez': 'en az {v}', 'ui.im.yontem': 'Yöntem', 'ui.im.adim': 'Adımlar', 'ui.im.takim': 'Takım', 'ui.im.k.welding': 'Kaynak', 'ui.im.k.cleaning': 'Oksitleyici temizliği',
    'ui.im.k.tooling': 'Takım', 'ui.im.v.Required': 'gerekli', 'ui.im.v.Cast in the case, bonded to the liner': 'gövdenin içine dökülür, astara yapışır', 'ui.im.v.Cartridge inserted into the case': 'kartuş, gövdeye takılır', 'ui.im.v.Spray coating': 'püskürtme kaplama', 'ui.im.v.Pressure test': 'basınç testi', 'ui.im.v.X-ray inspection': 'röntgen',
    'ui.im.v.Dimensional check': 'ölçü denetimi', 'ui.im.v.Potassium nitrate (KNO3)': 'potasyum nitrat', 'ui.im.v.Dextrose (C6H12O6)': 'dekstroz', 'ui.im.v.Sorbitol (C6H14O6)': 'sorbitol', 'ui.im.v.Sucrose (C12H22O11)': 'sakaroz', 'ui.im.v.cast_and_cure': 'döküm ve kür', 'ui.im.v.a few days': 'birkaç gün',
    'ui.im.o.autoclave_cure': 'otoklav kürü', 'ui.im.o.deburr_and_flow_check': 'çapak alma ve akış denetimi', 'ui.im.o.drill_core': 'göbek delme', 'ui.im.o.drill_holes': 'delme', 'ui.im.o.face_after_weld': 'kaynak sonrası alın tornası', 'ui.im.o.hydroclave_cure': 'hidroklav kürü',
    'ui.im.o.mix_deaerate_cast': 'karıştırma, gaz alma, döküm', 'ui.im.o.oven_cure': 'fırın kürü', 'ui.im.o.penetrant_test': 'sıvı penetrant', 'ui.im.o.saw_to_length': 'boy kesme', 'ui.im.o.tape_wrap_and_debulk': 'bant sarma', 'ui.im.o.tig_weld': 'TIG kaynağı',
    'ui.im.o.trim_ends': 'uç düzeltme', 'ui.im.o.turn_finish': 'ince torna', 'ui.im.o.turn_rough': 'kaba torna', 'ui.im.o.turn_seal_groove': 'conta oluğu', 'ui.im.o.waterjet_blank': 'su jeti', 'ui.im.o.weld_not_sized': 'kaynak boyutlandırılmadı'
  }
};
if (window.I18N) window.I18N.register(SOZLUK, 'kati/imalat.js');

/* bileşen biçemini kendisi getirir; kullanan sayfa ayrıca bağlamaz */
const BICEM = new URL('./imalat.css', import.meta.url).href;
if (![...document.styleSheets].some(q => q.href === BICEM)) { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = BICEM; document.head.append(l); }

/* ---------- küçük DOM yardımcıları: metin her yerde textContent ---------- */
const oge = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };
const nesne = v => !!v && typeof v === 'object' && !Array.isArray(v);
const TANIMSIZ = v => v === 'NOT_DEFINED' || v === 'NOT_MODELLED';
/* sunucunun sabit sözcükleri ("Required" …) sözlükten; tanınmayan cümle ortak çeviriciden, o da bilmiyorsa aynen */
const cumle = v => window.I18N && window.I18N.has('ui.im.v.' + v) ? T('ui.im.v.' + v) : String(SRV(v));
const parcaAdi = p => p.name && window.I18N && window.I18N.has('ui.m.' + p.name) ? T('ui.m.' + p.name) : String(p.name || p.id || '').replace(/_/g, ' ');
const adlar = l => (Array.isArray(l) ? l : Object.values(l || {}).flat()).map(x => typeof x === 'string' ? x : x && (x.name || x.id || x.rate)).filter(Boolean).filter((x, i, a) => a.indexOf(x) === i).map(x => String(x).replace(/_/g, ' '));
/* bilinen anahtarın adı; bilinmeyen anahtar yutulmaz, okunur biçimde kalır */
const ad = (onek, k) => window.I18N && window.I18N.has(onek + k) ? T(onek + k) : String(k).replace(/_/g, ' ');
const yuzde = v => { const s = nf(v, v % 1 ? 1 : 0); return document.documentElement.lang === 'tr' || (window.I18N && window.I18N.lang === 'tr') ? '%' + s : s + '%'; };
function satirlar(baslik, l) {
  const v = l.filter(s => s && s[1] != null && s[1] !== '');
  if (!v.length) return null;
  const f = oge('section', 'imb'), d = oge('dl', 'dl');
  f.append(oge('h3', '', baslik));
  v.forEach(([a, b]) => { const s = oge('div'); s.append(oge('dt', '', a), oge('dd', TANIMSIZ(b) ? 'yokd' : typeof b === 'string' && /^[^\d\s±%Ø−-]{2}/.test(b) ? 'soz' : '', TANIMSIZ(b) ? T('ui.im.tanimsiz') : b)); d.append(s); });
  f.append(d);
  return f;
}
const dayanak = metin => { if (!metin) return null; const d = oge('details', 'dayk'); d.append(oge('summary', '', T('ui.im.dayanak')), oge('p', '', duz(cumle(metin)))); return d; };
const ekle = (kap, ...l) => kap.append(...l.filter(Boolean));

export const imalatVar = y => nesne(y && y.manufacturing_analysis) && Object.keys(y.manufacturing_analysis).length > 0;
export const maliyetVar = y => nesne(y && y.cost_analysis) && Object.keys(y.cost_analysis).length > 0;

/* yatay pay çubuğu: [ad, değer, metin] */
const PAY_RENK = ['#ffa63d', '#4fdcf0', '#eef3f5', '#93a8ff', '#8b9197'];
function payCubugu(l) {
  const t = l.reduce((a, s) => a + s[1], 0), k = oge('div', 'imp'), c = oge('div', 'imc'), g = oge('ul', 'iml');
  c.setAttribute('aria-hidden', 'true');
  l.forEach(([a, v, m], i) => { const r = PAY_RENK[i % PAY_RENK.length], s = oge('i'), li = oge('li'), n = oge('i'); s.style.cssText = `flex:${v / t};background:${r}`; c.append(s); n.style.background = r; li.append(n, oge('span', '', a), oge('b', '', m)); g.append(li); });
  k.append(c, g);
  return k;
}

/* ---------- imalat ---------- */
function karisim(m) {
  if (!nesne(m)) return [];
  if (Array.isArray(m.components) && m.components.length) return m.components.filter(c => c && say(c.percent)).map(c => [cumle(c.label || ad('ui.im.r.', c.role)), c.percent, yuzde(c.percent)]);
  return [['oxidizer', m.oxidizer_percent], ['fuel', m.fuel_percent], ['binder', m.binder_percent], ['additive', m.additives_percent]].filter(s => say(s[1]) && s[1] > 0).map(([k, v]) => [ad('ui.im.r.', k), v, yuzde(v)]);
}
/* kolonlar: [başlık, okuyucu]; hiçbir parçada karşılığı olmayan kolon kurulmaz */
function tablo(baslik, l, kolon) {
  if (!Array.isArray(l) || !l.length) return null;
  const k = kolon.filter(q => l.some(p => q[1](p) != null)), f = oge('section', 'imt'), kap = oge('div', 'imtk'), t = oge('table', 'ceat'), h = oge('tr'), bas = oge('thead'), g = oge('tbody');
  k.forEach(q => h.append(oge('th', q[2] || '', T(q[0]))));
  l.forEach(p => { const r = oge('tr'); k.forEach(q => { const v = q[1](p); r.append(oge('td', q[2] || '', v == null ? '–' : v)); }); g.append(r); });
  bas.append(h); t.append(bas, g); kap.append(t); f.append(oge('h3', '', baslik), kap);
  return f;
}
const isAdi = o => { const n = nesne(o) ? o.process || o.name || o.id : o; return n == null ? '' : window.I18N && window.I18N.has('ui.im.o.' + n) ? T('ui.im.o.' + n) : cumle(String(n).replace(/_/g, ' ')); };
const stokAdi = s => s == null ? null : nesne(s) ? s.designation || s.name || s.kind || null : String(s);
const adet = p => say(p.quantity) ? nf(p.quantity) : null;
const imalatParcalari = (l, mlz) => tablo(T('ui.im.parcalar'), l, [
  ['ui.im.parca', parcaAdi], ['ui.im.adet', adet], ['ui.im.malzeme', p => p.material == null ? null : mlz(p.material), 'met'], ['ui.im.kutle', p => say(p.mass_kg) ? nf(p.mass_kg, p.mass_kg < 1 ? 3 : 2) + ' kg' : null], ['ui.im.stok', p => stokAdi(p.stock), 'met'],
  ['ui.im.islem', p => Array.isArray(p.operations) && p.operations.length ? p.operations.map(isAdi).filter(Boolean).join(', ') : null, 'met'], ['ui.im.saatB', p => say(p.hours) ? nf(p.hours, 1) : say(p.priced_hours) && p.priced_hours > 0 ? TF('ui.im.saatBilinmez', { v: nf(p.priced_hours, 1) }) : null]]);
const maliyetParcalari = l => tablo(T('ui.im.parcalar'), l, [
  ['ui.im.parca', parcaAdi], ['ui.im.adet', adet], ['ui.im.malzemeT', p => say(p.material_usd) ? nf(p.material_usd, 0) : null], ['ui.im.iscilikT', p => nesne(p.work_usd) && Object.values(p.work_usd).some(say) ? nf(Object.values(p.work_usd).filter(say).reduce((x, y) => x + y, 0), 0) : null],
  ['ui.im.toplamT', p => say(p.total_usd) ? nf(p.total_usd, 0) : say(p.cost_usd) ? nf(p.cost_usd, 0) : say(p.priced_subtotal_usd) ? TF('ui.im.kismiYildiz', { v: nf(p.priced_subtotal_usd, 0) }) : null]]);
export function imalatKur(kap, y, { malzemeAdi = v => v } = {}) {
  const m = y.manufacturing_analysis, p = m.propellant_manufacturing || {}, k = p.curing_process || {}, tp = m.totals || {}, kr = p.cure || {}, parca = Array.isArray(m.parts) ? m.parts : [], q = p.quality_requirements || {}, c = (m.case_manufacturing || {}).material_specs || {}, a = m.assembly_process || {}, pay = karisim(p.mixing_requirements), Tc = say(k.temperature_c) ? k.temperature_c : say(k.temperature_k) ? k.temperature_k - 273.15 : null, yz = v => say(v) ? '±' + yuzde(v) : null, var_ = v => v == null ? null : TANIMSIZ(v) ? v : cumle(v);
  const b = oge('header', 'pbas'), bd = oge('div'); bd.append(oge('h2', '', pay.length ? TF('ui.im.karisimBas', { liste: pay.map(s => `${s[2]} ${s[0]}`).join(', ') }) : nesne(p.mixing_requirements) ? T('ui.im.receteYok') : parca.length && say(tp.priced_hours) ? TF('ui.im.toplamSaat', { n: nf(parca.length), h: nf(tp.priced_hours, 0) }) : parca.length ? TF('ui.im.parcaSay', { n: nf(parca.length) }) : T('ui.im.imalat')), oge('p', '', m.totals ? '' : T('ui.im.genel'))); b.append(bd);
  const g = oge('div', 'img');
  ekle(g,
    satirlar(T(k.process === 'melt_cast' ? 'ui.im.dokum' : 'ui.im.kur'), [[T('ui.im.yontem'), p.method ? cumle(p.method) : k.process === 'melt_cast' ? T('ui.im.dokumNot') : null], [T(k.process === 'melt_cast' ? 'ui.im.dokumSicaklik' : 'ui.im.sicaklik'), Tc != null ? nf(Tc) + ' °C' : Array.isArray(kr.temperature_k) && kr.temperature_k.every(say) ? kr.temperature_k.map(v => nf(v - 273.15)).join('–') + ' °C' : null], [T('ui.im.sure'), kr.duration ? cumle(kr.duration) : null], [T('ui.im.sure'), say(k.time_hours) ? TF('ui.im.saat', { v: nf(k.time_hours) }) : null], [T('ui.im.basinc'), say(k.pressure_kpa) ? nf(k.pressure_kpa, 1) + ' kPa' : null], [T('ui.im.nem'), var_(k.humidity_control)]]),
    satirlar(T('ui.im.kalite'), [[T('ui.im.yogTol'), yz(q.density_tolerance_percent)], [T('ui.im.bosluk'), say(q.void_content_max_percent) ? yuzde(q.void_content_max_percent) : null], [T('ui.im.hizTol'), yz(q.burn_rate_tolerance_percent)]]),
    satirlar(T('ui.im.kasa'), [[T('ui.im.malzeme'), c.case_material ? malzemeAdi(c.case_material) : null], [T('ui.im.isil'), var_(c.heat_treatment)], [T('ui.im.yuzey'), say(c.surface_finish_ra_um) ? nf(c.surface_finish_ra_um, 1) + ' µm' : nesne(m.case_manufacturing) ? 'NOT_DEFINED' : null]]),
    satirlar(T('ui.im.montaj'), [[T('ui.im.yerlesim'), var_(a.grain_installation)], [T('ui.im.inhibitor'), var_(a.inhibitor_application)], [T('ui.im.denetim'), Array.isArray(a.quality_checks) ? a.quality_checks.map(cumle).join(', ') : null]]));
  ekle(kap, b, pay.length ? payCubugu(pay) : null, g, imalatParcalari(parca, malzemeAdi), Array.isArray(m.missing_parts) && m.missing_parts.length ? oge('p', 'acikla', TF('ui.im.eksikParca', { liste: m.missing_parts.map(parcaAdi).join(', ') })) : null, Array.isArray(m.missing_rates) && m.missing_rates.length ? oge('p', 'acikla', TF('ui.im.eksikHiz', { liste: adlar(m.missing_rates).join(', ') })) : null, dayanak([m.basis, (p.mixing_requirements || {}).basis, k.basis, kr.source, p.note].filter(v => typeof v === 'string').map(cumle).join(' ')));
}

/* ---------- maliyet ---------- */
const TOPLAM = /^total_/;
const kalemler = b => nesne(b) ? Object.entries(b).filter(([k, v]) => say(v) && !TOPLAM.test(k) && !/_(kg|mm|percent|usd)$/.test(k)).concat(nesne(b.priced_subtotals_usd) ? Object.entries(b.priced_subtotals_usd).filter(([k, v]) => v > 0 && !say(b[k])) : []) : [];
const toplam = b => { const t = nesne(b) ? Object.entries(b).find(([k, v]) => TOPLAM.test(k) && say(v)) : null; return t ? t[1] : nesne(b) && say(b.priced_subtotal_usd) ? b.priced_subtotal_usd : null; };
export function maliyetKur(kap, y, { dayanakMetni = null } = {}) {
  /* eritilip dökülen itici (şeker esaslı) kürlenmez: aynı kalem soğuma gözetimidir */
  const dokum = (((y.manufacturing_analysis || {}).propellant_manufacturing || {}).curing_process || {}).process === 'melt_cast';
  const c = y.cost_analysis, u = c.cost_per_flight || {}, mt = toplam(c.material_costs_usd), it = toplam(c.manufacturing_costs_usd), gt = toplam(c.development_costs_usd), usd = (v, d = 0) => nf(v, d);
  const b = oge('header', 'pbas'), bd = oge('div');
  const kismi = !say(u.recurring_cost_usd) && say(u.priced_subtotal_usd), bant = u.band_usd || {};
  bd.append(oge('h2', '', say(u.recurring_cost_usd) ? TF('ui.im.ucusBas', { v: usd(u.recurring_cost_usd) }) : kismi ? TF('ui.im.kismi', { v: usd(u.priced_subtotal_usd) }) : T('ui.im.maliyet')), oge('p', '', [kismi ? T('ui.im.kismiAlt') : '', say(bant.low) && say(bant.high) ? TF('ui.im.bant', { a: usd(bant.low), b: usd(bant.high) }) + '.' : '', say(gt) ? TF('ui.im.gelistirme', { v: usd(gt) }) : '', say(u.cost_per_ns_impulse) ? TF('ui.im.nsBasi', { v: nf(u.cost_per_ns_impulse, 3) }) : '', T('ui.im.tahmin')].filter(Boolean).join(' '))); b.append(bd);
  /* tek ana grafik: kalemler, büyükten küçüğe; renk grubun rengi */
  const grup = [['ui.im.malzemeG', c.material_costs_usd, '#ffa63d', mt], ['ui.im.iscilikG', c.manufacturing_costs_usd, '#4fdcf0', it]], l = grup.flatMap(([g, blok, renk]) => kalemler(blok).map(([k, v]) => ({ k, v, renk, g }))).sort((a, q) => q.v - a.v), enb = Math.max(...l.map(s => s.v), 1), gr = oge('div', 'imk');
  const gos = oge('ul', 'iml yatay'); grup.forEach(([g, , renk, t]) => { if (t == null) return; const li = oge('li'), n = oge('i'); n.style.background = renk; li.append(n, oge('span', '', T(g)), oge('b', '', usd(t) + ' USD')); gos.append(li); });
  l.forEach(s => { const r = oge('div', 'imr'), cz = oge('span', 'cz'), i = oge('i'); i.style.cssText = `width:${(s.v / enb * 100).toFixed(2)}%;background:${s.renk}`; cz.append(i); r.append(oge('span', 'a', s.k === 'curing' && dokum ? T('ui.im.dokumGozetim') : ad('ui.im.k.', s.k)), cz, oge('b', '', usd(s.v, s.v < 10 ? 1 : 0))); r.title = T(s.g); gr.append(r); });
  const fz = adlar([...adlar((c.material_costs_usd || {}).unpriced_items), ...adlar((c.not_priced || {}).missing_rates)]), gel = satirlar(T('ui.im.gelistirmeG'), kalemler(c.development_costs_usd).map(([k, v]) => [ad('ui.im.k.', k), usd(v) + ' USD']));
  ekle(kap, b, gos, l.length ? gr : null, fz.length ? oge('p', 'acikla', TF('ui.im.fiyatsiz', { liste: fz.join(', ') })) : null, gel, maliyetParcalari(c.parts), dayanak(dayanakMetni || c.basis));
}
