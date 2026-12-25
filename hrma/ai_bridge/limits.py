"""Yapay zekâ köprüsünün sabit bloğu (tek yer).

Her sayı ya kaynaklıdır ya da "HRMA seçimi" diye beyanlıdır.
"""

#: Sağlayıcı kimlikleri. İstekten gelen metin yalnız bu kümeyle KARŞILAŞTIRILIR.
PROVIDERS = ('codex', 'claude')

#: Kabul edilen en düşük sürümler.
#: * claude 2.1.248: ``--restricted`` bu sürümle geldi
#:   (code.claude.com/docs/en/cli-reference, 22 Ara 2026).
#: * codex 0.179.0: şema bu sürümden üretildi; daha eskisi SINANMADI.
MIN_VERSION = {'claude': (2, 1, 248), 'codex': (0, 179, 0)}

#: HRMA'nın iki sağlayıcıya verdiği MCP sunucu adı. ``hrma`` DEĞİL: kullanıcı
#: kendi ``~/.codex/config.toml``'una ``hrma`` adını yazmış olabilir (3.0.8 MCP
#: belgesi öneriyor); ``-c`` üst yazması o tabloyla KARIŞIRDI (env, enabled …).
MCP_SERVER_ID = 'hrma_panel'

# -- istek sınırları (HRMA seçimi) -------------------------------------------
#: Tek sohbet iletisi. Form bağlam paketi (226 alan) buna sığmalı.
MAX_MESSAGE_CHARS = 200_000
#: İstek gövdesi (UTF-8 + JSON kaçışı payı).
MAX_BODY_BYTES = 1024 * 1024
#: Giriş penceresine yazılan tek satır (sağlayıcının verdiği tek kullanımlık kod).
MAX_LOGIN_INPUT_CHARS = 2048

# -- çıktı sınırları (HRMA seçimi) -------------------------------------------
#: Sağlayıcıdan okunan tek satır. MCP araç metni 40 000 karakterle sınırlı
#: (``hrma/mcp/limits.py``); 8 MiB bunun çok üstünde. Aşan satır atılır.
MAX_LINE_BYTES = 8 * 1024 * 1024
#: Bir turda ekrana akacak metin; aşılırsa tur durdurulur.
MAX_TURN_CHARS = 400_000
#: Bellekte tutulan olay sayısı ve bir yoklamada dönen en çok olay.
MAX_EVENTS = 4000
MAX_EVENTS_PER_POLL = 500
#: Birleştirilen metin parçasının üst boyu (karakter).
MAX_DELTA_CHARS = 4000
#: Kısa sağlayıcı iletileri (hata ayrıntısı, araç iletisi).
MAX_DETAIL_CHARS = 600
#: Onay kartında tek argüman metni.
MAX_ARG_CHARS = 400
#: Onay kartında özeti gösterilebilen son hesap sayısı (özet birkaç yüz bayt).
MAX_DESIGNS = 64
#: Giriş penceresinde tutulan CLI metni.
MAX_LOGIN_TEXT_CHARS = 8000

# -- süreler (saniye; HRMA seçimi) -------------------------------------------
VERSION_TIMEOUT_S = 45.0
AUTH_STATUS_TIMEOUT_S = 20.0
RPC_TIMEOUT_S = 30.0
#: ``thread/start`` + MCP sunucusunun açılışı.
THREAD_START_TIMEOUT_S = 60.0
#: Tarayıcıda giriş için beklenen en uzun süre.
LOGIN_TIMEOUT_S = 600.0
#: Durdur isteğinden sonra sağlayıcı bu sürede bitirmezse süreç öldürülür.
INTERRUPT_GRACE_S = 10.0
#: Kapatmada: stdin kapandıktan / SIGTERM'den sonra beklenen süre.
STOP_GRACE_S = 2.0
#: Yanıtlanmayan onay kartı bu sürede REDDEDİLİR.
APPROVAL_TIMEOUT_S = 600.0
#: Tek turun üst süresi.
TURN_TIMEOUT_S = 1800.0
#: Boşta kalan sağlayıcı süreci kapatılır (sohbet sürdürülebilir).
IDLE_STOP_S = 900.0
#: Panel yoklamayı kesince (pencere kapandı) süreç kapatılır. Gizli sayfada
#: zamanlayıcılar dakikada bire inebildiği için 60 s'nin üstünde.
LEASE_IDLE_S = 90.0
#: Tur ya da giriş sürerken aynı süre (kullanıcı tarayıcıya geçmiş olabilir).
LEASE_BUSY_S = 600.0
WATCHDOG_PERIOD_S = 2.0

#: MCP araç süresi. HRMA hesabı en çok 55 s okur (``hrma/mcp/limits.py``);
#: Codex varsayılanı 60 s'dir (learn.chatgpt.com config reference).
MCP_TOOL_TIMEOUT_S = 90
MCP_STARTUP_TIMEOUT_S = 30
#: Onay biletinin ömrü: kullanıcı onayından sonra aracın bunu harcaması.
TICKET_TTL_S = 120.0

#: Sağlayıcının çalışma dizini: proje klasöründe ayrı, BOŞ alt dizin.
WORKSPACE_DIRNAME = 'ai_workspace'
