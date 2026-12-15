"""R29 native test lease. Only this boundary translates signals to R28 tickets."""

from time import monotonic_ns
from adapters.loco.r29_events import Binding
from adapters.webgl2.r28 import Lease


class Companion(Lease):
    def __init__(self, views, model):
        super().__init__(views, model)
        self.binding = Binding()
        self.ticket = 0
        self.pending_receipt = None

    def replace_clip(self):
        if hasattr(self.motion, "takeover"):
            self.motion.takeover()
        else:
            self.motion.cancel()

    def sample(self, msg):
        b = self.binding
        control = msg.get("control")
        fixture = self.model.fixture
        if "revoke" in msg.get("commands", []):
            b.scope = None
            b.invalidate()
            return {
                **super().sample(dict(time=msg["time"], commands=["revoke"])),
                "workshop": fixture.step("retire"),
            }
        audit = {}
        if self.pending_receipt:
            frame, keys = self.pending_receipt
            self.pending_receipt = None
            if msg.get("ack") == frame:
                receipt = fixture.receipt(keys)
                audit.update(
                    committed=frame,
                    receipt=receipt["stages"],
                    command=keys["command_id"],
                )
            elif hasattr(fixture, "missed"):
                fixture.missed(keys)
        event = fixture.step(control)
        recv = monotonic_ns()
        commands = []
        request = dict(time=msg["time"], ack=msg.get("ack"), commands=commands)

        def trigger(name):
            self.ticket += 1
            commands.append({name: self.ticket, "generation": self.clock.generation})

        def settle():
            if self.motion.speaking:
                trigger("EndSpeech")
            elif self.motion.clip:
                if hasattr(self.motion, "takeover"):
                    self.replace_clip()
                else:
                    commands.append("stop")

        if control in (
            "stop",
            "hide",
            "right",
            "front",
            "retire",
            "switch",
            "cancelAudio",
        ):
            b.invalidate()
            audit["reason"] = control
            if control == "retire":
                b.scope = None
                commands.append("revoke")
            elif control in ("right", "front", "stop"):
                commands.append(control)
            elif control == "hide":
                b.hidden = True
                commands.extend(["stop", "hide"])
            elif control == "cancelAudio":
                settle()
        if control == "show":
            b.hidden = False
            commands.extend(["show"])
        if event and control != "retire":
            action = b.accept(event)
            audit.update(product=event, receive=recv, decision=action)
            if action == "wait" and self.motion.clip != "ThinkEnter":
                if self.motion.clip:
                    self.replace_clip()
                trigger("ThinkEnter")
            elif action == "text" and self.motion.clip == "ThinkEnter":
                if self.motion.label() == "Attention":
                    self.replace_clip()
                else:
                    trigger("ThinkExit")
            elif action in ("attention", "settle", "prepare", "bind"):
                settle()
            if action == "prepare" and event.get("grant") and self.ready():
                audit["load"] = event["grant"]["id"]
                b.playback = audit["load"]["playback"]
            elif action == "prepare" and self.ready():
                audit["load"] = dict(
                    playback=b.playback,
                    generation=b.generation,
                    operation=b.operation,
                    file=event["audio"],
                )
            elif action == "prepare":
                b.invalidate()
        if control in ("greeting", "focus", "acknowledge"):
            if (
                b.scope
                and not b.hidden
                and not b.playback
                and b.stage in (-1, 5)
                and self.ready()
            ):
                trigger(
                    {
                        "greeting": "WaveL",
                        "focus": "ListenEnter",
                        "acknowledge": "acknowledge",
                    }[control]
                )
                if control == "greeting":
                    trigger("Smile")
                audit["synthetic"] = control
            else:
                audit["blocked"] = control
        packet = msg.get("audio")
        if packet:
            decision = b.audio(packet)
            audit.update(audio=decision, playback=packet.get("playback"))
            if decision == "start" and self.ready():
                if self.motion.clip:
                    self.replace_clip()
                trigger("Speech")
                if getattr(fixture, "smile", False):
                    trigger("Smile")
            elif decision == "sample" and self.motion.speaking:
                request["voice"] = dict(
                    generation=self.clock.generation,
                    serial=self.motion.serial,
                    time=packet["time"],
                    open=packet["open"],
                    form=0,
                    tail=packet.get("tail") is True,
                )
            elif decision == "close":
                if packet.get("kind") == "ended" and self.motion.speaking:
                    if self.motion.override == "Smile":
                        trigger("Neutral")
                    request["voice"] = dict(
                        generation=self.clock.generation,
                        serial=self.motion.serial,
                        time=self.motion.position,
                        open=0,
                        form=0,
                        done=True,
                        tail=True,
                    )
                else:
                    settle()
        if not commands and not self.motion.enabled and self.ready() and b.scope:
            commands.append("idle")
        data = super().sample(request)
        if (
            audit.get("decision") == "wait"
            and "accepted" in data.get("motionEvents", [])
            and "sequence" in data
        ):
            self.pending_receipt = (
                [data["generation"], data["sequence"]],
                fixture.projected_keys
                if hasattr(fixture, "projected_keys")
                else {
                    k: event[k]
                    for k in ("command_id", "core_epoch", "turn_id", "operation")
                },
            )
        data["audit"] = audit
        data["playback"] = b.playback
        return data
