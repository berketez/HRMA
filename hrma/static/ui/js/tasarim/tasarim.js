/* Tasarım uzayı ekranı: gereksinim → geniş tarama → adaylar → seçilen 1–3
   mimaride derin arama → adayı motor ekranında açma.
   Arama sunucuda ayrı süreçlerde koşar (/api/tasarim-uzayi). İlerleme
   değerlendirme SAYISIDIR: bütçe "en çok"tur, bu yüzden yüzde ve kalan süre
   yazılmaz. İş kimlikleri adres çubuğunda durur; sayfa yenilenince ya da motor
   ekranından dönülünce sonuç sunucudan yeniden okunur. */
import { $, T, TF, SRV, nf, esc, ustBar, armaCiz, hap, hapBagla, pencere, tost } from '../cekirdek.js';
import * as P from '../proje.js';
import { uygulamayaKoy } from '../analiz/devir.js';
import * as F from './gereksinim.js';
import * as A from './adlar.js';
import * as SN from './sonuc.js';
import { gereksinimOku } from './devret.js';

const UC = '/api/tasarim-uzayi', ARALIK_MS = 500, KOPMA = 5, DERIN_BASLANGIC = 5;
const E = $('#ekran');
let S = null, isler = { wide: null, deep: null }, asama = 'wide', kosan = null;
const gorunum = { wide: { secili: null, isaretli: new Set() }, deep: { secili: null, isaretli: new Set() } };

async function iste(yol, yontem = 'GET', govde) {
  let r, y = null; try { r = await fetch(yol, { method: yontem, headers: govde === undefined ? {} : { 'Content-Type': 'application/json' }, body: govde === undefined ? undefined : JSON.stringify(govde) }); } catch (e) { throw new Error(TF('ui.baglantiYok', { neden: e.message })); }
  try { y = await r.json(); } catch (e) { y = null; } if (!y || typeof y !== 'object') throw new Error('HTTP ' + r.status); return { kod: r.status, y };
}
const metin = y => SRV(y.message || y.error || '');

/* ---------- iskelet ---------- */
function iskelet() {
  E.innerHTML = ustBar(`<h1 class="tbas">${esc(T('ui.tu.ad'))}</h1>`) + `<main class="tana"><aside class="tsol">${F.html(S)}</aside><div class="tsag" id="tuSag"></div></main>`;
  armaCiz(); F.bagla(q => basla({ requirement: q, stage: 'wide' })); sagYaz();
}
function sagYaz() {
  const k = $('#tuSag'), is = isler[asama], R = is && is.state === 'done' ? is.result : null;
  k.innerHTML = `<div id="tuDurum"></div>${isler.wide || isler.deep ? `<div class="tasama" id="tuAsama">${hap({ wide: T('ui.tu.wide'), deep: T('ui.tu.deep') }, asama, T('ui.tu.asama'))}<p class="acikla">${esc(T('ui.tu.' + asama + 'Not'))}</p></div>` : ''}<div id="tuSonuc"></div>`;
  if ($('#tuAsama')) { $('#tuAsama .hap').querySelectorAll('button').forEach(b => { b.disabled = !isler[b.dataset.k]; }); hapBagla($('#tuAsama .hap'), a => { asama = a; sagYaz(); }); }
  durumYaz(); F.kilitle(!!kosan);
  if (R) SN.kur($('#tuSonuc'), Object.assign(gorunum[asama], { R, asama, mesgul: !!kosan, enCok: S.deep_max_architectures }), { derin, ac });
  else if (!isler.wide && !isler.deep) $('#tuSonuc').innerHTML = `<section class="tbos"><h2>${esc(T('ui.tu.bosBas'))}</h2><p>${esc(T('ui.tu.bosMetin'))}</p><ol>${[1, 2, 3].map(i => `<li>${esc(T('ui.tu.adim' + i))}</li>`).join('')}</ol><p class="acikla">${esc(T('ui.tu.guven'))}</p></section>`;
}

/* ---------- koşan iş: gerçek sayaç, geçen süre, durdur ---------- */
const saat = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
function durumYaz() {
  const k = $('#tuDurum'); if (!k) return; const is = isler[kosan || asama];
  if (!is || is.state === 'done') { k.replaceChildren(); return; }
  if (is.state !== 'running') { k.innerHTML = `<section class="kart tdur"><h2>${esc(T('ui.tu.bitis.' + is.state))}</h2>${is.message && is.state !== 'cancelled' ? `<p class="acikla">${esc(SRV(is.message))}</p>` : ''}</section>`; return; }
  const p = is.progress; if (!$('#tuDurdur', k)) { k.innerHTML = `<section class="kart tdur" role="status"><div><h2>${esc(T('ui.tu.kosuyor.' + kosan))}</h2><p class="acikla" id="tuKim"></p></div><dl class="tolgu" id="tuSayac"></dl><button type="button" class="dug" id="tuDurdur">${esc(T('ui.tu.durdur'))}</button></section>`; $('#tuDurdur').onclick = durdur; }
  $('#tuKim').textContent = p.searching.length ? TF('ui.tu.araniyorSinif', { l: p.searching.map(c => A.SINIF(c).toLocaleLowerCase(window.I18N.lang)).join(', ') }) : T('ui.tu.hazirlaniyor');
  $('#tuSayac').innerHTML = [[T('ui.tu.degerlendirilen'), nf(p.evaluated), TF('ui.tu.enCok', { n: nf(p.budget) })], [T('ui.tu.bulunan'), nf(p.found_feasible), ''], [T('ui.tu.gecen'), saat(is.elapsed_s), '']].map(x => `<div><dt>${esc(x[0])}</dt><dd>${esc(x[1])}${x[2] ? `<small>${esc(x[2])}</small>` : ''}</dd></div>`).join('');
}
async function basla(govde) {
  if (kosan) return; F.kilitle(true); let c; try { c = await iste(UC, 'POST', govde); } catch (e) { F.kilitle(false); F.genelRet(e.message); return; }
  if (c.kod === 409 && await isleriAl(kayittan(), true)) { F.genelRet(T('ui.tu.mesgul')); izle(suren()); return; }   /* süren arama başka pencerede başlatıldı: burada görünür ve durdurulur */
  if (c.kod !== 202) { F.kilitle(false); if (Array.isArray(c.y.invalid_fields)) F.ret(c.y.invalid_fields); else F.genelRet(c.kod === 409 ? T('ui.tu.mesgul') : metin(c.y)); return; }
  const a = govde.stage; if (a === 'wide') { isler = { wide: null, deep: null }; gorunum.wide.isaretli.clear(); } gorunum[a].secili = null; asama = a;
  isler[a] = { job_id: c.y.job_id, state: 'running', elapsed_s: 0, progress: { searching: [], evaluated: 0, budget: null, found_feasible: 0 }, requirement: govde.requirement }; adresYaz(); izle(a);
}
async function izle(a) {
  kosan = a; asama = a; sagYaz(); let kopuk = 0;
  for (;;) {
    let c = null; try { c = await iste(`${UC}/${isler[a].job_id}`); kopuk = 0; } catch (e) { if (++kopuk >= KOPMA) { isler[a] = Object.assign(isler[a], { state: 'crashed', message: e.message }); break; } }
    if (c && c.kod === 404) { isler[a] = null; F.genelRet(T('ui.tu.kayip')); asama = isler.wide ? 'wide' : a; break; }
    if (c && c.kod === 200) { isler[a] = c.y; if (c.y.state !== 'running') break; durumYaz(); }
    await new Promise(t => setTimeout(t, ARALIK_MS));
  }
  kosan = null; adresYaz(); sagYaz();
}
async function durdur() { const b = $('#tuDurdur'); b.disabled = true; b.textContent = T('ui.tu.durduruluyor'); try { await iste(`${UC}/${isler[kosan].job_id}`, 'DELETE'); } catch (e) { tost(e.message); b.disabled = false; } }

/* derin arama: taramanın o mimarideki en hafif tasarımlarından başlar */
function derin(mimariler) { const w = isler[asama]; basla({ requirement: w.requirement, stage: 'deep', architectures: mimariler, start_points: mimariler.flatMap(k => SN.enHafif(w.result, k).slice(0, DERIN_BASLANGIC)).map(p => ({ architecture: p.architecture, variables: p.variables })) }); }

/* ---------- adayı motor ekranında aç ---------- */
async function ac(p) {
  const b = $('#tuAc'), not = $('#tuAcNot'); b.disabled = true;
  try {
    const c = await iste(`${UC}/${isler[asama].job_id}/motor`, 'POST', { candidate_id: p.id });
    if (c.kod !== 200) { not.classList.add('uy'); not.textContent = c.y.error === 'design_input_not_in_form' ? TF('ui.tu.acilmaz', { l: c.y.fields.map(k => window.I18N.has('ui.tu.a.' + k) ? T('ui.tu.a.' + k) : k).join(', ') }) : c.kod === 404 ? T('ui.tu.kayip') : metin(c.y); return; }
    const m = p.metrics, gorev = isler[asama].result.requirement.mission, ad = await adSor(A.projeAdi(p, `${+((isler[asama].result.requirement.thrust_n || m.average_thrust_n) / 1000).toFixed(1)} kN`), TF('ui.tu.acMetin', { dolu: nf(m.loaded_mass_kg, 1), isp: nf(m.isp_s, 1) }) + (p.motor_class === 'hybrid' ? ' ' + T('ui.tu.acHibrit') : '') + (gorev ? ' ' + T('ui.tu.acGorev') + (gorev.launch_altitude_m ? ' ' + T('ui.tu.acYer') : '') : '')); if (!ad) return;
    const a = A.mimari(p.architecture), belge = { format: 'hrma-project', format_version: 1, motor_type: c.y.motor_type, name: ad, description: TF('ui.tu.projeNotu', { ad: a.itici + ', ' + a.duzen, dolu: nf(m.loaded_mass_kg, 1), isp: nf(m.isp_s, 1) }), inputs: Object.assign({ fields: c.y.fields }, c.y.flight ? { dynamic: { flight: c.y.flight } } : {}) };
    try { await P.kaydet(ad, belge, false); } catch (e) { if (e.status !== 409) throw e; if (!await pencere({ baslik: T('ui.tu.ac'), metin: TF('ui.uzerineYaz', { ad }), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.uzerineYazDugme'), ana: true, deger: 1 }] })) return; await P.kaydet(ad, belge, true); }
    /* boş değişiklik: motor ekranı projeyi açar ve hemen hesaplar */
    await uygulamayaKoy({ tur: c.y.motor_type, ad, degisen: {} }); location.href = P.adresi(c.y.motor_type, ad);
  } catch (e) { not.classList.add('uy'); not.textContent = e.message; } finally { b.disabled = false; }
}
function adSor(ilk, metin_) {
  const g = document.createElement('div'); g.className = 'padi'; const l = document.createElement('label'), i = document.createElement('input'), u = document.createElement('small'); l.textContent = T('ui.projeAdi'); l.htmlFor = 'tuAd'; i.id = 'tuAd'; i.maxLength = 80; i.value = ilk; u.hidden = true; u.textContent = T('ui.adGecersiz'); g.append(l, i, u); g.kur = () => { i.focus(); i.select(); };
  return pencere({ baslik: T('ui.tu.ac'), metin: metin_, govde: g, dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.tu.kaydetAc'), ana: true, deger: () => { const v = i.value.trim(); if (P.adGecerli(v)) return v; u.hidden = false; i.setAttribute('aria-invalid', 'true'); i.focus(); return undefined; } }] });
}

/* ---------- adres ve kuruluş ---------- */
/* Aramanın kimliği adreste ve tarayıcının kaydında durur: menüden çıkıp
   "Gereksinimden motor ara" ile dönen kullanıcının adresi boştur, süren arama
   görünmüyor ve durdurulamıyordu. Sunucunun tanımadığı arama kendiliğinden düşer. */
const KAYIT = 'hrma_ui_arama';
const adresYaz = () => { const l = ['wide', 'deep'].filter(a => isler[a]).map(a => a + '=' + isler[a].job_id).join('&'); history.replaceState(null, '', location.pathname + (l ? '#' + l : '')); try { if (l) localStorage.setItem(KAYIT, l); else localStorage.removeItem(KAYIT); } catch (e) { /* kayıt kapalıysa yalnız adres */ } };
const kayittan = () => { try { return new URLSearchParams(localStorage.getItem(KAYIT) || ''); } catch (e) { return new URLSearchParams(); } };
async function isleriAl(q, yalnizSuren) { let son = null; for (const a of ['wide', 'deep']) { const id = q.get(a); if (!id) continue; const c = await iste(`${UC}/${encodeURIComponent(id)}`); if (c.kod === 200 && (!yalnizSuren || c.y.state === 'running')) { isler[a] = c.y; son = a; } } return son; }
const suren = () => ['wide', 'deep'].find(a => isler[a] && isler[a].state === 'running');
async function adresten() {
  const q = new URLSearchParams(location.hash.slice(1)), g = gereksinimOku(location.hash), son = await isleriAl(q.get('wide') || q.get('deep') ? q : kayittan(), !!g);
  /* motor ekranından gelen gereksinim: form dolar, arama kullanıcıyı bekler; süren arama varsa sağda durur */
  if (g) F.yaz(Object.assign({ ambient_pressure_bar: undefined, motor_classes: S.motor_classes, propellants: 'any' }, g)); else if (!son) { adresYaz(); return; }
  if (!son) return; asama = son; if (!g) { F.yaz(isler[son].requirement); adresYaz(); } const k = suren(); if (k) izle(k); else sagYaz();
}
const c = await iste(UC + '/secenekler'); S = c.y; iskelet();
window.I18N.onChange(() => { const g = F.govde(); iskelet(); F.yaz(g); sagYaz(); });
try { await adresten(); } catch (e) { F.genelRet(e.message); }
document.documentElement.dataset.hazir = '1';
