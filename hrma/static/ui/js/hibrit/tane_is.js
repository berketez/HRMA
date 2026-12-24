/* Hibrit tane işleri (/api/hybrid-grain): port düzeni, artık duvar, imalat ve
   STEP. İş sunucuda ayrı süreçte koşar; sayaç onun kendi sayacıdır, toplamı
   bilinmeyen adımda oran yazılmaz. Bölüm değişince ya da ekran yeniden kurulunca
   iş sürer ve geri dönünce kaldığı yerden izlenir; motor yeniden hesaplanınca,
   Durdur'a basılınca ve sayfa kapanınca sunucudaki süreç ölür. */
import { T, TF, nf, say } from '../cekirdek.js';
import { oge, dugme, retMetni } from './ek.js';
export const UC = '/api/hybrid-grain';
const ARALIK_MS = 250, KOPMA = 5;

let yet = null;
export const yetenek = () => yet || (yet = fetch(UC + '/capabilities').then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).catch(e => { yet = null; throw e; }));
const kimlik = y => y.identity || (y.motor && y.motor.identity) || null;
const json = async (yol, o) => { const r = await fetch(yol, o); return { r, y: await r.json() }; };
/* ret kodu sözlükteyse iki dilde, değilse sunucunun cümlesi */
export const ret = (y, kod) => { const k = 'ui.h.ti.ret.' + (y.error || y.code); return window.I18N.has(k) ? T(k) : y.code ? String(y.message || y.code) : retMetni(y, kod); };
class Durdu extends Error {}

async function yurut(m, tur, secenek, sinyal, ilerle) {
  const y = m.y, b = await json(UC, { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: sinyal, body: JSON.stringify({ kind: tur, motor: { motor: y.motor, injector: y.injector, data_sources: y.data_sources }, options: secenek, source_identity: kimlik(y) }) });
  if (b.r.status !== 202) throw new Error(ret(b.y, b.r.status));
  const kes = () => fetch(b.y.cancel_url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', keepalive: true }).catch(() => {}); if (sinyal.aborted) { kes(); throw new Durdu(); } sinyal.addEventListener('abort', kes, { once: true });
  let kopuk = 0, d;
  for (;;) {
    await new Promise(t => setTimeout(t, ARALIK_MS)); if (sinyal.aborted) throw new Durdu(); if (window.currentResults !== y) { kes(); throw new Error(T('ui.h.ek.motorDegisti')); }
    try { const q = await json(b.y.poll_url, { signal: sinyal }); if (q.r.status === 404) throw new Error(T('ui.h.ti.kayip')); d = q.y; kopuk = 0; } catch (e) { if (sinyal.aborted) throw new Durdu(); if (!(e instanceof TypeError) || ++kopuk >= KOPMA) throw e instanceof TypeError ? new Error(TF('ui.baglantiYok', { neden: e.message })) : e; continue; }
    if (d.progress) ilerle(d.progress); if (d.state !== 'running') break;
  }
  if (d.state === 'cancelled') throw new Durdu(); if (d.state !== 'done') throw new Error(TF('ui.h.ti.bitis', { neden: d.message || d.state }));
  const s = await json(b.y.result_url, { signal: sinyal }); if (!s.r.ok) throw new Error(ret(s.y, s.r.status));
  if (window.currentResults !== y) throw new Error(T('ui.h.ek.motorDegisti')); return Object.assign(s.y, { dosya: b.y.file_url });
}
const anlat = p => !p ? '' : p.stage === 'shape' && say(p.total) ? TF('ui.h.ti.s.duzen', { n: nf(Math.max(0, p.done - 1)), t: nf(p.total - 1) }) : p.stage === 'required_web' ? TF('ui.h.ti.s.kalinlik', { n: nf(p.done) }) : T('ui.h.ti.s.' + p.stage);

/* süren işler: tür → { y, k, p, t0, soz }. Aynı motorun aynı işi iki kez açılmaz */
const ISLER = new Map(); addEventListener('pagehide', () => ISLER.forEach(r => r.k.abort()));
function ac(m, tur, secenek) {
  const r = { y: m.y, k: new AbortController(), p: null, t0: performance.now() }; r.soz = yurut(m, tur, secenek, r.k.signal, q => { r.p = q; }).catch(e => { throw r.k.signal.aborted ? new Durdu() : e; }).finally(() => { if (ISLER.get(tur) === r) ISLER.delete(tur); }); ISLER.set(tur, r); return r;
}
/* form → iş: çalıştır düğmesi, gerçek sayaç, geçen süre, durdur. kaydet her
   durumda, çiz yalnız bölüm hâlâ ekrandaysa çağrılır. */
export function bagla(m, F, tur, secenek, kaydet, ciz) {
  let r = null, z = 0, koptu = false; const dur = dugme(T('ui.h.ti.durdur'), () => r && r.k.abort()); dur.hidden = true; dur.dataset.durdur = '1'; F.s.before(dur);
  const yaz = () => { F.s.textContent = [anlat(r.p), TF('ui.h.ti.sure', { s: nf(Math.floor((performance.now() - r.t0) / 1000)) })].filter(Boolean).join(', '); };
  const izle = (q, f) => { r = q; F.d.disabled = true; dur.hidden = false; F.s.className = 'edurum'; yaz(); z = setInterval(yaz, 250);
    const bit = () => { clearInterval(z); r = null; if (koptu) return false; F.d.disabled = false; dur.hidden = true; return true; };
    q.soz.then(y => { if (bit()) F.s.textContent = ''; f(y); }).catch(e => { if (r) bit(); if (koptu) return; const d = e instanceof Durdu; F.s.className = 'edurum' + (d ? '' : ' hata'); F.s.textContent = d ? T('ui.h.ti.durduruldu') : String(e && e.message || e); }); };
  const son = y => { kaydet(y); if (!koptu) ciz(y); }, calis = (t, s, f) => { if (!r) izle(ac(m, t, s), f); };
  F.f.onsubmit = e => { e.preventDefault(); let s; try { s = secenek(); } catch (h) { F.s.className = 'edurum hata'; F.s.textContent = h.message; return; } calis(tur, s, son); };
  const suren = ISLER.get(tur); if (suren) { if (suren.y === m.y) izle(suren, son); else suren.k.abort(); }
  return { calis, cik: () => { koptu = true; clearInterval(z); } };
}

/* Üç bölümün ortak şekil girdileri: bir bölümde yazılan öbüründe durur. Başlangıç
   değerleri tasarım seçimidir, veri değildir; bırakılan duvar bilerek boştur. */
export const AYAR = { ring: '6', slice: '6', center: '1', fillet: '3', web: '', basis: 'initial', shape: 'wagon_wheel', sf: '1', g: '', dp: '' };
/* motor formunda artık et girilmişse o değerle başlar: kullanıcının kendi sayısıdır */
export const onDolu = m => { const g = m.m.grain_design || {}; if (AYAR.web === '' && g.residual_web_source === 'user_input' && say(g.residual_web_mm)) AYAR.web = String(g.residual_web_mm); };
const ALANLAR = { ring: ['halka', ''], slice: ['dilim', ''], center: ['merkez', ''], fillet: ['yuvar', 'mm'], web: ['duvar', 'mm'], sf: ['hedef', ''], g: ['ivme', 'g'], dp: ['fark', 'kPa'] };
export const alan = k => k === 'basis' ? { id: 'ti_basis', ad: T('ui.h.ti.a.kural'), ipucu: T('ui.h.ti.a.kuralI'), deger: AYAR.basis, sec: [['initial', T('ui.h.ti.a.kural0')], ['average', T('ui.h.ti.a.kural1')]] } : k === 'shape' ? { id: 'ti_shape', ad: T('ui.h.ti.a.sekil'), deger: AYAR.shape, sec: ['wagon_wheel', 'circular_ring', 'double_d'].map(s => [s, T('ui.h.tg.s.' + s)]) } : { id: 'ti_' + k, ad: T('ui.h.ti.a.' + ALANLAR[k][0]), birim: ALANLAR[k][1], ipucu: T('ui.h.ti.a.' + ALANLAR[k][0] + 'I'), deger: AYAR[k], yer: ['web', 'g', 'dp'].includes(k) ? T(k === 'web' ? 'ui.h.ti.sizGirin' : 'ui.h.ti.bos') : '' };
export const izle = f => f.addEventListener('input', e => { const k = e.target.id.slice(3); if (k in AYAR) AYAR[k] = e.target.value; });
/* boş alan boş gider; sayı olmayan yazılmaz */
export function sayi(k, zorunlu) { const v = String(AYAR[k]).trim(); if (!v) { if (zorunlu) throw new Error(TF('ui.h.ti.eksik', { ad: T('ui.h.ti.a.' + ALANLAR[k][0]) })); return null; } const q = Number(v); if (!isFinite(q)) throw new Error(TF('ui.h.ti.eksik', { ad: T('ui.h.ti.a.' + ALANLAR[k][0]) })); return q; }
export const olculer = s => s === 'circular_ring' ? { count: sayi('ring', 1), center_port_ratio: sayi('center', 1) } : s === 'wagon_wheel' ? { count: sayi('slice', 1), center_port_ratio: sayi('center', 1), fillet_radius_mm: sayi('fillet', 1) } : s === 'double_d' ? { fillet_radius_mm: sayi('fillet', 1) } : {};
export const not = (...l) => { const p = oge('p', 'acikla', l.filter(Boolean).join(' ')); return p; };
export const portAdi = p => `${nf(p.count)} × ${T('ui.h.tg.p.' + p.name)}`;
