"""HRMA MCP sunucusunun sabit bloğu (tek yer).

Her sayı ya kaynaklıdır ya da "HRMA seçimi" diye beyanlıdır. Ölçümler:
``docs/scofield/raw/OH/V308/mcp/ENVANTER.md`` ve ``ARASTIRMA.md``.
"""

#: Sunucunun kimliği (``serverInfo`` / ``io.modelcontextprotocol/serverInfo``).
SERVER_NAME = 'hrma'
SERVER_TITLE = 'HRMA rocket engine and tank design'
#: MCP katmanının kendi sürümü; HRMA uygulama sürümü değildir (o
#: ``hrma.__version__``). Prototip olduğu için 0.x.
SERVER_VERSION = '0.1.0'

#: Durumsuz ("modern") protokol sürümleri: istek başına ``_meta`` taşır.
#: Kaynak: spec/versioning ("The current protocol version is 2026-07-28").
MODERN_PROTOCOL_VERSIONS = ('2026-07-28',)

#: El sıkışmalı ("legacy") sürümler: ``initialize`` ile açılır. İlki en yeni;
#: desteklenmeyen bir sürüm istenirse bu döner (2025-11-25 lifecycle,
#: "Version Negotiation"). Kaynak: spec/2025-11-25/basic/lifecycle.
LEGACY_PROTOCOL_VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')

#: ``_meta`` anahtarları (spec/2026-07-28/basic/index, "Per-request
#: protocol fields").
META_PROTOCOL_VERSION = 'io.modelcontextprotocol/protocolVersion'
META_CLIENT_CAPABILITIES = 'io.modelcontextprotocol/clientCapabilities'
META_SERVER_INFO = 'io.modelcontextprotocol/serverInfo'

#: JSON-RPC 2.0 standart hata kodları (jsonrpc.org/specification §5.1).
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
#: MCP 2026-07-28 kodu (spec/2026-07-28/basic/index, "Error Codes").
UNSUPPORTED_PROTOCOL_VERSION = -32022

#: Gelen tek iletinin üst sınırı. HRMA seçimi: en büyük beklenen argüman
#: (106 alanlı katı motor formu) ölçümde 5 KB altında; 1 MiB 200 kat pay.
MAX_MESSAGE_BYTES = 1024 * 1024
#: ``tools/call`` argümanlarının JSON boyutu üst sınırı. HRMA seçimi.
MAX_ARGUMENTS_BYTES = 256 * 1024

#: HRMA'nın bağlandığı tek adres. Başka adres YOK (keyfi URL yasağı):
#: HRMA yalnız 127.0.0.1'e bağlanır (``hrma/run.py`` serve/app.run).
HRMA_HOST = '127.0.0.1'
#: HRMA'dan okunacak yanıtın üst sınırı. HRMA seçimi: ölçülen en büyük
#: yanıt 3 693 139 B (``/api/fea/planar-grain``) ve 3 009 271 B
#: (``/calculate``); 32 MiB ~9 kat pay. Aşan yanıt adlı hatayla kesilir.
MAX_HRMA_RESPONSE_BYTES = 32 * 1024 * 1024
#: Bağlantı kurma süresi (s). HRMA seçimi: yerel döngü; kapalı HRMA'da
#: bağlantı hemen reddedilir, 3 s yalnız askıda kalan soket içindir.
HRMA_CONNECT_TIMEOUT_S = 3.0
#: Okuma süreleri (s). HRMA seçimi; ölçüm (yüklü makine): /calculate 11,6 s,
#: /api/export-step 4,3 s. Codex CLI araç zaman aşımı varsayılanı 60 s
#: (learn.chatgpt.com/docs/extend/mcp) — hesap süresi bunun altında kalmalı.
HRMA_READ_TIMEOUT_CALC_S = 55.0
HRMA_READ_TIMEOUT_EXPORT_S = 55.0
HRMA_READ_TIMEOUT_SMALL_S = 15.0

#: Bellekte tutulan hesap sonucu sayısı ve ömrü. HRMA seçimi. Ölüm/yeniden
#: başlatmada kimlikler kaybolur; araç açıklaması bunu modele söyler.
RESULT_STORE_MAX = 16
RESULT_TTL_S = 3600.0

#: Araç sonucunda modele gidecek JSON metninin üst sınırı (karakter).
#: Kaynak: Claude Code 50 000 karakteri aşan sonucu diske yazıp dosya
#: başvurusuyla değiştirir (code.claude.com/docs/en/mcp, "MCP output
#: limits"); 40 000 bu eşiğin altında kalır.
MAX_TOOL_TEXT_CHARS = 40_000
#: HRMA ret gövdesinin modele aynen iletilecek kısmı (karakter). Ret
#: gövdeleri ölçümde < 2 KB; aşılırsa kesildiği AÇIKÇA yazılır.
MAX_REJECTION_BODY_CHARS = 20_000

#: Dışa aktarılan dosyaların proje dizini altındaki alt dizini.
EXPORT_SUBDIR = 'mcp_exports'
#: Dışa aktarma dosya adı kökünün izinli biçimi (yalnız ASCII). HRMA seçimi:
#: istemci metni dosya adına ham girmez.
EXPORT_STEM_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'

#: Form alanı kimliği biçimi (``inputs.fields`` anahtarları). Örnek
#: projelerdeki 256 alanın hepsi bu biçime uyar (ölçüm: tests/mcp).
FIELD_ID_PATTERN = r'^[A-Za-z_][A-Za-z0-9_]{0,63}$'
#: Bir form alanındaki metnin üst sınırı. Örnek hibrit projenin en uzun
#: alanı (motor_description) ~700 karakter; HRMA seçimi 4000.
MAX_FIELD_TEXT_CHARS = 4000
#: Bir formdaki alan sayısı üst sınırı. Örneklerde en çok 106 (katı).
MAX_FIELDS = 400
