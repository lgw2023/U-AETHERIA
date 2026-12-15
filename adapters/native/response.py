"""Committed reply -> bounded, reproducible targets on the R27 face atlas."""
import re
from math import sin
from adapters.loco.r25_idle import ease, pulse

# Heights L/R, brow forms, closed mouth ink. Roll, lid, pitch and gaze
# remain independent of voice aperture and never move the root or feet.
PROFILES = {
    "Neutral": ((.13, .12, .02, .02, 0), .004, .01, .01, -.27),
    "Warm": ((-.22, -.19, .42, .39, .40), -.044, .24, .23, -.49),
    "Pleased": ((.45, .43, .55, .55, .98), -.017, .15, -.06, -.18),
    "Curious": ((.87, .28, .66, .03, .01), .067, 0, -.19, .33),
}


def choose(text):
    text = text.strip()[:128]
    if re.search(r'[“”「」『』"《》]|但是|可是|然而|不过|虽然|遗憾|抱歉|失败|悲|伤|痛|难过|哭|失去|生病|拒绝|担心|不(?!先把)|没|无法|别|恐怕|糟|讨厌|坏|离开|可惜|未能|焦虑|害怕|失望|去世|累', text):
        return "Neutral", "sensitive-or-mixed"
    if text.count("？")+text.count("?") > 1 or re.search('反话|才怪|并非|是不是|算了|还差|丢了|受挫|摔|病|丧|死|噩耗|离世|辞退|分手|过世|糟糕|后悔|拒|倒霉|失业|悲伤|崩溃|坏消息|讽刺|的话|如果', text):
        return "Neutral", "uncertain"
    if re.match(r'^(真好|太好了|恭喜|做得好|好呀|太棒了)[，！。]', text):
        return "Pleased", "explicit-praise"
    if text.endswith(("？", "?")) and re.search(r'吗|呢|吧|怎么|什么|哪|多久|愿意|谁|几|为何', text):
        return "Curious", "direct-question"
    if re.search(r'我在听|我陪你|慢慢来|慢慢说|我们再一起|我也想看看|陪着你|休息一会', text):
        return "Warm", "companionship"
    return "Neutral", "fallback"


class Response:
    def __init__(self, job, text):
        self.job = job
        self.kind, self.basis = choose(text)
        self.long = len(text) > 18
        self.phrase = bool(re.search('[，。…、\\n].', text))
        self.age = self.energy = self.silence = self.t = 0.
        self.onset = None


    def update(self, dt, position, aperture):
        self.age += dt
        # Integrate only forward samples from the current playback clock.
        step = min(.1, max(0., position - self.t))
        self.t = max(self.t, position)
        if step:
            voiced = aperture > .09
            self.silence = 0 if voiced else self.silence + step
            if voiced and self.onset is None:
                self.onset = position
            self.energy += (float(voiced) - self.energy) * step / (.24 if voiced else .38)

    def apply(self, v):
        face, roll, lid, pitch, gaze = PROFILES[self.kind]
        t = self.t - self.onset if self.onset is not None else 0
        ready = 1 - ease(t, 0, .46)
        breath = sin(self.age * 2.65)
        sustain = self.energy * (1 - ease(self.silence, .12, .48))
        accent = 0
        if self.kind == "Pleased":
            accent = .69 * pulse(t, .06, .36, .42, .84)
            # A single invitation with a delayed forearm and an opening palm.
            # No periodic wrist beats. Short confirmations need no hand cue.
            if self.phrase:
                arm = pulse(t, .16, .84, 1.28, 2.11)
                if arm:
                    v["arm"] = .36 * arm
                    v["offer"] = pulse(t, .25, .91, 1.18, 2.05)
                    v["hand"] = .46 * pulse(t, .42, .89, 1.20, 1.94)
        elif self.kind == "Curious":
            roll += .023 * pulse(t, .32, .96, 1.37, 2.18)
            gaze -= .68 * ease(t, .22, .79)
        elif self.kind == "Warm" and self.long:
            accent = .32 * sustain * ease(t, .04, .85)
            roll *= .60 + .50 * sustain
        elif self.phrase:
            accent = .15 * sustain
        weight = ease(self.age, 0, .16)
        def mix(k, target):
            v[k] = v.get(k, 0) * (1 - weight) + weight * target
        mix("gaze", gaze * (1-ready) + (-.82 + .13*breath)*ready)
        mix("up", .57*ready + .18*sustain)
        mix("look", -.36*ready + roll*5)
        mix("tilt", roll + .027*ready + .006*sin(self.age*1.64))
        mix("nod", pitch + accent - ready*(.38+.05*breath))
        mix("breath", min(1, .55*v["breath"]+.32*ready+.22*sustain+.08*(1+breath)))
        mix("blink", max(v["blink"], lid * (1-.58*ready)))
        v["face"] = [a+(b+(.28*ready if i<2 else 0)-a)*weight
                     for i,(a,b) in enumerate(zip(v["face"],face))]
        v["face"][:2] = [min(1,x) for x in v["face"][:2]]
        if "mouth" in v:
            v["mouth"][1] = .84 * max(0,v["face"][4])
