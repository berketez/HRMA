/* Grafik PDF'ine giden çizimler: yanıtın kendi figürleri (plots.*).
   Teknik ve tam raporun grafiklerini sunucu kurar (chart_source: 'server',
   hrma/export/report_charts.py); eski motor sayfası artık açılmaz. */

/* yanıttaki figürler: [anahtar, figür JSON metni]; çözülemeyen figür listeye girmez */
export function sonucGrafikleri(y) {
  return Object.entries((y && y.plots) || {}).filter(([, v]) => { if (typeof v !== 'string' || !v) return false; try { const f = JSON.parse(v); return Array.isArray(f.data) && f.data.length > 0; } catch (e) { return false; } });
}
