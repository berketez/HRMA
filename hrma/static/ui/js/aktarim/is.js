/* Bir dışa aktarma işinin yaşamı: istek → denetim → dosya.
   İlerleme yüzdesi yoktur (sunucu yayımlamaz); ekrana yalnız geçen süre yazılır.
   Beklenen türde olmayan ya da boş yanıt dosya diye verilmez. */
import { T, TF, SRV } from '../cekirdek.js';

const IMZA = { 'application/pdf': '%PDF-', 'application/zip': 'PK', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'PK' };
/* çizim motoru (kaleido) bir kez zaman aşımına uğrarsa sunucu yeniden açılana dek çizemez: yeniden denemek işe yaramaz, bunu söyle */
const cizimDurdu = m => /chart renderer \(kaleido\) unavailable/.test(m);
export const neden = m => cizimDurdu(m) ? T('ui.ak.cizimMotoru') : String(SRV(m));
const retMetni = (g, durum) => g && (g.status === 'renderer_unavailable' || cizimDurdu(String(g.error || ''))) ? T('ui.ak.cizimMotoru') : window.HRMAReject && window.HRMAReject.metni ? String(window.HRMAReject.metni(g, durum)).replace(/^\[[^\]]+\]\s+(?=\S)/, '') :   /* baştaki köşeli ayraç sunucunun İngilizce durum kodudur; gerekçe arkasındadır */
  String((g && (g.message || g.error)) || 'HTTP ' + durum);

/* Kayıtlı projede inen dosya projenin adıyla başlar. Adsız motorda uçların kendi adı, kullanıcının verdiği motor adında o ad kalır. */
const VARSAYILAN = /^(HRMA[_-](LIQUID|SOLID|Motor|001)|liquid_engine|liquid_motor|solid_motor)(?=[._-])/i;
export function projeAdi(ad) {
  const p = new URLSearchParams(location.search).get('project'), d = p ? p.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ı/g, 'i').replace(/[^\w-]+/g, '_').replace(/^_+|_+$/g, '') : ''; if (!d) return ad;
  return VARSAYILAN.test(ad) ? ad.replace(VARSAYILAN, d) : /^propellant_tanks/.test(ad) ? d + '_' + ad : ad;
}
export function kaydet(blob, ad) {
  const u = URL.createObjectURL(blob), a = document.createElement('a'); a.href = u; a.download = ad;
  a.addEventListener('click', e => e.stopPropagation());      /* çekirdek, menü dışındaki tıklamada açık menüyü kapatır */
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 30000);
}

/* Tam pakette üretilemeyen parça MANIFEST.txt'de "[FAILED]" satırıdır; sunucu
   paketi yine 200 ile verir. O satırlar burada okunur ki eksik paket "indirildi"
   diye geçmesin. Dönüş: [[parça, neden], …]; liste okunamadıysa null. */
export async function paketEksikleri(blob) {
  const b = new Uint8Array(await blob.arrayBuffer()), v = new DataView(b.buffer), oku = (i, n) => new TextDecoder().decode(b.subarray(i, i + n)); let e = b.length - 22; while (e >= 0 && v.getUint32(e, true) !== 0x06054b50) e--; if (e < 0) return null;
  for (let i = v.getUint32(e + 16, true), n = v.getUint16(e + 10, true); n--;) {
    const ad = v.getUint16(i + 28, true); if (oku(i + 46, ad) === 'MANIFEST.txt') {
      const y = v.getUint32(i + 42, true), k = y + 30 + v.getUint16(y + 26, true) + v.getUint16(y + 28, true), ham = b.subarray(k, k + v.getUint32(i + 20, true));
      const m = v.getUint16(i + 10, true) ? await new Response(new Blob([ham]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).text() : new TextDecoder().decode(ham);
      return m.split('\n').map(l => /^\[FAILED\]\s+(.+?): (.*)$/.exec(l)).filter(Boolean).map(l => [l[1], l[2]]);
    }
    i += 46 + ad + v.getUint16(i + 30, true) + v.getUint16(i + 32, true);
  }
  return null;
}

/* istek: govde.js kaydı. Dönüş: { ad, boyut, ek } ya da Error (message: ekrana yazılacak neden) */
export async function dosyaIste(q, isaret) {
  let r; try { r = await fetch(q.uc, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(q.govde), signal: isaret }); } catch (e) { if (isaret.aborted) throw e; throw new Error(TF('ui.ak.baglanti', { neden: e.message })); }
  const tur = r.headers.get('content-type') || '';
  if (!r.ok) { let g = null; try { g = JSON.parse(await r.text()); } catch (e) { if (isaret.aborted) throw e; } throw new Error(retMetni(g, r.status)); }
  if (q.icerik) {                       /* .eng metni JSON içinde gelir */
    let g = null; try { g = JSON.parse(await r.text()); } catch (e) { if (isaret.aborted) throw e; }
    const m = g && g.status === 'success' ? g[q.icerik] : null; if (typeof m !== 'string' || !m) throw new Error(g ? retMetni(g, r.status) : T('ui.ak.icerikYok'));
    const b = new Blob([m], { type: 'text/plain' }), ad = projeAdi(g[q.adAlani] || q.ad); kaydet(b, ad); return { ad, boyut: b.size, ek: g };
  }
  const b = await r.blob(), z = IMZA[q.mime], bas = z ? new TextDecoder('latin1').decode(await b.slice(0, z.length).arrayBuffer()) : '';
  if (!b.size || !tur.includes(q.mime) || (z && bas !== z)) throw new Error(TF('ui.ak.beklenmeyen', { tur: tur.split(';')[0] || '–' }));
  const eksik = q.manifest ? await paketEksikleri(b).catch(() => null) : []; const ad = projeAdi(q.ad); kaydet(b, ad); return { ad, boyut: b.size, eksik };
}
