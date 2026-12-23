"""Onay bileti: "bu araç çağrısını kullanıcı HRMA'da onayladı" kanıtı.

NEDEN VAR: yazan araçların (proje kaydı, STEP dışa aktarımı) onayını önce
sağlayıcının kendi izin akışı sorar. O akış sağlayıcının elindedir: yönetilen
ayar, sürüm değişimi ya da hata çağrıyı SORMADAN geçirebilir. Son sözü HRMA
söylesin diye MCP alt süreci (``mcp_launch.py``) yazan aracı yalnız geçerli
bir bilet varsa çalıştırır. Bilet tek kullanımlıktır, kısa ömürlüdür ve araç
adı + argümanların TAMAMINA bağlıdır (onaylanan ``overwrite: false`` çağrısı
``overwrite: true`` olarak harcanamaz).

Biletler HRMA'nın özel geçici dizininde (0700) durur; sağlayıcıların dosya
yazan aracı yoktur. Yalnız standart kitaplık.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Dict


def ticket_name(tool: str, arguments: Dict[str, Any]) -> str:
    canonical = json.dumps([tool, arguments], sort_keys=True, ensure_ascii=True,
                           separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode('ascii')).hexdigest() + '.ticket'


def write_ticket(directory: str, tool: str, arguments: Dict[str, Any]) -> str:
    path = os.path.join(directory, ticket_name(tool, arguments))
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as fh:
        fh.write(repr(time.time()))
    return path


def consume_ticket(directory: str, tool: str, arguments: Dict[str, Any],
                   ttl_s: float) -> bool:
    """Bileti HARCAR (siler). Yoksa, bayatsa ya da silinemiyorsa ``False``."""
    try:
        path = os.path.join(directory, ticket_name(tool, arguments))
    except (TypeError, ValueError):
        return False
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
        with os.fdopen(os.open(path, flags), 'r', encoding='ascii') as fh:
            created = float(fh.read(64))
        os.unlink(path)
    except (OSError, ValueError):
        return False
    return 0 <= time.time() - created <= ttl_s
