"""Minimal FIX 4.4 initiator over asyncio — enough for a liquidity provider's
pricing and trading sessions (PrimeXM XCore today).

What it does:
  * frames, checksums and parses messages (FixParser / encode)
  * logs on, heartbeats, answers TestRequests, detects a dead link
  * reconnects with backoff, forever, until stop()
  * hands every application message to the owner's on_message callback

Inbound gaps: a pricing session (recover_gaps=False) logs and accepts them —
stale quotes are useless. A trading session (recover_gaps=True) asks for the
missing messages once with a ResendRequest (7=first missing, 16=0), as the
PrimeXM Taker API spec allows in both directions, so an ExecutionReport sent
while the link was down is not lost; the replays (43=Y) are handed to the
owner, which de-duplicates them on ExecID. Requests are rate-limited.
When the counterparty asks US to resend, we answer with a
SequenceReset-GapFill: replaying an old order hours later is never wanted.

PrimeXM resets every session's numbers in a weekly window, Fri 17:00:00 –
17:05:30 America/New_York. With weekly_seq_reset=True a 141=N session that
was last active before that window starts again at 1.

Sequence numbers live on the session object. With reset_on_logon=True (a
pricing session, 141=Y) both sides start at 1 on every logon. A trading
session (141=N) must carry them across reconnects; the owner can read and
seed out_seq / in_seq to persist them.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import ssl
import time
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger("fix44")

SOH = "\x01"
BEGIN_STRING = "FIX.4.4"

Field = Tuple[str, str]
Message = List[Field]


def fix_timestamp(dt: Optional[datetime] = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.strftime("%Y%m%d-%H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def _ny_utc_offset_hours(dt_utc: datetime) -> int:
    """New York's UTC offset (US daylight time: 2nd Sunday of March 07:00 UTC
    to 1st Sunday of November 06:00 UTC). No tz database needed."""
    y = dt_utc.year
    mar1 = datetime(y, 3, 1, tzinfo=timezone.utc)
    dst_start = mar1 + timedelta(days=(6 - mar1.weekday()) % 7 + 7, hours=7)
    nov1 = datetime(y, 11, 1, tzinfo=timezone.utc)
    dst_end = nov1 + timedelta(days=(6 - nov1.weekday()) % 7, hours=6)
    return -4 if dst_start <= dt_utc < dst_end else -5


def new_york_time(dt_utc: Optional[datetime] = None) -> datetime:
    """Wall-clock New York time (naive) for a UTC moment."""
    dt_utc = dt_utc or datetime.now(timezone.utc)
    return (dt_utc + timedelta(hours=_ny_utc_offset_hours(dt_utc))).replace(tzinfo=None)


def last_weekly_reset(now: Optional[datetime] = None) -> datetime:
    """The latest Friday 17:05:00 New York (UTC) at or before `now`: inside
    PrimeXM's weekly sequence-reset window."""
    now = now or datetime.now(timezone.utc)
    ny = new_york_time(now)
    cand = (ny - timedelta(days=(ny.weekday() - 4) % 7)).replace(hour=17, minute=5, second=0, microsecond=0)
    if cand > ny:
        cand -= timedelta(days=7)
    guess = cand.replace(tzinfo=timezone.utc) + timedelta(hours=5)
    return cand.replace(tzinfo=timezone.utc) - timedelta(hours=_ny_utc_offset_hours(guess))


def encode(
    msg_type: str,
    sender_comp_id: str,
    target_comp_id: str,
    seq: int,
    fields: Iterable[Field] = (),
    *,
    sending_time: Optional[str] = None,
    begin_string: str = BEGIN_STRING,
) -> bytes:
    """Build one wire message. `fields` keeps its order, so repeating groups
    are written exactly as given."""
    header: List[Field] = [
        ("35", msg_type),
        ("49", sender_comp_id),
        ("56", target_comp_id),
        ("34", str(seq)),
        ("52", sending_time or fix_timestamp()),
    ]
    body = "".join(f"{t}={v}{SOH}" for t, v in [*header, *fields]).encode()
    head = f"8={begin_string}{SOH}9={len(body)}{SOH}".encode()
    msg = head + body
    return msg + f"10={sum(msg) % 256:03d}{SOH}".encode()


def get(msg: Sequence[Field], tag: str) -> Optional[str]:
    """First value of `tag`, or None."""
    for t, v in msg:
        if t == tag:
            return v
    return None


def pretty(msg: Sequence[Field]) -> str:
    """Loggable form with the password masked."""
    return "|".join(f"{t}={'***' if t == '554' else v}" for t, v in msg)


class FixParser:
    """Turns a TCP byte stream into parsed messages.

    Frames on BodyLength (tag 9), not on the first `10=`, so a value that
    happens to contain "10=" can't split a message. A bad checksum or a
    garbled frame drops bytes up to the next "8=FIX" and carries on."""

    _START = b"8=FIX"

    def __init__(self) -> None:
        self._buf = bytearray()
        self.bad_frames = 0

    def feed(self, data: bytes) -> List[Message]:
        self._buf += data
        out: List[Message] = []
        while True:
            start = self._buf.find(self._START)
            if start < 0:
                # keep a possible partial "8=FI" at the tail
                del self._buf[: max(0, len(self._buf) - len(self._START))]
                return out
            if start:
                del self._buf[:start]
            first_soh = self._buf.find(b"\x01")
            if first_soh < 0:
                return out
            len_end = self._buf.find(b"\x01", first_soh + 1)
            if len_end < 0:
                return out
            len_field = bytes(self._buf[first_soh + 1 : len_end])
            if not len_field.startswith(b"9="):
                self._resync()
                continue
            try:
                body_len = int(len_field[2:])
            except ValueError:
                self._resync()
                continue
            body_end = len_end + 1 + body_len
            frame_end = body_end + 7  # "10=NNN\x01"
            if len(self._buf) < frame_end:
                return out
            trailer = bytes(self._buf[body_end:frame_end])
            if not (trailer.startswith(b"10=") and trailer.endswith(b"\x01")):
                self._resync()
                continue
            raw = bytes(self._buf[:body_end])
            try:
                ok = int(trailer[3:6]) == sum(raw) % 256
            except ValueError:
                ok = False
            if not ok:
                self._resync()
                continue
            del self._buf[:frame_end]
            out.append(self._split(raw))

    def _resync(self) -> None:
        self.bad_frames += 1
        nxt = self._buf.find(self._START, 1)
        if nxt < 0:
            self._buf.clear()
        else:
            del self._buf[:nxt]

    @staticmethod
    def _split(raw: bytes) -> Message:
        msg: Message = []
        for part in raw.decode("ascii", errors="replace").split(SOH):
            if not part:
                continue
            tag, _, value = part.partition("=")
            msg.append((tag, value))
        return msg


_EXPECTED_SEQ = re.compile(r"expect(?:ing|ed)?\D{0,20}(\d+)", re.IGNORECASE)


def _expected_seq(text: str) -> Optional[int]:
    """The sequence number a 'MsgSeqNum too low/high, expecting N' logout asks for."""
    t = (text or "").lower()
    if not ("low" in t or "high" in t):
        return None
    m = _EXPECTED_SEQ.search(text)
    return int(m.group(1)) if m else None


OnMessage = Callable[[str, Message], Awaitable[None]]
OnLogon = Callable[[], Awaitable[None]]


class FixSession:
    """One FIX initiator session that keeps itself connected."""

    LOGON_TIMEOUT_SEC = 10.0
    BACKOFF_START_SEC = 2.0
    BACKOFF_MAX_SEC = 60.0

    def __init__(
        self,
        *,
        name: str,
        host: str,
        port: int,
        sender_comp_id: str,
        target_comp_id: str,
        username: str,
        password: str,
        use_ssl: bool = False,
        reset_on_logon: bool = True,
        heartbeat_sec: int = 30,
        on_message: Optional[OnMessage] = None,
        on_logon: Optional[OnLogon] = None,
        log_messages: bool = False,
        recover_gaps: bool = False,
        weekly_seq_reset: bool = False,
    ) -> None:
        self.name = name
        self.host = host
        self.port = int(port)
        self.sender_comp_id = sender_comp_id
        self.target_comp_id = target_comp_id
        self.username = username
        self.password = password
        self.use_ssl = use_ssl
        self.reset_on_logon = reset_on_logon
        self.heartbeat_sec = max(5, int(heartbeat_sec))
        self.on_message = on_message
        self.on_logon = on_logon
        # Log every message in and out (password masked). For a trading
        # session that's a handful a minute and it's what the LP asks for when
        # something goes wrong; a price stream would flood the log.
        self.log_messages = log_messages
        self.recover_gaps = recover_gaps
        self.weekly_seq_reset = weekly_seq_reset

        self.out_seq = 1  # next MsgSeqNum we send
        self.in_seq = 1   # next MsgSeqNum we expect
        self.logged_on = False
        self.last_logout_text: Optional[str] = None
        # Wall-clock time of the last message in or out (the owner persists
        # it with the sequence numbers, for the weekly reset).
        self.last_activity = 0.0
        self._missing: set = set()        # inbound numbers asked for, not yet received
        self._resend_sent_at = 0.0
        self._resends_this_conn = 0

        self._running = False
        self._writer: Optional[asyncio.StreamWriter] = None
        self._send_lock = asyncio.Lock()
        self._last_sent = 0.0
        self._last_recv = 0.0
        self._test_req_pending: Optional[str] = None
        self._logon_event = asyncio.Event()
        self._log = logging.getLogger(f"fix44.{name}")

    # ── public ────────────────────────────────────────────────────────
    async def run_forever(self) -> None:
        self._running = True
        backoff = self.BACKOFF_START_SEC
        while self._running:
            started = time.monotonic()
            try:
                await self._run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._running:  # not just our own stop() closing the socket
                    self._log.warning("session error: %s", str(exc) or repr(exc))
            finally:
                await self._close()
            if not self._running:
                break
            # A session that stayed up for a while earns a fast reconnect.
            if time.monotonic() - started > 120:
                backoff = self.BACKOFF_START_SEC
            self._log.info("reconnecting in %.0fs", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.BACKOFF_MAX_SEC)

    async def stop(self) -> None:
        self._running = False
        if self._writer and self.logged_on:
            with contextlib.suppress(Exception):
                await self.send("5", [])
        await self._close()

    async def send(self, msg_type: str, fields: Iterable[Field] = (),
                   on_seq: Optional[Callable[[int], None]] = None) -> int:
        """Send one message; returns its MsgSeqNum. `on_seq` is called with
        that number before the bytes leave, so a reply can't beat it."""
        async with self._send_lock:
            w = self._writer
            if w is None:
                raise ConnectionError(f"{self.name}: not connected")
            fields = list(fields)
            seq = self.out_seq
            if on_seq:
                on_seq(seq)
            w.write(encode(msg_type, self.sender_comp_id, self.target_comp_id, seq, fields))
            if self.log_messages:
                self._log.info("OUT 35=%s|34=%d|%s", msg_type, seq, pretty(fields))
            self.out_seq += 1
            self._last_sent = time.monotonic()
            self.last_activity = time.time()
            await w.drain()
            return seq

    async def disconnect(self) -> None:
        """Drop the link; run_forever reconnects (and the owner resubscribes)."""
        await self._close()

    # ── one connection ────────────────────────────────────────────────
    async def _run_once(self) -> None:
        ssl_ctx = None
        if self.use_ssl:
            # PrimeXM trading sessions use a self-signed certificate.
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE
            ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self._log.info("connecting to %s:%s", self.host, self.port)
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, ssl=ssl_ctx), timeout=15
            )
        except asyncio.TimeoutError:
            # Live LP endpoints drop packets from IPs they haven't whitelisted.
            raise ConnectionError(
                f"no TCP answer from {self.host}:{self.port} in 15s — "
                "is this server's public IP whitelisted with the LP?"
            ) from None
        self._writer = writer
        self._logon_event.clear()
        self.logged_on = False
        self.last_logout_text = None
        if self.reset_on_logon:
            self.out_seq = 1
            self.in_seq = 1
        elif self.weekly_seq_reset and self.last_activity:
            boundary = last_weekly_reset().timestamp()
            if self.last_activity < boundary <= time.time():
                self._log.info(
                    "PrimeXM weekly sequence reset since last activity — MsgSeqNums restart at 1 (were out=%d in=%d)",
                    self.out_seq, self.in_seq)
                self.out_seq = self.in_seq = 1
                self._missing.clear()
        self._resends_this_conn = 0
        self._resend_sent_at = 0.0
        self._last_recv = time.monotonic()
        self._test_req_pending = None

        await self.send("A", [
            ("98", "0"),
            ("108", str(self.heartbeat_sec)),
            ("141", "Y" if self.reset_on_logon else "N"),
            ("553", self.username),
            ("554", self.password),
        ])

        parser = FixParser()
        hb_task = asyncio.create_task(self._heartbeat_loop(), name=f"fix-{self.name}-hb")
        logon_deadline = time.monotonic() + self.LOGON_TIMEOUT_SEC
        try:
            while self._running:
                timeout = 1.0
                try:
                    data = await asyncio.wait_for(reader.read(65536), timeout=timeout)
                except asyncio.TimeoutError:
                    if not self.logged_on and time.monotonic() > logon_deadline:
                        raise ConnectionError("no Logon reply within %.0fs" % self.LOGON_TIMEOUT_SEC)
                    if hb_task.done():
                        hb_task.result()  # surfaces the dead-link error
                    continue
                if not data:
                    raise ConnectionError(
                        "connection closed by peer"
                        + (f" ({self.last_logout_text})" if self.last_logout_text else "")
                    )
                self._last_recv = time.monotonic()
                for msg in parser.feed(data):
                    await self._handle(msg)
                if parser.bad_frames:
                    self._log.warning("dropped %d malformed frame(s)", parser.bad_frames)
                    parser.bad_frames = 0
        finally:
            hb_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await hb_task

    async def _handle(self, msg: Message) -> None:
        msg_type = get(msg, "35") or ""
        try:
            seq = int(get(msg, "34") or 0)
        except ValueError:
            seq = 0
        poss_dup = get(msg, "43") == "Y"
        self.last_activity = time.time()
        if self.log_messages:
            self._log.info("IN  %s", pretty(msg))

        if msg_type == "4":  # SequenceReset — sets the next inbound number itself
            try:
                new_seq = int(get(msg, "36") or 0)
            except ValueError:
                new_seq = 0
            if get(msg, "123") == "Y":  # GapFill: numbers [34, 36) carry nothing
                if seq > self.in_seq:
                    await self._gap(self.in_seq, seq)
                if seq and new_seq > seq:
                    self._missing.difference_update(range(seq, new_seq))
                if new_seq > self.in_seq:
                    self.in_seq = new_seq
            elif new_seq:  # Reset mode: start over at 36
                self.in_seq = new_seq
                self._missing.clear()
            self._check_recovered()
            return

        replay = False
        if seq:
            if seq > self.in_seq:
                if not (msg_type == "A" and self.reset_on_logon):
                    await self._gap(self.in_seq, seq)
                self.in_seq = seq + 1
            elif seq < self.in_seq:
                if seq in self._missing:
                    # A message we asked to be resent: process it once.
                    self._missing.discard(seq)
                    self._check_recovered()
                    if msg_type in ("0", "1", "2", "5", "A"):
                        return
                    replay = True
                elif poss_dup:
                    return  # a replay we already have
                elif msg_type == "A":
                    # The counterparty restarted its numbering (PrimeXM's weekly
                    # reset, Fri 17:05 New York): follow it.
                    self._log.info("counterparty restarted its MsgSeqNum at %d (was expecting %d)", seq, self.in_seq)
                    self.in_seq = seq + 1
                elif msg_type != "5":
                    raise ConnectionError(f"MsgSeqNum too low: expected {self.in_seq}, got {seq}")
            else:
                self.in_seq = seq + 1

        if replay:
            if self.on_message:
                await self.on_message(msg_type, msg)
            return

        if msg_type == "A":
            self.logged_on = True
            self._logon_event.set()
            self._log.info("logged on (heartbeat %ss)", get(msg, "108") or self.heartbeat_sec)
            if self._missing and self.recover_gaps:
                await self._request_resend(min(self._missing))
            if self.on_logon:
                await self.on_logon()
        elif msg_type == "0":
            if self._test_req_pending and get(msg, "112") == self._test_req_pending:
                self._test_req_pending = None
        elif msg_type == "1":
            await self.send("0", [("112", get(msg, "112") or "")])
        elif msg_type == "2":
            await self._answer_resend(msg)
        elif msg_type == "3":
            self._log.warning("session Reject: %s", pretty(msg))
            if self.on_message:  # the owner maps 45=RefSeqNum to its order
                await self.on_message(msg_type, msg)
        elif msg_type == "5":
            self.last_logout_text = get(msg, "58") or ""
            self._log.warning("Logout from counterparty: %s", self.last_logout_text or "(no reason)")
            expected = _expected_seq(self.last_logout_text)
            if expected and expected != self.out_seq and not self.reset_on_logon:
                # "MsgSeqNum too low/high, expecting N": our stored number is
                # off (crash between saves, or PrimeXM's weekly reset).
                # Resume from theirs.
                self._log.warning("resuming outbound MsgSeqNum at %d as the counterparty expects", expected)
                self.out_seq = expected
            if self.logged_on:
                with contextlib.suppress(Exception):
                    await self.send("5", [])
            raise ConnectionError(f"logged out: {self.last_logout_text or 'no reason'}")
        elif self.on_message:
            await self.on_message(msg_type, msg)

    async def _answer_resend(self, msg: Message) -> None:
        try:
            begin = int(get(msg, "7") or 1)
        except ValueError:
            begin = 1
        if begin >= self.out_seq:
            self._log.info("ResendRequest from %d, but our next number is %d — nothing to resend", begin, self.out_seq)
            return
        self._log.info("ResendRequest from %d — answering with GapFill to %d", begin, self.out_seq)
        async with self._send_lock:
            w = self._writer
            if w is None:
                return
            now = fix_timestamp()
            w.write(encode(
                "4", self.sender_comp_id, self.target_comp_id, begin,
                [("43", "Y"), ("122", now), ("123", "Y"), ("36", str(self.out_seq))],
                sending_time=now,
            ))
            self._last_sent = time.monotonic()
            await w.drain()

    MAX_TRACKED_GAP = 5000          # a bigger jump is not a gap we can fill
    MAX_RESENDS_PER_CONN = 5
    RESEND_RETRY_SEC = 30.0

    async def _gap(self, first: int, upto: int) -> None:
        """Inbound numbers [first, upto) never arrived."""
        if not self.recover_gaps or upto - first > self.MAX_TRACKED_GAP:
            self._log.warning("inbound gap: expected %d, got %d — accepted", first, upto)
            return
        self._missing.update(range(first, upto))
        self._log.warning("inbound gap: expected %d, got %d — asking PrimeXM to resend", first, upto)
        await self._request_resend(min(self._missing))

    async def _request_resend(self, first: int) -> None:
        now = time.monotonic()
        if self._resend_sent_at and now - self._resend_sent_at < self.RESEND_RETRY_SEC:
            return  # one outstanding request (16=0 = "to the end") covers it
        if self._resends_this_conn >= self.MAX_RESENDS_PER_CONN:
            self._log.error("inbound messages %d.. still missing; not asking again on this connection", first)
            return
        self._resends_this_conn += 1
        self._resend_sent_at = now
        await self.send("2", [("7", str(first)), ("16", "0")])

    def _check_recovered(self) -> None:
        if not self._missing and self._resend_sent_at:
            self._log.info("inbound gap recovered")
            self._resend_sent_at = 0.0

    async def _heartbeat_loop(self) -> None:
        hb = self.heartbeat_sec
        while True:
            await asyncio.sleep(1.0)
            if not self.logged_on:
                continue
            now = time.monotonic()
            if now - self._last_sent >= hb:
                await self.send("0", [])
            silent = now - self._last_recv
            if self._test_req_pending is None and silent > hb * 1.2:
                self._test_req_pending = f"TR{int(time.time() * 1000)}"
                await self.send("1", [("112", self._test_req_pending)])
            elif self._test_req_pending is not None and silent > hb * 2.5:
                raise ConnectionError(f"no data for {silent:.0f}s after TestRequest — link is dead")

    async def _close(self) -> None:
        self.logged_on = False
        w, self._writer = self._writer, None
        if w is not None:
            with contextlib.suppress(Exception):
                w.close()
                await asyncio.wait_for(w.wait_closed(), timeout=3)
