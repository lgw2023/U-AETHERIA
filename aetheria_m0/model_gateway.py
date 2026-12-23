"""One Core lifetime. Only the owning driver can authorize a send or publish a result."""
import asyncio
import json
import os

from .gateway_transport import Transport, current_transport, stream_text
from .model_policy import permitted
from .identity import Rejected, new_id
from . import batch_protocol, schema_v2, memory_extraction_v3 as v3
from .local_intent import IntentPort
from .schema_pipeline import INTENT_INSTRUCTION, Intent, SLOTS, intent_decision


class ModelGateway:
    def __init__(self):
        self.transport = Transport()
        self.pending = {}
        self.intent_jobs = {}
        self.cancellations = {}

    def register(self, attempt_id, cancel):
        if attempt_id in self.cancellations or self.transport.closed:
            raise Rejected("invalidated")
        self.cancellations[attempt_id] = cancel

    def release(self, attempt_id):
        self.cancellations.pop(attempt_id, None)

    async def run(self, attempt_id, start):
        if attempt_id in self.cancellations or self.transport.closed:
            raise Rejected("invalidated")
        token = current_transport.set(self.transport)
        try:
            task = self.pending[attempt_id] = asyncio.create_task(start())
        finally:
            current_transport.reset(token)
        self.register(attempt_id, task.cancel)
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise Rejected("cancelled") from None
        finally:
            self.pending.pop(attempt_id)
            self.release(attempt_id)

    def cancel(self, attempt_id):
        cancel = self.cancellations.get(attempt_id)
        return cancel is not None and cancel()

    async def close(self):
        self.transport.close()
        tasks = [*self.pending.values(), *self.intent_jobs.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def supersede_intent(self, scope):
        job = self.intent_jobs.pop(scope, None)
        if job:
            job.cancel()

    def start_intent(self, port: IntentPort, ticket, text, current, apply):
        """Independent work, never awaited by submit. No fallback or retry."""
        self.supersede_intent(ticket.scope)
        if self.transport.closed:
            return
        deadline = asyncio.get_running_loop().time() + 45
        consumed = False

        def valid():
            return (self.intent_jobs.get(ticket.scope) is job and not job.cancelling()
                    and not self.transport.closed and asyncio.get_running_loop().time() < deadline
                    and current(ticket) and port.authorized(ticket) is True)

        def before_send():
            nonlocal consumed
            if consumed or not valid():
                raise Rejected("authorization_changed")
            consumed = True

        async def decide():
            try:
                if not valid():
                    return
                instruction = schema_v2.INTENT_INSTRUCTION % ", ".join(SLOTS)
                async with asyncio.timeout_at(deadline):
                    raw = await self.run(new_id(), lambda: port.infer(instruction, text, before_send))
                if consumed and valid():
                    result = schema_v2.classify(raw, text, SLOTS)
                    if result.action != "none":
                        apply(ticket, result)
            except Exception:
                # Provider and permission failures must not disturb the text worker.
                return
            finally:
                if self.intent_jobs.get(ticket.scope) is job:
                    del self.intent_jobs[ticket.scope]

        job = self.intent_jobs[ticket.scope] = asyncio.create_task(decide())

    async def intent(self, local_infer, text, *, v2=False):
        """The caller supplies a trusted local capability, never a chat/API credential."""
        neutral = schema_v2.Decision() if v2 else Intent()
        if local_infer is None:
            return neutral
        instruction = schema_v2.INTENT_INSTRUCTION % ", ".join(SLOTS) if v2 else INTENT_INSTRUCTION
        task = asyncio.create_task(self.run(new_id(), lambda: local_infer(instruction, text)))
        try:
            # No remote classifier on the foreground path. Bound even a
            # misconfigured slow local callback and discard its late effects.
            done, _ = await asyncio.wait({task}, timeout=.04 if v2 else .4)
            if done:
                if v2:
                    return schema_v2.classify(task.result(), text, SLOTS)
                return intent_decision(task.result(), text)
            return neutral
        except Exception:
            # Classifier unavailability cannot grant a pause or strand a chat.
            return neutral
        finally:
            if not task.done():
                task.cancel()
                task.add_done_callback(lambda t: None if t.cancelled() else t.exception())

    async def messages(self, attempt, binding, instruction, text, before_send):
        if not permitted(binding):
            raise Rejected("authorization_changed")
        ref = binding["credential_target"]["credential_ref"]
        key = os.environ.get(ref)
        if not key:
            raise Rejected("live_unavailable")
        model = binding["model"]
        typed = binding.get("discovery_rules") == v3.SCHEMA
        params = v3.transport(binding, instruction) if typed else {}
        if binding.get("discovery_rules") == batch_protocol.SCHEMA:
            from . import care_contract as care
            from . import chapters
            if instruction in (chapters.INSTRUCTION, chapters.REFLECTION, chapters.CHOICE, chapters.RESONANCE, chapters.DECIDE):
                from .memory import digest
                approved = binding.get("chapter_approval")
                base = {k: v for k, v in binding.items() if k != "chapter_approval"}
                if approved != chapters.approval(digest(base)):
                    raise Rejected("authorization_changed")
                # Check the full approved base too. Structured consolidation has its
                # own reviewed mode so reasoning cannot exhaust the output window.
                batch_protocol.transport(base, batch_protocol.evolution_contract.INSTRUCTION)
                params = dict(thinking={"type": chapters.THINKING})
                model = binding["evolution_model"]
            elif instruction in care.PURPOSES:
                if (binding.get("care_authorization") != care.controls()
                        or binding.get("care_purpose") != care.PURPOSES[instruction]):
                    raise Rejected("authorization_changed")
                params = batch_protocol.transport(binding, batch_protocol.evolution_contract.INSTRUCTION)
                model = binding["evolution_model"]
            else:
                params = batch_protocol.transport(binding, instruction)
            if instruction == batch_protocol.batch_fidelity.INSTRUCTION:
                model = binding["review_model"]
            if instruction == batch_protocol.evolution_contract.INSTRUCTION:
                model = binding["evolution_model"]
            from . import flash_scope
            instruction = flash_scope.select(instruction, text)
            typed = True
        reflection = binding.get("purpose") == "persona_reflection" and "instruction_hash" in binding
        if reflection:
            from .reflection_contract import INSTRUCTION
            from hashlib import sha256
            if (instruction != INSTRUCTION or binding["instruction_hash"] != sha256(instruction.encode()).hexdigest()
                    or binding.get("categories") != ["selected_role_observations"]
                    or binding.get("model") != "deepseek-flash" or binding.get("thinking") != "enabled"
                    or binding.get("thinking_effort") != "low"):
                raise Rejected("authorization_changed")
            params = dict(thinking={"type":"enabled"}, output_config={"effort":"low"})
        hint = binding.get("purpose") == "scheduled_check_in" and "hint_instruction" in binding
        # The ordinary greeting has a 128-token cap including reasoning. Flash
        # may otherwise exhaust it before emitting even one public JSON token.
        if (not hint and binding.get("purpose") == "scheduled_check_in"
                and binding.get("model") == "deepseek-flash"):
            params = dict(thinking={"type": "disabled"})
        if hint:
            from .proactive_generation import digest, HINT_INSTRUCTION
            if (instruction != HINT_INSTRUCTION or binding["hint_instruction"] != digest(instruction)
                    or binding["messages_url"] != "https://api.deepseek.com/anthropic/v1/messages"
                    or binding.get("model") != "deepseek-flash" or binding.get("thinking") != "enabled"
                    or binding.get("thinking_effort") != "low"):
                raise Rejected("authorization_changed")
            params = dict(thinking={"type":"enabled"}, output_config={"effort":"low"})
        limit = v3.RAW_LIMIT if typed or reflection or hint else 65536
        body = json.dumps(dict(**params, model=model, max_tokens=binding["max_tokens"],
                               stream=True, system=instruction,
                               messages=[dict(role="user", content=[dict(type="text", text=text)])]),
                          ensure_ascii=False).encode()

        def admit():
            if os.environ.get(ref) != key:
                raise Rejected("authorization_changed")
            before_send()

        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "Accept": "text/event-stream"}
        try:
            raw = await self.run(attempt, lambda: self.transport.post(
                binding["messages_url"], binding, headers, body, admit, limit))
            text = stream_text(raw, expected_model=model if typed or reflection or hint else None)
            if typed and len(text) > v3.PUBLIC_LIMIT:
                raise Rejected("response_size_limit")
            return text
        except (ValueError, KeyError, TypeError, RecursionError, asyncio.LimitOverrunError):
            raise Rejected("invalid_output") from None
