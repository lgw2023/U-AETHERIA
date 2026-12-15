"""One volatile playback capability for the isolated C03 mock host."""
import asyncio
import os
from .local_speech import Job, Writer
from hashlib import sha256
from time import monotonic_ns, time
from uuid import uuid4

# SHA-256 of the frozen local WAV, not a URL supplied by a renderer.
CLIPS = {
    "你好，今天过得怎么样？": (0, "55d5f8ce0beaa616dbb8b305020ffe63da5410e739d56ca435f2e23b2726e630"),
    "我在听，你可以慢慢说。": (1, "7fd7ffec1a2d3d84f6215dca578912ec46f3d17afd6d2a01cc257cb061245ff2"),
    "原来是这样，我明白了。": (3, "4875e2756bbd8d4da64ecc722d746792d5f4fde3217512758a96c187f7cabf7c"),
    "嗯，我想一想。": (9, None),  # missing fixture, never playable
}


class OfflineMedia:
    def __init__(self):
        self.pending = self.grant = self.binding = None
        self.until = 0
        self.confirmed = None
        self.pool = Writer()
        self.writer = os.getenv("QG_LOCAL_WRITER")
        self.job = self.timer = self.draining = None

    def discard(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.job:
            self.job.cancel()
            self.draining = self.job.task
            self.job = None
        self.grant = None

    def generate(self, identity, text, request, item, now):
        job = self.job
        if job is None:
            if self.pending != item["operation"] or request != "acquire" or self.grant:
                return None
            if self.draining and not self.draining.done():
                return {"waiting": True}
            self.pending = None
            self.binding = identity
            self.job = job = Job(self.writer, text, identity, self.pool)
            job.times.update(confirmed_ns=self.confirmed, accepted=self.accepted)
        elif (now >= self.until or job.identity != identity or not isinstance(request, dict)
              or request.get("job") != job.key or request.get("offset") != job.offset
              or request.get("phase") != "generate"):
            if request != "acquire" and (job.identity == identity or isinstance(request, dict) and request.get("job") == job.key):
                self.discard()
            return None
        if self.timer:
            self.timer.cancel()
        self.until = now + 500_000_000
        self.timer = asyncio.get_running_loop().call_later(.5, self.discard)
        if job.data and job.offset == len(job.data):
            if request.get("sha256") != job.digest:
                self.discard()
                return None
            self.timer.cancel()
            self.timer = self.job = None
            self.grant = dict(playback=uuid4().hex, generation=item["generation"],
                              operation=item["operation"], reply_id=identity[-1],
                              file=job.key, sha256=job.digest)
            return dict(id=self.grant, approved_ns=now, until_ns=self.until)
        packet = job.packet()
        if job.error:
            self.discard()
        return {"synthesis": packet}

    def committed(self, operation):
        if operation == self.pending:
            self.confirmed = monotonic_ns()

    def submitted(self, operation):
        # Only newly committed user requests from this process are eligible.
        self.discard()
        self.confirmed = None
        self.pending = operation
        self.accepted = monotonic_ns()
        if self.writer and os.getenv("QG_READY") == "1":
            self.pool.prepare(self.writer)

    def retire(self, surface, generation):
        if not self.job and not self.grant:
            self.pool.close()
        if self.binding and self.binding[:2] == (surface, generation):
            self.discard()
            self.pool.close()

    def decide(self, base, status, item, turn, request):
        now = monotonic_ns()
        if now >= self.until:
            self.grant = None
        op = item["operation"]
        text = turn.get("response")
        if (turn.get("id") != op or turn.get("turn_id") != item["turn_id"]
                or turn.get("turn_state") != "completed" or not text or (not self.writer and text not in CLIPS)
                or item["expires_at"] <= time()*1000 or status["state"] != "active"
                or status["character_state"] != "active"):
            return None
        clip, digest = CLIPS.get(text, (None, None))
        reply = sha256((op + "\0" + text).encode()).hexdigest()
        identity = (base["surface_id"], base["generation"], base["outfit_scope"],
                    item["character_id"], item["conversation_id"], item["core_epoch"],
                    status["context_generation"], status["version"], status["basis_revision"][2],
                    op, item["turn_id"], reply, digest)
        if self.writer:
            if self.confirmed is None or text == "好的。" or len(text) > 128:
                return None
            identity = identity[:-1]
            if not self.grant:
                return self.generate(identity, text, request, item, now)
        if request == "acquire":
            if self.pending != op or self.grant:
                return None
            self.pending = None
            self.binding = identity
            self.grant = dict(playback=uuid4().hex, generation=item["generation"], operation=op,
                              reply_id=reply, file=clip, sha256=digest)
        elif (not self.grant or self.binding != identity or not isinstance(request, dict)
              or request.get("id") != self.grant):
            return None
        elif request.get("phase") in ("ended", "failed", "interrupted", "expired"):
            self.grant = None
            return None
        elif request.get("phase") not in ("approved", "playing", "paused"):
            return None
        self.until = now + 500_000_000
        return dict(id=self.grant, approved_ns=now, until_ns=self.until)
