"""Process request time, including simctl overhead. Both clients use mach_absolute_time."""
import datetime,sys,time,subprocess,re,json
cmd=sys.argv[1:]
stamp=datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')
begin=time.monotonic_ns()
r=subprocess.run(cmd,text=True,stdout=subprocess.PIPE)
end=time.monotonic_ns()
print(r.stdout,end='',flush=True)
r.check_returncode()
m=re.search(r'mainNs (\d+) coldNs (\d+) layerMs ([.\d]+) indexMs ([.\d]+) commitNs (\d+) fullNs (\d+)',r.stdout)
assert m
entry,cold,layer,index,commit,full=m.groups()
assert begin<=int(entry)<=int(cold)<=int(commit)<=int(full)<=end
print('clock',json.dumps(dict(at=stamp,begin=begin,entry=int(entry),commandToEntryMs=(int(entry)-begin)/1e6,commandToCorrectCommitMs=(int(commit)-begin)/1e6,commandToFullMs=(int(full)-begin)/1e6,layerMs=float(layer),indexMs=float(index))),flush=True)
