"""One volatile playback capability for the isolated C03 mock host."""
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

    def submitted(self, operation):
        # Only newly committed user requests from this process are eligible.
        self.pending = operation

    def retire(self, surface, generation):
        if self.binding and self.binding[:2] == (surface, generation):
            self.grant = None

    def decide(self, base, status, item, turn, request):
        now = monotonic_ns()
        if now >= self.until:
            self.grant = None
        op = item["operation"]
        text = turn.get("response")
        if (turn.get("id") != op or turn.get("turn_id") != item["turn_id"]
                or turn.get("turn_state") != "completed" or text not in CLIPS
                or item["expires_at"] <= time()*1000 or status["state"] != "active"
                or status["character_state"] != "active"):
            return None
        clip, digest = CLIPS[text]
        reply = sha256((op + "\0" + text).encode()).hexdigest()
        identity = (base["surface_id"], base["generation"], base["outfit_scope"],
                    item["character_id"], item["conversation_id"], item["core_epoch"],
                    status["context_generation"], status["version"], status["basis_revision"][2],
                    op, item["turn_id"], reply, digest)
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
