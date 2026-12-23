/* Belge ekranlarının girişi: <html data-belge> hangi ekranın kurulacağını söyler. */
const MODUL = { formuller: './formuller.js', kilavuz: './kilavuz.js', surum: './surum.js', ayarlar: './ayarlar.js' };
const { kur } = await import(MODUL[document.documentElement.dataset.belge]);
await kur();
document.documentElement.dataset.hazir = '1';
