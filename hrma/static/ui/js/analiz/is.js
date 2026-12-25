/* Uzun hesabın iş yolu (/api/analysis-jobs): başlat, gerçek sayacı izle,
   durdur, sonucu al. Sonuç gövdesi eski ucun yanıtıyla aynıdır.
   Sayaç çözücünün kendi yinelemesidir; toplamı bilinmeyen işte yüzde yoktur. */
import { T, TF, nf, say } from '../cekirdek.js';
import { Durduruldu, gonder } from './kosu.js';
import { ustel } from './bicim.js';
const UC = '/api/analysis-jobs', ARALIK_MS = 400, KOPMA = 5;
export const kimlik = k => { const y = (k && k.sonuc) || {}; return y.identity || (y.motor && y.motor.identity) || null; };
/* iş sonuç vermeden bitti: neden, süre sınırında ise sınırın kendisi, kaldığı adım ve ne yapılabileceği */
export function bitisMetni(d) {
  const m = T('ui.az.is.bitis.' + d.state, d.message || d.state); if (d.state !== 'timed_out' || !say(d.time_limit_s)) return m; const p = d.progress || {}, dk = nf(d.time_limit_s / 60);
  return m + ' ' + (say(p.done) && say(p.total) && p.total > 0 ? TF('ui.az.is.sinirAdim', { m: dk, n: nf(p.done), t: nf(p.total) }) : TF('ui.az.is.sinir', { m: dk })) + ' ' + T('ui.az.is.sinirNe');
}
/* sayaç satırı → ekran cümlesi */
function anlat(p, h) {
  const d = p.detail || {}, k = { n: nf(p.done), k: say(d.residual) ? ustel(d.residual) : '–', h: say(d.target) ? ustel(d.target) : '–', b: nf(d.unknowns), m: nf(d.march), t: nf(p.total), c: nf(d.drawable) };
  if (say(p.done) && say(p.total)) { h.ilerle(p.done, p.total, TF('ui.az.is.' + p.stage, k)); return; }
  h.ilerle(0, 0, say(p.done) ? TF('ui.az.is.' + p.stage, k) : T('ui.az.is.' + p.stage, p.stage));
}
const al = async (yol, sinyal, kip) => { const r = await fetch(yol, { method: kip || 'GET', headers: kip ? { 'Content-Type': 'application/json' } : {}, body: kip ? '{}' : undefined, signal: sinyal }); return { r, y: await r.json() }; };
export const isKos = (tur, govde, h, motor) => isYurut(UC, `{"kind":${JSON.stringify(tur)},"request":${JSON.stringify(govde)},"source_identity":${JSON.stringify(motor ? kimlik(motor) : null)}}`, h);
/* Aynı iş biçimini kullanan her uç (parametrik tarama: /api/parametric-sweeps) */
export async function isYurut(uc, metin, h) {
  const b = await gonder(uc, null, h.sinyal, { sinir: 0, metin }); if (b.kod !== 202) return { ok: false, kod: b.kod, y: b.y };
  const a = b.y, kes = () => fetch(a.cancel_url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', keepalive: true }); h.is(a.cancel_url); h.iptal(kes);
  /* motor değişti ya da ekran sıfırlandı: sunucudaki süreç de ölür */
  h.sinyal.addEventListener('abort', () => { kes().catch(() => {}); }, { once: true });
  let kopuk = 0, durum;
  for (;;) {
    await new Promise(t => setTimeout(t, ARALIK_MS)); if (h.sinyal.aborted) throw new Durduruldu();
    try { const { r, y } = await al(a.poll_url, h.sinyal); if (r.status === 404) throw new Error(T('ui.az.is.kayip')); durum = y; kopuk = 0; }
    catch (e) { if (h.sinyal.aborted) throw new Durduruldu(); if (!(e instanceof TypeError) || ++kopuk >= KOPMA) throw e instanceof TypeError ? new Error(TF('ui.baglantiYok', { neden: e.message })) : e; continue; }
    if (durum.progress) anlat(durum.progress, h); if (durum.state !== 'running') break;
  }
  if (durum.state === 'cancelled') throw new Durduruldu(T('ui.az.is.durduruldu'));
  if (durum.state !== 'done') throw new Error(bitisMetni(durum));
  const s = await gonder2(a.result_url, h.sinyal); return Object.assign(s, { is: a, kaynak: durum.source_identity });
}
async function gonder2(yol, sinyal) { const r = await fetch(yol, { signal: sinyal }), ham = await r.text(); let y; try { y = JSON.parse(ham); } catch (e) { throw new Error(TF('ui.az.yanitBozuk', { kod: r.status })); } return { ok: r.ok, kod: r.status, y }; }
export async function alanAl(yol, sinyal) { const r = await fetch(yol, { signal: sinyal }); if (!r.ok) throw new Error(TF('ui.az.yanitBozuk', { kod: r.status })); return r.arrayBuffer(); }
/* Türev sonuç bu motorun mu? '' = evet; değilse ekranda yazılacak neden */
export function bagla(kaynak, motor) { const m = kimlik(motor); return !m ? T('ui.az.kim.motorYok') : !kaynak ? T('ui.az.kim.sonucYok') : kaynak.result_id !== m.result_id ? T('ui.az.kim.baska') : ''; }
