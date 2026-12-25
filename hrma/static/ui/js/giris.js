/* Sayfanın giriş noktası: <html data-ekran> hangi ekranın kurulacağını söyler. */
const cad = await (await fetch('/static/ui/veri/ornek_cad.json')).json();
for (const k of ['hibrit', 'kati', 'sivi']) cad[k].tur = k;
{ const n = cad.sivi.parcalar.find(p => p.name === 'nozzle_housing').geometry.profile_rz_mm; cad.arma = n.slice(0, n.length / 2); }
if (document.documentElement.dataset.ekran === 'sivi') (await import('./sivi.js')).kur(JSON.parse(document.getElementById('formSemasi').textContent), cad.arma);
else (await import('./acilis.js')).kur(cad);
