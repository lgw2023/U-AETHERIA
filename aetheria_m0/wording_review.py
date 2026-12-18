"""Check a disputed utterance against the last projected turn, never the draft."""
from dataclasses import dataclass, replace
import re

from . import meaning
from .expression import reaction
from .response_scope import Observation, modal_report, praise_response
from .utterance import fields as decode_fields
from .speech import outside_quotes, subjects


_CHALLENGE = re.compile(
    r'你(?:刚才|刚刚|上(?:一)?[句轮条]|方才|之前).{0,12}(?:说|讲|提|写|回|原话|意思|认定|断定|觉得|怎么)|'
    r'(?:你|我)(?:刚才|刚刚)?(?:真(?:的)?|有|有没有|没|是不是|何时|什么时候|哪有|哪里)(?:这么|这样)?(?:说|提|讲|写)|'
    r'你(?:说过|不是说|说的[是原])|我说过.{0,48}[吗么？?]|上(?:一)?[轮句条].{0,10}(?:说|讲|写|原话)')
_REPORT = re.compile(
    r'(?:是)?我(?:自己)?(?:刚才|刚刚|上(?:一)?[句条轮]|当时|确实|也|之前|的原话)?(?:也|真|确实)?'
    r'(?:说(?!错|不[清准]|不好)|写|提(?:到|过)|讲|回答)(?:成)?(?:了|过|的)?(?:是)?[：:]?'
    r'|(?:说|写)成了?|我的原话是|我(?:刚才)?的意思是')
_OWNER_REPORT = re.compile(
    r'你(?:刚才|上(?:一)?[句轮条]|之前|当时)?(?:只|只是|确实)?(?:说|讲|提到|写)(?:过|了|的)?(?:是)?[：:]?$')
_DENIAL = re.compile(r'我(?:刚才|上(?:一)?[句轮条])?(?:并|可)?(?:没(?:有)?|不曾|从没)说(?:过)?[：:]?$')
_ATTRIBUTED = re.compile(r'(?:我那句|我(?:当时|刚才)?的原话|我上(?:一)?[句轮条])(?:是)?[：:]?$')
_RETROSPECTIVE = re.compile(r'(?:往|把|以为|理解成|当成|猜的?是|脑补)[“「‘"]')
_IMPLICATION = re.compile(r'(?:往|朝|沿着).{1,32}(?:想|猜|推断)|说得(?:好)?像|听起来像是我在说')
_CONTRAST = re.compile(
    r'(?:没有?|不)[，,]你(?:只|只是)?(?:说|讲|提到)(?:了|过)?([^，,。？！]{2,48})[，,]'
    r'(?:你)?没(?:有)?(?:说|讲|提到)(?:过)?([^，,。？！]{2,48})[。！!]')
_QUOTED = re.compile(r'“([^”]+)”|「([^」]+)」|‘([^’]+)’|"([^"]+)"')


_BOUNDARY = re.compile(r'[，,。！？!?；;：:\n]|——')
_UNCERTAIN = re.compile(r'不(?:太)?(?:确定|清楚|知道|敢说)|记不[清得]|没法确认|无法确认|说不[清准]')
_ASSERTION_TYPES = frozenset(('事实', '既成事实', '结果', '定论'))
_INTENT_TYPES = ('打算', '计划', '准备')
_NEGATED_REPORT = re.compile(r'没|不|未|如果|假如|也许|可能')
_ACK = re.compile(r'(?:嗯+|哦+|好[的啊]?|我在听|我听着)[。！!，,\s]*')
_ADMISSION = re.compile(r'我.{0,6}(?:推了|推断|猜的|猜错|想多|多想|脑补|多说|说错|误会|加的|理解错)')
_SCOPE = re.compile(r'不|没|未|别|如果|假如|可能|也许|或许|大概|怕是|好像|似乎|想|打算|准备|计划|希望|猜|担心|愿意|答应|说|问|[他她你我]|昨|明|曾|以前|之前|后来|[“「‘"]')


def supported(claim, previous, literal):
    # A substring inside a question, negation or reported speech can
    # reverse the meaning. Prefer a complete clause. Never paraphrase a quote.
    if not claim:
        return False
    if claim == previous or claim == previous.rstrip('。！!'):
        return True
    # A brief summary can drop the first-person frame of a preference.
    # Keep the rest of the coordinated choices together and in order.
    if not literal:
        choice = re.match(r'我(?:自己)?(?:大概|可能|更倾向于)?只会(.+?)(?:[。；！!]|$)', previous)
        if choice and '只' + choice[1].replace('，', '、') == claim:
            return True
    for part in re.split(r'(?<=[。！？!?；;\n])', previous):
        if not literal and part.startswith(('我有点', '我稍微')):
            part = '我' + part[3:]
        if part.endswith(('？', '?')) and not claim.endswith(('？', '?')):
            continue
        if claim not in part:
            continue
        before, after = part.split(claim, 1)
        if before and not _BOUNDARY.search(before[-1]):
            continue
        if _SCOPE.search(before) or re.search(r'没有|了吗|[吗呢]|还没|才怪|并不|未必|[”」’"]', after):
            continue
        if not after or _BOUNDARY.match(after):
            return True
    return False


_SHARE = re.compile(r'(?:只|就是|只是)(?:想|要)?(?:跟你|和你|与你)?分享|(?:不|没)(?:觉得|认为)你.{0,6}(?:说错|有错)')


def resumed_sharing(text):
    return (len(text) <= 150 and not re.search(r'[？?]|[吗呢][。！!]?$|为什么|怎么|哪[里儿]', text)
            and bool(_SHARE.search(text)))


_SPEAKER = re.compile(
    r'(?:^|[，,。！？；;])([你我他她])(?:刚才|刚刚|上一?[轮句条]|当时)?(?:确实|真的|只|只是|并|也)?'
    r'(?:没(?:有)?|不曾|有)?(?:这么|这样)?(?:[向跟对][你我他她])?(?:告诉[我你他她]|说|讲|提(?:到)?|写)(?!错)')


def disputed(text):
    return (len(text) <= 420 and not resumed_sharing(text) and bool(_CHALLENGE.search(text) or subjects(text))
            and not re.search(r'帮我|翻译|写一段|假如|假设', text)
            and ('我没说' not in text or bool(re.search(r'[？?]|你(?:刚才|上句)', text))))


@dataclass(frozen=True)
class WordingReview:
    previous: str
    owner: tuple[str, ...]
    question: str
    targets: tuple[str, ...]
    paired: bool
    reference: str = ""
    request: str = ""

    @property
    def subject(self):
        return self.targets[0] if len(set(self.targets)) == 1 else None

    def _answer_before_implication(self, draft):
        # Keep a standalone answer only when both sides of the contrast
        # can be traced to the right speaker, with no contradictory record.
        head = _CONTRAST.match(draft)
        if head and _IMPLICATION.search(draft[head.end():]):
            stated, denied = head.groups()

            def attested(line):
                if supported(stated, line, True):
                    return True
                # An event can also modify a noun or precede a result.
                return (line.startswith((stated + '的', stated + '才'))
                        and not _SCOPE.search(line) and not re.search(r'[？?吗呢]', line))

            if (denied in self.question and denied not in self.previous
                    and not any(denied in line for line in self.owner)
                    and any(attested(line) for line in self.owner)):
                return head[0]
        return self.fallback()

    def fallback(self):
        # Replaying a disputed assertion as a fallback can repeat the
        # very error the user asked us to correct.
        return '我不确定当时的原话。'

    def _decision(self, draft):
        """Project only answer fields. The evidence must match the last
        displayed message, not a similar sentence in an older turn.
        """
        fields = decode_fields(draft, {'source', 'decision', 'owner', 'self'})
        if not fields and self.reference:
            keys = {'reference', 'decision', 'owner', 'self'}
            fields = decode_fields(draft, keys | {'voice'}) or decode_fields(draft, keys)
            if not fields or fields['reference'] != self.reference or self.reference in fields['owner'] + fields['self']:
                return self.fallback()
        elif not fields or not self.previous or fields['source'] != self.previous:
            return self.fallback()
        decision = fields['decision']
        owner, reply = fields['owner'].strip(), fields['self'].strip()
        # Optional commentary is a separate field, not a text suffix.
        # Do not discard a supported correction just because it was unasked.
        if 'user' not in self.targets:
            owner = ''
        if 'assistant' not in self.targets and decision == 'stand':
            reply = ''
        if (decision not in ('stand', 'revise', 'unsure')
                or not self.targets or set(self.targets) - {'user', 'assistant'}
                or ('user' in self.targets) != bool(owner)
                or ('assistant' in self.targets or decision == 'revise') != bool(reply)):
            return self.fallback()
        if decision == 'revise' and (_ACK.fullmatch(self.previous) or not self.owner):
            return self.fallback()
        answer = self._checked_fields(decision, owner, reply)
        voice = fields.get('voice', '').strip()
        praise = meaning.praise_object(self.question, self.previous) if voice else ''
        # An explicit denial of an inference in self has its own scope.
        # Only a qualification of the reaction can retract the first act.
        if self.reference and answer != self.fallback():
            voice = praise_response(voice, praise, _QUALIFIER)
        qualified = _QUALIFIER.search(reply)
        # Only an authenticated present reaction to an independently
        # resolved compliment may outlive a failed historical answer.
        grounded = (self.reference and praise and decision == 'stand'
                    and self._complete(reply) and self._complete(owner)
                    and not any(c in reply + owner for c in '{}[]'))
        if (voice and (answer != self.fallback() or grounded) and (praise or feedback(self.question))
                and not qualified and not _QUALIFIER.search(owner) and meaning.present_feeling(voice, praise)):
            return voice + answer
        if answer != self.fallback() and self.reference and reaction(voice, praise, reply, owner, self.question, _QUALIFIER):
            return voice + answer
        return answer

    @staticmethod
    def _complete(text):
        # A field must not depend on the next field to close an operator.
        # Retain whole sentences, never synthesize the missing complement.
        clauses = [c.strip() for c in _BOUNDARY.split(outside_quotes(text)) if c.strip()]
        return (bool(clauses) and not text.endswith(('，', ',', '：', ':'))
                and all(not c.endswith(('不', '并非', '并未', '因为', '如果', '虽然')) for c in clauses))

    def _checked_fields(self, decision, owner, reply):
        """Authenticate the envelope first, then check each complete speech
        act in its own speaker scope. Never borrow the other field's text
        to complete a citation, sentence or correction.
        """
        if len(owner) + len(reply) > 220 or any(c in owner + reply for c in '{}[]'):
            return self.fallback()
        pieces = {'user': owner, 'assistant': reply}
        for role, text in pieces.items():
            # The field's speaker is fixed by the request. Do not let
            # an explicit attribution transfer it to the other party.
            if (role == 'assistant' and text.startswith(('你', '对方'))
                    and not meaning.endorsed_topic(self.previous, self.question, text)):
                return self.fallback()
            # The owner field reports the addressee. Even an unrecognized
            # verb cannot turn a first-person assertion into owner evidence.
            # A first-person epistemic frame still needs the addressee.
            outer = outside_quotes(text)
            if role == 'user' and outer.startswith('我') and not any(
                    person in _BOUNDARY.split(outer)[0] for person in ('你', '对方')):
                return self.fallback()
            first = _SPEAKER.match(text)
            if first and (first[1] == '我') != (role == 'assistant'):
                return self.fallback()
        if self.reference:
            # A checksum cannot validate a sensory claim, transfer a
            # question to its addressee, or grant another speech protocol.
            if any(key in owner + reply for key in ('reference', 'decision', 'voice', 'continuation')):
                return self.fallback()
            if re.search(r'(?:^|[，。；！])我(?:刚才|当时|确实|真的|亲眼|亲耳|已经|也)*(?:看见|看到|听见|听到)了?', reply):
                reply = ''
                pieces['assistant'] = ''
                if not owner.startswith('你') or not self._complete(owner):
                    return self.fallback()
            if owner and (not self.owner or meaning.promotes_question(owner, self.owner)):
                return self.fallback()
        if owner:
            user = replace(self, targets=('user',))
            if _QUOTED.search(owner) and not user._denied_topic(owner):
                return self.fallback()
            if not self._complete(owner) or user._verify(owner) != owner:
                return self.fallback()
        if reply:
            agent = replace(self, targets=('assistant',))
            if _QUOTED.search(reply):
                if decision == 'revise':
                    if not agent._cites_inference(reply):
                        reply = (agent._restore_source(reply)
                                 or self._separate_clarification(reply))
                elif decision == 'stand':
                    quotes = list(_QUOTED.finditer(reply))
                    topical = (self.paired and len(quotes) == 1 and meaning.explains(
                        self.previous, self.request, self.question, reply, quotes[0]))
                    if not topical and not agent._mentions_modality(reply):
                        example = (self.paired and len(quotes) == 1 and meaning.offered_example(
                            self.previous, self.question, reply, quotes[0]))
                        reply = example or agent._contextual_mention(reply)
                else:
                    reply = None
            if (reply and self._complete(reply)
                    and agent._verify(reply, correction=reply if decision == 'revise' else '') == reply):
                pieces['assistant'] = reply
            else:
                # An invalid self-report cannot erase an independently
                # complete, explicitly attributed answer about the user.
                actors = list(_SPEAKER.finditer(owner))
                if (self.paired and owner.endswith(('。', '！', '!')) and not _QUOTED.search(owner)
                        and ((actors and all(actor[1] == '你' for actor in actors))
                             or (not actors and owner.startswith('对方') and _SPEAKER.match('你' + owner[2:])))):
                    return owner
                return self.fallback()
        return ''.join(pieces[k] for k in dict.fromkeys((*self.targets, 'assistant')))

    def _contextual_mention(self, answer):
        """Bind a mention in an explanation to an entire visible sentence.

        A substring is a locator only. Never attest it as a free-standing
        proposition or search earlier turns for an alternative source.
        """
        spans = list(_QUOTED.finditer(answer))
        if not self.paired or len(spans) != 1 or _QUALIFIER.search(answer):
            return None
        span, = spans
        locator = span[span.lastindex]
        if (not 3 <= len(locator) <= 32 or self.previous.count(locator) != 1
                or not _REPORT.fullmatch(answer[:span.start()])
                or not answer.startswith('我')
                or not answer[span.end():].startswith(('是在', '是指', '指的是'))):
            return None
        # A subsequent sentence could retract or reassign the statement.
        source = re.split(r'(?<=[。！？!?；;])', self.previous.rstrip('。！!'))[-1].strip()
        if (not self.previous.endswith(('。', '！', '!')) or not source.endswith(locator)
                or len(source) > 64 or outside_quotes(source) != source
                # The addressee can occur in the restored context. A
                # reporting predicate still blocks nested attribution.
                or _SCOPE.search(source[:-len(locator)].replace('你', ''))
                or _SPEAKER.search(source) or _QUALIFIER.search(source)
                or _UNCERTAIN.search(source) or not supported(source, self.previous, True)):
            return None
        return answer[:span.start() + 1] + source + answer[span.end() - 1:]

    def _mentions_modality(self, answer):
        """A cited uncertainty marker can itself be the object of a
        speech check. It cannot license a fragment of the proposition.
        """
        quotes = list(_QUOTED.finditer(answer))
        if not self.paired or len(quotes) != 1:
            return False
        quote, = quotes
        marker = quote[quote.lastindex]
        source = self.previous.rstrip('。！!')
        if (marker not in ('也许', '可能', '或许', '大概', '似乎', '好像')
                or source.count(marker) != 1 or _BOUNDARY.search(source)
                or outside_quotes(source) != source or _QUALIFIER.search(source)
                or _SCOPE.search(source.replace(marker, ''))):
            return False
        # Mention, not quotation of the outcome. Keep the denial of
        # certainty attached to the marker, never infer actual receipt.
        before, after = answer[:quote.start()], answer[quote.end():]
        return (before.startswith(('我没有断言', '我没断言', '没有断言'))
                and before.endswith(('用', '用了', '有')) and not _BOUNDARY.search(after.rstrip('。！!'))
                and not _NEGATED_REPORT.search(after.replace('不确定', '')) and not _QUALIFIER.search(answer)
                and any(word in after for word in ('推测', '猜测', '不确定')))

    def _denied_topic(self, answer):
        """A quoted proposition under denial is mentioned, not attributed.

        Require the disputed span in the actual question and the entire
        predicate to be negative. Reject collisions with admitted sources.
        """
        quotes = list(_QUOTED.finditer(answer))
        if len(quotes) != 1 or not self.owner or self.subject != 'user':
            return False
        quote, = quotes
        topic = quote[quote.lastindex]
        before = answer[:quote.start()].strip()
        if before and not before.endswith(('。', '！', '!')):
            return False
        if not 2 <= len(topic) <= 40 or _BOUNDARY.search(topic):
            return False
        if any(topic in source for source in self.owner):
            return False
        outer = outside_quotes(self.question).rstrip('？?')
        if outer.count(topic) != 1 or topic not in _BOUNDARY.split(outer)[-1]:
            return False
        tail = answer[quote.end():].strip().removeprefix('这句').rstrip('。！!')
        denial = _SPEAKER.fullmatch(tail.removesuffix('过'))
        return bool(denial and denial[1] == '你' and '没' in denial[0])

    def _separate_clarification(self, reply):
        """A self-clarification and a retraction are separate acts.
        If the cited retraction fails, reconsider only the complete,
        unquoted denial. It must still pass the normal speaker checks.
        """
        if not self.paired or set(self.targets) != {'assistant', 'user'}:
            return None
        lead, boundary, rest = reply.partition('；')
        if (not boundary or _QUALIFIER.search(reply) or _QUOTED.search(lead)
                or not _QUOTED.search(rest) or not rest.startswith(('把', '但把', '我把'))
                or _SPEAKER.search(rest) or not lead.startswith(('我不是说', '我没有说', '我没说'))
                or any(x in lead for x in ('假如', '如果', '除非', '虽然', '他说', '她说'))):
            return None
        clauses = _BOUNDARY.split(lead)
        if (len(clauses) == 2 and clauses[1].startswith(('只是', '是根据'))
                and len(clauses[1]) > 5 and '你' in clauses[1] and '描述' in clauses[1]
                and all(len(c) > 4 for c in clauses)):
            return lead + '。'
        return None

    def _cites_inference(self, reply):
        """The object of a reported inference belongs to the assistant.

        A correction can mention a detail to withdraw it. Check its
        unique occurrence in an unqualified, visible assertion. Do not
        search the user's history to justify this kind of citation.
        """
        spans = list(_QUOTED.finditer(reply))
        if not self.paired or self.subject != 'assistant' or len(spans) != 1:
            return False
        span, = spans
        detail = span[span.lastindex]
        if not 3 <= len(detail) <= 32 or _BOUNDARY.search(detail):
            return False
        visible = outside_quotes(self.previous)
        if visible.count(detail) != 1 or self.previous.count(detail) != 1:
            return False
        if span.start() == 0 and challenged_detail(self.previous, self.question) == detail:
            # A recantation can name the disputed wording as its topic.
            # The remainder must expressly withdraw certainty, leaving
            # any unverified purpose or outcome open.
            claim, sep, tail = reply[span.end():].partition('，')
            error, _, remainder = tail.partition('；')
            if (sep and claim.startswith('把') and claim.endswith(('说成了确定事实', '说成了事实'))
                    and claim.isalpha() and len(claim) <= 20 and not _SCOPE.search(claim.partition('说成了')[0])
                    and error.rstrip('。') in ('这一步多推了', '是我多推了', '我多推了一步')
                    and (not remainder or (remainder.endswith('仍未知。') and '是否' in remainder
                         and remainder[:-1].isalpha() and not _QUALIFIER.search(remainder)))):
                return True
        sentence = next(part for part in re.split(r'(?<=[。！？!?；;])', visible)
                        if detail in part)
        if (not sentence.endswith(('。', '！', '!')) or _SCOPE.search(sentence)
                or _QUALIFIER.search(sentence) or _UNCERTAIN.search(sentence)
                or '…' in sentence):
            return False
        before = _BOUNDARY.split(reply[:span.start()])[-1]
        after = _BOUNDARY.split(reply[span.end():])[0]
        return (before.endswith(('说成', '说成了')) and '把' in before
                and not _SCOPE.search(before.removeprefix('我').removesuffix('了').removesuffix('说成'))
                and after.startswith(('是我', '我')) and '多推' in after
                and not _NEGATED_REPORT.search(after) and not _QUALIFIER.search(reply))

    def _restore_source(self, reply):
        """Expand a compressed reference only to a single, intact owner
        clause. Neither a model paraphrase nor a reconstruction is a quote.
        A gapped excerpt must have two unique ordered anchors.
        """
        quotes = list(_QUOTED.finditer(reply))
        if not self.paired or len(self.owner) != 1 or not 1 <= len(quotes) <= 2:
            return None
        if len(quotes) == 2:
            # The object of the contrast and the reported conclusion
            # have different authors. Restore each from its own source.
            result = quotes[1]
            predicate = _REPORT.search(reply, quotes[0].end())
            words = result[result.lastindex]
            prior = self.previous.rstrip('。！!')
            if (not predicate or predicate.end() != result.start()
                    or not 3 <= len(words) <= len(prior) <= 48
                    or prior.count(words) != 1 or _BOUNDARY.search(prior)
                    or _QUOTED.search(prior) or _QUALIFIER.search(prior)
                    or _SCOPE.search(prior.replace(words, '').removeprefix('你'))):
                return None
            reply = reply[:result.start()] + '“' + prior + '”' + reply[result.end():]
        source = self.owner[0].rstrip('。！!')
        span = quotes[0]
        if (not reply[:span.start()].endswith('把') or not 2 <= len(source) <= 48
                or _BOUNDARY.search(source) or _QUOTED.search(source)
                or _QUALIFIER.search(source) or _UNCERTAIN.search(source)
                or any(c in source for c in ('没', '不', '未', '别', '假如', '可能', '据说'))):
            return None
        words = span[span.lastindex]
        if words not in source:
            alignments = []
            # Count total evidence, not a fixed width per side. In a
            # compact paraphrase the verb can be a single character.
            # Restore the *whole* original only if both spans uniquely
            # locate one small gap. A weak anchor also needs a neutral gap.
            if len(words) < 4:
                return None
            for i in range(1, len(words)):
                left, right = words[:i], words[i:]
                if source.count(left) == source.count(right) == 1:
                    gap = source.index(right) - source.index(left) - len(left)
                    omitted = source[source.index(left) + len(left):source.index(right)]
                    if 0 < gap <= 4 and (min(len(left), len(right)) >= 2 or not _SCOPE.search(omitted)):
                        alignments.append(i)
            if len(alignments) != 1:
                return None
        return reply[:span.start()] + '“' + source + '”' + reply[span.end():]

    def _grounded_retraction(self, claim):
        # Elision is safe only for a continuous excerpt of an unqualified
        # assertion. Never use similarity or drop a modal to match a quote.
        if len(claim) < 4 or self.previous.count(claim) != 1:
            return False
        left, right = self.previous.split(claim)
        return (not _SCOPE.search(left + right)
                and not _QUALIFIER.search(self.previous)
                and not _UNCERTAIN.search(self.previous)
                and not _BOUNDARY.search(self.previous.rstrip('。！!'))
                and not _QUOTED.search(self.previous))

    def _contrast(self, draft):
        """Project a challenged word as a *mention* by the right speaker.

        No historical proposition or explanation is certified here. Require
        both ends of a lexical substitution in the visible pair. Use only
        the two speech heads and their literal objects from the answer.
        """
        if (not self.paired or self.targets or not self.request or not self.previous
                or not _CHALLENGE.search(self.question) or len(draft) > 420
                or set(draft).intersection('{}[]`') or not outside_quotes(draft)
                or _QUALIFIER.search(draft)):
            return
        from .lexical import words
        from .expression import discourse
        from .response_units import _clauses
        opening = next(discourse(draft), '')
        if not opening.endswith('。'):
            return
        clauses = list(_clauses(opening[:-1]))
        quoted = [(c, m) for c in clauses for m in _QUOTED.finditer(c)]
        if len(quoted) != 2:
            return
        reports = []
        for (clause, span), actor, source, other in zip(
                quoted, '你我', (self.request, self.previous), (self.previous, self.request)):
            obj = span[span.lastindex]
            if (span.end() != len(clause) or not obj.isalpha() or source.count(obj) != 1
                    or obj in other or outside_quotes(source).count(obj) != 1
                    or _NEGATED_REPORT.search(clause[:span.start()])):
                return
            # A bare quoted token must be an entire lexical item, not a
            # character in an unrelated name or the end of a compound.
            tokens = [token for piece in _BOUNDARY.split(outside_quotes(source))
                      for token, _ in words(piece)]
            if tokens.count(obj) != 1:
                return
            frame = clause[:span.start()]
            if frame.count(actor) != 1 or set(frame).intersection(set('你我他她') - {actor}):
                return
            rest = frame.partition(actor)[2]
            # Verify the lexical citation independent of time, focus and
            # manner. Neither an adverb nor a missing field can prove it.
            heads = [actor + rest[i:] for i in range(len(rest))
                     if (_OWNER_REPORT if actor == '你' else _REPORT).fullmatch(actor + rest[i:])]
            if not heads or meaning._FRAME.search(frame[:-len(heads[-1])+1]):
                return
            reports.append(heads[-1] + span[0])
        # A new assertion in the challenge isn't evidence for the old
        # reply. It must actually ask about the disputed item.
        question = list(discourse(outside_quotes(self.question)))
        disputed_word = quoted[-1][1]
        if (not question or not question[-1].endswith(('？', '?'))
                or disputed_word[disputed_word.lastindex] not in question[-1]):
            return
        return '，'.join(reports) + '。'

    def apply(self, draft):
        answer = self._review(draft)
        if answer == self.fallback() and not self.targets:
            return self._contrast(draft) or answer
        return answer

    def _review(self, draft):
        if self.targets and ('{' in draft or draft.lstrip().startswith(('[', '```'))):
            if not draft.lstrip().startswith('{') or len(draft) > 2048:
                return self.fallback()
            return self._decision(draft)
        if self.reference and (self.reference in draft or any(
                key in draft for key in ('reference', 'decision', 'owner', 'self', 'voice'))):
            return self.fallback()
        # In the reply, first and second person swap. A leading denial
        # about the wrong speaker is still an error, even if literally true.
        if self.targets:
            reports = list(_SPEAKER.finditer(_QUOTED.sub('…', draft)))
            actors = [{'你': 'user', '我': 'assistant', '他': 'third', '她': 'third'}[r[1]]
                      for r in reports]
            if not self.subject:
                # A correct answer about one speaker cannot discharge the
                # other question. No self-report across a missing turn.
                if ('assistant' in self.targets and not self.previous
                        or 'user' in self.targets and not self.owner
                        or not set(self.targets).issubset(actors)):
                    return self.fallback()
            elif reports:
                report = reports[0]
                actor = actors[0]
                # A contrast can include both speakers, provided each
                # quoted claim survives the checks below.
                contrast = len(reports) > 1 and any(r[1] == '我' for r in reports) and any(
                    r[1] == '你' for r in reports)
                if actor != self.subject and not contrast and not _UNCERTAIN.search(draft[:report.start()]):
                    if not (self.subject == 'user' and actor == 'assistant'
                            and _ADMISSION.search(draft) and _QUOTED.search(draft)):
                        return self.fallback()
        if self.subject == 'user' and self.owner and self.previous and len(self.targets) == 1:
            # Recheck the complete owner answer independently only if a
            # separate self-report fails. Never truncate a sound correction.
            # This does not turn a bare yes/no into evidence.
            for boundary in re.finditer(r'[。！!；;]', draft):
                lead, rest = draft[:boundary.end()], draft[boundary.end():]
                report = _REPORT.match(rest)
                if not report and not rest.startswith(('我上一', '我刚才', '我之前')):
                    continue
                actors = list(_SPEAKER.finditer(lead))
                if (not actors or any(m[1] != '你' for m in actors) or '没' not in lead
                        or _QUOTED.search(lead) or _ADMISSION.search(rest)
                        or _QUALIFIER.search(rest) or _SPEAKER.search(rest[report.end() if report else 1:])):
                    continue
                quotes = list(_QUOTED.finditer(rest))
                mismatch = any(not supported(q[q.lastindex], self.previous, True) for q in quotes)
                if mismatch or (report and self._verify(draft) == self.fallback()):
                    return self._verify(lead.rstrip('；;。') + '。')
                break
        if self.paired and not set(self.targets) - {'assistant'}:
            observed = Observation.disputed(self.previous, self.question)
            if observed:
                answer = observed.correction(draft, self.question)
                if answer:
                    return answer
        result = self._verify(draft)
        if result == self.fallback() and self.paired and self.targets == ('user',):
            report = modal_report(self.request, draft)
            if report:
                return report
        # A short, intact question can show exactly what was asked.
        # Keep its punctuation and never extract a premise from it.
        if (result == self.fallback() and self.subject == 'assistant' and self.paired and 1 < len(self.previous) <= 32
                and self.previous.endswith(('？', '?')) and not _BOUNDARY.search(self.previous[:-1])
                and outside_quotes(self.previous) == self.previous):
            return f'我上句问的是「{self.previous}」'
        return result

    def _corrects_modality(self, draft, report, claim):
        """A speech-act category isn't a verbatim quote of the old reply.

        Require the same topic in the source plan, delivered assertion
        and challenge. A correction must restore the original source,
        leaving the outcome open. A quoted claim never uses this path.
        """
        if (self.targets != ('assistant',) or not self.paired or len(self.owner) != 1
                or not report[0].endswith(('成', '成了')) or _QUOTED.search(draft)
                or claim not in _ASSERTION_TYPES):
            return False
        prior = self.previous.rstrip('。！!')
        source = self.owner[0].rstrip('。！!')
        if any(_BOUNDARY.search(x) or _QUALIFIER.search(x) or _UNCERTAIN.search(x)
               for x in (prior, source)):
            return False
        if _SCOPE.search(prior) or not prior.endswith('了'):
            return False
        topic, _, outcome = prior.partition('已经')
        if not outcome or len(topic) < 2 or topic not in self.question or source.count(topic) != 1:
            return False
        # Remove just the prospective modality. A surviving negation,
        # attribution or second modality makes this proof inconclusive.
        plans = [word for word in _INTENT_TYPES if source.count(word) == 1]
        if len(plans) != 1 or _SCOPE.search(source.replace(plans[0], '')):
            return False
        suffix = draft[report.end() + len(claim):]
        before, found, after = suffix.partition(source)
        if not found or not before or not after:
            return False
        prefix = _BOUNDARY.split(before)[-1]
        clauses = [c for c in _BOUNDARY.split(after) if c]
        return (prefix in ('', '是') and _BOUNDARY.match(after) is not None
                and len(clauses) == 1 and bool(_UNCERTAIN.search(clauses[0]))
                and not _QUALIFIER.search(after))

    def _attested_speech_act(self, report, draft):
        if self.subject != 'assistant' or not self.paired or report.start() != 0:
            return False
        prior = self.previous.rstrip('。！!')
        if (len(prior) < 3 or _BOUNDARY.search(prior) or _QUOTED.search(prior)
                or _SCOPE.search(prior) or _QUALIFIER.search(prior) or _UNCERTAIN.search(prior)):
            return False
        before, match, after = outside_quotes(self.question).partition(prior)
        return bool(match and before.endswith(('说', '说过', '说了'))
                    and '你' in before and not _NEGATED_REPORT.search(before)
                    and after.rstrip('？?') in ('', '吗', '，对吗', '，是吗', '，对吧'))

    def _verify(self, draft, *, correction=''):
        if not self.previous and not (self.subject in ('user', 'third') and self.owner):
            # An uncertain coda cannot license an assertion in another clause.
            clause = draft.strip().rstrip('。！!')
            if (_UNCERTAIN.search(clause) and not _BOUNDARY.search(clause)
                    and not _REPORT.search(clause) and not _QUOTED.search(clause)
                    and not re.search(r'没|不曾|确实|肯定|当然|但是|不过', clause)):
                return draft
            return self.fallback()
        unquoted = _QUOTED.sub(lambda m: '' if m[m.lastindex] in self.previous else m[0], draft)
        if (_IMPLICATION.search(unquoted) and
                re.search(r'上一?[句条轮]|当时|刚才|是我|我(?:自己)?(?:多|把|往|朝)|[想猜]了', unquoted)):
            return self._answer_before_implication(draft)
        if _ACK.fullmatch(self.previous) and _ADMISSION.search(draft):
            # Preserve a separate answer to the user's question, never
            # extract part of a reversal or a dependent clause.
            head = re.split(r'(?<=[。！!])', draft, maxsplit=1)[0]
            if not _ADMISSION.search(head) and re.search(r'没提|没讲|不清楚|不知道|不确定', head):
                return head
            return self.fallback()
        for quoted in _QUOTED.finditer(draft):
            before = draft[:quoted.start()]
            words = quoted[quoted.lastindex]
            if _OWNER_REPORT.search(before) and not any(supported(words, line, True) for line in self.owner):
                return self.fallback()
            if _DENIAL.search(before) and supported(words, self.previous, True):
                return self.fallback()
            if _ATTRIBUTED.search(before) and not supported(words, self.previous, True):
                return self.fallback()
            # The source of a mistaken interpretation can legitimately
            # be an owner's quote. Its interpretation is a different claim.
            if before.endswith('把') and any(words in line for line in self.owner):
                continue
            if (_RETROSPECTIVE.search(before[-5:] + quoted[0][0])
                    and re.search(r"猜|推断|脑补|以为|理解", draft) and words not in self.previous):
                return self.fallback()
        for report in _REPORT.finditer(draft):
            # An indirect object inside "you told me" is not a new
            # first-person report. Do not let it introduce a literal.
            if (self.subject == 'user' and not _QUOTED.search(draft)
                    and any(m[1] == '你' and m.start() < report.start() < m.end()
                            and m[0].endswith(('跟我说', '对我说', '向我说'))
                            for m in _SPEAKER.finditer(draft))):
                continue
            tail = draft[report.end():].lstrip()
            # A complete acknowledgment of the act of speaking has no
            # reported object. Do not turn the following correction into
            # a purported quotation. Bind the omitted object to the full,
            # unqualified assertion in the challenge and visible answer.
            if (report[0].endswith('过') and tail.startswith(('，', ',', '。', '；'))
                    and self._attested_speech_act(report, draft)):
                continue
            quote = _QUOTED.match(tail)
            claim = quote[quote.lastindex] if quote else re.split(r'[，。！？；,!?;\n]', tail, maxsplit=1)[0]
            if not claim and tail.startswith(('，', ',')):
                claim = _BOUNDARY.split(tail[1:], 1)[0]
            if (correction and not quote and draft.endswith(correction)
                    and report.start() >= len(draft) - len(correction)
                    and self._grounded_retraction(claim)):
                continue
            if (quote and correction == draft and self._cites_inference(draft)
                    and report.end() == _QUOTED.search(draft).start()):
                continue
            if (not quote and correction == draft and _QUOTED.match(draft)
                    and report[0] == '说成了' and claim in ('确定事实', '事实')
                    and self._cites_inference(draft)):
                continue
            if not quote and self._corrects_modality(draft, report, claim):
                continue
            # A correction may contrast two *types* of proposition
            # rather than quoting a past utterance. Verify the transition
            # against the same subject matter in both admitted turns.
            if (correction and not quote and report[0].removesuffix('了') == '说成'
                    and self.paired and len(self.owner) == 1
                    and re.fullmatch(r'(?:那|这)句话把(?:有条件的)?(?:打算|计划|准备)说成了?(?:已经发生的|既成的)?(?:事实|结果)。', draft)
                    and any(k in self.request for k in ('要是', '如果', '打算', '计划', '准备'))
                    and not _QUALIFIER.search(self.previous) and not _QUOTED.search(self.previous)
                    and not re.search(r'[你他她说问“「？?]|没有|不曾|已经|从未', self.request)
                    and re.fullmatch(r'你已经[一-鿿]+了[一-鿿]*。', self.previous)):
                action = self.previous[3:-1].partition('了')[0]
                if len(action) >= 2 and action in self.request and action in self.question:
                    continue
            if not supported(claim, self.previous, bool(quote)):
                return self.fallback()
        return draft


def challenged_detail(previous, question):
    """A leading request for grounds can precede a separate check
    about the user. Identify the challenged assertion locally, without
    treating the quotation as the user's own testimony.
    """
    quote = _QUOTED.match(question)
    if not quote or not question[quote.end():].startswith((
            '是怎么知道的？', '有什么依据？', '是怎么得出的？', '有依据吗？')):
        return None
    detail = quote[quote.lastindex]
    visible = outside_quotes(previous)
    if (not 3 <= len(detail) <= 32 or not detail.isalpha()
            or previous.count(detail) != 1 or visible.count(detail) != 1):
        return None
    before, _, after = visible.partition(detail)
    lead = re.split('[。！？!?]', before)[-1]
    end = re.split('[，,。！？!?]', after)[0]
    # A subject can mark whose visit it was. It cannot introduce
    # another speaker, a conditional, or a denied proposition.
    subject = lead.removeprefix('你').removeprefix('的')
    if (not lead.isalpha() or len(lead) > 8 or _SCOPE.search(subject + detail + end.replace('你', ''))
            or _QUALIFIER.search(lead + detail + end)
            or set(end).intersection('我她他') or not after[len(end):].startswith(('，', '。', '！'))):
        return None
    return detail


def wording_review(archive, question):
    turns = archive.get('turns', ())
    entries = turns[-1]['entries'] if turns else ()
    replies = [e['text'] for e in entries if e['role'] == 'assistant']
    owner = tuple(e['text'] for t in turns for e in t['entries'] if e['role'] == 'user')
    owner += tuple(m['content'] for m in archive.get('memory', ()))
    paired = [e['role'] for e in entries] == ['user', 'assistant']
    targets = subjects(question)
    # Recover a speech predicate after an introductory connective.
    # Test the same grammar on the outer question, never the reported
    # statement before it. An open request for reasons stays open.
    if not targets and question.endswith(('？', '?')):
        tail = re.split(r'[。！？!?]', outside_quotes(question)[:-1])[-1]
        intro = _CHALLENGE.search(tail)
        if intro and intro.start() > 0:
            targets = subjects(tail[intro.start():] + '?')
        if not targets:
            clause = tail.rsplit('，', 1)[-1]
            intro = _CHALLENGE.search(clause)
            if intro and intro.start() > 0:
                targets = subjects(clause[intro.start():] + '?')
    # A contrast can ask how an expression came about without
    # repeating a speech verb. Only inherit authorship from a uniquely
    # located, explicitly appreciated span in the preceding answer.
    # An unquoted evaluation can establish the addressee of a question,
    # never the content of a quotation or the truth of the evaluation.
    opening = _BOUNDARY.split(question, maxsplit=1)[0]
    evaluation, addressee, _ = opening.partition('你')
    addressed = (addressee and not _QUOTED.search(question) and
                 _PERSONAL.fullmatch(evaluation + addressee))
    if paired and targets == ('user',) and (meaning.praise_object(question, replies[0]) or addressed):
        parts = [s for s in re.split('[。？！?!；;]', outside_quotes(question)) if s]
        if len(parts) == 3:
            contrast = meaning._remove_one(parts[1], ('不过', '但是', '可是', '但')).lstrip('，,')
            # In a cleft the focused object precedes its author.
            # Restore the subject for routing only. No quotation is
            # validated or reconstructed from this normalized form.
            topic, attribution, predicate = contrast.partition('是你')
            if (attribution and topic.startswith(('那', '这')) and topic.isalpha()
                    and not set(topic).intersection('你我他她不没说问')):
                contrast = '你是' + predicate
            if contrast.startswith('你'):
                contrast = '你' + meaning._remove_one(contrast[1:], ('刚才', '刚刚', '当时'))
            parts[1] = contrast
        if (len(parts) == 3 and subjects(parts[-1] + '?') == targets
                and parts[1].startswith('你') and not _SPEAKER.search(parts[1])
                and any(link in parts[1] for link in ('还是', '或是', '或者'))
                and (parts[1].startswith('你是') or '…' in parts[1])
                and any(kind in parts[1] for kind in ('想象', '联想', '推断', '猜', '比喻', '觉得', '认为', '现编', '在编'))):
            targets = ('assistant', 'user')
    # Resolve the role of each independently addressed question.
    # Connectives outside the question do not change its addressee.
    if (paired and targets == ('user',) and (addressed or feedback(question))
            and (not _QUOTED.search(question) or
                 all(replies[0].count(m[m.lastindex]) == 1 for m in _QUOTED.finditer(question)))):
        from .expression import discourse
        from .lexical import words
        questions = [q for q in discourse(outside_quotes(question)) if q.endswith(('？', '?'))]
        if len(questions) == 2:
            for i, q in enumerate(questions):
                if subjects(q) or subjects(questions[1-i]) != ('user',):
                    continue
                # A speech predicate can have a full clause as object.
                # Recover the speaker inside the addressed question without
                # treating the embedded proposition as a statement.
                clauses = _BOUNDARY.split(q)
                addressed_roles = []
                for clause in clauses:
                    # A connective does not supply a speaker. Do not infer
                    # agency by hunting for a pronoun inside a complement.
                    tokens = words(clause)
                    if tokens and tokens[0][1] == b'Conjunction':
                        clause = clause[len(tokens[0][0]):]
                    if speaker := _SPEAKER.match(clause):
                        addressed_roles.append(speaker[1])
                if addressed_roles == ['你'] and sum(c.startswith('你') for c in clauses[1:]) == 1:
                    targets = ('assistant', 'user') if i == 0 else ('user', 'assistant')
                    break
                head = clauses[0]
                tokens = words(head)
                actor = next((s for s, tag in tokens if tag in (b'Pronoun', b'Noun', b'Verb')), '')
                if actor == '你' and (any(k in q for k in meaning._FIGURE) or meaning._OBSERVATION.search(q)):
                    targets = ('assistant', 'user') if i == 0 else ('user', 'assistant')
    if paired and targets == ('user',) and challenged_detail(replies[0], question):
        targets = ('assistant', 'user')
    ref = ''
    if paired and set(targets) == {'assistant', 'user'} and not archive.get('memory') and not archive.get('persona'):
        ref = meaning.reference(archive, question)
    return WordingReview(replies[0] if len(replies) == 1 else '', owner, question, targets, paired,
                         ref, entries[0]['text'] if paired else '')


# Approval of a phrase is not assent to the proposition it expresses.
_ATTITUDE = re.compile(r'喜欢|欣赏|认同|赞同|同意|接受|反感|反对|收回')
_PERSONAL = re.compile(r'(?:^|[，,。；;！!])(?:而且|不过|但是|其实|可)?我(?:还|倒|真|确实)?(?:很|蛮|挺|特别|好|真)?'
                       r'(?:喜欢|欣赏|认同|赞同)你(?:刚才|刚刚|上句)?(?:说的|问我|问的|用的|写的|的)?(?:那|这)?(?:一?句|说法|个词)?$')
_QUALIFIER = re.compile(r'反话|讽刺|才怪|收回|不对|其实不|不再|不喜欢|并不|才不|假如|如果|要是|[？?]|[吗呢]$')


def direct_feedback(text):
    """An evaluation can contain an embedded action or speech predicate.
    Only the leading first-person evaluation owns that predicate. Exclude
    separate requests, questions, conditionals and third-person reports.
    """
    if len(text) > 180:
        return False
    outer = outside_quotes(text)
    first, *rest = _BOUNDARY.split(outer)
    lead, target, action = first.partition('你')
    return (bool(target) and _PERSONAL.fullmatch(lead + target) is not None
            and action.startswith(('刚才', '刚刚')) and '我' in action
            and not _QUALIFIER.search(outer) and not subjects(text)
            and not any(_CHALLENGE.search(c) or re.search(r'请|帮我|翻译|写一段', c) for c in rest))


def feedback(text):
    return direct_feedback(text) or (len(text) <= 180 and bool(_ATTITUDE.search(outside_quotes(text))) and bool(_QUOTED.search(text))
            and not re.search(r'帮我|翻译|写一段|改写|解释一下', text))


@dataclass(frozen=True)
class QuotedAttitude:
    """A question can mention an evaluation without endorsing it.

    Validate literal self-attributions against the last visible turn.
    Neither the challenged quote nor the model's repetition proves it.
    """
    previous: str
    owner: tuple[str, ...]

    def apply(self, draft):
        # An optional statement about the listener needs its own support,
        # even if the preceding sentence correctly acknowledged a guess.
        # Stop at its boundary. Never reuse assistant words as that support.
        start = 0
        for part in re.split(r'(?<=[。！？!?])', draft):
            outer = outside_quotes(part)
            if '你' in outer and not any(
                    part.replace('你', '我') == source for source in self.owner):
                # A denial of knowledge in a discarded owner sentence
                # does not undo an explicit admission in the prior one.
                if (not start or _QUALIFIER.search(draft[:start]) or not outside_quotes(draft[:start])
                        or any(m[0] != '并不' or not draft.startswith(('清楚', '知道', '确定', '了解'), m.end())
                               for m in _QUALIFIER.finditer(draft, start))
                        or not draft[:start].endswith(('。', '！', '!'))):
                    return '我不确定当时的原话。'
                draft = draft[:start]
                break
            start += len(part)
        for m in _QUOTED.finditer(draft):
            span = m[m.lastindex]
            if _REPORT.search(draft[:m.start()]) and not any(
                    supported(prefix + span, self.previous, True) for prefix in ('', '也')):
                return '我不确定当时的原话。'
        return draft


def quoted_attitude(text, archive):
    if len(text) > 180 or not _ATTITUDE.search(text) or _ATTITUDE.search(outside_quotes(text)):
        return None
    if not _QUOTED.search(text) or not outside_quotes(text).endswith(('？', '?')):
        return None
    turns = archive.get('turns', ())
    replies = [e['text'] for t in turns[-1:] for e in t['entries'] if e['role'] == 'assistant']
    owner = tuple(e['text'] for t in turns for e in t['entries'] if e['role'] == 'user')
    return QuotedAttitude(replies[0] if len(replies) == 1 else '', owner)


def appreciation(text):
    """Split out a personal evaluation without treating a quoted question
    as a new request. Keep other clauses available to their own reviewers.
    """
    if not feedback(text):
        return None
    quote = _QUOTED.search(text)
    if not quote:
        return None
    prefix = _PERSONAL.search(text[:quote.start()])
    if prefix:
        rest = text[:prefix.start()] + '。' + text[quote.end():]
    elif quote.start() == 0:
        # A fronted citation binds only the immediately adjacent
        # first-person evaluation. Never cross another speaker or claim.
        after = text[quote.end():].lstrip('，, ')
        evaluation = _BOUNDARY.split(after, maxsplit=1)[0]
        if not _PERSONAL.fullmatch(evaluation):
            return None
        rest = after[len(evaluation):]
    else:
        return None
    if disputed(rest) or _QUALIFIER.search(outside_quotes(rest)):
        return None
    return quote[quote.lastindex]


def approved_reference(text, turns):
    """Return the span endorsed by this speaker, never an extra source of user facts."""
    words = appreciation(text)
    if not words or not 2 <= len(words) <= 40 or len(list(_QUOTED.finditer(text))) != 1:
        return None
    matches = []
    for index in reversed(range(len(turns))):
        answers = [e['text'] for e in turns[index]['entries'] if e['role'] == 'assistant']
        if len(answers) != 1:
            break
        # An embedded quotation cannot supply the speaker's own words.
        visible = outside_quotes(answers[0])
        for sentence in visible.splitlines():
            for part in re.split(r'(?<=[。！？!?])', sentence):
                if words in part and not re.search(r'[他她你].{0,6}(?:说|写|提到)', part):
                    matches.append((index, words))
    return matches[0] if len(matches) == 1 else None


def approved_wording(text, turns):
    match = approved_reference(text, turns)
    return match[1] if match else None


def conflicting_quote(draft, endorsed):
    # A shorter contiguous mention can refer back to the approved words,
    # but dropping negation or another qualifier can invert their meaning.
    for match in _QUOTED.finditer(draft):
        words = match[match.lastindex]
        if words == endorsed:
            continue
        if not endorsed or len(words) < 2 or endorsed.count(words) != 1:
            return True
        before, after = endorsed.split(words)
        if _SCOPE.search(before + after) or _QUALIFIER.search(before + after):
            return True
    return False
