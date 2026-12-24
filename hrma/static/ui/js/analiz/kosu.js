/* Bir analizin koşusu: istek, ölçülen geçen süre, iptal, sonuç ya da neden.
   Süre ölçülür; uç ilerleme yayımlamıyorsa yüzde gösterilmez. */
import { TF, SRV } from '../cekirdek.js';
const SINIR_MS = window.HRMA_ISTEK_ZAMAN_ASIMI_MS;   /* fea_panel.js: tek kaynak */
export class Durduruldu extends Error {}
export async function gonder(uc, govde, sinyal, { sinir = SINIR_MS, metin } = {}) {
  let r; const z = sinir ? AbortSignal.timeout(sinir) : null;
  try { r = await fetch(uc, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: metin || JSON.stringify(govde), signal: z ? AbortSignal.any([sinyal, z]) : sinyal }); const ham = await r.text(); let y = null; try { y = JSON.parse(ham); } catch (e) { y = null; } if (sinyal.aborted) throw new Durduruldu(); if (!y || typeof y !== 'object') throw new Error(TF('ui.az.yanitBozuk', { kod: r.status })); return { ok: r.ok, kod: r.status, y }; }
  catch (e) { if (sinyal.aborted) throw new Durduruldu(); if (z && z.aborted) throw new Error(TF('ui.az.sureAsildi', { s: Math.round(sinir / 1000) })); if (e instanceof TypeError) throw new Error(TF('ui.baglantiYok', { neden: e.message })); throw e; }
}
/* Ret metni: eski sayfanın okuyucusu (reject_body.js) */
export function retMetni(y, kod) {
  if (y && y.error === 'analysis_jobs_busy') return TF('ui.az.is.dolu', { n: y.max_running });
  const g = Object.assign({}, y); ['message', 'error', 'detail'].forEach(k => { if (typeof g[k] === 'string') g[k] = SRV(g[k]); });
  if (typeof g.detail === 'string' && g.detail) return g.detail;
  return String(window.HRMAReject && window.HRMAReject.metni ? window.HRMAReject.metni(g, kod) : g.message || g.error || 'HTTP ' + kod);
}
