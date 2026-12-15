"""Committed reply -> bounded, reproducible targets on the R27 face atlas."""
import re
from collections import deque
from math import sin
from adapters.loco.r25_idle import ease, pulse

# Heights L/R, brow forms, closed mouth ink. Roll, lid, pitch and gaze
# remain independent of voice aperture and never move the root or feet.
PROFILES = {
    "Neutral": ((.13, .12, .02, .02, 0), .004, .01, .01, -.27),
    "Warm": ((-.22, -.19, .42, .39, .40), -.044, .24, .23, -.49),
    "Pleased": ((.45, .43, .55, .55, .98), -.017, .15, -.06, -.18),
    "Curious": ((.87, .28, .66, .03, .01), .067, 0, -.19, .33),
    "GentleConcern": ((-.34, -.25, -.50, -.43, -.12), -.063, .22, .44, -.39),
    "SoftDelight": ((.24, .27, .58, .52, .61), .036, .31, .12, -.23),
    "Focused": ((-.41, -.32, -.38, -.40, -.28), .018, .11, .16, .09),
}


def choose(text):
    text = text.strip()
    if len(text) > 4096 or re.search(r"[‘’'〈〉【】]|难道|怎么可能|岂|何尝|何必|却|然而|只是|偏偏|可惜|哪有|哪里算|算什么|拒绝|不能|不行|绝非|未必|哪能|但|无缘|才怪|真的吗", text):
        return "Neutral", "ambiguous-or-contrast"
    # Resolve complete clauses before generic sensitivity words. Never
    # turn a quoted or negated comfort phrase into a positive cue.
    if re.search(r"白忙|作废|清空了|收回了|泡汤|白费|白干|全没了|搞砸|落空", text):
        return "Neutral", "loss-or-irony"
    if re.fullmatch(r"(?:你)?累了就(?:先)?(?:歇|休息|坐|睡)[^，。！？“”不没]{0,10}[。！]?", text):
        return "GentleConcern", "rest"
    if re.fullmatch(r"(?:太好了|真好|好呀)[，！](?:加班|罚款|故障|多余的会议)(?:已经)?(?:取消|结束)了[。！]?", text):
        return "SoftDelight", "resolved-burden"
    if re.fullmatch(r"(?:太好了|真好|恭喜)[，！](?:这次)?没有(?:出错|受伤|迟到|损失)[。！]?", text):
        return "SoftDelight", "averted"
    if re.search("取消|撤销", text):
        return "Neutral", "ambiguous-change"
    if re.search(r'[“”「」『』"《》]|但是|可是|然而|不过|虽然|遗憾|抱歉|失败|悲|伤|痛|难过|哭|失去|生病|拒绝|担心|不(?!先把)|没|无法|别|恐怕|糟|讨厌|坏|离开|可惜|未能|焦虑|害怕|失望|去世|累', text):
        return "Neutral", "sensitive-or-mixed"
    if text.count("？")+text.count("?") > 1 or re.search('反话|才怪|并非|是不是|算了|还差|丢了|受挫|摔|病|丧|死|噩耗|离世|辞退|分手|过世|糟糕|后悔|拒|倒霉|失业|悲伤|崩溃|坏消息|讽刺|的话|如果', text):
        return "Neutral", "uncertain"
    if re.search("辛苦了|先歇|深呼吸|我在这里陪你|先缓一缓|累了就", text):
        return "GentleConcern", "explicit-care"
    if re.search("松口气|放松下来|安心了|好开心|轻松多了|放心了", text):
        return "SoftDelight", "relief"
    if re.match("^(先把|首先|第一步|请先|先在 )", text):
        return "Focused", "instruction"
    if re.match(r'^(真好|太好了|恭喜|做得好|好呀|太棒了)[，！。]', text):
        return "Pleased", "explicit-praise"
    if text.endswith(("？", "?")) and re.search(r'吗|呢|吧|怎么|什么|哪|多久|愿意|谁|几|为何', text):
        return "Curious", "direct-question"
    if re.search(r'我在听|我陪你|慢慢来|慢慢说|我们再一起|我也想看看|陪着你|休息一会', text):
        return "Warm", "companionship"
    # A single affirmative first-person clause can carry interest without
    # a question mark. Keep reported speech and shifts in tone neutral.
    if re.fullmatch(r"我(?:也|还)?(?:很|有点)?(?:好奇|想听听|想知道)[一-鿿]{1,22}[。！]?", text):
        return "Curious", "stated-interest"
    if re.fullmatch(r"我(?:也|更|很)?喜欢(?!的)[一-鿿]{1,20}[。！]?", text):
        return "Warm", "personal-preference"
    return "Neutral", "fallback"


class Recent:
    """Only action IDs survive in the current presentation scope."""
    def __init__(self, seed=36):
        self.records = deque(maxlen=6)
        self.seed = seed

    def pick(self, kind, phrase, experiment):
        options = ["still"]
        if kind == "Pleased":
            options = ["smile", "nod", "return"]
            if experiment and phrase and not any(v == "offer" for _, v in self.records):
                options.insert(0, "offer")
        if kind == "Curious":
            options = ["glance", "tilt", "lift"]
        recent = [v for k, v in self.records if k == kind][-2:]
        choices = [v for v in options if v not in recent] or options
        result = choices[self.seed % len(choices)]
        self.records.append((kind, result))
        return result


class Response:
    def __init__(self, job, text, recent=None, experiment=False):
        self.job = job
        self.kind, self.basis = choose(text)
        self.long = len(text) > 18
        self.phrase = bool(re.search('[，。…、\\n].', text))
        self.age = self.energy = self.silence = self.t = 0.
        self.onset = None
        self.variant = (recent or Recent()).pick(self.kind, self.phrase, experiment)
        self.silent = job is None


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
        if self.silent:
            t = self.age
        ready = 1 - ease(self.age if self.silent else t, 0, .46)
        breath = sin(self.age * 2.65)
        sustain = self.energy * (1 - ease(self.silence, .12, .48))
        accent = 0
        if self.kind == "Pleased":
            if self.variant == "nod":
                accent = .63 * pulse(t, .06, .36, .42, .84)
            elif self.variant == "return":
                gaze += .77 * pulse(t, .08, .38, .51, .93)
                roll -= .033 * pulse(t, .11, .52, .78, 1.39)
            elif self.variant == "smile":
                face = (*face[:4], .83)
            # A single invitation with a delayed forearm and an opening palm.
            # No periodic wrist beats. Short confirmations need no hand cue.
            if self.variant == "offer":
                arm = pulse(t, .16, .84, 1.28, 2.11)
                if arm:
                    v["arm"] = .36 * arm
                    v["offer"] = arm
                    v["hand"] = .46 * pulse(t, .42, .89, 1.20, 1.94)
        elif self.kind == "Curious":
            if self.variant == "tilt":
                roll += .029 * pulse(t, .32, .96, 1.37, 2.18)
            elif self.variant == "lift":
                roll *= -.52
                pitch -= .24 * pulse(t, .22, .71, .98, 1.4)
            else:
                roll *= .32
                gaze -= .81 * ease(t, .22, .79)
        elif self.kind == "GentleConcern":
            accent = .19 * pulse(t, .16, .54, .68, 1.25) if self.silent else .14 * sustain
            roll *= .75 + .31 * ease(self.age, .25, 1.05)
        elif self.kind == "SoftDelight":
            lid += .12 * pulse(t, .07, .46, .55, 1.04)
            accent = -.28 * pulse(t, .15, .68, .8, 1.37)
        elif self.kind == "Warm" and self.long:
            accent = .32 * sustain * ease(t, .04, .85)
            roll *= .60 + .50 * sustain
        elif self.phrase:
            accent = .15 * sustain
        weight = ease(self.age, 0, .16)
        def mix(k, target):
            v[k] = v.get(k, 0) * (1 - weight) + weight * target
        mix("gaze", gaze * (1-ready) + (-.14 + .09*breath)*ready)
        mix("up", .18*ready + .18*sustain)
        mix("look", -.36*ready + roll*5)
        mix("tilt", roll*(1-ready) - .024*ready + .006*sin(self.age*1.64))
        mix("nod", pitch*(1-ready) + accent - ready*(.62+.06*breath))
        mix("breath", min(1, .55*v["breath"]+.32*ready+.22*sustain+.08*(1+breath)))
        mix("blink", max(v["blink"], lid * (1-.58*ready)))
        v["face"] = [a+(b+(.38*ready if i<2 else 0)-a)*weight
                     for i,(a,b) in enumerate(zip(v["face"],face))]
        v["face"][:2] = [min(1,x) for x in v["face"][:2]]
        if "mouth" in v:
            v["mouth"][1] = .84 * max(0,v["face"][4])
