import asyncio
import json
import os
import unittest
from unittest.mock import patch

from aetheria_m0 import memory_extraction_v3 as v3
from aetheria_m0.identity import Rejected
from aetheria_m0.model_gateway import ModelGateway


def event():
    return dict(schema=v3.SCHEMA, kind="event", evidence_id="source", quote="我托溪禾明天送花给小宁。",
                speaker="owner", action="请人代送花束", actor="owner", phase="planned", modality="planned",
                recipient=dict(external_id="p1", mention="溪禾"), object="花束", time_quote="明天", content="委托送花")


def stream(text, stop=True):
    def block(kind, **fields):
        data = json.dumps(dict(type=kind, **fields))
        return f"event: {kind}\ndata: {data}\n\n".encode()

    return b"".join([
        block("message_start", message=dict(id="fixture", model="deepseek-flash", usage=dict(input_tokens=4, output_tokens=0))),
        block("content_block_start", index=0, content_block=dict(type="thinking", thinking="")),
        block("content_block_delta", index=0, delta=dict(type="thinking_delta", thinking="private"*12000)),
        block("content_block_stop", index=0),
        block("content_block_start", index=1, content_block=dict(type="text", text="")),
        block("content_block_delta", index=1, delta=dict(type="text_delta", text=text)),
        block("content_block_stop", index=1),
        block("message_delta", delta=dict(stop_reason="end_turn"), usage=dict(output_tokens=4)),
        block("message_stop") if stop else b"",
    ])


class Protocol(unittest.TestCase):
    def test_extractor_cannot_invent_protocol_labels_in_review_summaries(self):
        item = event()
        for label in ("owner", "Owner", "ＣＨＡＲＡＣＴＥＲ", "external_id", "time_quote", "actor"):
            with self.subTest(label=label), self.assertRaises(Rejected):
                v3.parse(json.dumps(dict(item, content=f"由{label}明天送花")), item["quote"])
        text = "项目 owner 和 homeowner 明天请溪禾送花。"
        raw = json.dumps(dict(item, quote=text, content=text))
        self.assertEqual(v3.parse(raw, text)["content"], text)

    def test_bound_source_and_independent_roles(self):
        item = event()
        parsed = v3.parse(json.dumps(item), item["quote"])
        self.assertEqual(parsed["action"], "请人代送花束")
        self.assertEqual(parsed["recipient"]["external_id"], "p1")
        for change in (dict(speaker="character"), dict(quote="我托"), dict(evidence_id="prior"),
                       dict(actor="their"), dict(phase="completed"), dict(time_quote="后天"),
                       dict(actor=dict(external_id="p1", mention="小宁")), dict(actor={"external_id":"p1"}),
                       dict(recipient=dict(external_id="p1", mention="小青")), dict(memory_id="other"),
                       dict(valid_at=True, precision="instant"), dict(action=None), dict(subject_id="p1")):
            with self.subTest(change=change), self.assertRaises(Rejected):
                v3.parse(json.dumps({**item, **change}), item["quote"])
        with self.assertRaises(Rejected):
            v3.parse('{"kind":"none",'+json.dumps(item)[1:], item["quote"])
        self.assertIsNone(v3.parse(json.dumps(dict(schema=v3.SCHEMA, kind="none")), item["quote"]))

    def test_standing_preferences_keep_existing_protocol(self):
        from m0.tests.test_schema_pipeline import proposal
        text = "我偏爱很薄的瓷杯。"
        extra = dict(scope="durable") if v3.MEMORY_SCHEMA == "memory_extraction_v2" else {}
        fact = json.loads(proposal(text, schema=v3.MEMORY_SCHEMA, **extra))
        raw = json.dumps(dict(schema=v3.SCHEMA, kind="fact", fact=fact))
        self.assertEqual(v3.parse(raw, text)[0].memory_type, "fact")
        with self.assertRaises(Rejected):
            v3.parse(raw, "其他文字")

    def test_single_envelope_and_ordered_roles(self):
        self.assertNotIn("no_candidate", v3.INSTRUCTION)
        self.assertEqual(v3.INSTRUCTION.count(v3.MEMORY_SCHEMA), 1)
        item = json.loads(v3.INSTRUCTION.split("Example: ")[1].split("Required common")[0])
        for _ in range(2):
            result = v3.parse(json.dumps(item), item["quote"])
            self.assertEqual((result["from"], result["to"]), (item["from"], item["to"]))
            item["from"], item["to"] = item["to"], item["from"]
            item["content"] = item["quote"] = "I am Kai's debate coach."
        for bad in (dict(item, to=item["from"]), dict(item, to=dict(external_id="p2", mention="Kai")),
                    dict(schema=v3.SCHEMA, kind="relation", relation=item)):
            with self.assertRaises(Rejected):
                v3.parse(json.dumps(bad), item["quote"])

    def test_relative_deadline_has_no_clock(self):
        loop = dict(schema=v3.SCHEMA, kind="open_loop", speaker="owner", evidence_id="source",
                    quote="I will call tomorrow", content="I will call tomorrow", modality="planned",
                    holder="owner", commitment="call", loop_kind="owner_plan", state="open",
                    time_quote="tomorrow", precision="relative")
        self.assertEqual(v3.parse(json.dumps(loop), loop["quote"])["precision"], "relative")
        for field in (*v3.TIMES, "time_zone"):
            with self.subTest(field=field), self.assertRaises(Rejected):
                value = "UTC" if field == "time_zone" else 1800000000000
                v3.parse(json.dumps({**loop, field: value}), loop["quote"])
        absolute = dict(loop, precision="instant", time_quote="2030-01-01T00:00Z",
                        quote="I will call 2030-01-01T00:00Z", due_until=1893456000000, time_zone="UTC")
        self.assertEqual(v3.parse(json.dumps(absolute), absolute["quote"])["due_until"], absolute["due_until"])

    def test_loop_and_relation_constraints(self):
        common = dict(schema=v3.SCHEMA, speaker="owner", evidence_id="source", quote="我在等回复。",
                      modality="asserted", content="等待答复")
        loop = dict(common, kind="open_loop", holder="owner", counterparty="character", loop_kind="agreement",
                    commitment="等待答复", state="open")
        relation = {**common, "kind":"relation", "from":"owner", "to":"character", "relation":"搭档",
                    "state":"confirmed", "direction":"directed"}
        for obj in (loop, relation):
            self.assertEqual(v3.parse(json.dumps(obj), obj["quote"])["kind"], obj["kind"])
        for obj in (dict(loop, due_from=1), dict(loop, contact_policy="allow"), dict(relation, to="owner"),
                    dict(loop, counterparty="owner"), dict(loop, due_from=8, due_until=8,
                                                          time_quote="等", precision="instant")):
            with self.assertRaises(Rejected):
                v3.parse(json.dumps(obj), obj["quote"])


class Gateway(unittest.IsolatedAsyncioTestCase):
    async def test_limit_cancel_and_public_projection(self):
        gateway = ModelGateway()
        self.addAsyncCleanup(gateway.close)
        binding = dict(v3.controls(4096), purpose="memory_extraction", categories=["selected_owner_text"],
                       credential_target={"credential_ref":"TEST_M2_KEY"}, model="deepseek-flash",
                       messages_url="http://127.0.0.1/v1/messages")
        calls = []
        responses = iter([stream("public"), stream("x"*8001), stream("partial", False), None])

        async def post(url, tag, headers, body, admit, limit):
            self.assertEqual(limit, 8*1024*1024)
            self.assertEqual(json.loads(body)["max_tokens"], 4096)
            admit()
            response = next(responses)
            if response is None:
                await asyncio.Future()
            return response

        def send(**updates):
            return gateway.messages("attempt", {**binding, **updates}, v3.INSTRUCTION, "selected", lambda: calls.append(1))

        with patch.dict(os.environ, TEST_M2_KEY="fixture"), patch.object(gateway.transport, "post", post):
            for change in (dict(raw_limit=1), dict(public_chars=9000), dict(thinking_effort="max"),
                           dict(instruction_hash="bad"), dict(purpose="continuous_memory")):
                with self.assertRaisesRegex(Rejected, "authorization_changed"):
                    await send(**change)
            self.assertFalse(calls)
            self.assertEqual(await send(), "public")
            with self.assertRaisesRegex(Rejected, "response_size_limit"):
                await send()
            with self.assertRaisesRegex(Rejected, "invalid_output"):
                await send()
            task = asyncio.create_task(send())
            async with asyncio.timeout(2):
                while len(calls) < 4:
                    await asyncio.sleep(.001)
                gateway.cancel("attempt")
                with self.assertRaisesRegex(Rejected, "cancelled"):
                    await task
            self.assertFalse(gateway.pending)
