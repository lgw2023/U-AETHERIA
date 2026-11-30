"""Core authority for the resident pet's single static presentation profile."""
import json

from .identity import Rejected, new_id, now_ms

PROFILE = "desktop-pet"
PACKAGES = {
    "base": ("full/E02", "e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63"),
    "work": ("work/W01", "050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb"),
}


DEFAULT_PORTRAIT = ("03_透明动作_深海工坊/DeepSeek/待机/01_站立待机.png",
                    "937c94356f26de07cab3dada9dd542809c402775032f5c420d7cd8e9b4367128")


def package(outfit):
    if outfit == "default":
        route, digest = DEFAULT_PORTRAIT
        return dict(outfit_id=outfit, package_id="deepseek-portrait", package_version="1",
                    digest=digest, entry_route=route, mapping_version="portrait-1")
    if not isinstance(outfit, str) or outfit not in PACKAGES:
        raise Rejected("invalid_outfit")
    route, digest = PACKAGES[outfit]
    return dict(outfit_id=outfit, package_id="qiguang-" + outfit, package_version="1",
                digest=digest, entry_route=route, mapping_version="static-1")


SCOPE = {"character_id", "profile_id"}
LEASE = SCOPE | {"core_epoch", "lease"}
TICKET = LEASE | set(package("base")) | {"binding_generation", "selection_id"}
INPUTS = {"outfit_open": SCOPE, "outfit_state": SCOPE, "outfit_retire": LEASE, "outfit_inspect": LEASE,
          "outfit_begin": LEASE | set(package("base")), "outfit_frame": TICKET,
          "outfit_cancel": TICKET, "outfit_watch": SCOPE | {"lease", "selection_id"}}


class Outfits:
    def __init__(self, store, epoch):
        self.store = store
        self.epoch = epoch
        self.leases = {}
        self.pending = {}

    def active(self, character):
        row = self.store.db.execute("SELECT active FROM pet_outfits WHERE character_id=? AND profile_id=?",
                                    (character, PROFILE)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def command(self, request):
        method = request["method"]
        fields = {k: v for k, v in request.items() if k not in ("method", "id")}
        if fields.keys() != INPUTS[method] or fields["profile_id"] != PROFILE:
            raise Rejected("invalid_request")
        character = fields["character_id"]
        if not isinstance(character, str) or self.store.identity.get(character)["state"] != "active":
            raise Rejected("scope_inactive")
        if method == "outfit_watch":
            active = self.active(character)
            owned = bool(fields["lease"] and fields["lease"] == self.leases.get(character))
            selection = active["ticket"]["selection_id"] if active else None
            result = {"owned": owned, "core_epoch": self.epoch}
            if selection != fields["selection_id"]:
                result["active"] = active
            return result
        if method == "outfit_state":
            return {"active": self.active(character), "core_epoch": self.epoch}
        if method == "outfit_open":
            self.pending.pop(character, None)
            lease = self.leases[character] = new_id()
            return dict(**fields, core_epoch=self.epoch, lease=lease, active=self.active(character))
        if fields["core_epoch"] != self.epoch or fields["lease"] != self.leases.get(character) or not fields["lease"]:
            raise Rejected("stale_binding")
        if method == "outfit_inspect":
            return {"active": self.active(character), "pending": character in self.pending}
        if method == "outfit_retire":
            del self.leases[character]
            self.pending.pop(character, None)
            return {"retired": True}
        if any(fields[k] != v for k, v in package(fields["outfit_id"]).items()):
            raise Rejected("invalid_outfit")
        db = self.store.db
        if method == "outfit_begin":
            with db:
                generation = db.execute("""
                    INSERT INTO pet_outfits(character_id,profile_id,generation) VALUES (?,?,1)
                    ON CONFLICT(character_id,profile_id) DO UPDATE SET generation=generation+1
                    RETURNING generation
                """, (character, PROFILE)).fetchone()[0]
            ticket = dict(**fields, binding_generation=generation, selection_id=new_id())
            self.pending[character] = ticket
            return {"ticket": ticket}
        if type(fields["binding_generation"]) is not int:
            raise Rejected("invalid_request")
        if fields != self.pending.get(character):
            active = self.active(character)
            if method == "outfit_frame" and active and fields == active["ticket"]:
                latest = db.execute("SELECT generation FROM pet_outfits WHERE character_id=? AND profile_id=?",
                                    (character, PROFILE)).fetchone()[0]
                if fields["binding_generation"] == latest:
                    return {"active": active}
            raise Rejected("stale_binding")
        if method == "outfit_cancel":
            del self.pending[character]
            return {"cancelled": True}
        active = dict(ticket=fields, activated_at=now_ms())
        with db:
            db.execute("UPDATE pet_outfits SET active=? WHERE character_id=? AND profile_id=?",
                       (json.dumps(active), character, PROFILE))
        del self.pending[character]
        return {"active": active}
