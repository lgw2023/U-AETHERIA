"""Live cold recovery and native capability checks on the local host."""
import argparse
import asyncio
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.wire import RequestRejected
from character_lifecycle_acceptance import create_source
from memory_acceptance import act, memory
from m0.tests.integration import eventually, gone
from m0.tests.identity_integration import state
from m0.tests.provider import provider
from persona_review_acceptance import new_conversation, action, probe
from quick_chat_acceptance import control, inspect, ipc, open_chat, send_from_field
from service_settings_acceptance import REF, apply, settings
from workshop_acceptance import Catalog, build, parser, provenance, session
from workshop_follow_acceptance import synthetic_art


def save(path, item):
    path.write_text(json.dumps(item,indent=2,ensure_ascii=False))


@contextmanager
def host(args, source, mode, endpoint):
    cmd=[sys.executable,'-Bm','aetheria_m0','--state',str(args.core_state),'start','--adapter',mode]
    if mode in ('dsh','live'):
        cmd.extend(['--node',args.node,'--dsh',str(args.dsh)])
    if mode=='dsh':
        cmd.extend(['--provider-port',str(endpoint.server_port)])
    env=os.environ.copy()
    env.pop("PYTHONPATH",None)
    if mode=="live":
        env[REF]=endpoint.key
    proc=subprocess.Popen(cmd,cwd=source,env=env)
    status={}
    try:
        status=asyncio.run(eventually(lambda:request(args.core_state,'status'),lambda r:r.get('core_pid'),'core readiness'))
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)
        assert proc.returncode == 0
        if status.get('core_pid'):
            asyncio.run(gone(status['core_pid']))


def run(opts):
    out=opts.output
    out.mkdir(mode=0o700)
    root=Path.cwd()
    assert not os.environ.get(REF), "fixture credential must be scoped to the child Host"
    with provider() as a,provider() as b,ExitStack() as stack:
        a.responder=b.responder=lambda text,arch:'合成回执'
        synthetic_art(stack)
        ui=out/'renderer'
        ui.mkdir(mode=0o700)
        (ui/'window.plist').write_bytes(plistlib.dumps(dict(top=True,placement=dict(width=186,x=.04,y=.02))))
        args=parser().parse_args(['--state',str(ui),'--core-state',str(out/'core')])
        args.probe,args.node,args.dsh=True,shutil.which('node'),opts.dsh.resolve()
        binary=build(args,out/'build')
        catalog=Catalog(ui/'assets')
        summary={}
        for name,mode,source in [('mock','mock',root),('dsh','dsh',root),('legacy','live',opts.old_host)]:
            args.core_state=out/name
            args.core_state.mkdir(mode=0o700)
            with host(args,source,mode,a),session(args,binary,catalog,out/(name+'.jsonl')) as pet:
                open_chat(pet)
                view=settings(pet,'open')
                assert view['visible'] and view['status']['adapter']==mode and not view['checked']
                if name=='legacy':
                    assert view['status']['state']=='unsupported'
                    assert '仅支持查看模式' in view['current'] and '支持文字服务设置的 Host' in view['current']
                    assert '无法读取文字服务详情' in view['current'] and '尚无配置' not in view['current']
                else:
                    assert '需以 live 模式启动' in view['current']
                    if mode == 'mock':
                        assert 'DSH' not in view['current']
                after=settings(pet,'review')
                assert not after['checked'] and not after['pending']
                summary[name]=view['current']
                pet.quit()
        assert not a.requests and not a.discovery_requests
        core=args.core_state=out/'live'
        core.mkdir(mode=0o700)
        route=core/'live-route.json'
        with host(args,root,'live',a),session(args,binary,catalog,out/'live.jsonl') as pet:
            open_chat(pet)
            settings(pet,'open')
            first=apply(pet,a,calls=1)
            grant=first['status']['applied']['grant']
            create_source(pet,core)
            scope=new_conversation(pet)
            gate=a.hold('未知回复')
            try:
                send_from_field(pet,'未知回复')
                row=inspect(pet,lambda r:r['cancel_enabled'] and '回复　' in r['history'])
                op=row['operation']
                original=ipc(core,'get',**scope,operation=op)
                old=ipc(core,'status')
                os.kill(old['dsh_pid'],signal.SIGKILL)
                unknown=asyncio.run(state(core,scope,op,'unknown'))
            finally:
                gate.set()
            assert unknown['attempt']==original['attempt'] and unknown['route']['grant']==grant
            runtime=core/'live-runtime'/grant
            unavailable=runtime.with_name(grant+'.held')
            runtime.rename(unavailable)
            try:
                apply(pet,b,calls=1)
                assert ipc(core,'get',**scope,operation=op)['turn_state']=='unknown'
                assert len(a.requests)==1 and not b.requests
                reapply=apply(pet,a,calls=1)
                assert not reapply['status']['can_send']
                assert ipc(core,'get',**scope,operation=op)['turn_state']=='unknown'
                before=ipc(core,'status')
                os.kill(before['core_pid'],signal.SIGKILL)
                after=asyncio.run(eventually(lambda:request(core,'status'),
                    lambda r:r.get('runtime')=='ready' and r.get('core_pid')!=before['core_pid'],'cold core'))
                asyncio.run(gone(before['dsh_pid']))
                assert after['core_restarts']==1
                again=settings(pet,'refresh')
                assert again['status']['applied']['used_calls']==1 and not again['status']['can_send']
                assert ipc(core,'get',**scope,operation=op)['turn_state']=='unknown'
            finally:
                if runtime.exists(): runtime.rename(runtime.with_name(grant+'.after-cold'))
                unavailable.rename(runtime)
            settings(pet,'disable')
            assert 'disabled'==settings(pet,'refresh')['status']['state']
            assert act(pet,'open')['visible']
            memory(pet,'close')
            assert action(pet,'open')['visible']
            probe(pet,'close')
            # Force atomic replace failure on a disposable target after valid offline review.
            route.rename(core/'prior-route')
            route.mkdir()
            settings(pet,'refresh')
            settings(pet,'review')
            failed=settings(pet,'apply')
            current = failed['status']
            # The directory at live-route.json still differs from the applied route.
            assert current['state'] == 'configuration_changed' and not current['can_send'], current
            assert current['last']['state'] == 'failed' and current['last']['reason'] == 'persistence_failed', current
            assert 'persistence_failed' in failed['notice'], failed['notice']
            route.rmdir()
            summary['fault']=failed['status']['last']
            settings(pet,'refresh')
            applied=apply(pet,a,calls=1)
            assert not applied['status']['can_send']
            pet.quit()
        with host(args,root,'live',a),session(args,binary,catalog,out/'relaunch.jsonl') as pet:
            open_chat(pet)
            current=settings(pet,'open')
            assert current['status']['applied']['used_calls']==1 and not current['status']['can_send']
            assert control(pet,'inspect')['scope']==scope
            try:
                ipc(core,'submit', **scope, operation=uuid4().hex,text='预算外')
            except RequestRejected as exc:
                assert str(exc)=='live_budget_exhausted'
            else:
                raise AssertionError('admitted over budget')
            assert len(a.requests)==1 and not b.requests
            restored=ipc(core,'get',**scope,operation=op)
            for key in ('attempt','route','session','message','turn','turn_id'):
                assert restored[key]==original[key]
            summary.update(unknown=unknown['turn_state'],after_restore=restored['turn_state'],http=[len(a.requests),len(b.requests)],
                           used=current['status']['applied']['used_calls'],scope=scope,external_requests=0,
                           old_host_sha=subprocess.check_output(['git','-C',opts.old_host,'rev-parse','HEAD'],text=True).strip())
            pet.quit()
    save(out/'summary.json',dict(provenance(),**summary))

if __name__=='__main__':
    parser_=argparse.ArgumentParser()
    for k in ('old-host','dsh','output'): parser_.add_argument('--'+k,type=Path,required=True)
    os.umask(0o077)
    run(parser_.parse_args())
