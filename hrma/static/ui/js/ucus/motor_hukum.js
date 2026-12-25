/* Uçan motorun kendi dayanım hükmü. Uçuş çözücüsü motoru dayanıyor sayar;
   kasa ya da oda cidarı kalıyorsa uçuş ekranı tek başına onay veremez.
   Eşik ve katsayı burada hesaplanmaz: motor ekranının okuduğu alanlar
   okunur (kati/veri.js, hibrit/veri.js, sivi_veri.js: sf, sfHedef).
   İkinci hüküm motorun kuru kütlesidir: çizilemeyen ya da tartılamayan parça
   0 kg değildir; araç daha ağırdır ve uçuşun tepesi iyimserdir. */
import { T, TF, nf, say } from '../cekirdek.js';
import { yol, sayi } from '../analiz/kaynak.js';
import { sfGecersiz } from '../sivi_veri.js';

const OKU = {
  solid: y => { const p = 'safety_analysis.pressure_safety.'; return { sf: sayi(y, p + 'safety_factor'), hedef: sayi(y, p + 'design_safety_factor'), disi: yol(y, p + 'model_validity_limit_exceeded') === true }; },
  hybrid: y => { const c = 'motor.structural_analysis.chamber_analysis.'; return { sf: sayi(y, c + 'hoop_safety_factor'), hedef: sayi(y, c + 'design_safety_factor_target'), disi: yol(y, c + 'model_validity_limit_exceeded') === true }; },
  liquid: (y, g) => { const c = 'structural_analysis.chamber_structure.'; return { sf: sayi(y, c + 'wall_stack_safety_factor') ?? sayi(y, c + 'hoop_safety_factor'), hedef: say((g || {}).safety_factor) ? g.safety_factor : null, disi: sfGecersiz(y) }; }
};
const dizi = v => Array.isArray(v) ? v : [];
/* Motorun kendi yanıtına göre kuru kütlede OLMAYAN parçaların adları. Hibrit:
   mass_gaps ve dry_mass_complete; katı: arka birleşim ya da montajın hiç
   kurulamaması; sıvı: dry_mass_lower_bound (toplamın alt sınır olma nedeni). */
const EKSIK = {
  hybrid: y => { const b = dizi(yol(y, 'motor.structural_analysis.weight_analysis.mass_gaps')).map(q => q.item); return b.length || yol(y, 'motor.design_summary.key_dimensions.dry_mass_complete') !== false ? b : ['other_parts']; },
  solid: y => { const b = yol(y, 'design_summary.masses.inert_breakdown') || {}; return b.source === 'estimate' ? ['other_parts'] : b.joint_missing_reason || dizi(y.warnings).some(q => q && q.code === 'warn.motor.joint_not_in_dry_mass') ? ['aft_joint'] : []; },
  liquid: y => { const c = y.component_sizing || {}, alt = c.dry_mass_lower_bound; return alt === undefined ? (yol(c, 'head_end_drawn.in_total_dry_mass') === false ? ['head_end'] : []) /* 3.1.0 öncesi yanıt */ : dizi(alt && alt.parts); }
};
const PARCA = ['head_joint', 'aft_joint', 'throat_insert', 'other_parts', 'head_end', 'head_end_part', 'turbopump_assembly', 'electric_pump_assembly', 'ablative_liner', 'ablative_liner_nozzle'];
export const eksikKutle = k => k && k.sonuc && EKSIK[k.tur] ? [...new Set(EKSIK[k.tur](k.sonuc))] : [];
/* → null (engel yok) ya da { kod: 'akar' | 'disi' | 'hedef' | 'eksikKutle', sf,
   hedef, tur, parca }. Dayanım önce gelir; eksik parçalar her durumda 'parca'dadır.
   Boyutlandırılmış cidarda katsayı hedefe eşittir; yuvarlama payı bırakılır. */
export function motorDurumu(k) {
  if (!k || !k.sonuc || !OKU[k.tur]) return null; const d = Object.assign(OKU[k.tur](k.sonuc, k.govde), { tur: k.tur, parca: eksikKutle(k) });
  if (say(d.sf) && d.sf < 1) return Object.assign(d, { kod: 'akar' }); if (d.disi) return Object.assign(d, { kod: 'disi' });
  return say(d.sf) && say(d.hedef) && d.sf < d.hedef * (1 - 1e-6) ? Object.assign(d, { kod: 'hedef' }) : d.parca.length ? Object.assign(d, { kod: 'eksikKutle' }) : null;
}
const parcaAdi = a => PARCA.includes(a) ? T('ui.uc.m.par.' + a) : String(a || '').replace(/_/g, ' ');
/* Eksik kütlenin cümlesi ('' = eksik yok). Tepeyi motorun hükmü olmadan yazan
   yer de (6 serbestlik dereceli uçuş çözülemediğinde) bunu yanına koyar. */
export const eksikMetni = k => { const p = eksikKutle(k); return p.length ? TF('ui.uc.m.eksikKutle', { p: p.map(parcaAdi).join('; ') }) : ''; };
/* Uçuşun hükmüne (model.js hukum) motorun hükmünü ekler. Uçuş zaten kötüyse
   başlığı kalır, motorun nedeni öne yazılır. */
export function motorla(h, k) {
  const d = motorDurumu(k); if (!d) return h; const p = T(d.tur === 'solid' ? 'ui.uc.m.kasa' : 'ui.uc.m.oda'), dayanim = d.kod !== 'eksikKutle', n = [], care = [];
  if (dayanim) { n.push(TF('ui.uc.m.' + d.kod, { p, s: nf(d.sf, 2), h: nf(d.hedef, 2) })); care.push(T('ui.uc.m.care.' + d.kod)); }
  const ek = d.parca.length ? [eksikMetni(k)] : []; if (ek.length) care.push(T('ui.uc.m.care.eksikKutle'));
  if (d.kod !== 'akar' || h.ton === 'kotu') return Object.assign({}, h, { ton: h.ton === 'kotu' ? 'kotu' : 'uyari', neden: [...n, ...ek, ...h.neden], care: [...care, ...h.care] });
  return Object.assign({}, h, { ton: 'kotu', bas: T('ui.uc.m.dayanmaz'), neden: [...n, TF('ui.uc.m.varsayim', { u: h.bas }), ...ek, ...h.neden], care: [...care, ...h.care] });
}
