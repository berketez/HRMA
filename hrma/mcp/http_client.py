"""HRMA yerel HTTP API'sinin İNCE istemcisi (yalnız standart kitaplık).

İlke (MCP_SUNUCU brifi §1): hesap mantığı burada YOK. Her araç HRMA'nın
kendi ucuna gider; ucun doğrulama ve ret kapıları atlanmaz. Uç adlı 4xx
dönerse gövde :class:`HrmaRejected` içinde AYNEN taşınır.

Güvenlik: adres sabit ``127.0.0.1`` + tamsayı port; yol yalnız çağıran
kodun sabit dizgesinden ve ``quote(..., safe='')`` ile kaçırılmış tek bir
yol parçasından kurulur. Yönlendirme izlenmez (keyfi URL yasağı).
"""
from __future__ import annotations

import http.client
import json
import socket
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

from hrma.mcp import limits


class HrmaError(Exception):
    """İnce istemci hatalarının atası."""


class HrmaUnavailable(HrmaError):
    """HRMA yerel sunucusuna ulaşılamadı (kapalı, port yanlış, zaman aşımı)."""


class HrmaRejected(HrmaError):
    """HRMA ucu isteği adlı bir hatayla reddetti (HTTP >= 400)."""

    def __init__(self, endpoint: str, status: int, body: Any):
        self.endpoint = endpoint
        self.status = int(status)
        self.body = body
        super().__init__(f'{endpoint} returned HTTP {status}')


class HrmaBadResponse(HrmaError):
    """Yanıt beklenen biçimde değil (boyut aşımı, JSON değil, yanlış tür)."""


def encode_path_segment(value: str) -> str:
    """Tek bir URL yol parçası: ``/`` dahil her ayırıcı kaçırılır."""
    return quote(value, safe='')


class HrmaClient:
    """``http://127.0.0.1:<port>`` üzerinde JSON / ikili istek."""

    def __init__(self, port: int):
        if isinstance(port, bool) or not isinstance(port, int) \
                or not (1 <= port <= 65535):
            raise ValueError(f'invalid HRMA port: {port!r}')
        self.port = port

    @property
    def base_url(self) -> str:
        return f'http://{limits.HRMA_HOST}:{self.port}'

    def _request(self, method: str, path: str, body: Optional[bytes],
                 read_timeout: float) -> Tuple[int, str, bytes]:
        if not path.startswith('/') or '//' in path or '\n' in path \
                or '\r' in path or ' ' in path:
            raise ValueError(f'refusing unsafe request path: {path!r}')
        conn = http.client.HTTPConnection(
            limits.HRMA_HOST, self.port,
            timeout=limits.HRMA_CONNECT_TIMEOUT_S)
        try:
            try:
                conn.connect()
            except (ConnectionRefusedError, socket.timeout, OSError) as exc:
                raise HrmaUnavailable(
                    f'HRMA is not reachable at {self.base_url} ({exc.__class__.__name__})'
                ) from None
            conn.sock.settimeout(read_timeout)
            headers = {'Host': f'{limits.HRMA_HOST}:{self.port}',
                       'Accept': 'application/json'}
            if body is not None:
                headers['Content-Type'] = 'application/json'
            try:
                conn.request(method, path, body=body, headers=headers)
                resp = conn.getresponse()
                data = resp.read(limits.MAX_HRMA_RESPONSE_BYTES + 1)
            except socket.timeout:
                raise HrmaUnavailable(
                    f'HRMA did not answer {path} within {read_timeout:.0f} s') from None
            except (ConnectionError, http.client.HTTPException, OSError) as exc:
                raise HrmaUnavailable(
                    f'HRMA connection failed during {path} ({exc.__class__.__name__})'
                ) from None
            if len(data) > limits.MAX_HRMA_RESPONSE_BYTES:
                raise HrmaBadResponse(
                    f'{path}: response exceeds {limits.MAX_HRMA_RESPONSE_BYTES} bytes')
            ctype = (resp.getheader('Content-Type') or '').split(';')[0].strip()
            return resp.status, ctype, data
        finally:
            conn.close()

    @staticmethod
    def _parse_json(path: str, ctype: str, data: bytes) -> Any:
        if ctype != 'application/json':
            raise HrmaBadResponse(f'{path}: expected application/json, got {ctype or "none"}')
        try:
            return json.loads(data.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise HrmaBadResponse(f'{path}: response is not valid JSON') from None

    def _raise_for_status(self, path: str, status: int, ctype: str, data: bytes):
        if status < 400:
            return
        try:
            body = self._parse_json(path, ctype, data)
        except HrmaBadResponse:
            body = {'non_json_body': data[:2000].decode('utf-8', 'replace')}
        raise HrmaRejected(path, status, body)

    def get_json(self, path: str, read_timeout: float) -> Dict[str, Any]:
        status, ctype, data = self._request('GET', path, None, read_timeout)
        self._raise_for_status(path, status, ctype, data)
        doc = self._parse_json(path, ctype, data)
        if not isinstance(doc, dict):
            raise HrmaBadResponse(f'{path}: expected a JSON object')
        return doc

    def post_json(self, path: str, payload: Dict[str, Any],
                  read_timeout: float) -> Tuple[Dict[str, Any], int]:
        """JSON gönder, JSON al. ``(gövde, yanıt bayt sayısı)`` döner."""
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        status, ctype, data = self._request('POST', path, body, read_timeout)
        self._raise_for_status(path, status, ctype, data)
        doc = self._parse_json(path, ctype, data)
        if not isinstance(doc, dict):
            raise HrmaBadResponse(f'{path}: expected a JSON object')
        return doc, len(data)

    def post_for_file(self, path: str, payload: Dict[str, Any],
                      expected_type: str, read_timeout: float) -> bytes:
        """JSON gönder, dosya al (ör. STEP ZIP). Tür denetlenir."""
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        status, ctype, data = self._request('POST', path, body, read_timeout)
        self._raise_for_status(path, status, ctype, data)
        if ctype != expected_type:
            raise HrmaBadResponse(f'{path}: expected {expected_type}, got {ctype or "none"}')
        return data
