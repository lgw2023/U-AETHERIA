from viewer import *
verifyBase()
os.chdir(BASE)
sys.path.insert(0,str(BASE))
# Use the original BASE adapter, leaving temporary files and logs in H10.
base=runpy.run_path(str(BASE/'viewer.py'))
renderer=base['prepare'].__globals__
renderer['W']=BASE
with sync_playwright() as pw:
 b,p=base['prepare']()(pw,'--test' in sys.argv)
 try:
  state=status(p);print(p.title(),state)
  must('R06' in p.locator('#desk small').first.inner_text() and state['mode']=='N' and not any(state['gl']),'BASE')
  if '--test' not in sys.argv:p.wait_for_event('close',timeout=0)
 finally:b.close()
