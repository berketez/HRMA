/* "Analiz programına aktar": çözülen modeli Abaqus/CalculiX, ANSYS ve Nastran
   dosyalarıyla indiren pencere. İki yerden açılır: motor ekranının "Dışa aktar"
   menüsü (menuyeEkle) ve 3B gerilme kartı (kartDugmesi).
   Uç: /api/cae-transfer (hrma/api_aktarim.py). Hangi modelin yazılabildiğini ve
   nedenini sunucu söyler; sayaç sunucunun biten adımıdır, süreden kestirim yok.
   2B ısıl modelin gaz profili gövdesi analiz ekranınınkidir (ThermalFeaPanel). */
import { $, $$, T, TF, SRV, esc, nf, say, IK, hap, hapBagla } from '../cekirdek.js';
import { kaydet } from './is.js';

const UC = '/api/cae-transfer', ARALIK_MS = 400, ORTAM_K = 293.15, A = k => 'ui.ak.cae.' + k;
const TUR = { hibrit: 'hybrid', kati: 'solid', sivi: 'liquid' };
/* pencere yalnız burada kullanılır: biçemi de burada */
const BICEM = `.cae{width:min(760px,calc(100vw - 24px));max-width:none;max-height:calc(100vh - 32px);overflow-y:auto;scrollbar-width:thin}
.cae fieldset{border:0;padding:0;margin:14px 0 0;min-width:0}.cae legend{font:550 14px/1.4 var(--metin);padding:0 0 2px}
.cae .cs{display:grid;grid-template-columns:18px minmax(0,1fr);align-content:start;gap:1px 10px;padding:7px 0;border-top:1px solid var(--ciz2)}.cae fieldset .cs:first-of-type{border-top:0}.cae .cs input{width:16px;height:16px;margin:2px 0 0;accent-color:var(--cam)}.cae .cs label{font-size:14px;line-height:1.4;overflow-wrap:anywhere}.cae .cs small,.cae .cs .kx{grid-column:2;font-size:13px;line-height:1.4;color:var(--kul);overflow-wrap:anywhere}.cae .cs.kapali label{color:var(--kul)}.cae .cyok{font-size:13px;line-height:1.45;color:var(--kul);border-top:1px solid var(--ciz2);padding:7px 0 7px 28px;overflow-wrap:anywhere}.cae .cyok a{color:var(--ay);text-underline-offset:3px}
.cae .kx{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:3px}.cae select{height:28px;max-width:100%;padding:0 6px;border:0;border-radius:7px;background:#34373c;color:var(--ay);font-size:13px}.cae .kx a{color:var(--ay);text-underline-offset:3px}
.cae .cbic{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 22px}.cae .cbic .cs{border-top:0}.cae .cno{font-size:13px;line-height:1.45;color:var(--kul);margin-top:12px}
.cae .cdu{display:flex;gap:8px;align-items:flex-start;font-size:13.5px;line-height:1.45;margin-top:12px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}.cae .cdu:empty{display:none}.cae .cdu svg{width:16px;height:16px;flex:none;margin-top:2px}.cae .cdu span{min-width:0}.cae progress{width:100%;height:6px;margin-top:8px;accent-color:var(--cam)}
.cae .cso{margin-top:10px;overflow-x:auto}.cae .cso table{width:100%;border-collapse:collapse}.cae .cso th,.cae .cso td{padding:5px 8px 5px 0;text-align:right;font:500 12.5px/1.4 var(--mono);border-top:1px solid var(--ciz2);vertical-align:top}.cae .cso th{font:400 12.5px/1.4 var(--metin);color:var(--kul);border:0}.cae .cso td:first-child,.cae .cso th:first-child{text-align:left;overflow-wrap:anywhere}.cae .cso td:last-child,.cae .cso th:last-child{padding-left:14px;text-align:left;font-family:var(--metin);font-weight:400;padding-right:0}
.cae .cyo{margin-top:10px}.cae .cyo summary{cursor:pointer;font-size:13.5px;color:var(--kul)}.cae .cyo li{font-size:13px;line-height:1.45;color:var(--kul);margin:4px 0 0 16px}.cae .pend{position:sticky;bottom:-18px;margin:10px -24px -18px;padding:12px 24px 18px;background:#232529;flex-wrap:wrap}.cae .pend .dug:disabled{opacity:.4;cursor:default}
@media (max-width:640px){.cae .cbic{grid-template-columns:1fr}}`;
const dugum = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };
const betik = yol => new Promise(b => { const e = document.createElement('script'); e.src = yol; e.onload = e.onerror = b; document.head.append(e); });
async function hazirla() { if (!$('#caeBicem')) { const s = dugum('style'); s.id = 'caeBicem'; s.textContent = BICEM; document.head.append(s); } if (!window.I18N.has(A('dugme'))) await betik('/static/ui/i18n/i18n_ui_aktarim.js'); }
const iste = async (yol, govde, sinyal) => { let r; try { r = await fetch(yol, { method: govde === undefined ? 'GET' : 'POST', headers: govde === undefined ? {} : { 'Content-Type': 'application/json' }, body: govde === undefined ? undefined : JSON.stringify(govde), signal: sinyal }); } catch (e) { if (sinyal && sinyal.aborted) throw e; throw new Error(TF('ui.ak.baglanti', { neden: e.message })); } let y = null; try { y = await r.json(); } catch (e) { y = null; } if (!y) throw new Error('HTTP ' + r.status); return { ok: r.ok, kod: r.status, y }; };
const dilde = m => (m && (m[window.I18N.lang] || m.en)) || '';
/* ret kodu → ekran cümlesi; tanınmayan kod sunucunun kendi nedeniyle yazılır */
export const retMetni = y => window.I18N.has(A('k.' + y.error)) ? TF(A('k.' + y.error), { neden: String(SRV(y.detail || y.message || '–')) }) : dilde(y.reason) || String(SRV(y.message || y.error || '?'));
const boyut = b => b < 1048576 ? nf(b / 1024) + ' KB' : nf(b / 1048576, 1) + ' MB';
const saat = s => new Date(s * 1e3).toLocaleString(window.I18N.lang === 'tr' ? 'tr-TR' : 'en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
const motorSozlugu = y => (y && y.motor) || y;

/* 2B cidarın istekleri: analiz ekranının kendi gövde kurucuları */
async function cidarIstekleri(tur, sonuc, l) {
  const m = motorSozlugu(sonuc), g = {}; if (l.includes('wall_structural')) g.structural = { motor_results: m }; if (!l.includes('wall_thermal')) return g;
  if (!window.ThermalFeaPanel) await betik('/static/js/thermal_fea_panel.js'); if (window.AnalysisDock && window.AnalysisDock._setMotorType) window.AnalysisDock._setMotorType(tur);
  const p = window.ThermalFeaPanel._buildWallProfileBody(sonuc); if (p.missing.length) throw new Error(TF('ui.ak.engEksik', { liste: p.missing.join(', ') })); g.wall_profile = p.body; g.thermal = { motor_results: m, ambient_temperature_K: ORTAM_K }; return g;
}

/* o: { tur: 'hybrid'|'solid'|'liquid', sonuc: motor yanıtı, ad: motor adı, sec: seçili gelen model, kayit: { parça: kayıt no } } */
export async function pencereAc(o) {
  await hazirla(); const d = dugum('dialog', 'pen cae'), ic = dugum('div'), du = dugum('div', 'cdu'), pr = dugum('progress'), so = dugum('div', 'cso'), alt = dugum('div', 'pend'), kap = dugum('button', 'dug', T(A('kapat'))), dur = dugum('button', 'dug', T(A('durdur'))), haz = dugum('button', 'dug ana', T(A('hazirla')));
  d.setAttribute('aria-label', T(A('dugme'))); du.setAttribute('role', 'status'); [kap, dur, haz].forEach(b => { b.type = 'button'; }); pr.hidden = dur.hidden = true; haz.disabled = true; alt.append(kap, dur, haz); d.append(dugum('h2', '', T(A('dugme'))), ic, du, pr, so, alt); document.body.append(d);
  const kes = new AbortController(), D = { birim: 'm', is: null }, durum = (m, ik) => { du.innerHTML = m ? ik || '' : ''; if (m) du.append(dugum('span', '', m)); };
  kap.onclick = () => d.close(); d.addEventListener('close', () => { kes.abort(); if (D.is) durdur(); d.remove(); }); d.addEventListener('click', e => { if (e.target === d && !D.is) d.close(); }); d.showModal();
  const durdur = () => fetch(D.is.cancel_url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', keepalive: true }).catch(() => {}); dur.onclick = () => { dur.disabled = true; durdur(); };
  durum(T(A('soruluyor'))); let S; try { S = await iste(UC + '/options', { motor_type: o.tur, results: o.sonuc }, kes.signal); } catch (e) { if (!kes.signal.aborted) durum(e.message, IK.uyari); return; }
  if (!S.ok || S.y.stale.length) { durum(S.ok ? T(A('k.stale_result')) : retMetni(S.y), IK.uyari); return; } durum('');
  const secili = ad => $$(`[data-grup=${ad}] input[type=checkbox]:checked`, ic).map(e => e.value), denetle = () => { haz.disabled = !!D.is || !secili('model').length || !secili('bicim').length; };
  ic.append(kume('model', modelSatirlari(S.y.models, o)), kume('bicim', S.y.formats.map(f => satir(f.id, T(A('f.' + f.id), f.id), T(A('d.' + f.id), ''), { acik: true, sec: true })), 'cbic'), birimSatiri(S.y.units, D), dugum('p', 'cno', T(A('icerik')))); ic.addEventListener('change', denetle); denetle();
  haz.onclick = async () => {
    so.replaceChildren(); const l = secili('model'), kayit = {}; $$('select[data-parca]', ic).forEach(s => { kayit[s.dataset.parca] = s.value; }); D.is = { cancel_url: '' }; denetle(); $$('input,select,.hap button', ic).forEach(e => { e.dataset.acik = e.disabled ? '' : '1'; e.disabled = true; });
    let e = null; try { const r = await yurut(await cidarIstekleri(o.tur, o.sonuc, l), l, kayit); durum(TF(A('bitti'), { ad: r.y.filename, b: boyut(r.y.bytes), n: nf(r.y.n_files) }), IK.tamam); sonucYaz(so, r.y); } catch (h) { e = h; }
    D.is = null; pr.hidden = dur.hidden = true; dur.disabled = false; kap.hidden = false; $$('[data-acik="1"]', ic).forEach(q => { q.disabled = false; }); denetle(); if (e && !kes.signal.aborted) durum(e.durdu ? T(A('k.transfer_job_cancelled')) : TF(A('hata'), { neden: e.message }), e.durdu ? IK.bilgi : IK.uyari); (e ? haz : kap).focus();
  };
  const yurut = async (cidar, l, kayit) => {
    const b = await iste(UC, { motor_type: o.tur, results: o.sonuc, motor_name: o.ad || '', models: l, formats: secili('bicim'), unit: D.birim, saved: kayit, wall_requests: cidar }, kes.signal); if (b.kod !== 202) throw new Error(retMetni(b.y)); D.is = b.y; dur.hidden = false; kap.hidden = true; pr.hidden = false; pr.max = b.y.steps.length; pr.value = 0; let q;
    for (;;) { await new Promise(t => setTimeout(t, ARALIK_MS)); const r = await iste(D.is.poll_url, undefined, kes.signal); if (!r.ok) throw new Error(retMetni(r.y)); q = r.y; if (q.state !== 'running') break; const p = q.progress || {}, n = say(p.done) ? p.done : 0; pr.value = n; durum(TF(A('adim'), { n: Math.min(n + 1, pr.max), t: pr.max, ad: adimAdi(p.stage || 'load'), s: nf(Math.floor(q.elapsed_s)) })); }
    if (q.state === 'cancelled') throw Object.assign(new Error(''), { durdu: true }); const s = await iste(D.is.result_url, undefined, kes.signal); if (!s.ok) throw new Error(retMetni(s.y)); const f = await fetch(D.is.file_url, { signal: kes.signal }), blob = await f.blob(); if (!f.ok || blob.size !== s.y.bytes) throw new Error(T('ui.ak.icerikYok')); kaydet(blob, s.y.filename); return s;
  };
  window.HRMACae = { pencere: d, secenek: S.y };
}
const adimAdi = s => s.startsWith('solid:') ? TF(A('a.solid'), { ad: T(A('m.' + s)) }) : T(A('a.' + s), s);
function kume(ad, satirlar, sinif) { const f = dugum('fieldset'), k = dugum('div', sinif || ''); f.dataset.grup = ad; k.append(...satirlar); f.append(dugum('legend', '', T(A(ad))), k); return f; }
function satir(id, ad, not, { acik, sec }) { const s = dugum('div', 'cs' + (acik ? '' : ' kapali')), g = dugum('input'), l = dugum('label', '', ad); g.type = 'checkbox'; g.value = id; g.id = 'cae_' + id.replace(':', '_'); g.checked = !!(acik && sec); g.disabled = !acik; l.htmlFor = g.id; s.dataset.id = id; s.append(g, l); if (not) { const n = dugum('small', '', not); n.id = g.id + '_n'; g.setAttribute('aria-describedby', n.id); s.append(n); } return s; }
/* motorda olmayan parçalar tek satırda; koşmamış parçaların yolu bir kez yazılır */
function modelSatirlari(M, o) {
  const yok = M.filter(m => m.code === 'part_not_in_motor'), kosmamis = M.some(m => m.code === 'stress_not_run'), l = M.filter(m => !yok.includes(m)).map(m => modelSatiri(m, o));
  if (kosmamis) { const p = dugum('p', 'cyok', T(A('once')) + ' '), a = dugum('a', '', T(A('git'))); a.href = '/yeni/analiz#gerilme3b'; if (!o.sec) p.append(a); l.push(p); }
  if (yok.length) l.push(dugum('p', 'cyok', TF(A('motordaYok'), { liste: yok.map(m => T(A('m.' + m.id), m.id)).join(', ') }))); return l;
}
function modelSatiri(m, o) {
  const kayitAd = q => TF(A('kayit'), { a: T(A('duzey.' + q.level), q.level), z: saat(q.saved_at) }), parca = m.id.startsWith('solid:') ? m.id.slice(6) : '', K = m.saved || [], not = !m.available ? T(A('k.' + m.code), m.code) : parca ? (K.length === 1 ? kayitAd(K[0]) : '') : T(A('n.' + m.id)) + (m.note ? ' ' + T(A('n.' + m.note)) : '');
  const s = satir(m.id, T(A('m.' + m.id), m.id), not, { acik: m.available, sec: o.sec ? o.sec === m.id : m.id === 'wall_structural' });
  if (m.available && K.length > 1) { const k = dugum('div', 'kx'), c = dugum('select'); c.dataset.parca = parca; c.setAttribute('aria-label', T(A('kayitSec'))); K.forEach(q => { const n = dugum('option', '', kayitAd(q)); n.value = q.id; n.selected = !!o.kayit && o.kayit[parca] === q.id; c.append(n); }); k.append(c); s.append(k); }
  return s;
}
function birimSatiri(l, D) { const f = dugum('fieldset'); f.dataset.grup = 'birim'; f.append(dugum('legend', '', T(A('birim')))); const k = dugum('div'); k.innerHTML = hap(Object.fromEntries(l.map(b => [b, T(A('b.' + b))])), D.birim, T(A('birim'))); $$('button', k).forEach(b => { b.type = 'button'; }); hapBagla($('.hap', k), b => { D.birim = b; }); f.append(k); return f; }
/* paketin içinden okunan sayılar: model dosyaları, sonra pakette olmayanlar */
function sonucYaz(k, y) {
  const t = dugum('table'), h = dugum('tr'), g = dugum('tbody'), th = dugum('thead'); ['dosya', 'dugum', 'eleman', 'durum'].forEach(a => h.append(dugum('th', '', T(A('t.' + a))))); th.append(h); t.append(th, g);
  y.files.filter(f => f.counts && say(f.counts.nodes)).forEach(f => { const r = dugum('tr'); r.dataset.yol = f.path; [f.path.split('/').slice(1).join('/'), nf(f.counts.nodes), nf(f.counts.elements), dilde(f.note) || dilde(f.content)].forEach(m => r.append(dugum('td', '', m))); g.append(r); }); if (g.children.length) k.append(t);
  const l = y.not_published.filter(q => q.code !== 'geometry'); if (l.length) { const e = dugum('details', 'cyo'), u = dugum('ul'); e.append(dugum('summary', '', `${T(A('yok'))} (${l.length})`)); l.forEach(q => u.append(dugum('li', '', `${dilde(q.item)}: ${dilde(q.reason)}`))); e.append(u); k.append(e); }
}

/* ---------- "Dışa aktar" menüsündeki satır (aktarim.js tek satırla çağırır) ---------- */
export async function menuyeEkle(E, tur, sonuc, kilit) {
  await hazirla(); const kur = () => { const p = $('.akm .akp', E); if (!p || $('[data-cae]', p)) return; const s = dugum('div', 'aks akal'), y = dugum('div', 'aky'), b = dugum('button', 'dug', T(A('ac'))); b.type = 'button'; b.dataset.cae = ''; b.setAttribute('aria-describedby', 'akh'); b.setAttribute('aria-label', T(A('dugme'))); y.append(dugum('b', '', T(A('dugme'))), dugum('p', '', T(A('aciklama')))); s.append(y, b); p.append(s); b.disabled = !!kilit(); b.addEventListener('click', e => { e.stopPropagation(); if (kilit()) return; b.closest('details').open = false; const c = document.querySelector('.ust .pr'); pencereAc({ tur: TUR[tur], sonuc: sonuc(), ad: c ? c.textContent.trim() : '' }); }); };
  const yaz = () => { kur(); const b = $('[data-cae]', E); if (b) b.disabled = !!kilit(); }; yaz(); new MutationObserver(yaz).observe(E, { childList: true, attributes: true, attributeFilter: ['class'], subtree: false }); const h = $('#hesapla'); if (h) new MutationObserver(yaz).observe(h, { attributes: true, attributeFilter: ['disabled'] }); $$('.akm', E).forEach(m => m.addEventListener('toggle', yaz));
}

/* ---------- 3B gerilme kartındaki düğme ---------- */
export async function kartDugmesi(kok, y) {
  await hazirla(); if (!kok.isConnected || !y.motor || $('.cae-kart', kok)) return; const k = dugum('div', 'cae-kart'), b = dugum('button', 'dug', T(A('dugme'))), kayit = y.saved_id; k.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:14px 0 4px'; b.type = 'button'; b.disabled = !kayit; k.append(b); if (!kayit) k.append(dugum('span', 'an-not', TF(A('k.kayitsiz'), { neden: y.save_error || '–' })));
  b.onclick = () => pencereAc({ tur: y.motor.tur, sonuc: y.motor.sonuc, ad: y.motor.ad || '', sec: 'solid:' + y.part, kayit: { [y.part]: kayit } }); const t = $('.an-g3t', kok) || $('.an-ay', kok); if (t) t.after(k); else kok.append(k);
}
