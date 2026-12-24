/* Uçan motorun kendi dayanım hükmü. Uçuş çözücüsü motoru dayanıyor sayar;
   kasa ya da oda cidarı kalıyorsa uçuş ekranı tek başına onay veremez.
   Eşik ve katsayı burada hesaplanmaz: motor ekranının okuduğu alanlar
   okunur (kati/veri.js, hibrit/veri.js, sivi_veri.js: sf, sfHedef). */
import { T, TF, nf, say } from '../cekirdek.js';
import { yol, sayi } from '../analiz/kaynak.js';
import { sfGecersiz } from '../sivi_veri.js';

const OKU = {
  solid: y => { const p = 'safety_analysis.pressure_safety.'; return { sf: sayi(y, p + 'safety_factor'), hedef: sayi(y, p + 'design_safety_factor'), disi: yol(y, p + 'model_validity_limit_exceeded') === true }; },
  hybrid: y => { const c = 'motor.structural_analysis.chamber_analysis.'; return { sf: sayi(y, c + 'hoop_safety_factor'), hedef: sayi(y, c + 'design_safety_factor_target'), disi: yol(y, c + 'model_validity_limit_exceeded') === true }; },
  liquid: (y, g) => { const c = 'structural_analysis.chamber_structure.'; return { sf: sayi(y, c + 'wall_stack_safety_factor') ?? sayi(y, c + 'hoop_safety_factor'), hedef: say((g || {}).safety_factor) ? g.safety_factor : null, disi: sfGecersiz(y) }; }
};
/* → null (engel yok) ya da { kod: 'akar' | 'disi' | 'hedef', sf, hedef, tur }.
   Boyutlandırılmış cidarda katsayı hedefe eşittir; yuvarlama payı bırakılır. */
export function motorDurumu(k) {
  if (!k || !k.sonuc || !OKU[k.tur]) return null; const d = Object.assign(OKU[k.tur](k.sonuc, k.govde), { tur: k.tur });
  if (say(d.sf) && d.sf < 1) return Object.assign(d, { kod: 'akar' }); if (d.disi) return Object.assign(d, { kod: 'disi' });
  return say(d.sf) && say(d.hedef) && d.sf < d.hedef * (1 - 1e-6) ? Object.assign(d, { kod: 'hedef' }) : null;
}
/* Uçuşun hükmüne (model.js hukum) motorun hükmünü ekler. Uçuş zaten kötüyse
   başlığı kalır, motorun nedeni öne yazılır. */
export function motorla(h, k) {
  const d = motorDurumu(k); if (!d) return h; const p = T(d.tur === 'solid' ? 'ui.uc.m.kasa' : 'ui.uc.m.oda'), n = TF('ui.uc.m.' + d.kod, { p, s: nf(d.sf, 2), h: nf(d.hedef, 2) }), care = [T('ui.uc.m.care.' + d.kod), ...h.care];
  if (d.kod !== 'akar' || h.ton === 'kotu') return Object.assign({}, h, { ton: h.ton === 'kotu' ? 'kotu' : 'uyari', neden: [n, ...h.neden], care });
  return Object.assign({}, h, { ton: 'kotu', bas: T('ui.uc.m.dayanmaz'), neden: [n, TF('ui.uc.m.varsayim', { u: h.bas }), ...h.neden], care });
}
