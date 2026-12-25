"""Panel metinleri: EN/TR eşliği, sunucu kodlarının karşılığı, tarayıcısız güvenlik."""
import json
import pathlib
import re
import subprocess

from hrma.ai_bridge import wiring

KOK = pathlib.Path(__file__).resolve().parents[2]
JS = KOK / 'hrma/static/js/ai_bridge_panel.js'
PAKET = KOK / 'hrma/ai_bridge'


def _node(kod):
    r = subprocess.run(['node'], input=f'const P=require({json.dumps(str(JS))});{kod}',
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_en_tr_ayni_anahtarlar_ayni_yer_tutucular():
    s = _node('console.log(JSON.stringify(P.STR))')
    assert set(s['en']) == set(s['tr'])
    for k in s['en']:
        assert s['en'][k].strip() and s['tr'][k].strip()
        assert set(re.findall(r'\{\w+\}', s['en'][k])) \
            == set(re.findall(r'\{\w+\}', s['tr'][k])), k


def test_sunucunun_her_kodunun_metni_var():
    kaynak = '\n'.join(p.read_text('utf-8') for p in PAKET.glob('*.py'))
    hata = set(re.findall(r"ProviderUnavailable\(\s*'(\w+)'", kaynak))
    hata |= set(re.findall(r"RpcFailure\('(\w+)'", kaynak))
    hata |= set(re.findall(r"fail_closed\('(\w+)'", kaynak))
    hata |= set(re.findall(r"add\('error', code='(\w+)'", kaynak))
    hata |= {'internal_error', 'busy', 'text_too_long', 'token_invalid'}
    bilgi = set(re.findall(r"notice\('(\w+)'", kaynak))
    assert len(hata) > 20 and len(bilgi) >= 6      # tarama gerçekten buluyor
    en = _node('console.log(JSON.stringify(P.STR.en))')
    eksik = [k for k in sorted(hata) if f'aib.err.{k}' not in en
             and f'aib.err.{k}.codex' not in en]
    assert eksik == []
    assert [k for k in sorted(bilgi) if f'aib.notice.{k}' not in en] == []


def test_her_aracin_metni_her_yazanin_sorusu_var():
    en = _node('console.log(JSON.stringify(P.STR.en))')
    for ad in wiring.TOOL_NAMES:
        assert f'aib.action.{ad}' in en and f'aib.done.{ad}' in en, ad
    assert {k[len('aib.ask.'):] for k in en if k.startswith('aib.ask.hrma_')} \
        == set(wiring.WRITE_TOOLS)


def test_arac_satiri_yalniz_gelen_sayilari_basar():
    olay = {'tool': 'hrma_calculate_motor', 'summary': {'motor_type': 'liquid', 'metrics': [
        {'key': 'isp', 'field': 'isp_sl_s', 'value': 281.26, 'unit': 's'}]}}
    assert _node(f'console.log(JSON.stringify(P.toolDoneText({json.dumps(olay)})))') \
        == 'Liquid engine calculated: sea-level Isp 281.3 s'
    olay['summary'] = {'motor_type': 'solid'}
    assert _node(f'console.log(JSON.stringify(P.toolDoneText({json.dumps(olay)})))') \
        == 'Solid engine calculated'


def test_js_html_yorumlayan_cagri_icermez():
    kaynak = JS.read_text('utf-8')
    kod = re.sub(r'/\*.*?\*/|//[^\n]*', '', kaynak, flags=re.S)
    for yasak in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write',
                  'eval(', 'new Function', '.href', 'localStorage', 'sessionStorage'):
        assert yasak not in kod, yasak


def test_css_yalniz_panel_altinda():
    css = re.sub(r'/\*.*?\*/', '', (KOK / 'hrma/static/css/ai_bridge.css').read_text('utf-8'),
                 flags=re.S)
    for blok in re.findall(r'([^{}]+)\{', css):
        for secici in blok.split(','):
            assert secici.strip().startswith('.hrma-aib'), secici
