"""Ortak olay modeli: iki sağlayıcı da AYNI olaylara çevrilir.

Olay = düz JSON sözlüğü: ``seq`` (artan tamsayı), ``type`` ve türün alanları.
Dil taşımaz: arayüz ``code``/``tool`` adlarını TR/EN metne çevirir.

==================== =======================================================
tür                  alanlar
==================== =======================================================
user_message         text, context_chars (eklenen form bağlamının boyu)
turn_started         turn
text_delta           msg, text (aynı ``msg`` parçaları sırayla eklenir)
message              msg, text (iletinin son hâli)
tool_started         call, tool
tool_finished        call, tool, ok, summary {motor_type, metrics, …}, detail
approval_requested   approval, tool, args, overwrites, design (onaylanan çağrının
                     yazacağı motor: motor_type + metrics; bu sohbette
                     hesaplanmadıysa null)
approval_resolved    approval, decision (approve | decline | expired | cancelled)
notice               code, params
error                code, detail
turn_finished        turn, outcome (completed | interrupted | failed), code
login                state (started | done | failed | cancelled), code
==================== =======================================================

Olaylar yalnız BELLEKTE durur; diske ya da günlüğe yazılmaz. Giriş CLI'ının
istem metni olay DEĞİLDİR: yalnız giriş sürerken durum nesnesinde görünür
(``session.ProviderSession.snapshot``), giriş bitince silinir.
"""
from __future__ import annotations

import secrets
import threading
from collections import deque
from typing import Any, Dict, List, Tuple

from hrma.ai_bridge import limits

EVENT_FIELDS = {
    'user_message': ('text', 'context_chars'),
    'turn_started': ('turn',),
    'text_delta': ('msg', 'text'),
    'message': ('msg', 'text'),
    'tool_started': ('call', 'tool'),
    'tool_finished': ('call', 'tool', 'ok', 'summary', 'detail'),
    'approval_requested': ('approval', 'tool', 'args', 'overwrites', 'design'),
    'approval_resolved': ('approval', 'decision'),
    'notice': ('code', 'params'),
    'error': ('code', 'detail'),
    'turn_finished': ('turn', 'outcome', 'code'),
    'login': ('state', 'code'),
}


class EventLog:
    """Sınırlı olay halkası. ``log_id`` değişince arayüz ekranı temizler."""

    def __init__(self, max_events: int = limits.MAX_EVENTS):
        self._lock = threading.Lock()
        self._events: deque = deque(maxlen=max_events)
        self._seq = 0
        self._delivered = 0
        self.log_id = secrets.token_hex(8)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._seq = 0
            self._delivered = 0
            self.log_id = secrets.token_hex(8)

    def add(self, type_: str, **fields: Any) -> int:
        expected = EVENT_FIELDS[type_]
        if set(fields) != set(expected):
            raise ValueError(f'{type_}: fields {sorted(fields)} != {sorted(expected)}')
        with self._lock:
            last = self._events[-1] if self._events else None
            if (type_ == 'text_delta' and last is not None
                    and last['type'] == 'text_delta' and last['msg'] == fields['msg']
                    and last['seq'] > self._delivered
                    and len(last['text']) + len(fields['text']) <= limits.MAX_DELTA_CHARS):
                # Henüz hiçbir yoklamaya verilmemiş parça: aynı olaya eklenir.
                last['text'] += fields['text']
                return last['seq']
            self._seq += 1
            event: Dict[str, Any] = {'seq': self._seq, 'type': type_}
            event.update(fields)
            self._events.append(event)
            return self._seq

    def since(self, after: int, log_id: str | None = None) -> Tuple[List[dict], int, bool]:
        """``(olaylar, sonraki imleç, kayıp var mı)``."""
        with self._lock:
            if log_id != self.log_id:
                after = 0
            oldest = self._events[0]['seq'] if self._events else self._seq + 1
            lost = after + 1 < oldest and self._seq > 0
            out = []
            for event in self._events:
                if event['seq'] > after:
                    out.append(dict(event))
                    if len(out) >= limits.MAX_EVENTS_PER_POLL:
                        break
            cursor = out[-1]['seq'] if out else max(after, 0)
            self._delivered = max(self._delivered, cursor)
            return out, cursor, lost
