"""Sağlayıcıdan bağımsız sohbet oturumu: tur, onay, durum, süre sınırları.

Alt sınıflar (``claude_client``, ``codex_client``) yalnız sağlayıcının
iletilerini buradaki yardımcılara çevirir; olay biçimi, onay bileti, metin
temizliği ve sınırlar TEK yerdedir.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from hrma.ai_bridge import limits, tickets, tool_summary, wiring
from hrma.ai_bridge.events import EventLog
from hrma.ai_bridge.executables import ProviderUnavailable, build_env, read_version
from hrma.ai_bridge.process import ManagedProcess
from hrma.ai_bridge.textsafe import StreamCleaner, clean_args, clean_text

#: Günlüğe yalnız sabit kodlar ve istisna SINIF adı yazılır; ileti metni,
#: hesap bilgisi, sağlayıcı çıktısı ASLA.
log = logging.getLogger('hrma.ai_bridge')


class SessionBusy(Exception):
    """Aynı anda tek tur."""


class Approval:
    __slots__ = ('id', 'tool', 'args', 'reply', 'deadline', 'ref')

    def __init__(self, tool: str, args: Dict[str, Any], reply: Callable[[bool], None],
                 ref: Any):
        self.id = secrets.token_hex(8)
        self.tool = tool
        self.args = args
        self.reply = reply
        self.ref = ref
        self.deadline = time.monotonic() + limits.APPROVAL_TIMEOUT_S


class ProviderSession:
    provider = ''

    def __init__(self, host):
        #: ``manager.Bridge``: dizinler, ikili bulucu, tarayıcı açıcı.
        self.host = host
        self.log = EventLog()
        self.lock = threading.RLock()
        self.proc = None
        self.closed = False
        self._check_lock = threading.Lock()
        self.prefix: Optional[List[str]] = None
        self.version: Optional[str] = None
        self.problem: Optional[str] = None
        self.checked = False
        self.checking = False
        self.auth = 'unknown'          # unknown | signed_in | signed_out
        self.auth_kind: Optional[str] = None   # subscription | api_key | other
        self.starting = False
        self.turn: Optional[str] = None
        self.turn_deadline = 0.0
        self.interrupt_deadline: Optional[float] = None
        self.interrupted = False
        self.turn_chars = 0
        self.last_activity = time.monotonic()
        self.approvals: Dict[str, Approval] = {}
        self.login_active = False
        self.login_text = ''
        self.login_url: Optional[str] = None
        self.login_deadline = 0.0
        #: Sağlayıcı hata verdi: sonraki iletiden önce giriş durumu yeniden sorulur.
        self.recheck_auth = False
        self._cleaners: Dict[str, StreamCleaner] = {}
        #: ``result_id`` -> hesap özeti: onay kartı neyin yazılacağını gösterir.
        self._designs: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Alt sınıfın sağladıkları
    # ------------------------------------------------------------------
    def _read_auth(self, port: int) -> None:
        raise NotImplementedError

    def _submit(self, text: str, port: int, turn: str) -> None:
        raise NotImplementedError

    def _send_interrupt(self) -> None:
        raise NotImplementedError

    def _login_start(self, port: int) -> None:
        raise NotImplementedError

    def _login_cancel(self) -> None:
        raise NotImplementedError

    def _forget_conversation(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Durum
    # ------------------------------------------------------------------
    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            proc = 'starting' if self.starting else \
                'ready' if self.proc is not None else 'stopped'
            return {
                'provider': self.provider, 'checked': self.checked,
                'checking': self.checking, 'version': self.version,
                'problem': self.problem, 'auth': self.auth,
                'auth_kind': self.auth_kind, 'process': proc,
                'busy': self.turn is not None,
                'login': {'active': self.login_active, 'text': self.login_text,
                          'can_open': self.login_url is not None},
                'approvals': [self._approval_view(a) for a in self.approvals.values()],
            }

    # ------------------------------------------------------------------
    # Kurulum + giriş denetimi
    # ------------------------------------------------------------------
    def command(self, *args: str) -> List[str]:
        prefix = self.prefix
        if prefix is None:
            raise ProviderUnavailable('not_installed')
        return prefix + list(args)

    def env(self) -> Dict[str, str]:
        return build_env(self.provider, self.command())

    def ensure_installed(self, refresh: bool = False) -> None:
        """``refresh``: kullanıcı CLI'ı yeni kurmuş ya da güncellemiş olabilir."""
        if self.prefix is not None and not refresh:
            return
        try:
            prefix = self.host.find_executable(self.provider)
            version = read_version(prefix, build_env(self.provider, prefix),
                                   self.host.workspace())
            with self.lock:
                self.version = '.'.join(str(v) for v in version)
            if version < limits.MIN_VERSION[self.provider]:
                raise ProviderUnavailable('version_too_old')
        except ProviderUnavailable:
            self.prefix = None
            raise
        # Tek atama: süren bir gönderim hiçbir an "kurulu değil" görmez.
        self.prefix = prefix

    def check(self, port: int) -> bool:
        """Kurulu mu, sürümü uygun mu, giriş yapılmış mı (arka planda)."""
        with self.lock:
            if self.checking:
                return False
            self.checking = True
            self.problem = None
            self.touch()
        self._spawn(self._check, port)
        return True

    def _check(self, port: int) -> None:
        try:
            self._check_now(port)
        except ProviderUnavailable as exc:
            self._set_problem(exc)
        finally:
            with self.lock:
                self.checking = False
                self.checked = True

    def _check_now(self, port: int) -> None:
        with self._check_lock:
            self.ensure_installed(refresh=self.proc is None)
            self._read_auth(port)
            self.recheck_auth = False

    def _set_problem(self, exc: ProviderUnavailable) -> None:
        log.warning('ai_bridge %s unavailable: %s', self.provider, exc.code)
        with self.lock:
            self.problem = exc.code

    def _spawn(self, target, *args) -> None:
        def run():
            try:
                target(*args)
            except ProviderUnavailable as exc:
                self._set_problem(exc)
            except Exception as exc:  # son savunma: iş parçacığı sessiz ölmesin
                log.error('ai_bridge %s internal error: %s', self.provider,
                          exc.__class__.__name__)
                with self.lock:
                    self.problem = 'internal_error'
                self.finish_turn('failed', 'internal_error')
        threading.Thread(target=run, name=f'hrma-ai-{self.provider}', daemon=True).start()

    # ------------------------------------------------------------------
    # Tur
    # ------------------------------------------------------------------
    def send(self, text: str, port: int, context: str = '') -> str:
        with self.lock:
            if self.turn is not None or self.login_active:
                raise SessionBusy()
            self.turn = secrets.token_hex(8)
            self.turn_deadline = time.monotonic() + limits.TURN_TIMEOUT_S
            self.interrupted = False
            self.interrupt_deadline = None
            self.turn_chars = 0
            self._cleaners.clear()
            self.touch()
            turn = self.turn
        self.log.add('user_message', text=clean_text(text), context_chars=len(context))
        self.log.add('turn_started', turn=turn)
        self._spawn(self._send, text + ('\n\n' + context if context else ''), port, turn)
        return turn

    def _send(self, text: str, port: int, turn: str) -> None:
        try:
            if self.auth != 'signed_in' or self.prefix is None or self.recheck_auth:
                self._check_now(port)
                with self.lock:
                    self.checked = True
            if self.auth != 'signed_in':
                raise ProviderUnavailable('signed_out')
            with self.lock:
                self.problem = None
                if self.turn != turn or self.interrupted:
                    cancelled = True
                else:
                    cancelled = False
            if cancelled:
                self.finish_turn('interrupted', '', turn)
                return
            self._submit(text, port, turn)
        except ProviderUnavailable as exc:
            if exc.code != 'signed_out':
                self._set_problem(exc)
            self.log.add('error', code=exc.code,
                         detail=clean_text(exc.detail, limits.MAX_DETAIL_CHARS))
            self.finish_turn('failed', exc.code, turn)

    def finish_turn(self, outcome: str, code: str, turn: Optional[str] = None) -> bool:
        with self.lock:
            if self.turn is None or (turn is not None and self.turn != turn):
                return False
            if self.interrupted and outcome == 'failed':
                outcome, code = 'interrupted', ''
            done, self.turn = self.turn, None
            self.interrupt_deadline = None
            pending = list(self.approvals.values())
            self.approvals.clear()
            self.touch()
        for approval in pending:
            self.log.add('approval_resolved', approval=approval.id, decision='cancelled')
        self.log.add('turn_finished', turn=done, outcome=outcome, code=code)
        return True

    def interrupt(self) -> bool:
        with self.lock:
            if self.turn is None:
                return False
            self.interrupted = True
            if self.interrupt_deadline is None:
                self.interrupt_deadline = time.monotonic() + limits.INTERRUPT_GRACE_S
            pending = list(self.approvals)
        for approval_id in pending:
            self.resolve_approval(approval_id, False, 'cancelled')
        self._send_interrupt()
        return True

    def new_chat(self) -> None:
        self.stop_process()
        self._forget_conversation()
        with self.lock:
            self.turn = None
            self.interrupt_deadline = None
            self.approvals.clear()
            self._designs.clear()
        self.log.reset()

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    # ------------------------------------------------------------------
    # Süreç
    # ------------------------------------------------------------------
    def launch(self, argv: List[str], on_message: Callable[[Dict[str, Any]], None]):
        """Satır başına JSON konuşan sağlayıcı sürecini açar."""
        def on_output(proc, line: bytes) -> None:
            with self.lock:
                if self.proc is not proc:
                    return          # kapatılmış sürecin artığı
            try:
                message = json.loads(line)
            except (ValueError, UnicodeDecodeError, RecursionError):
                return
            if isinstance(message, dict):
                try:
                    on_message(message)
                except Exception as exc:  # tek bozuk ileti okuyucuyu öldürmesin
                    log.error('ai_bridge %s bad message: %s', self.provider,
                              exc.__class__.__name__)

        try:
            proc = ManagedProcess(argv, self.host.workspace(), self.env(),
                                  on_output=on_output, on_exit=self.process_exited,
                                  on_oversize=lambda: self.notice('line_dropped'))
        except OSError as exc:
            raise ProviderUnavailable('cli_start_failed', exc.__class__.__name__) from None
        with self.lock:
            refused = self.closed
            if not refused:
                # Boşta süresi sürecin açılışından sayılır. HRMA'nın açılışından
                # sayılınca bekçi, 15 dakikadır açık programda yeni süreci hemen
                # kapatıyordu (25 Ara 2026: panel "kullanılamıyor" dedi).
                self.touch()
                self.proc = proc
        proc.start()
        if refused:             # HRMA kapanırken açıldı: ardında süreç kalmaz
            proc.stop()
            raise ProviderUnavailable('shutdown')
        return proc

    def _detach(self):
        """Süreci oturumdan ayırır: bundan sonra gelen hiçbir satır işlenmez."""
        with self.lock:
            proc, self.proc = self.proc, None
            self.starting = False
        return proc

    def stop_process(self) -> None:
        proc = self._detach()
        if proc is not None:
            proc.stop()

    def fail_closed(self, code: str, detail: str = '') -> None:
        """Güvenlik beklentisi tutmadı: süreç HEMEN kapanır, tur biter."""
        log.error('ai_bridge %s refused: %s', self.provider, code)
        with self.lock:
            self.problem = code
            turn = self.turn
        self.log.add('error', code=code, detail=clean_text(detail, limits.MAX_DETAIL_CHARS))
        proc = self._detach()
        self.finish_turn('failed', code, turn)
        if proc is not None:
            # Okuyucu iş parçacığından çağrılır; kapatma onu beklemesin.
            self._spawn(proc.stop)

    def process_exited(self, proc, code: int) -> None:
        with self.lock:
            if self.proc is not proc:
                return          # bilerek kapatıldı
            self.proc = None
            self.starting = False
            turn = self.turn
        log.warning('ai_bridge %s process exited with code %s', self.provider, code)
        if turn is not None:
            if not self.interrupted:
                self.log.add('error', code='process_exited', detail=str(code))
            self.finish_turn('failed', 'process_exited', turn)

    # ------------------------------------------------------------------
    # Olay yardımcıları
    # ------------------------------------------------------------------
    def delta(self, msg: str, text: str) -> None:
        if not isinstance(text, str) or not text:
            return
        with self.lock:
            if self.turn is None:
                return
            self.touch()
            self.turn_chars += len(text)
            over = self.turn_chars > limits.MAX_TURN_CHARS
            cleaned = self._cleaners.setdefault(msg, StreamCleaner()).feed(text)
        if over:
            if self.interrupt_deadline is None:
                self.log.add('notice', code='output_limit',
                             params={'max': limits.MAX_TURN_CHARS})
                self.interrupt()
            return
        if cleaned:
            self.log.add('text_delta', msg=msg, text=cleaned)

    def message(self, msg: str, text: str) -> None:
        with self.lock:
            self._cleaners.pop(msg, None)
            self.touch()
        cleaned = clean_text(text, limits.MAX_TURN_CHARS)
        if cleaned.strip():
            self.log.add('message', msg=msg, text=cleaned)

    def tool_started(self, call: str, tool: str) -> None:
        self.touch()
        self.log.add('tool_started', call=clean_text(call, 100), tool=tool)

    def tool_finished(self, call: str, tool: str, ok: bool, data: Any,
                      fallback: Any = '') -> None:
        self.touch()
        summary = tool_summary.summarize(tool, data) if ok else {}
        result_id = data.get('result_id') if isinstance(data, dict) else None
        if ok and tool == 'hrma_calculate_motor' and isinstance(result_id, str):
            with self.lock:
                self._designs[result_id] = summary
                while len(self._designs) > limits.MAX_DESIGNS:
                    del self._designs[next(iter(self._designs))]
        self.log.add('tool_finished', call=clean_text(call, 100), tool=tool, ok=bool(ok),
                     summary=summary,
                     detail='' if ok else tool_summary.error_detail(data, fallback))

    def notice(self, code: str, **params: Any) -> None:
        self.log.add('notice', code=code, params=clean_args(params, 200))

    # ------------------------------------------------------------------
    # Onay
    # ------------------------------------------------------------------
    def _approval_view(self, approval: Approval) -> Dict[str, Any]:
        """Kartın içeriği. ``design`` modelin SÖYLEDİĞİ değil, HRMA'nın o
        ``result_id`` için hesapladığıdır; bilinmiyorsa ``None``."""
        result_id = approval.args.get('result_id')
        return {'approval': approval.id, 'tool': approval.tool,
                'args': clean_args(approval.args, limits.MAX_ARG_CHARS),
                'overwrites': approval.args.get('overwrite') is True,
                'design': self._designs.get(result_id)
                if isinstance(result_id, str) else None}

    def ask_approval(self, tool: str, args: Any, reply: Callable[[bool], None],
                     ref: Any = None) -> None:
        """Yalnız HRMA'nın yazan araçları sorulur; gerisi sorulmadan reddedilir."""
        if tool not in wiring.WRITE_TOOLS or not isinstance(args, dict):
            self.notice('request_declined', kind='tool' if tool else 'unknown')
            reply(False)
            return
        with self.lock:
            if self.turn is None or self.interrupted:
                refused = True
            else:
                refused = False
                approval = Approval(tool, args, reply, ref)
                self.approvals[approval.id] = approval
                self.touch()
        if refused:
            reply(False)
            return
        self.log.add('approval_requested', **self._approval_view(approval))

    def resolve_approval(self, approval_id: str, approve: bool,
                         decision: Optional[str] = None) -> bool:
        with self.lock:
            approval = self.approvals.pop(approval_id, None)
            self.touch()
        if approval is None:
            return False
        if approve:
            try:
                tickets.write_ticket(self.host.ticket_dir(), approval.tool, approval.args)
            except (OSError, TypeError, ValueError) as exc:
                log.error('ai_bridge ticket write failed: %s', exc.__class__.__name__)
                self.log.add('error', code='approval_not_recorded', detail='')
                approve, decision = False, 'cancelled'
        approval.reply(bool(approve))
        self.log.add('approval_resolved', approval=approval.id,
                     decision=decision or ('approve' if approve else 'decline'))
        return True

    def drop_approval_ref(self, ref: Any) -> None:
        """Sağlayıcı soruyu geri çekti (tur bitti ya da iptal)."""
        with self.lock:
            gone = [a for a in self.approvals.values() if a.ref == ref]
            for approval in gone:
                del self.approvals[approval.id]
        for approval in gone:
            self.log.add('approval_resolved', approval=approval.id, decision='cancelled')

    # ------------------------------------------------------------------
    # Giriş
    # ------------------------------------------------------------------
    def login_start(self, port: int) -> bool:
        with self.lock:
            if self.login_active or self.turn is not None:
                raise SessionBusy()
            self.login_active = True
            self.login_text = ''
            self.login_url = None
            self.login_deadline = time.monotonic() + limits.LOGIN_TIMEOUT_S
            self.problem = None
        self.log.add('login', state='started', code='')
        self._spawn(self._login_run, port)
        return True

    def _login_run(self, port: int) -> None:
        try:
            self.ensure_installed()
            self._login_start(port)
        except ProviderUnavailable as exc:
            self._set_problem(exc)
            self.login_finished('failed', exc.code)

    def login_finished(self, state: str, code: str = '') -> bool:
        with self.lock:
            if not self.login_active:
                return False
            self.login_active = False
            self.login_text = ''
            self.login_url = None
        self.log.add('login', state=state, code=code)
        return True

    def login_cancel(self) -> bool:
        if not self.login_finished('cancelled'):
            return False
        self._login_cancel()
        return True

    def login_input(self, text: str) -> bool:
        """Yalnız Claude CLI'ı kod isterse; saklanmaz, günlüğe yazılmaz."""
        return False

    def login_open(self) -> bool:
        with self.lock:
            url = self.login_url
        return url is not None and self.host.open_login_url(self.provider, url)

    # ------------------------------------------------------------------
    # Bekçi (manager.Bridge her WATCHDOG_PERIOD_S'de çağırır)
    # ------------------------------------------------------------------
    def tick(self, now: float, last_poll: float) -> None:
        with self.lock:
            expired = [a.id for a in self.approvals.values() if now > a.deadline]
            turn = self.turn
            overdue = turn is not None and now > self.turn_deadline \
                and self.interrupt_deadline is None
            stuck = turn is not None and self.interrupt_deadline is not None \
                and now > self.interrupt_deadline
            busy = turn is not None or self.login_active
            login_over = self.login_active and now > self.login_deadline
            running = self.proc is not None
            idle = running and not busy and now - self.last_activity > limits.IDLE_STOP_S
        for approval_id in expired:
            self.resolve_approval(approval_id, False, 'expired')
        if login_over:
            self.login_finished('failed', 'login_timeout')
            self._login_cancel()
        if overdue:
            self.notice('turn_timeout', seconds=int(limits.TURN_TIMEOUT_S))
            self.interrupt()
        if stuck:
            # Sağlayıcı durdur isteğine uymadı.
            self.stop_process()
            self.finish_turn('interrupted', '', turn)
        lease = limits.LEASE_BUSY_S if busy else limits.LEASE_IDLE_S
        gone = now - last_poll > lease
        if (running or busy) and gone:
            log.info('ai_bridge %s stopped: panel gone', self.provider)
            if self.login_active:
                self.login_cancel()
            self.stop_process()
            self.finish_turn('failed', 'panel_gone', turn)
        elif idle:
            self.stop_process()

    def shutdown(self) -> None:
        with self.lock:
            self.closed = True
        if self.login_active:
            self.login_cancel()
        turn = self.turn
        self.stop_process()
        self.finish_turn('failed', 'shutdown', turn)
