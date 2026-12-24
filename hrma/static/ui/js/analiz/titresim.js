/* Titreşim: montajın doğal frekansı (/api/stress-jobs, part: modal). Karar K16:
   frekans yalnız bant (yalnız cıvatadan tutulan – bütün yüzleri yapışık) ve
   "doğrulanmamış" etiketiyle; yalnız eğilme, eksenel, burulma. Kip şekli
   durağan çizilir: genliği keyfîdir ve büyütülmüştür, canlandırma yoktur. */
import { $, T, TF, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { cubuk, okuma } from './alan.js';
import { bagla } from './is.js';
import { FeSahne, stresKos, stresRet, hazirla, secenek, kapaliNeden, kayitlilar, kaydet, alanlari, duzeyAlani, govdeKur, denetimler, webglYok, ayrintiYaz } from './gerilme3b.js';
const UC = '/api/stress-jobs', TUR = ['bending', 'axial', 'torsion'], S = { kip: 'yok', id: '' };
/* çizimdeki en büyük hareket / gövdenin en büyük boyu: yalnız görünürlük için */
const GENLIK = .06;
const bant = m => Math.round(m.low_hz) === Math.round(m.high_hz) ? nf(m.low_hz) : `${nf(m.low_hz)} – ${nf(m.high_hz)}`, ad = m => TF('ui.az.tit.kip', { ad: T('ui.az.tit.' + m.kind), n: m.order }), ilk = (y, k) => y.modes.find(m => m.kind === k && m.order === 1);
export default {
  id: 'titresim', uc: () => UC, hazirla,
  uygun(k) { const o = secenek(k); if (!o) return null; return o.hata || (o.stale.length ? T('ui.az.g3.bayat.' + o.stale[0].code, o.stale[0].message) : o.parts.modal.available ? null : kapaliNeden(o, 'modal')); },
  alanlar(k) { const o = secenek(k); return !o || o.hata ? [] : [...alanlari(o, 'modal'), duzeyAlani()]; },
  bosEk: (g, k, v, yerlestir) => kayitlilar(g, k, 'modal', yerlestir),
  async kos(k, v, h) { const y = await stresKos(govdeKur(k, 'modal', v, secenek(k)), h); kaydet(k, y); return Object.assign(y, { motor: k }); },
  hukum(y) { const m = y.modes.slice().sort((a, b) => a.low_hz - b.low_hz)[0]; return { ton: 'bilgi', metin: TF('ui.az.tit.hukum', { ad: T('ui.az.tit.' + m.kind).toLocaleLowerCase(window.I18N.lang), f: bant(m) }) }; },
  alt: y => TF('ui.az.tit.alt', { m: T('ui.az.g3.o.support.' + y.support).toLocaleLowerCase(window.I18N.lang), n: nf(y.mesh.n_elements), b: nf(y.mesh.n_dof) }),
  ozet: y => { const m = y.modes.slice().sort((a, b) => a.low_hz - b.low_hz)[0]; return nf(m.low_hz) + ' Hz'; },
  sayilar: y => [...TUR.map(k => { const m = ilk(y, k), r = y.rows.find(q => q.id === k + '_1'); return { ad: TF('ui.az.tit.ilk', { ad: T('ui.az.tit.' + k).toLocaleLowerCase(window.I18N.lang) }), v: m ? bant(m) : null, b: 'Hz', dar: true, yok: T('ui.az.tit.bulunmadi'), alt: m ? T('ui.az.tit.dogrulanmadi') : TF('ui.az.g3.n.not_found_below', { hz: nf(((r || {}).params || {}).below_hz) }) }; }), { ad: T('ui.az.g3.k.modal_mass'), v: nf(y.facts[0].value, 2), b: 'kg', alt: TF('ui.az.tit.disarida', { n: nf((y.left_out || []).length) }) }],
  ciz(kap, y) {
    this.tablo(kap, y); const e = bagla(y.source_identity, y.motor); if (e) { kap.neden(e); return; } if (webglYok()) { kap.neden(T('ui.webglYok')); return; }
    const F = y.field, A = y.alan; if (!y.modes.some(m => m.id === S.id)) S.id = y.modes[0].id; const X = A.dugum, uc = [0, 0, 0].map((_, j) => { let a = 9e9, b = -9e9; for (let i = j; i < X.length; i += 3) { a = Math.min(a, X[i]); b = Math.max(b, X[i]); } return j ? 2 * b : b - a; }), boy = GENLIK * Math.max(...uc); let s = null;
    const genlik = v => { const o = new Float32Array(v.length / 3); for (let i = 0; i < o.length; i++) o[i] = 100 * Math.hypot(v[i * 3], v[i * 3 + 1], v[i * 3 + 2]); return o; }, ol = () => ({ v: this._g, min: 0, max: 100, rampa: 'hiz', tam: T('ui.az.tit.hareket') });
    kap.ust.innerHTML = hap(Object.fromEntries(y.modes.map(m => [m.id, ad(m)])), S.id, T('ui.az.tit.kipSec')) + '<div class="cubuk an-cub"></div>'; const koy = () => { if (s) s.birak(); const v = A.vektor[S.id], q = F.vectors.find(z => z.id === S.id), m = y.modes.find(z => z.id === S.id), eski = s && [s.yaw, s.pitch, s.yak, s.kip, s.oran]; this._g = genlik(v); $('.an-cub', kap.ust).outerHTML = cubuk(ol(), 0);
      const D = kap.kok.querySelector('.an-3k'); if (D) D.remove(); s = new FeSahne(kap.sahne, { alan: A, duzen: F, ad: TF('ui.az.tit.gorselAd', { ad: ad(m) }), okuEl: kap.oku, bosOku: TF('ui.az.tit.okuBos', { ad: ad(m), f: bant(m) }), bakis: [-32, 16], yakin: 0, deger: ol, sekil: { v, isaretY: q.mirror_y, isaretZ: q.mirror_z, boy }, satir: d => okuma([[T('ui.az.tit.hareketKisa'), TF('ui.az.a3.yuzde', { v: nf(d) })]]) });
      if (eski) { [s.yaw, s.pitch, s.yak] = eski; } denetimler(kap, s, F, S); kap.oku.textContent = TF('ui.az.tit.okuBos', { ad: ad(m), f: bant(m) }); window.HRMAAnaliz.titresim = s; };
    koy(); kap.birak(() => s.birak()); hapBagla($('.hap', kap.ust), a => { S.id = a; koy(); }); kap.not(TF('ui.az.tit.genlikNot', { p: nf(100 * GENLIK), mm: nf(boy, 0) }));
  },
  tablo(kap, y) {
    const s = document.createElement('section'), enb = Math.max(...y.modes.map(m => m.high_hz)) * 1.05; s.className = 'an-g3t an-tit'; s.innerHTML = '<h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div><p class="an-not"></p><p class="an-not"></p>'; $('h3', s).textContent = T('ui.az.tit.tablo'); const [n1, n2] = s.querySelectorAll('.an-not'); n1.textContent = T('ui.az.tit.bantNot'); n2.textContent = TF('ui.az.tit.kabuk', { n: nf(y.shell_modes_dropped), hz: nf(y.complete_below_hz) });
    ['kipSec', 'altUc', 'ustUc', 'yer', 'pay', 'durum'].forEach(k => { const t = document.createElement('th'); t.textContent = T('ui.az.tit.t.' + k); $('thead tr', s).append(t); });
    y.modes.slice().sort((a, b) => a.low_hz - b.low_hz).forEach(m => { const t = document.createElement('tr'); t.dataset.satir = m.id; [ad(m), nf(m.low_hz) + ' Hz', nf(m.high_hz) + ' Hz', null, say(m.share_pct) ? TF('ui.az.a3.yuzde', { v: nf(m.share_pct) }) : '–', T('ui.az.tit.dogrulanmadi')].forEach(v => { const d = document.createElement('td'); if (v === null) { const a = 100 * m.low_hz / enb, b = 100 * (m.high_hz - m.low_hz) / enb; d.className = 'g3-bar'; d.innerHTML = `<i style="left:${a.toFixed(2)}%;width:max(3px,${b.toFixed(2)}%)"></i>`; } else d.textContent = v; t.append(d); }); $('tbody', s).append(t); });
    TUR.filter(k => !ilk(y, k)).forEach(k => { const r = y.rows.find(q => q.id === k + '_1'), t = document.createElement('tr'); [ad({ kind: k, order: 1 }), '–', '–', '', '–', TF('ui.az.g3.n.not_found_below', { hz: nf(((r || {}).params || {}).below_hz) })].forEach(v => { const d = document.createElement('td'); d.textContent = v; t.append(d); }); $('tbody', s).append(t); }); $('.an-ay', kap.kok).before(s);
  },
  ayrinti(y, ek) { ayrintiYaz(y, ek); ek.tablo(T('ui.az.tit.baglar'), [T('ui.az.tit.parcaA'), T('ui.az.tit.parcaB'), T('ui.az.tit.bagTuru')], y.joints.map(j => [j.a, j.b].map(q => { const k = 'ui.az.g3.govde.' + q; return window.I18N.has(k) ? T(k) : q.replace(/_/g, ' '); }).concat(T('ui.az.tit.bag.' + j.kind)))); }
};
