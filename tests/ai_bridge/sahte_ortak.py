"""Sahte sağlayıcıların ortak parçaları (TEST ALTYAPISI; ürün verisi değil).

Sahte Codex/Claude süreçleri gerçek hesap ve model KULLANMAZ; ama HRMA'nın
verdiği MCP komutunu GERÇEKTEN çalıştırır: bağlantı dizgesi, onay bileti ve
araç kapısı böylece uçtan uca sınanır.

Senaryoyu kullanıcı iletisinin ilk sözcüğü seçer (``merhaba``, ``kaydet`` …).
Denetim ortam değişkenleri: ``SAHTE_KAYIT`` (gelen satırların yazıldığı
dosya), ``SAHTE_DURUM`` (giriş durumu dosyası), ``SAHTE_MOD``.
"""
import json
import os
import subprocess
import sys

ALANLAR = {'chamber_pressure': 25, 'thrust': 3000}
if os.environ.get('SAHTE_ALANLAR'):      # gerçek HRMA ile: örnek projenin formu
    with open(os.environ['SAHTE_ALANLAR'], encoding='utf-8') as _fh:
        ALANLAR = json.load(_fh)

#: Arayüz çizimini ve HTML'in metin kaldığını sınayan ileti.
BICIMLI = '''## Sonuç
Oda basıncı **25 bar**, `chamber_pressure` alanı. [bağ](javascript:alert(1))
<img src=x onerror="window.SIZDI=1"><script>window.SIZDI=1</script>

| Büyüklük | Değer |
|---|---|
| Isp | 209,7 s |

1. Birinci
2. İkinci

```hrma-oneri
{"hrma_oneri": 1, "motor_type": "hybrid", "degisiklikler": []}
```'''


def kaydet(tur, veri):
    yol = os.environ.get('SAHTE_KAYIT')
    if yol:
        with open(yol, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps([tur, veri], ensure_ascii=False) + '\n')


def yaz(ileti):
    sys.stdout.buffer.write((json.dumps(ileti, ensure_ascii=False) + '\n').encode('utf-8'))
    sys.stdout.buffer.flush()


def mod(ad):
    return ad in os.environ.get('SAHTE_MOD', '').split(',')


def giris_var():
    yol = os.environ.get('SAHTE_DURUM')
    return not yol or os.path.exists(yol)


def giris_yap():
    with open(os.environ['SAHTE_DURUM'], 'w') as fh:
        fh.write('1')


def torun_ac():
    """Ayrı oturumda uzun ömürlü torun: süreç grubuyla ölmez."""
    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'],
                         start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    kaydet('torun', p.pid)


class Mcp:
    """HRMA'nın verdiği komutla açılan gerçek MCP sunucusu."""

    def __init__(self, komut, argumanlar):
        self.p = subprocess.Popen([komut] + list(argumanlar), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
        kaydet('mcp_pid', self.p.pid)
        self.n = 0
        self.istek('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                  'clientInfo': {'name': 'sahte', 'version': '0'}})
        self._yaz({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def _yaz(self, m):
        self.p.stdin.write((json.dumps(m) + '\n').encode())
        self.p.stdin.flush()

    def istek(self, metod, params):
        self.n += 1
        self._yaz({'jsonrpc': '2.0', 'id': self.n, 'method': metod, 'params': params})
        return json.loads(self.p.stdout.readline())['result']

    def araclar(self):
        return self.istek('tools/list', {})['tools']

    def cagir(self, ad, argumanlar):
        return self.istek('tools/call', {'name': ad, 'arguments': argumanlar})
