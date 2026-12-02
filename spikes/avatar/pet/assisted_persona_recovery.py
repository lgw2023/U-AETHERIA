"""Hold real SDK fetches while AppKit closes, then kill and reopen the packaged Renderer."""
import argparse
import asyncio
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import shutil
import signal
import sqlite3
from unittest.mock import patch

from aetheria_m0.identity import new_id
from aetheria_m0.live import PERSONA_CATEGORIES
from aetheria_m0.reflection_contract import payload
from aetheria_m0.store import Store
from assisted_persona_acceptance import reply
from context_preview_acceptance import save
from local_app_acceptance import opened, run_pet, until
from m0.tests.assisted_persona_integration import CASES
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source
from persona_review_acceptance import action, item, probe
from quick_chat_acceptance import ipc, open_chat, inspect
from workshop_acceptance import owned_host, parser


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    core, root = out/"core", out/"app"
    core.mkdir(parents=True)
    root.mkdir()
    field,one,two,_,_ = CASES[0]
    with closing(Store(core/"core.sqlite")) as store:
        _,scope = new_conversation(store,"原生反思恢复角色")
        reports=[(topic,quote,source(store,scope,new_id(),quote)) for topic,quote in (one,two,("structure","你这次分段阐述了要点。"))]
    ui = root/"ui"/sha256(os.fsencode(core)).hexdigest()
    ui.mkdir(parents=True)
    save(ui/"chat-binding.json",dict(core=str(core),**scope._asdict()))
    args=parser().parse_args(["--state",str(out),"--core-state",str(core),"--start-host","live"])
    args.dsh, args.node=opts.dsh,shutil.which("node")
    text=payload(field,None,[one[1],two[1]])
    def last():
        with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            db.row_factory=sqlite3.Row
            return dict(db.execute("SELECT attempt_id,request_key,status,sent_at,candidate_id FROM reflection_attempts ORDER BY rowid DESC LIMIT 1").fetchone())
    with provider() as endpoint:
        route=configure(core,endpoint,categories=PERSONA_CATEGORIES)
        endpoint.responder=reply
        with patch.dict(os.environ,{route["credential_ref"]:endpoint.key}),owned_host(args):
            asyncio.run(ready(core))
            for topic,quote,sid in reports:
                plan=ipc(core,"observation_source",**scope._asdict(),source_event_id=sid)
                pending=ipc(core,"observation_record",**scope._asdict(),source_event_id=sid,confirmed=True,
                            topic="observation."+field+"."+topic,start=0,end=len(quote),review=plan["review"])
                ipc(core,"memory_review",character_id=scope.character_id,request_key=new_id(),target_id=pending["candidate_id"],
                    change=dict(action="accept",expected_version=1))
            receipts=[]
            with opened(opts.app,root) as connection:
                pet=run_pet(connection,core,"attach")
                open_chat(pet)
                inspect(pet,lambda r:r["scope"] and r["scope"]["conversation_id"]==scope.conversation_id)
                for number,case in enumerate(("close","kill"),1):
                    action(pet,"open")
                    action(pet,"pane",index=0)
                    item(pet,"表达风格")
                    action(pet,"reflect")
                    action(pet,"addReport")
                    action(pet,"addReport")
                    action(pet,"previewReports")
                    if number==1:
                        probe(pet,"quota",index=1)
                        action(pet,"authorizeReports")
                    gate=endpoint.hold(text,before_text=True)
                    try:
                        action(pet,"confirmReports")
                        until(lambda:len(endpoint.requests),lambda n:n==number)
                        if case=="close":
                            action(pet,"close")
                        else:
                            renderer=pet.process.pid
                            os.kill(renderer,signal.SIGKILL)
                            asyncio.run(gone(renderer))
                        receipt=until(last,lambda r:r["status"]!="admitted")
                        assert receipt["sent_at"] and not receipt["candidate_id"] and receipt["status"] in ("cancelled","surface_lost")
                        receipts.append(receipt)
                    finally:
                        gate.set()
            with opened(opts.app,root) as connection:
                pet=run_pet(connection,core,"attach")
                assert pet.process.pid!=renderer
                open_chat(pet)
                inspect(pet,lambda r:r["scope"] and r["scope"]["conversation_id"]==scope.conversation_id)
                action(pet,"open")
                item(pet,"表达风格")
                restored=action(pet,"receipt")["notice"]
                assert receipts[-1]["status"] in restored and last()==receipts[-1],restored
                assert len(endpoint.requests)==2 and not endpoint.discovery_requests
                with closing(sqlite3.connect(core/"core.sqlite")) as db:
                    assert db.execute("SELECT count(*) FROM evolution_candidates").fetchone()==(0,)
                    assert db.execute("SELECT count(*) FROM reflection_attempts").fetchone()==(2,)
                # A new, independently confirmed evaluation includes an uncited observation.
                action(pet,"reflect")
                for _ in range(3):
                    action(pet,"addReport")
                action(pet,"previewReports")
                probe(pet,"quota",index=2)
                action(pet,"authorizeReports")
                assert len(endpoint.requests)==2
                action(pet,"confirmReports")
                pending=until(lambda:probe(pet),lambda r:r["selected"].get("status")=="pending" and not r["busy"])
                refs=pending["selected"]["evidence_refs"]
                assert len(refs)==3 and [r["preview_number"] for r in refs if r["model_cited"]]==[1,2]
                assert "送审，模型未引用" in pending["detail"] and "你这次分段阐述了要点。" in pending["detail"]
                action(pet,"reject")
            assert len(endpoint.requests)==3 and not endpoint.discovery_requests
            save(out/"summary.json",dict(attempts=receipts,old_renderer=renderer,reopened=pet.process.pid,
                    receipt=restored,posts_before_new_confirmation=2,candidates_after_recovery=0,
                    new_request_posts=1,review=pending["detail"]))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ("app","output","dsh"):
        cli.add_argument("--"+name,type=Path,required=True)
    run(cli.parse_args())
