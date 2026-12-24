/* Bir sayfa parçasındaki bütün sayılı metinler: [{y, b, a, m}]
   y: bulunduğu öğe türü, b: en yakın başlık, a: ad (dt, satır | sütun başlığı,
   alan etiketi), m: metin. Gizli öğe okunmaz; sayı üretilmez, yalnız okunur. */
root => {
  const out = [], sayili = /\d/;
  const gorunur = e => { for (let q = e; q && q !== document; q = q.parentNode) { if (q.nodeType === 1 && (q.hidden || q.matches('template,script,style,.gizli'))) return false; if (q.nodeName === 'DETAILS' && !q.open && !(e.closest('summary') && e.closest('summary').parentNode === q)) continue; } return true; };
  const yazi = e => { const p = []; (function g(n) { if (n.nodeType === 3) { const t = n.nodeValue.replace(/[ \t\r\n]+/g, ' ').trim(); if (t) p.push(t); } else if (n.nodeType === 1 && n.nodeName.toLowerCase() !== 'svg' && !n.hidden && !n.matches('script,style')) n.childNodes.forEach(g); })(e); return p.join(' '); };
  const baslik = e => { for (let q = e; q && q !== root.parentNode; q = q.parentNode) { let s = q; while ((s = s.previousElementSibling)) { const h = s.matches && (s.matches('h1,h2,h3,summary,figcaption') ? s : s.querySelector(':scope>h2,:scope>h3,:scope>div>h2')); if (h) return yazi(h); } } return ''; };
  const ekle = (y, e, a, m) => { if (m && sayili.test(m)) out.push({ y, b: baslik(e), a: a || '', m }); };
  const gez = e => {
    if (e.nodeType !== 1 || e.hidden) return; const n = e.nodeName.toLowerCase();
    if (e.matches('script,style,template,#form .ipucu')) return;
    if (n === 'dl') { let ad = ''; e.querySelectorAll('dt,dd').forEach(q => { if (!gorunur(q)) return; if (q.nodeName === 'DT') { ad = yazi(q); return; } const sm = [...q.children].filter(c => c.nodeName === 'SMALL' || c.classList.contains('huk')); let t = yazi(q); if (q.classList.contains('alt')) ekle('alt', q, ad, t); else { sm.forEach(c => { const k = yazi(c); if (/\d/.test(k)) { ekle('alt', q, ad, k); t = t.replace(k, ' ').trim(); } }); ekle('dl', q, ad, t); } }); return; }
    if (n === 'table') { const bas = [...e.querySelectorAll('thead tr:last-child th, thead tr:last-child td')].map(yazi); e.querySelectorAll('tbody tr, :scope>tr').forEach(r => { if (!gorunur(r)) return; const h = [...r.children].map(yazi); h.forEach((m, i) => { if (i) ekle('tablo', r, [h[0], bas[i]].filter(Boolean).join(' | '), m); else ekle('tablo', r, bas[0] || '', m); }); }); return; }
    if (n === 'svg') { e.querySelectorAll('text').forEach(t => { const m = (t.textContent || '').replace(/[ \t\r\n]+/g, ' ').trim(); if (sayili.test(m)) out.push({ y: 'cizim', b: baslik(e), a: t.previousElementSibling && t.previousElementSibling.nodeName === 'text' ? t.previousElementSibling.textContent : '', m }); }); return; }
    if (n === 'select') return;
    if (n === 'input') { if (e.type === 'number' || e.type === 'text') { const l = e.id && root.querySelector(`label[for="${CSS.escape(e.id)}"]`); ekle('girdi', e, (l ? yazi(l) : '') + ' #' + e.id, String(e.value)); } return; }
    const kendi = [...e.childNodes].some(q => q.nodeType === 3 && q.nodeValue.trim());
    if (kendi || e.matches('h1,h2,h3,p,li:not(:has(ul,dl,table)),output,.oku,figcaption')) { ekle(n, e, e.getAttribute('aria-label') || '', yazi(e)); e.querySelectorAll('svg').forEach(gez); return; }
    [...e.children].forEach(gez);
  };
  /* emniyet işaretleri: onay (yeşil), uyarı (sarı), kötü, bilgi. Ad: en yakın dt ya da bölüm başlığı */
  const isaret = e => { const t = e.getAttribute('data-ton') || e.getAttribute('data-durum'), h = e.innerHTML; return t ? { iyi: 'tamam', tamam: 'tamam', kotu: 'kotu', uyari: 'uyari', bilgi: 'bilgi', yok: 'bilgi' }[t] || t : /7fdda0/.test(h) ? 'tamam' : /ff7a6b/.test(h) ? 'kotu' : /dfe95f/.test(h) ? 'uyari' : /aeb0b5/.test(h) ? 'bilgi' : ''; };
  root.querySelectorAll('.huk,.hkm,.hks,.hukum,.an-bas i[data-ton],header [data-ton]').forEach(e => { if (!gorunur(e)) return; const i = isaret(e), d = e.closest('dl>div'), a = d && d.querySelector('dt'); if (i) out.push({ y: 'hukum', b: baslik(e), a: a ? yazi(a) : yazi(e.closest('header') || e).slice(0, 160), m: i }); });
  gez(root); return out;
}
