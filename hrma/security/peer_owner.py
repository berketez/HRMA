"""Bağlantının öteki ucu bu kullanıcının mı? (3.1.0 güvenlik denetimi, T16)

NEDEN. HRMA ``127.0.0.1``de dinler ve kimlik sormaz. Köken kapısı
(``origin_gate``) tarayıcının eklediği başlıklara dayanır; aynı makinedeki
BAŞKA bir kullanıcının açtığı ``curl`` bu başlıkları istediği gibi yazar.
3.1.0'ın yapay zekâ paneliyle o istek kullanıcının kendi Codex/Claude
hesabını kullandırır, sohbetini okutur ve yazma onayı verdirir. Çekirdek ise
soketin hangi sürece ait olduğunu bilir ve istemci onu değiştiremez.

NASIL. İstemci soketinin yerel portu ``REMOTE_PORT``, karşı portu bizim
portumuzdur. Bu çift bu kullanıcının süreçlerinde aranır:

* macOS: ``libproc`` (``proc_listpids`` + ``proc_pidfdinfo``; alan yerleri
  ``<sys/proc_info.h>`` ``struct socket_fdinfo``, 24 Ara 2026'da ``offsetof``
  ile okundu). Ayrıcalıksız süreç yalnız kendi kullanıcısının süreçlerini
  okuyabilir; aradığımız da odur. ``net.inet.tcp.pcblist_n`` KULLANILMAZ:
  macOS 27 ayrıcalıksız sürece yalnız kendi soketlerini gösteriyor (ölçüldü).
* Linux: ``/proc/net/tcp`` ve ``tcp6`` (``proc(5)``), yalnız ESTABLISHED
  satır: kapanmış soketin sahibi 0 yazılır, root sanılmamalı.

Bulunamayan istemci REDDEDİLİR: başka kullanıcının süreci de, isteği yollayıp
bağlantıyı hemen kapatan süreç de böyle görünür.

ÖZ DENETİM. Aynı arama önce sunucunun DİNLEYEN soketini bulmalıdır; bulamazsa
okuma bu işletim sisteminde çalışmıyor demektir: kapı kullanıcıyı kendi
programından etmez, susar ve bir kez günlüğe yazar.

SINIR. Windows'ta kapı YOKTUR (:func:`supported`): bu makinede sınanamadı.
"""
import ctypes
import logging
import os
import struct
import sys
import threading
import time

log = logging.getLogger('hrma.security')

# <sys/proc_info.h>
_PROC_UID_ONLY = 4
_PROC_PIDLISTFDS = 1
_PROC_PIDFDSOCKETINFO = 3
_FDTYPE_SOCKET = 2
_SOCKINFO_TCP = 2
_SOCKET_FDINFO_BYTES = 792
_KIND_AT, _FPORT_AT = 256, 264      # soi_kind; insi_fport, ardından insi_lport

#: Kabul edilmiş bağlantı bu süre yeniden aranmaz [s] (HRMA seçimi). Panel
#: saniyede bir yoklar ve bağlantısını açık tutar; port bu sürede başka
#: kullanıcıya geçse bile o, belirteci bilmez.
TRUST_S = 20.0
_MAX_TRUSTED = 256

_libproc = None
_lock = threading.Lock()
_trusted = {}
_last_pid = [0]
_warned = [False]


def supported():
    return sys.platform == 'darwin' or sys.platform.startswith('linux')


# -- macOS -------------------------------------------------------------------
def _proc():
    global _libproc
    if _libproc is None:
        _libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    return _libproc


def _own_pids():
    api = _proc()
    buffer = (ctypes.c_int * 16384)()
    size = api.proc_listpids(_PROC_UID_ONLY, ctypes.c_uint32(os.getuid()),
                             buffer, ctypes.sizeof(buffer))
    pids = [p for p in buffer[:max(0, size) // 4] if p > 0]
    # Son bulunan süreç (tarayıcının ağ süreci) önce bakılır, sonra yeniler.
    pids.sort(key=lambda p: (p != _last_pid[0], -p))
    return pids


def _process_has(pid, local_port, foreign_port, fds, info):
    api = _proc()
    size = api.proc_pidinfo(pid, _PROC_PIDLISTFDS, ctypes.c_uint64(0), fds,
                            ctypes.sizeof(fds))
    for i in range(max(0, size) // 8):
        fd, kind = fds[2 * i], fds[2 * i + 1]
        if kind != _FDTYPE_SOCKET:
            continue
        if api.proc_pidfdinfo(pid, fd, _PROC_PIDFDSOCKETINFO, info,
                              _SOCKET_FDINFO_BYTES) != _SOCKET_FDINFO_BYTES:
            continue
        if struct.unpack_from('=i', info, _KIND_AT)[0] != _SOCKINFO_TCP:
            continue
        # Portlar ``int`` içinde ağ bayt sırasıyla durur (ilk iki bayt).
        if struct.unpack_from('!H2xH', info, _FPORT_AT) == (
                foreign_port, local_port):
            return True
    return False


def _darwin_mine(local_port, foreign_port, only=None):
    fds = (ctypes.c_int * 16384)()
    info = ctypes.create_string_buffer(_SOCKET_FDINFO_BYTES)
    for pid in ([only] if only else _own_pids()):
        if _process_has(pid, local_port, foreign_port, fds, info):
            if not only:
                _last_pid[0] = pid
            return True
    return False


# -- Linux -------------------------------------------------------------------
def linux_uid(text, local_port, foreign_port):
    """``/proc/net/tcp`` metninde soketin ``uid`` sütunu ya da ``None``.

    Karşı port 0 ise dinleyen (``0A``), değilse kurulu (``01``) satır."""
    local, foreign = f':{local_port:04X}', f':{foreign_port:04X}'
    state = '01' if foreign_port else '0A'
    for line in text.splitlines():
        cells = line.split()
        if len(cells) > 7 and cells[3] == state and cells[1].endswith(local) \
                and cells[2].endswith(foreign) and cells[7].isdigit():
            return int(cells[7])
    return None


def _linux_mine(local_port, foreign_port, only=None):
    text = ''
    for path in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            with open(path, encoding='ascii', errors='replace') as handle:
                text += handle.read() + '\n'
        except OSError:
            continue
    # root kabul edilir: her şeyi zaten yapabilir (WSL köprüsü root koşar).
    return linux_uid(text, local_port, foreign_port) in (os.getuid(), 0)


# -- hüküm -------------------------------------------------------------------
def _mine(local_port, foreign_port, only=None):
    search = _darwin_mine if sys.platform == 'darwin' else _linux_mine
    return search(local_port, foreign_port, only)


def _port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        return 0
    return port if 0 < port < 65536 else 0


def rejection(environ):
    """İsteği yollayan bu kullanıcı değilse ret nedeni, yoksa ``None``.

    ``REMOTE_PORT`` taşımayan ortam gerçek bir soketten gelmemiştir (WSGI
    deneme istemcisi); denetlenecek bağlantı yoktur.
    """
    client, server = _port(environ.get('REMOTE_PORT')), _port(
        environ.get('SERVER_PORT'))
    if not client or not server or not supported():
        return None
    now, key = time.monotonic(), (client, server)
    with _lock:
        if _trusted.get(key, 0.0) > now:
            return None
    if _mine(client, server):
        with _lock:
            if len(_trusted) >= _MAX_TRUSTED:
                _trusted.clear()
            _trusted[key] = now + TRUST_S
        return None
    if not _mine(server, 0, only=os.getpid()):
        if not _warned[0]:
            _warned[0] = True
            log.warning('peer owner check is off: sockets of this system '
                        'could not be read')
        return None
    return 'peer_other_user'
