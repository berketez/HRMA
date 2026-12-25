"""V310/G2: çevrim şeması Turbopompa kartında, gerçek tarayıcıda.

Ölçütler: ``docs/scofield/raw/OH/V310/son-sivi-cevrim/OLCUT.md`` (C1–C3, F1).
Motor yanıtları ürünün hesap ucundan gelir. Geometri çizilen SVG'den okunur:
hat kutudan geçmez, iki hat kesişmez, yazı yazıya ya da kutuya binmez.
"""
import json
import urllib.request

import pytest

from tests.ui.test_ui_analiz_ekran import SABIR_S, _hazir

ORTAK = dict(cooling_type='regenerative', chamber_material='cucrzr',
             safety_factor=2.0)
RP1 = dict(ORTAK, fuel_type='rp1', oxidizer_type='lox', thrust=25000,
           chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
           injector_type='unlike_impinging')
SURUCU = dict(electric_motor_efficiency=98, electric_inverter_efficiency=95,
              electric_motor_power_density=5.3,
              electric_inverter_power_density=60,
              electric_pump_power_density=20, battery_specific_energy=198,
              battery_specific_power=6.95, battery_pack_factor=1.1)
MOTOR = {
    'pressure_fed': dict(RP1, engine_cycle='pressure_fed', feed_pressure=75),
    'gas_generator': dict(RP1, engine_cycle='gas_generator'),
    'electric_pump': dict(RP1, engine_cycle='electric_pump',
                          max_burn_duration=30, **SURUCU),
    # LE-9 (JAXA/MHI): yayımlanmış motor, girdiler
    # tests/test_v310_cevrim_motora_bagli.py'dekiyle aynı. (100 kN / 36 bar'lık
    # uydurma motor 24 Ara'da reddedildi: ceket düşümü marşın kendi
    # toleransıyla sıçrıyor, debi döngüsü kapanmıyor.)
    'expander_bleed': dict(
        ORTAK, fuel_type='lh2', oxidizer_type='lox', thrust=1471000,
        chamber_pressure=100, mixture_ratio=7.184, nozzle_expansion_ratio=37,
        max_burn_duration=300, injector_type='coaxial',
        engine_cycle='expander_bleed', design_ambient_mode='vacuum',
        characteristic_length=1.6, bleed_turbine_arrangement='series',
        bleed_coolant_branch='bleed', bleed_turbine_inlet_temp=443,
        bleed_turbine_inlet_pressure=83, bleed_turbine_efficiency=65,
        turbine_expansion_ratio=8.5, oxidizer_turbine_expansion_ratio=2.5,
        oxidizer_turbine_efficiency=71, oxidizer_pump_discharge_pressure=179,
        fuel_pump_discharge_pressure=191),
    'full_flow_staged_combustion': dict(
        ORTAK, fuel_type='methane', oxidizer_type='lox', thrust=500000,
        chamber_pressure=150, mixture_ratio=3.4, nozzle_expansion_ratio=30,
        injector_type='coaxial', engine_cycle='full_flow_staged'),
}

GEOMETRI = """() => { const s = document.querySelector('.cs-svg');
 if (!s) return [['şema yok']];
 const o = s.getBoundingClientRect(), f = s.viewBox.baseVal, h = [],
  X = x => o.left + x * o.width / f.width,
  Y = y => o.top + y * o.height / f.height,
  k = [...s.querySelectorAll('[data-dugum]')].map(g => { const r =
   g.querySelector('rect').getBoundingClientRect();
   return [g.dataset.dugum, r.left, r.top, r.right, r.bottom]; }), par = [];
 s.querySelectorAll('[data-nokta]').forEach(g => { const p =
  g.dataset.nokta.split(' ').map(q => q.split(',').map(Number));
  for (let i = 1; i < p.length; i++) par.push([g.dataset.kenar,
   X(p[i-1][0]), Y(p[i-1][1]), X(p[i][0]), Y(p[i][1])]); });
 par.forEach(([e, a, b, c, d]) => k.forEach(([n, l, t, r, u]) => {
  if (Math.max(a, c) > l + 1 && Math.min(a, c) < r - 1
   && Math.max(b, d) > t + 1 && Math.min(b, d) < u - 1)
   h.push(['hat kutudan geçiyor', e, n]); }));
 for (let i = 0; i < par.length; i++) for (let j = i + 1; j < par.length; j++) {
  const a = par[i], b = par[j]; if (a[0] === b[0]) continue;
  if (a[0].split('>')[0] === b[0].split('>')[0]
   && Math.abs(a[1] - b[1]) < 1 && Math.abs(a[2] - b[2]) < 1) continue;
  const ay = Math.abs(a[2] - a[4]) < .01, by = Math.abs(b[2] - b[4]) < .01;
  const ort = (p, q, r, t) => Math.min(Math.max(p, q), Math.max(r, t))
   - Math.max(Math.min(p, q), Math.min(r, t));
  if (ay === by) { if (ay ? Math.abs(a[2] - b[2]) < 1
    && ort(a[1], a[3], b[1], b[3]) > 1 : Math.abs(a[1] - b[1]) < 1
    && ort(a[2], a[4], b[2], b[4]) > 1) h.push(['üst üste', a[0], b[0]]);
   continue; }
  const y = ay ? a : b, d = ay ? b : a;
  if (d[1] > Math.min(y[1], y[3]) + .5 && d[1] < Math.max(y[1], y[3]) - .5
   && y[2] > Math.min(d[2], d[4]) + .5 && y[2] < Math.max(d[2], d[4]) - .5)
   h.push(['kesişiyor', a[0], b[0]]); }
 const t = [...s.querySelectorAll('text')].map(e => { const r =
  e.getBoundingClientRect(); return [e.textContent, r.left, r.top + 2,
  r.right, r.bottom - 2, parseFloat(getComputedStyle(e).fontSize)]; });
 t.forEach((a, i) => { if (a[5] < 12) h.push(['küçük yazı', a[0], a[5]]);
  t.slice(i + 1).forEach(b => { if (Math.min(a[3], b[3]) - Math.max(a[1], b[1])
   > .5 && Math.min(a[4], b[4]) - Math.max(a[2], b[2]) > .5)
   h.push(['yazı yazıya biniyor', a[0], b[0]]); }); });
 s.querySelectorAll('[data-dugum]').forEach(g => { const r =
  g.querySelector('rect').getBoundingClientRect();
  g.querySelectorAll('text').forEach(e => { const q =
   e.getBoundingClientRect(); if (q.right > r.right - 3 || q.left < r.left + 3)
   h.push(['yazı kutudan taşıyor', e.textContent]); }); });
 s.querySelectorAll('.cs-e').forEach(e => { const q =
  e.getBoundingClientRect(); k.forEach(([n, l, y, r, b]) => {
   if (Math.min(q.right, r) - Math.max(q.left, l) > 1
    && Math.min(q.bottom - 2, b) - Math.max(q.top + 2, y) > 1)
    h.push(['etiket kutuya biniyor', e.textContent, n]); }); });
 return h; }"""
BITTI = ("['tamam','hata','bos'].includes("
         "HRMAAnaliz.durum('turbopompa').hal)")


@pytest.fixture(scope='module')
def yanit(tarayici):
    _, taban = tarayici
    kayit = {}

    def al(ad):
        if ad not in kayit:
            r = urllib.request.Request(
                taban + '/calculate_liquid', json.dumps(MOTOR[ad]).encode(),
                {'Content-Type': 'application/json'})
            with urllib.request.urlopen(r, timeout=SABIR_S) as y:
                kayit[ad] = json.loads(y.read())
        return kayit[ad]
    return al


def _kart(tarayici, sonuc, dil, w):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': 900})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(taban + '/yeni/analiz#turbopompa')
    _hazir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', {
        'tur': 'liquid', 'ad': 'Sınama', 'govde': {}, 'zaman': 1.7e12,
        'sonuc': sonuc})
    s.click('[data-kos]')
    s.wait_for_function(BITTI, timeout=SABIR_S * 1000)
    assert s.evaluate("HRMAAnaliz.durum('turbopompa').neden || ''") == ''
    s.wait_for_selector('.cs-svg', state='attached')
    return s


@pytest.mark.parametrize('ad', sorted(MOTOR))
def test_sema_okunur_hatlar_kesismez(tarayici, yanit, ad):
    y = yanit(ad)
    s = _kart(tarayici, y, 'tr', 1440)
    try:
        for w in (1440, 1280, 720):
            s.set_viewport_size({'width': w, 'height': 900})
            s.wait_for_timeout(250)
            assert s.evaluate(GEOMETRI) == [], (ad, w)
            assert s.evaluate('document.documentElement.scrollWidth'
                              ' - innerWidth') <= 0
        dugum = set(s.evaluate(
            "[...document.querySelectorAll('[data-dugum]')]"
            ".map(e => e.dataset.dugum)"))
        kenar = s.evaluate("document.querySelectorAll('[data-kenar]').length")
        from hrma.analysis.cycle_graph import build_cycle_graph
        g = build_cycle_graph(y)
        assert g['cycle_type'] == ad
        assert dugum == {n['id'] for n in g['nodes']}
        assert kenar == len(g['edges'])
        assert s.hatalar == []
    finally:
        s.context.close()


def test_ingilizce_semada_ham_anahtar_yok(tarayici, yanit):
    s = _kart(tarayici, yanit('electric_pump'), 'en', 1280)
    try:
        yazi = s.evaluate("document.querySelector('.cs').textContent")
        assert 'Battery' in yazi and 'Oxidizer pump' in yazi
        assert 'ui.cs.' not in yazi and 'undefined' not in yazi
        assert s.evaluate(GEOMETRI) == []
    finally:
        s.context.close()
