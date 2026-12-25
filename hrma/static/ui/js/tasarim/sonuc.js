/* Biten aramanın görünümü: grafik, seçilen tasarım, mimari tablosu, elenenler.
   Sayılar yanıttan okunur; ekranda sıralama ve öneri üretilmez. */
import { $, $$, T, TF, SRV, nf, nfs, say, esc } from '../cekirdek.js';
import { bc } from '../bicim.js';
import * as A from './adlar.js';
import { ciz, lejant } from './grafik.js';

/* sunucu yanıtı anahtarları alfabetik döndürür; ekrandaki sıra bu listenindir */
const DEG_BASAMAK = { material: 0, chamber_pressure_bar: 1, of_ratio: 2, expansion_ratio: 2, contraction_ratio: 2, cooling_channel_fill: 2, cooling_channel_width_mm: 1, liner_thickness_mm: 2, coolant_velocity_target_m_s: 0, initial_gox_kg_m2_s: 0, core_ratio: 2, insulation_thickness_mm: 1, liftoff_thrust_to_weight: 2 };
export const enHafif = (R, k) => R.feasible.filter(p => p.architecture === k).sort((a, b) => a.metrics.loaded_mass_kg - b.metrics.loaded_mass_kg);
const iyimser = p => p.engine_warnings.includes('warn.solid.delivered_isp_excludes_two_phase_loss');
/* kütlenin kaynağı: çizilen motorun parçaları ya da kestirim (sunucu yazar) */
/* çizilemeyen motor parçaları: kütle alt sınırdır (uçuş ekranının uyarısıyla aynı) */
const EKSIK_PARCA = ['head_joint', 'aft_joint', 'throat_insert', 'head_end', 'head_end_part'];
const kestirim = t => t.mass_source !== 'drawn_assembly';
const DEG_SIRA = Object.keys(DEG_BASAMAK), degSira = k => { const i = DEG_SIRA.indexOf(k); return i < 0 ? DEG_SIRA.length : i; };
const satir = (k, v, not = '', uy = false) => `<div><dt>${esc(k)}</dt><dd>${v}${not ? `<small${uy ? ' class="uy"' : ''}>${esc(not)}</small>` : ''}</dd></div>`;

/* G: { R, asama, secili, isaretli:Set }; h: { sec, derin, ac } */
export function kur(kap, G, h) {
  const R = G.R, q = R.requirement;
  const olgu = (q.mission ? [[T('ui.tu.f.payload_kg'), nfs(q.mission.payload_kg) + ' kg'], [T('ui.tu.f.apogee_m'), nfs(q.mission.apogee_m) + ' m']] : [[T('ui.tu.f.thrust_n'), bc('N', q.thrust_n, 'N')], [T('ui.tu.f.burn_time_s'), bc('sure', q.burn_time_s, 's')], [T('ui.tu.f.total_impulse_ns'), bc('Ns', q.total_impulse_ns, 'N·s')]])
    .concat([[T('ui.tu.bulunan'), nf(R.feasible.length)], [T('ui.tu.elenenSayi'), nf(R.excluded.length)], [T('ui.tu.sure'), nf(R.timing_s.total, 0) + ' s']]);
  kap.innerHTML = `<dl class="tolgu">${olgu.map(x => `<div><dt>${esc(x[0])}</dt><dd>${esc(x[1])}</dd></div>`).join('')}</dl><p class="acikla tguven">${esc(T('ui.tu.guven'))}</p>
${R.feasible.length ? `<div class="tiki"><section class="kart"><h3>${esc(T('ui.tu.grafik'))}</h3><p class="acikla">${esc(T('ui.tu.grafikNot'))}</p><div class="tgraf" id="tuGraf"></div>${lejant(R)}</section><aside class="kart tayr" id="tuAyr" aria-live="polite"></aside></div>
<section class="kart"><h3>${esc(T('ui.tu.tablo'))}</h3><p class="acikla">${esc(T('ui.tu.tabloNot'))}</p><div class="tkay"><table class="ttab"><thead><tr>${['', 'ui.tu.t.mimari', 'ui.tu.t.uygun', 'ui.tu.t.dolu', 'ui.tu.t.kuru', 'ui.tu.t.isp', 'ui.tu.t.boy', 'ui.tu.t.cap', 'ui.tu.t.alt'].map(k => `<th scope="col">${k ? esc(T(k)) : ''}</th>`).join('')}</tr></thead><tbody id="tuTab"></tbody></table></div><div class="tserit"><button type="button" class="dug ana" id="tuDerin"></button><p class="acikla">${esc(T('ui.tu.derinNot'))}</p></div></section>`
    : `<section class="kart tyok"><h3>${esc(T('ui.tu.yokBas'))}</h3><p class="acikla">${esc(T('ui.tu.yokMetin'))}</p></section>`}
<div class="tiki esit">${elenen(R)}${puansiz(R)}</div>`;
  if (!R.feasible.length) return;
  const derin = $('#tuDerin'), dugme = () => { const n = G.isaretli.size; derin.textContent = n ? TF('ui.tu.derinN', { n }) : T('ui.tu.derin'); derin.disabled = !n || G.mesgul; };
  const sec = (id, odak) => { G.secili = id; grafik(); ayrinti(); tablo(); if (odak) { const e = $$('.nokta', kap).find(g => g.dataset.id === id); if (e) e.focus(); } };
  const grafik = () => ciz($('#tuGraf'), R, G.secili, sec);
  function ayrinti() {
    const p = R.feasible.find(x => x.id === G.secili), t = p.metrics, a = A.mimari(p.architecture), sogut = t.cooling || {};
    $('#tuAyr').innerHTML = `<h3>${A.isaret(a.sinif)}${esc(a.itici)}</h3><p class="acikla">${esc(a.duzen)}</p>
<dl class="tdl buyuk">${satir(T('ui.tu.t.dolu'), nf(t.loaded_mass_kg, 1))}${satir(T('ui.tu.t.isp'), nf(t.isp_s, 1), iyimser(p) ? T('ui.tu.iyimser') : '', true)}</dl>
<button type="button" class="dug ana" id="tuAc">${esc(T('ui.tu.ac'))}</button><p class="acikla" id="tuAcNot">${esc(T('ui.tu.acNot'))}</p>
<h4>${esc(T('ui.tu.degiskenler'))}</h4><dl class="tdl">${Object.entries(p.variables).sort((x, y) => degSira(x[0]) - degSira(y[0])).map(([k, v]) => satir(A.degisken(k), say(v) ? nf(v, DEG_BASAMAK[k] === undefined ? 2 : DEG_BASAMAK[k]) : esc(window.I18N.has('ui.tu.y.' + v) ? T('ui.tu.y.' + v) : v))).join('')}${say(sogut.wall_temperature_k) ? satir(T('ui.tu.cidar'), nf(sogut.wall_temperature_k, 0) + ' K', say(sogut.allowable_k) ? TF('ui.tu.izin', { k: nf(sogut.allowable_k, 0) }) : '') : ''}${say(t.liftoff_mass_kg) ? satir(T('ui.tu.kalkis'), nf(t.liftoff_mass_kg, 1) + ' kg') + satir(T('ui.tu.apoje'), nf(t.apogee_m, 0) + ' m') : ''}</dl>
<h4>${esc(T('ui.tu.kutle'))}</h4><dl class="tdl">${t.mass_items.map(k => satir(A.kutle(k.key), nf(k.mass_kg, 2) + ' kg')).join('')}${satir(T(t.mass_items.some(k => k.key === 'reserve_propellant') ? 'ui.tu.iticiYedeksiz' : 'ui.tu.itici'), nf(t.loaded_mass_kg - t.mass_items.reduce((s, k) => s + k.mass_kg, 0), 2) + ' kg')}<div class="top"><dt>${esc(T('ui.tu.toplam'))}</dt><dd>${nf(t.loaded_mass_kg, 2)} kg</dd></div></dl>
<p class="acikla" data-kutle="${esc(t.mass_source || '')}">${esc(T(!kestirim(t) ? (p.motor_class === 'solid' ? 'ui.tu.kutleCizilen' : 'ui.tu.kutleCizilenTank') : p.motor_class === 'liquid' ? 'ui.tu.kutleKestirimSivi' : 'ui.tu.kutleKestirim'))}</p>
${t.mass_not_included.length ? `<p class="acikla">${esc(TF('ui.tu.tartilmayan', { l: [...new Set(t.mass_not_included.map(k => A.kutle(k.key)))].join(', ') }))}</p>` : ''}
${t.mass_not_included.some(k => EKSIK_PARCA.includes(k.key)) ? `<p class="acikla" data-eksik="1">${esc(T('ui.tu.eksikKutle'))}</p>` : ''}
${t.engine_mass_cross_check && say(t.engine_mass_cross_check.dry_mass_kg) ? `<p class="acikla">${esc(TF('ui.tu.kiyasKutle', { k: nf(t.engine_mass_cross_check.dry_mass_kg, 0) }) + (say((t.engine_mass_cross_check.relation || {}).dry_mass_kg) ? ' ' + TF('ui.tu.kiyasBaginti', { b: nf(t.engine_mass_cross_check.relation.dry_mass_kg, 0), a: nf(t.engine_mass_cross_check.relation.low_kg, 0), u: nf(t.engine_mass_cross_check.relation.high_kg, 0) }) : ''))}</p>` : ''}
<p class="acikla">${esc(TF('ui.tu.kisitGecti', { n: p.constraints.length }))}${p.engine_warnings.length ? ' ' + esc(T('ui.tu.uyarilar')) : ''}${p.ambient_note ? ' ' + esc(T('ui.tu.ortamNotu')) : ''}</p>`;
    $('#tuAc').onclick = () => h.ac(p);
  }
  function tablo() {
    const s = R.feasible.find(x => x.id === G.secili);
    $('#tuTab').innerHTML = R.comparison.map(k => { const p = enHafif(R, k.architecture)[0], a = A.mimari(k.architecture), t = p.metrics; return `<tr data-k="${esc(k.architecture)}"${s && s.architecture === k.architecture ? ' class="secili"' : ''}><td><input type="checkbox" aria-label="${esc(TF('ui.tu.derinSec', { ad: a.itici + ', ' + a.duzen }))}"${G.isaretli.has(k.architecture) ? ' checked' : ''}></td><td><button type="button" class="tad">${A.isaret(a.sinif)}<span>${esc(a.itici)}<small>${esc(a.duzen)}</small>${iyimser(p) ? `<small class="uy">${esc(T('ui.tu.iyimser'))}</small>` : ''}</span></button></td><td>${nf(k.feasible_count)}</td><td>${nf(t.loaded_mass_kg, 1)}${kestirim(t) ? `<small style="display:block;font-size:12px;color:var(--kul)">${esc(T('ui.tu.kestirim'))}</small>` : ''}</td><td>${nf(t.dry_mass_kg, 1)}</td><td>${nf(t.isp_s, 1)}</td><td>${nf(t.length_m, 2)}</td><td>${nf(t.outer_diameter_m * 1000, 0)}</td><td>${nf(t.complexity)}</td></tr>`; }).join('');
    $$('#tuTab tr').forEach(r => { const k = r.dataset.k, i = $('input', r); $('.tad', r).onclick = () => sec(enHafif(R, k)[0].id); i.onchange = () => { if (i.checked && G.isaretli.size >= G.enCok) i.checked = false; G.isaretli[i.checked ? 'add' : 'delete'](k); dugme(); }; }); dugme();
  }
  derin.onclick = () => h.derin([...G.isaretli]);
  if (!R.feasible.some(p => p.id === G.secili)) G.secili = (R.pareto.length ? [...R.pareto] : [...R.feasible]).sort((a, b) => a.metrics.loaded_mass_kg - b.metrics.loaded_mass_kg)[0].id;
  ayrinti(); tablo(); let w = 0, y = 0; new ResizeObserver(() => { const g = $('#tuGraf'); if (!g || g.clientWidth === w && g.clientHeight === y) return; w = g.clientWidth; y = g.clientHeight; grafik(); }).observe($('#tuGraf'));
}

/* Motorun ret metni. Sınır ve boyutlandırma retleri ekranın dilinde kurulur;
   ötekiler sunucunun cümlesidir (sözlükte karşılığı varsa çevrilir). */
export function retMetni(n) {
  const t = String(n).replace(/^engine\.refused:\s*/, ''), d = v => nfs(+v);
  let q = t.match(/^the (\w+) motor page accepts (\w+) between ([-\d.e+]+) and ([-\d.e+]+) ?(.*?), this design needs ([-\d.e+]+)$/);
  if (q) { const a = 'ui.tu.a.' + q[2], b = q[5] ? ' ' + q[5] : ''; const ad = window.I18N.has(a) ? T(a) : q[2]; return TF('ui.tu.ret.sinir', { a: ad.charAt(0).toLocaleUpperCase(window.I18N.lang) + ad.slice(1), lo: d(q[3]), hi: d(q[4]) + b, v: d(q[6]) + b }); }
  q = t.match(/^no grain of this family meets .*outer diameter ([\d.]+) mm, length ([\d.]+) mm\)$/);
  if (q) return T('ui.tu.ret.tane');
  q = t.match(/the initial port flow area ([\d.]+) mm\^2 .*? is not larger than the throat area ([\d.]+) mm\^2/);
  if (q) return TF('ui.tu.ret.port', { p: d(q[1]), b: d(q[2]) });
  return SRV(t.replace(/^[A-Z]\w+: /, ''));   /* istisna adı kullanıcıya bir şey söylemez */
}
function retler(R) {
  const g = {}; R.excluded.forEach(x => new Set(x.reasons.filter(n => n.startsWith('engine.refused:')).map(retMetni)).forEach(n => { g[n] = (g[n] || 0) + 1; }));
  /* sayıları farklı aynı cümle tek satırdır: ilk örneği yazılır */
  const k = {}; Object.entries(g).forEach(([n, s]) => { const a = n.replace(/[\d.,]+/g, '#'); (k[a] = k[a] || { n, s: 0 }).s += s; });
  const l = Object.values(k).sort((a, b) => b.s - a.s || (a.n < b.n ? -1 : 1)); if (!l.length) return '';
  return `<h4>${esc(T('ui.tu.retBas'))}</h4><ul class="tlis" id="tuRetler">${l.slice(0, 6).map(x => `<li><b>${esc(TF('ui.tu.retSay', { n: nf(x.s) }))}</b><span>${esc(x.n)}</span></li>`).join('')}</ul>`;
}

/* Neden elendi: kısıt başına nokta sayısı + uygun tasarımı çıkmayan mimariler */
function elenen(R) {
  const e = Object.entries(R.excluded_summary).sort((a, b) => b[1] - a[1]), en = Math.max(1, ...e.map(x => x[1])), var_ = new Set(R.feasible.map(p => p.architecture)), g = {};
  R.excluded.forEach(x => { if (var_.has(x.architecture)) return; const o = g[x.architecture] = g[x.architecture] || {}; new Set(x.reasons.map(n => n.split(':')[0])).forEach(n => { o[n] = (o[n] || 0) + 1; }); });
  const yok = Object.entries(g).sort((a, b) => a[0] < b[0] ? -1 : 1);
  return `<section class="kart"><h3>${esc(T('ui.tu.elendiBas'))}</h3><p class="acikla">${esc(T('ui.tu.elendiNot'))}</p>${e.length ? `<div class="tcub">${e.map(([k, v]) => `<span>${esc(A.kisit(k))}</span><span><i style="width:${(100 * v / en).toFixed(1)}%"></i></span><span>${nf(v)}</span>`).join('')}</div>` : `<p class="acikla">${esc(T('ui.tu.yok'))}</p>`}
${retler(R)}
${yok.length ? `<h4>${esc(T('ui.tu.cikmayan'))}</h4><ul class="tlis">${yok.map(([k, o]) => { const a = A.mimari(k); return `<li><b>${esc(a.itici)}, ${esc(a.duzen)}</b><span>${esc(Object.entries(o).sort((x, y) => y[1] - x[1]).slice(0, 3).map(([n, s]) => `${A.kisit(n)} (${nf(s)})`).join(', '))}</span></li>`; }).join('')}</ul>` : ''}</section>`;
}
function puansiz(R) {
  const g = {}; R.architectures_not_scored.forEach(x => { const a = A.mimari(x.architecture), n = x.reasons[0].split(':')[0], k = n === 'grain.strain' ? a.duzen : a.itici; (g[k + '|' + n] = g[k + '|' + n] || { k, n, s: 0 }).s++; }); const l = Object.values(g);
  return `<section class="kart"><h3>${esc(T('ui.tu.puansiz'))}</h3><p class="acikla">${esc(T('ui.tu.puansizNot'))}</p>${l.length ? `<ul class="tlis">${l.map(x => `<li><b>${esc(x.k)}</b><span>${esc(A.kisit(x.n))}, ${esc(TF('ui.tu.mimariSay', { n: x.s }))}</span></li>`).join('')}</ul>` : `<p class="acikla">${esc(T('ui.tu.yok'))}</p>`}
${R.not_enumerated.length ? `<h4>${esc(T('ui.tu.kapsamDisi'))}</h4><ul class="tlis">${R.not_enumerated.map(x => `<li><b>${esc(A.SINIF(x.motor_class))}</b><span>${esc(T('ui.tu.dis.' + x.motor_class))}</span></li>`).join('')}</ul>` : ''}</section>`;
}
