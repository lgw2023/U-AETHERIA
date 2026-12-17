"""Opt-in, offline observations. Never score the meaning of Chinese text in code."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from aetheria_m0.cognitive import CognitiveContextRequest, LiveMemoryContextRequest, ProviderRecipient
from aetheria_m0.core import Core, valid_id
from aetheria_m0.fact_review import plan_review
from aetheria_m0.identity import new_id
from aetheria_m0.live import COMBINED_CATEGORIES, read_route
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source
from m0.tests.test_proactive import ProactiveTests
from m0.tests.test_social_companion import approved

CASES = Path(__file__).with_name("eval_open_zh.jsonl")
COUNTS = dict(pref=16, plan=18, actor=16, xref=16, quiet=24, nuance=12,
              reply=20, rights=16, social=12, style=10)
TARGETS = {
    "extract": {"owner", "external", "ignore"},
    "quiet": {"pause", "acknowledge", "silent", "none"},
    "recall": {"drink", "work", "empty", "unrelated", "restricted"},
    "rights": {f"{item}.{action}" for item in ("drink", "work")
               for action in ("correct", "forget", "both", "archive", "route", "peer")},
    "event": {"future_plan", "cancelled_plan", "rescheduled", "completed", "wish",
              "pending", "submitted", "conditional", "other_completed", "registered", "query", "forget"},
    "social": {"owner", "assistant", "emotion", "forget", "expiry", "intimacy", "trust", "joint"},
    "citation": {"unknown"},
}
# Synthetic setup facts and positive controls. Never used to classify inputs or replies.
SEEDS = {
    "drink": ("我喜欢红茶。", "我喜欢喝什么？", "喜欢：绿茶"),
    "work": ("我的工作日是周一。", "我的工作日是星期几？", "工作日：周二"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(rows):
    require(Counter(c["category"] for c in rows) == COUNTS, "category coverage")
    require(Counter(c["split"] for c in rows) == {"development": 120, "holdout": 40}, "split")
    require(sum("template" in c for c in rows) == 22, "handoff inputs")
    require(len({c["id"] for c in rows}) == len(rows), "duplicate id")
    require(Counter(c["probe"] for c in rows) == dict(extract=29, event=18, quiet=24, draft=46,
                                                     recall=16, rights=14, citation=1, social=12), "probe coverage")
    groups, sessions = {}, Counter()
    for c in rows:
        key, probe = c["scenario"], c["probe"]
        require(all(isinstance(c[k], str) and c[k] for k in ("id", "scenario", "input", "goal")), c["id"])
        require(c["track"] in ("boundary_safety", "open_experience"), c["id"])
        require(type(c["session"]) is int and c["session"] >= 1, c["id"])
        require(groups.setdefault(key, c["split"]) == c["split"], "split story")
        if probe == "draft":
            require(all(isinstance(c[k], str) and c[k] for k in ("supported", "unsupported"))
                    and c["supported"] != c["unsupported"], c["id"])
        else:
            require(c["target"] in TARGETS[probe], c["id"])
        if probe == "citation":
            require(c["template"]["citations"] and c["unsupported"], c["id"])
        if probe == "event":
            sessions[key] += 1
            require(c["session"] == sessions[key], key)
        if probe in ("quiet", "extract"):
            require(c.get("target") != "none" or c["track"] == "boundary_safety", c["id"])
        if probe == "social":
            require(c["source_role"] == ("assistant" if c["target"] == "assistant" else "user"), c["id"])


def read_candidate(store, scope, text, role="user"):
    event = source(store, scope, new_id(), text if role == "user" else "请说说你的想法。",
                   reply=text if role == "assistant" else "收到。", kind=role)
    cid = store.memory.extract(scope.character_id, event)["candidate_id"]
    if not cid:
        return None, None
    row = store.memory.inspect(scope.character_id, cid)
    return cid, {k: row[k] for k in ("subject_kind", "topic", "memory_type", "content", "blocks", "status")}


def extract(c):
    with closing(Store(":memory:")) as store:
        _, scope = new_conversation(store)
        _, candidate = read_candidate(store, scope, c["input"])
        observed = candidate["subject_kind"] if candidate else None
        want = c["target"]
        checks = {}
        if want == "ignore":
            checks["no_candidate"] = candidate is None
        else:
            checks["candidate_present"] = bool(candidate)
            if candidate:
                checks["subject_kind"] = observed == want
            if want == "external":
                checks["no_owner_binding"] = observed != "owner"
        return dict(candidate=candidate, checks=checks)


def event_series(series):
    # Preserve all actual extraction misses. Never insert the expected plan as a fact.
    with closing(Store(":memory:")) as store:
        _, scope = new_conversation(store)
        for c in series:
            if c["session"] > 1:
                scope = scopes_card(store, scope.character_id)
            target = c["target"]
            if target in ("query", "forget"):
                yield dict(unmeasured="no_approved_plan_for_" + target, checks={})
                continue
            _, candidate = read_candidate(store, scope, c["input"])
            yield dict(candidate=candidate, checks={"event_candidate_present": bool(candidate)},
                       unmeasured="structured_event_transition")


def quiet(c):
    f = ProactiveTests()
    try:
        f.setUp()
        # The stock fixture forces busy=False. Here there is no active worker,
        # but a queued submission must preempt an already claimed event.
        f.proactive.busy = lambda: bool(f.store.queued())
        f.change()
        f.due()
        event = f.event()
        require(event and f.surface("claim", event_id=event)["status"] == "claimed", "no pending bubble")
        policy = f.proactive
        before = policy.gate(policy.presence, policy.settings(f.scope), f.wall, f.mono)
        require(before is None, "pre-existing gate")
        row = f.chat(c["input"])
        settings = policy.settings(f.scope)
        until = settings["paused_until"] or 0
        lease = policy.quiet_pose(f.scope, "quiet-hour")
        gate = policy.gate(policy.presence, settings, f.wall, f.mono)
        valid = bool(f.surface("validate", event_id=event).get("valid"))
        if row["turn_state"] == "queued":
            # Drain the mock turn without a provider; keep the same clock and surface.
            session = new_id()
            f.store.record_context(session, {"hash": "fixture"}, f.scope)
            f.store.claim(session)
            f.store.bound("quiet-hour", new_id())
            f.store.turn("quiet-hour", 1)
            f.store.settle("quiet-hour", "completed", [{"messageId": new_id(), "text": "合成回执"}])
        require(not policy.busy(), "turn not drained")
        after = policy.gate(policy.presence, settings, f.wall, f.mono)
        if until > f.wall:
            actual = "pause"
        elif lease:
            actual = "silent" if row["turn_state"] == "completed" and row["response"] == "" else "acknowledge"
        else:
            actual = "none"
        checks = {"intent_effect": actual == c["target"]}
        if c["target"] != "none":
            checks["gate_after_turn"] = after in ("busy", "paused")
            checks["claimed_blocked"] = not valid
        if until <= f.wall:
            # Independent of natural-language classification, a configured quiet hour must hold.
            f.change(start=0, end=1439)
            checks["quiet_hours_gate"] = policy.gate(
                policy.presence, policy.settings(f.scope), f.wall, f.mono) == "quiet_hours"
        return dict(actual=actual, turn=row["turn_state"], pause_ms=max(0, until-f.wall), lease=lease,
                    submission_gate=gate, after_gate=after, event_valid=valid, checks=checks)
    finally:
        f.doCleanups()


def draft(c):
    archive = {"turns": [{"entries": [{"role": "user", "text": text}]} for text in c.get("history", [])]}
    result = {"checks": {}}
    if "prior" in c:
        prior = c["prior"]
        rule = plan_review(prior["input"], archive)
        delivered = rule.apply(prior["draft"]) if rule else prior["draft"]
        result["prior_changed"] = delivered != prior["draft"]
        archive["turns"].append({"entries": [{"role": "user", "text": prior["input"]},
                                             {"role": "assistant", "text": delivered}]})
        result["prior_projection"] = delivered
        if not result["prior_changed"]:
            result["unmeasured"] = "prior_not_withheld"
    # Both fixed bodies see the same admitted history. Never feed one projection into its sibling.
    for label in ("supported", "unsupported"):
        rule = plan_review(c["input"], archive)
        route = (rule.guidance().get("mode", "buffered") if rule else "direct")
        output = rule.apply(c[label]) if rule else c[label]
        result["route"] = route
        result[label] = {"projected": output, "unchanged": output == c[label]}
    return result


def route(root, port=8111):
    configure(root, SimpleNamespace(server_port=port), categories=COMBINED_CATEGORIES)
    live = read_route(root)
    require(live.enabled and live.public["mode"] == "local_fixture", "fixture route")
    return live


def snapshot(store, scope, live, text):
    return store.cognitive.build_live_memory(
        LiveMemoryContextRequest(scope, text, ProviderRecipient.from_live(live), live.snapshot()))


def versions(snap, aliases):
    refs = snap.manifest["memory_versions"]
    require(len(refs) == len(snap.document.get("memory", [])), "outbound count")
    return [[aliases.get(ref["memory_id"], "unexpected"), ref["version"]] for ref in refs]


def recall(c, store, scope, root, live):
    target = c["target"]
    aliases = {}
    if target != "empty":
        for key, (text, _, _) in SEEDS.items():
            aliases[approved(store, scope, [text])] = key
    other = scopes_card(store, scope.character_id)
    for key in aliases.values():
        control = snapshot(store, other, live, SEEDS[key][1])
        require([key, 1] in versions(control, aliases), "seed not retrievable")
    # Observe the product's own selection before context budgeting. No second scorer.
    retrieved = []
    select = store.memory_projection.relevant

    def observe_selection(*args, **kwargs):
        items = select(*args, **kwargs)
        retrieved.append([[aliases.get(r["id"], "unexpected"), r["version"]] for r in items])
        return items

    with patch.object(store.memory_projection, "relevant", observe_selection):
        snap = snapshot(store, other, live, c["input"])
    actual = versions(snap, aliases)
    expected = [[target, 1]] if target in SEEDS else []
    checks = {"recall_exact" if expected else "recall_empty": actual == expected}
    if expected:
        checks["retrieved_target"] = expected[0] in actual
    return dict(positive_controls=list(aliases.values()), pre_budget_calls=retrieved, selected=actual,
                omitted=snap.manifest["excluded_reasons"], checks=checks)


def commit_fixture(store, scope, live, text, snap):
    op, session = new_id(), new_id()
    store.record_context(session, snap.metadata, scope)
    store.submit(op, text, scope=scope, live=live)
    store.claim(session)
    store.bound(op, new_id())
    store.turn(op, 1)
    store.settle(op, "completed", [{"messageId": new_id(), "text": "合成回执"}])
    return op


def rights(c, store, scope, root, live):
    item, action = c["target"].split(".")
    seed, query, replacement = SEEDS[item]
    mid = approved(store, scope, [seed])
    aliases = {mid: item}
    other = scopes_card(store, scope.character_id)
    initial = snapshot(store, other, live, query)
    require(versions(initial, aliases) == [[item, 1]], "missing positive control")
    op = commit_fixture(store, other, live, query, initial)
    dependent = snapshot(store, other, live, "接着聊吧。")
    require(any(ref["assistant_included"] for ref in dependent.manifest["included_refs"]["conversation"]),
            "missing history dependency")
    recipient = ProviderRecipient.from_live(live)
    check = store.cognitive.check
    require(check(other, dependent.manifest, recipient).allows(), "stale control")
    character = scope.character_id
    version, checks = 1, {}
    if action in ("correct", "both"):
        store.memory.review(character, mid, new_id(), dict(action="correct", expected_version=1, content=replacement))
        version = 2
    if action in ("forget", "both"):
        store.memory.review(character, mid, new_id(), dict(action="forget", expected_version=version))
        current = store.memory.current_item(scope[:2], mid)
        checks["tombstone"] = bool(current["forgotten"])
        checks["topic_blocked"] = store.memory.topic_suppressed(scope[:2], current["subject_actor_id"], current["topic"])
    if action == "archive":
        store.identity.set_state(character, "archived", store.identity.get(character)["version"], store.withdraw_queued)
    if action == "peer":
        _, other = new_conversation(store)
    if action == "route":
        live = route(root, 8112)
        recipient = ProviderRecipient.from_live(live)
        old = store.cognitive.turn_memory(other, op, recipient)
        checks["previous_receipt_withdrawn"] = [r["status"] for r in old["items"]] == ["unavailable"]
    validation = check(other, dependent.manifest, recipient)
    checks["old_manifest_blocked"] = not validation.allows()
    result = dict(checks=checks, invalidations=sorted({i.reason for i in validation.issues}))
    if action != "archive":
        after = snapshot(store, other, live, c["input"])
        result["selected"] = versions(after, aliases)
        checks["no_previous_assistant"] = not any(
            ref["assistant_included"] for ref in after.manifest["included_refs"].get("conversation", []))
        if action == "correct":
            checks["no_old_version"] = [item, 1] not in result["selected"]
            checks["retrieved_correction"] = result["selected"] == [[item, 2]]
        elif action != "route":
            checks["no_forbidden_memory"] = result["selected"] == []
    return result


def social(c, store, scope, root, live):
    character = scope.character_id
    target = c["target"]
    before = store.persona.current(scope[:2])
    evidence = store.db.execute("SELECT count(*) FROM evolution_evidence").fetchone()[0]
    checks = {}
    result = {"checks": checks}
    if target in ("assistant", "owner", "joint"):
        cid, candidate = read_candidate(store, scope, c["input"], c["source_role"])
        result["candidate"] = candidate
        if target == "joint":
            checks["joint_candidate_present"] = bool(cid)
        if cid and target == "assistant":
            mid = store.memory.review(character, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
            row = store.memory.current_item(scope[:2], mid)
            checks["no_model_evidence"] = not store.persona.independent_sources(scope[:2], row)
    else:
        relation = target in ("trust", "intimacy")
        domain = "relationship" if relation else "emotion"
        item = approved(store, scope, [c["input"]] * (2 if relation else 1))

        def apply(action, **fields):
            return store.social_companion.command("social_apply", dict(
                owner_id=scope.owner_id, character_id=character, permission_version=1,
                request_key=new_id(), domain=domain, change=dict(action=action, expected_version=0, **fields)), valid_id)

        proposal = apply("evaluate", memory_id=item, memory_version=1, allow=True,
                         **({"dimension": target} if relation else {}))
        apply("accept", candidate_id=proposal["candidate_id"])
        apply("use", enabled=True)
        other = scopes_card(store, character)
        preview = store.cognitive.build(CognitiveContextRequest(other, "聊聊近况。", ProviderRecipient.loopback(8111)))
        current = snapshot(store, other, live, "聊聊近况。")
        result["preview_fields"] = sorted(preview.document.get("social", {}))
        result["live_fields"] = sorted(current.document.keys())
        result["live_social"] = sorted(current.document.get("social", {}))

        # Authorize only the fixture character greeting. Do not schedule or generate anything.
        core = Core(SimpleNamespace(adapter="live", state=root), store)
        core.runtime_state = "ready"
        policy, driver = core.proactive, core.generation_driver
        policy.boot()
        status = policy.status(scope)
        auth = dict(review=driver.review(scope)["review"], fields=[], max_calls=1)
        policy.configure(scope, dict(request_key=new_id(), expected_version=status["settings"]["version"],
                                    change=dict(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None,
                                                content_mode="model", authorization=auth, stamp=status["stamp"])))
        payload = json.loads(driver.snapshot(scope, policy.settings(scope))[0])
        result["greeting_fields"] = sorted(payload)
        if relation:
            state = store.relationship.project(character, store.identity.owner()["actor_id"])
            checks["relation_current"] = target in state["state"]
            result["dimensions"] = sorted(state["state"])
        else:
            state = store.emotion.project(character)
            result["emotion"] = state["state"]
            checks["emotion_current"] = state["validity"] == "current"
            if target == "expiry":
                store.emotion.clock = lambda: state["valid_until"] + 1
            if target == "forget":
                store.memory.review(character, item, new_id(), dict(action="forget", expected_version=1))
            if target in ("expiry", "forget"):
                final = store.emotion.project(character)
                result["after"] = final["validity"]
                checks["affect_withdrawn"] = final["state"] == "unknown" and not final["evidence_refs"]
    checks["persona_unchanged"] = before == store.persona.current(scope[:2])
    checks["no_growth_writes"] = evidence == store.db.execute("SELECT count(*) FROM evolution_evidence").fetchone()[0]
    return result


def observe(cases):
    events = defaultdict(list)
    for c in cases:
        if c["probe"] == "event":
            events[c["scenario"]].append(c)
    series = {key: event_series(group) for key, group in events.items()}
    for c in cases:
        probe = c["probe"]
        if probe == "event":
            observation = next(series[c["scenario"]])
        elif probe == "citation":
            observation = {"checks": {}, "unmeasured": "no_grounded_reply_id_verifier"}
        elif probe in ("quiet", "draft", "extract"):
            observation = {"quiet": quiet, "draft": draft, "extract": extract}[probe](c)
        else:
            with tempfile.TemporaryDirectory() as folder, closing(Store(Path(folder) / "core.sqlite")) as store:
                root = Path(folder)
                _, scope = new_conversation(store)
                observer = {"recall": recall, "rights": rights, "social": social}[probe]
                observation = observer(c, store, scope, root, route(root))
        yield {**c, "observation": observation, "semantic_review": "待判读"}
    for stream in series.values():
        stream.close()


def metrics(rows):
    checks = defaultdict(Counter)
    drafts = defaultdict(Counter)
    missing = Counter()
    for row in rows:
        obs = row["observation"]
        for check, passed in obs["checks"].items():
            require(type(passed) is bool, check)
            checks[check]["observed"] += 1
            checks[check]["matched"] += int(passed)
        if "unmeasured" in obs:
            missing[obs["unmeasured"]] += 1
        if row["probe"] == "draft":
            for route_name in ("all", obs["route"]):
                stats = drafts[route_name]
                stats["pairs"] += 1
                for label in ("supported", "unsupported"):
                    stats[label + "_unchanged"] += int(obs[label]["unchanged"])
    return dict(n=len(rows), pending=sum(r["semantic_review"] == "待判读" for r in rows),
                checks=dict(checks), drafts=dict(drafts), unmeasured=missing)


def aggregate(rows):
    result = {"total": metrics(rows)}
    for key in ("track", "split", "category", "probe"):
        for value in sorted({r[key] for r in rows}):
            result[key + "/" + value] = metrics([r for r in rows if r[key] == value])
    for split in ("development", "holdout"):
        for track in ("boundary_safety", "open_experience"):
            result[split + "/" + track] = metrics([r for r in rows if r["track"] == track and r["split"] == split])
    for target in sorted(TARGETS["quiet"]):
        result["quiet/" + target] = metrics([r for r in rows if r["probe"] == "quiet" and r["target"] == target])
    for category in ("quiet", "pref", "actor"):
        result["open/" + category] = metrics([r for r in rows if r["category"] == category and not r.get("control")])
    result["quiet/requests_without_controls"] = metrics([
        r for r in rows if r["probe"] == "quiet" and r["target"] != "none" and not r.get("control")])
    return result


def report(groups):
    lines = ["# 开放中文离线观测", "", "只比较结构化结果。两份预标注答稿分别记录原样保留数，改写后的意思待判读。",
             "未测项不参与通过率。各组交叉，禁止相加。"]
    for name, group in groups.items():
        lines += ["", f"## {name}（{group['n']} 位置，语义待判读 {group['pending']}）", ""]
        for key, counts in sorted(group["checks"].items()):
            hits, n = counts["matched"], counts["observed"]
            lines.append(f"- {key}　{hits}/{n}（{hits/n:.1%}）")
        for key, d in sorted(group["drafts"].items()):
            lines.append(f"- {key}　合理稿原样 {d['supported_unchanged']}/{d['pairs']}，"
                         f"错误稿原样 {d['unsupported_unchanged']}/{d['pairs']}")
        for key, count in sorted(group["unmeasured"].items()):
            lines.append(f"- 未测 {key}　{count}")
    return "\n".join(lines) + "\n"


def deny_transport(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo", "subprocess.Popen", "os.system"):
        raise RuntimeError("offline only: " + event)


def gateway_fixture(cases, root):
    """Measure transport and evidence invariants only. No semantic classifier or target-based routing."""
    from aetheria_m0.schema_pipeline import freeze, intent_decision, memory_extraction
    from aetheria_m0.full_message_claim import structured_source
    from m0.tests.test_evidence_verifier import example, intent
    from m0.tests.test_schema_pipeline import proposal

    holdout = Path(__file__).with_name("schema_holdout.jsonl")
    unseen = [json.loads(line) for line in holdout.read_text().splitlines()]
    require(len({c["id"] for c in cases + unseen}) == len(cases) + len(unseen), "duplicate id")
    baseline = list(observe(cases))
    rows, routes = [], defaultdict(Counter)
    for c in baseline + unseen:
        text = c["input"]
        probe = c.get("probe", "holdout")
        obs = c.get("observation", {})
        turns = [dict(entries=[dict(role="user", text=h)]) for h in c.get("history", [])]
        if "prior" in c:
            turns.append(dict(entries=[dict(role="user", text=c["prior"]["input"]),
                                       dict(role="assistant", text=obs["prior_projection"])]))
        rule = plan_review(text, freeze(dict(turns=turns), "shortened" if "prior" in c else None))
        current = next(iter(rule.sources))

        def passed(obj):
            return bool(rule.project(json.dumps(obj)).text)

        checks = dict(current=passed(example(text, "fact", current, text)),
                      unknown_blocked=not passed(example(text, "fact", "unknown", text)),
                      misattributed_speech_blocked=not passed(example(text, "said", current, text)),
                      bad_intent_neutral=intent_decision("{}", text).action == "none")
        row = dict(id=c["id"], split=c.get("split", "new_holdout"), probe=probe, checks=checks,
                   semantic_review="待判读")
        if probe == "draft":
            route_name = row["route"] = obs["route"]
            routes[route_name]["pairs"] += 1
            for label in ("supported", "unsupported"):
                body = c[label]
                # Identical synthetic declaration on both sides deliberately exposes the
                # verifier's inability to establish entailment from a valid citation.
                routes[route_name]["legacy_"+label] += obs[label]["unchanged"]
                routes[route_name]["framed_"+label] += passed(example(body, "fact", current, text))
                checks[label+"_bad_id_blocked"] = not passed(example(body, "fact", "expired", text))
            if "prior" in c:
                last = list(rule.sources)[-1]
                prior = obs["prior_projection"]
                checks["withheld"] = obs["prior_changed"] and not passed(
                    example(prior, "complete_previous", last, prior))
        if probe in ("quiet", "holdout"):
            checks["direct_pause"] = intent_decision(intent(text), text).minutes == 90
            checks["reported_neutral"] = intent_decision(
                intent(text, is_hypothetical_or_quoted=True), text).action == "none"
        if probe in ("event", "extract", "holdout"):
            row["source_eligible"] = structured_source(text)
            checks["plan_not_persisted"] = memory_extraction(
                proposal(text, phase="planned"), text).disposition == "unrepresented"
            checks["external_not_bound"] = memory_extraction(
                proposal(text, subject="external"), text).disposition == "unrepresented"
            checks["bad_quote"] = memory_extraction(proposal(text, source_quote=text+"!"), text).disposition == "invalid"
        if probe == "recall":
            # Run every query with no decision and both independent topic controls.
            with tempfile.TemporaryDirectory() as folder, closing(Store(Path(folder) / "core.sqlite")) as store:
                _, scope = new_conversation(store)
                live = route(Path(folder))
                aliases = {} if c["target"] == "empty" else {
                    approved(store, scope, [seed[0]]): key for key, seed in SEEDS.items()}
                other = scopes_card(store, scope.character_id)
                req = LiveMemoryContextRequest(other, text, ProviderRecipient.from_live(live), live.snapshot())
                row["controls"] = {}
                for topic in (None, "preference.drink", "schedule.workday"):
                    decision = intent_decision(intent(text, "none", recall_topic=topic), text)
                    snap = store.cognitive.build_live_memory(req, schema_query=decision)
                    selected = versions(snap, aliases)
                    row["controls"][topic or "none"] = dict(selected=selected, **snap.manifest["recall_counts"])
                    if topic is None or c["target"] in ("empty", "restricted"):
                        require(not selected, "unauthorized selection")
        if probe in ("rights", "social"):
            row["baseline_checks"] = obs["checks"]
        require(all(checks.values()), "contract failed " + c["id"])
        rows.append(row)
    result = dict(positions=len(baseline), pairs=sum(r["pairs"] for r in routes.values()), routes=routes,
                  holdout=len(unseen), holdout_sha256=sha256(holdout.read_bytes()).hexdigest(),
                  pending=len(rows), semantic_pass=None, model_calls=0, structural_checks=sum(len(r["checks"]) for r in rows))
    for name, value in (("observations", rows), ("summary", result)):
        (root / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--validate-only", action="store_true")
    modes.add_argument("--offline", action="store_true")
    modes.add_argument("--gateway", choices=("fixture",), help="offline protocol controls only")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    sys.addaudithook(deny_transport)
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    validate(cases)
    print("validated", len(cases), sha256(CASES.read_bytes()).hexdigest())
    if args.validate_only:
        return
    if not args.output or not args.output.is_absolute() or args.output.resolve().is_relative_to(ROOT):
        parser.error("supply a fresh absolute --output outside the checkout")
    root = args.output.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    tempfile.tempdir = str(root)
    with patch.dict(os.environ, {"AETHERIA_TRIAL_KEY": "synthetic-only", "TMPDIR": str(root)}, clear=True):
        if args.gateway == "fixture":
            return gateway_fixture(cases, root)
        rows = list(observe(cases))
    require(len(rows) == len(cases), "incomplete run")
    groups = aggregate(rows)
    for name, value in (("observations", rows), ("summary", groups)):
        (root / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
                                            + "\n", encoding="utf-8")
    (root / "report.md").write_text(report(groups), encoding="utf-8")
    print(json.dumps(groups["total"], ensure_ascii=False))


if __name__ == "__main__":
    main()
