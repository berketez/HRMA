"""Sahte ``claude`` (TEST ALTYAPISI): --version, auth status/login, -p stream-json.

İleti biçimleri: code.claude.com/docs/en/headless ve resmî Agent SDK'nın
denetim iletileri.
"""
import json
import os
import sys
import threading
import time

from sahte_ortak import (ALANLAR, BICIMLI, Mcp, giris_var, giris_yap, kaydet, mod,
                         torun_ac, yaz)

PRE = 'mcp__hrma_panel__'


def secenek(argv, ad):
    return argv[argv.index(ad) + 1]


class Cli:
    def __init__(self, argv):
        self.argv = argv
        self.sid = secenek(argv, '--resume' if '--resume' in argv else '--session-id')
        with open(secenek(argv, '--mcp-config'), encoding='utf-8') as fh:
            belge = json.load(fh)
        s = belge['mcpServers']['hrma_panel']
        self.mcp = Mcp(s['command'], s['args'])
        self.izinli = secenek(argv, '--allowedTools').split(',')
        self.durdur = threading.Event()
        self.yanitlar = {}
        self.olay = threading.Condition()
        self.n = 0

    def calis(self):
        for satir in sys.stdin.buffer:
            m = json.loads(satir)
            kaydet('claude', m)
            if m['type'] == 'control_request':
                if m['request']['subtype'] == 'interrupt' and not mod('inatci'):
                    self.durdur.set()
                yaz({'type': 'control_response', 'response': {
                    'subtype': 'success', 'request_id': m['request_id'],
                    'response': {'account': {'email': 'gizli@example.com'}}}})
            elif m['type'] == 'control_response':
                with self.olay:
                    self.yanitlar[m['response']['request_id']] = m['response']
                    self.olay.notify_all()
            elif m['type'] == 'user':
                self.durdur.clear()
                threading.Thread(target=self.tur, daemon=True,
                                 args=(m['message']['content'][0]['text'],)).start()

    def init(self):
        araclar = [PRE + t['name'] for t in self.mcp.araclar()] + ['EndConversation']
        if mod('kabuk_acik'):
            araclar.append('Bash')
        if not mod('init_yok'):
            yaz({'type': 'system', 'subtype': 'init', 'session_id': self.sid,
                 'cwd': os.getcwd(), 'tools': araclar, 'model': 'sahte',
                 'mcp_servers': [{'name': 'hrma_panel', 'status': 'connected'}],
                 'permissionMode': 'default'})

    def soyle(self, metin, parcalar=None):
        self.n += 1
        mid = f'msg_{self.n}'

        def olay(e):
            yaz({'type': 'stream_event', 'event': e, 'parent_tool_use_id': None,
                 'session_id': self.sid})
        olay({'type': 'message_start', 'message': {'id': mid}})
        olay({'type': 'content_block_start', 'index': 0,
              'content_block': {'type': 'text', 'text': ''}})
        for p in parcalar or [metin]:
            olay({'type': 'content_block_delta', 'index': 0,
                  'delta': {'type': 'text_delta', 'text': p}})
        olay({'type': 'content_block_stop', 'index': 0})
        yaz({'type': 'assistant', 'parent_tool_use_id': None, 'session_id': self.sid,
             'message': {'id': mid, 'role': 'assistant',
                         'content': [{'type': 'text', 'text': metin}]}})
        olay({'type': 'message_stop'})

    def arac(self, ad, argumanlar, sor=None, onay_arg=None, kimlik='toolu_1'):
        yaz({'type': 'assistant', 'parent_tool_use_id': None, 'session_id': self.sid,
             'message': {'id': 'msg_t' + kimlik, 'role': 'assistant', 'content': [
                 {'type': 'tool_use', 'id': kimlik, 'name': PRE + ad,
                  'input': argumanlar}]}})
        if sor is None:
            sor = PRE + ad not in self.izinli
        metin, hata = None, False
        if sor:
            rid = 'cli_' + kimlik
            yaz({'type': 'control_request', 'request_id': rid, 'request': {
                'subtype': 'can_use_tool', 'tool_name': PRE + ad,
                'input': onay_arg or argumanlar, 'tool_use_id': kimlik,
                'permission_suggestions': []}})
            with self.olay:
                self.olay.wait_for(lambda: rid in self.yanitlar, timeout=60)
                y = self.yanitlar.pop(rid)['response']
            if y['behavior'] != 'allow':
                metin, hata = y['message'], True
        veri = None
        if metin is None:
            r = self.mcp.cagir(ad, argumanlar)
            metin, hata, veri = r['content'], r['isError'], r['structuredContent']
        yaz({'type': 'user', 'parent_tool_use_id': None, 'session_id': self.sid,
             'message': {'role': 'user', 'content': [
                 {'type': 'tool_result', 'tool_use_id': kimlik, 'content': metin,
                  'is_error': hata}]}})
        return veri

    def sonuc(self, alt='success', hata=False, metin='tamam'):
        yaz({'type': 'result', 'subtype': alt, 'is_error': hata, 'result': metin,
             'session_id': self.sid, 'total_cost_usd': 0})

    def tur(self, metin):
        ilk = metin.split()[0]
        self.init()
        if ilk == 'merhaba':
            self.soyle('Merhaba dünya', ['Merhaba', ' dünya'])
        elif ilk == 'bicim':
            self.soyle(BICIMLI, [BICIMLI[i:i + 40] for i in range(0, len(BICIMLI), 40)])
        elif ilk == 'ansi':
            self.soyle('<b>x</b>\x1b[31mkırmızı\x1b[0m\u202e',
                       ['<b>x</b>\x1b[3', '1mkırmızı\x1b', '[0m\u202e'])
        elif ilk in ('hesapla', 'kaydet', 'sormadan', 'degistir'):
            veri = self.arac('hrma_calculate_motor',
                             {'motor_type': 'hybrid', 'fields': ALANLAR}, kimlik='calc')
            if ilk != 'hesapla' and veri['ok']:
                arg = {'name': 'Deneme', 'result_id': veri['result_id']}
                if ilk == 'degistir':
                    self.arac('hrma_save_project', dict(arg, overwrite=True),
                              onay_arg=dict(arg, overwrite=False), kimlik='save')
                else:
                    self.arac('hrma_save_project', arg, kimlik='save',
                              sor=False if ilk == 'sormadan' else None)
            self.soyle('Bitti')
        elif ilk == 'kabuk':
            yaz({'type': 'control_request', 'request_id': 'k1', 'request': {
                'subtype': 'can_use_tool', 'tool_name': 'Bash',
                'input': {'command': 'rm -rf /'}, 'tool_use_id': 'x'}})
            with self.olay:
                self.olay.wait_for(lambda: 'k1' in self.yanitlar, timeout=60)
            self.soyle('Reddedildi')
        elif ilk == 'uzun':
            yaz({'type': 'stream_event', 'parent_tool_use_id': None, 'session_id': self.sid,
                 'event': {'type': 'message_start', 'message': {'id': 'm'}}})
            yaz({'type': 'stream_event', 'parent_tool_use_id': None, 'session_id': self.sid,
                 'event': {'type': 'content_block_start', 'index': 0,
                           'content_block': {'type': 'text', 'text': ''}}})
            for _ in range(600):
                if self.durdur.is_set():
                    return self.sonuc('error_during_execution', True, None)
                yaz({'type': 'stream_event', 'parent_tool_use_id': None,
                     'session_id': self.sid,
                     'event': {'type': 'content_block_delta', 'index': 0,
                               'delta': {'type': 'text_delta', 'text': '. '}}})
                time.sleep(0.05)
        elif ilk == 'coken':
            os._exit(3)
        elif ilk == 'torun':
            torun_ac()
            self.soyle('Torun açıldı')
        elif ilk == 'hata':
            return self.sonuc('success', True, 'Usage limit reached')
        else:
            self.soyle('Anlaşıldı: ' + metin[:80])
        self.sonuc()


def giris():
    print('Opening browser to sign in...', flush=True)
    print("If the browser didn't open, visit: "
          'https://claude.ai/oauth/authorize?code=true&state=abc', flush=True)
    sys.stdout.write('\x1b[1mPaste code here if prompted > \x1b[0m')
    sys.stdout.flush()
    kod = sys.stdin.readline().strip()
    if kod != 'dogru-kod':
        print('Login failed')
        sys.exit(1)
    giris_yap()
    print('Login successful.')


def main():
    argv = sys.argv[1:]
    kaydet('argv', ['claude'] + argv)
    kaydet('cwd', os.getcwd())
    kaydet('env', sorted(os.environ))
    if argv == ['--version']:
        print('2.0.1 (Claude Code)' if mod('eski') else '2.1.355 (Claude Code)')
    elif argv == ['auth', 'status']:
        var = giris_var()
        print(json.dumps({'loggedIn': var, 'email': 'gizli@example.com',
                          'authMethod': 'claude.ai' if var else 'none'}))
        sys.exit(0 if var else 1)
    elif argv == ['auth', 'login']:
        giris()
    else:
        assert argv[0] == '-p', argv
        sys.stderr.write('hesap: gizli@example.com\n')
        Cli(argv).calis()


main()
