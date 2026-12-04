"""Attended, bounded enrollment fixture. All local decisions stay off the wire."""

import asyncio
import hashlib
import threading

from authority import Authority, DENIED
from mac_approval import signed_review


class PhoneHost:
    def __init__(self, folder, host, ca, helper, audit, context, automated=None):
        self.auth = Authority(folder / "auth.sqlite", host, ca)
        self.helper = helper
        self.audit = audit
        self.automated = automated
        self.challenge = None
        self.pending_cert = None
        self.attempts = 0
        self.review = None
        self.closed = threading.Event()
        self.loop, self.host = context

    def counts(self, event):
        with self.auth.tx() as db:
            rows = {
                name: db.execute(
                    f"SELECT count(*) FROM {name} WHERE state='active'"
                ).fetchone()[0]
                for name in ("pairing", "session")
            }
        self.audit(event, case=self.challenge, **rows)

    async def approve(self, ceremony):
        decision = asyncio.create_task(
            signed_review(
                self.host,
                self.auth,
                ceremony,
                self.helper,
                "962554J6D3",
                fixture_action=self.automated,
            )
        )
        try:
            while not decision.done() and not self.closed.is_set():
                await asyncio.sleep(0.05)
            if decision.done():
                self.counts("local-" + decision.result()["result"])
        finally:
            if not decision.done():
                self.host.stopping.set()
            await decision

    def respond(self, request, cert):
        if set(request) != {"route", "body"}:
            return DENIED
        route, body = request["route"], request["body"]
        if not isinstance(body, dict) or not all(type(v) is str for v in body.values()):
            return DENIED
        if route == "challenge" and body == {}:
            if self.attempts >= 4 or (self.review and not self.review.done()):
                return DENIED
            if self.challenge:
                with self.auth.tx() as db:
                    state = db.execute(
                        "SELECT state,until FROM challenge WHERE id=?",
                        (self.challenge,),
                    ).fetchone()
                    paired = db.execute(
                        "SELECT state FROM pairing WHERE challenge=?", (self.challenge,)
                    ).fetchone()
                    if paired and paired[0] == "active":
                        return DENIED
                    if (
                        state[0] in ("issued", "pending")
                        and state[1] > self.auth.clock()
                    ):
                        return DENIED
            challenge = self.auth.issue()
            self.challenge = challenge["id"]
            self.pending_cert = self.review = None
            self.attempts += 1
            self.counts("challenge")
            return challenge
        if route == "redeem":
            if body.get("id") != self.challenge or "statement" not in body:
                return DENIED
            result = self.auth.rpc(route, body, None)
            if result.get("result") == "pending":
                self.pending_cert = result["certificate"]
                review = self.auth.review(self.challenge)
                with self.auth.tx() as db:
                    marker = db.execute(
                        "SELECT marker FROM installation_binding WHERE host=? AND installation=? AND fingerprint=?",
                        (self.auth.host, review["installation"], review["fingerprint"]),
                    ).fetchone()[0]
                self.audit(
                    "host-independent-verify", case=self.challenge,
                    markerSHA256=hashlib.sha256(marker.encode()).hexdigest(),
                    spkiSHA256=review["fingerprint"],
                    installationSHA256=hashlib.sha256(
                        review["installation"].encode()
                    ).hexdigest(),
                )
            return result
        if (
            not cert
            or cert != self.pending_cert
            or route not in ("status", "bootstrap", "refresh", "check")
        ):
            return DENIED
        result = self.auth.rpc(route, body, cert)
        if (
            route == "bootstrap"
            and result == DENIED
            and self.review is None
            and self.auth.review(self.challenge)
        ):
            self.counts("before-local-approval")
            self.review = asyncio.run_coroutine_threadsafe(
                self.approve(self.challenge), self.loop
            )
        if route in ("bootstrap", "refresh") and result.get("result") == "issued":
            self.counts(route)
        if route == "check" and result.get("result") == "pairing.status":
            # This isolated Host revokes immediately after proving the rotated credential works.
            self.auth.revoke(self.challenge)
            self.counts("host-revoked")
        return result

    def close(self):
        self.closed.set()
        try:
            if self.review:
                self.review.result()
        finally:
            if self.challenge:
                self.auth.revoke(self.challenge)
            self.counts("authority-closed")
