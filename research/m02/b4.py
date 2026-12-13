import os
import sys,time,asyncio,json,gc,math,urllib.request
from pathlib import Path
sys.path.insert(0,'.')
from observability import meo_candles as m
import ccxt.pro as feeds
out=Path(sys.argv[2])
cg=Path('/sys/fs/cgroup'+Path('/proc/self/cgroup').read_text().strip().split('::')[1])
q,p=map(int,(cg/'cpu.max').read_text().split())
assert q*5==p*2 and int((cg/'memory.max').read_text())==536870912
now=time.monotonic
def stats():
 return [round(now(),3),time.time_ns()//1000000,int((cg/'memory.current').read_text()),int((cg/'cpu.stat').read_text().split()[1])]
def save(key,obj):
 f=out/(key+'.tmp')
 f.write_text(json.dumps(obj,allow_nan=False))
 f.replace(out/(key+'.json'))
def health():
 with urllib.request.urlopen(os.environ['LAB_HEALTH_URL'],timeout=3) as r:
  return {x['key']:x['status'] for x in json.load(r)['links'] if x['status']!='OK'}
async def prepare(v,e,k):
 ex=m.ccxt_factory(e,k)
 try:
  markets=await asyncio.wait_for(ex.load_markets(),25)
  picked={}
  for a in m.ASSETS:
   s=m.symbol(a,k)
   x=markets.get(s)
   if x and x.get('active') and (x.get('spot') if k=='spot' else x.get('linear') and x.get('swap') and x.get('contractSize')):
    picked[s]=x
  print(v,len(markets),len(picked),stats(),flush=True)
  return picked
 finally: await ex.close()
async def venue(v,e,k,markets,state):
 ex=getattr(feeds,e)({'enableRateLimit':True,'options':{'defaultType':'swap' if k=='perp' else 'spot'}})
 async def watch(s):
  z=state[s]
  while True:
   try:
    b=await asyncio.wait_for(ex.watch_order_book(s),30)
    bid,ask=b['bids'][0],b['asks'][0]
    if not (0<bid[0]<ask[0] and bid[1]>0 and ask[1]>0): raise ValueError()
    z.update(status='ok',recv=now(),exchange=b.get('timestamp'),bid=bid[0],ask=ask[0],n=z['n']+1)
   except Exception as err:
    z.update(status=type(err).__name__,errors=z['errors']+1)
    await asyncio.sleep(min(30,2**min(z['errors'],5)))
 try:
  ex.set_markets(markets)
  await asyncio.gather(*(watch(s) for s in markets))
 finally: await ex.close()
async def main():
 configs={}
 states={}
 print('init',feeds.__version__,stats(),flush=True)
 for v,e,k in m.venue_plan():
  try: markets=await prepare(v,e,k)
  except Exception as err:
   print(v,type(err).__name__,flush=True)
   save(v,{'error':type(err).__name__})
   continue
  gc.collect()
  if not markets: continue
  states[v]={s:dict(status='pending',n=0,errors=0,size=x.get('contractSize'),id=x['id']) for s,x in markets.items()}
  configs[v]=(v,e,k,markets,states[v])
 save('metadata',states)
 tasks={v:asyncio.create_task(venue(*c)) for v,c in configs.items()}
 t=now()
 reset=False
 bad=0
 with open(out/'samples','x',buffering=1) as f:
  while now()-t<600:
   elapsed=now()-t
   if not reset and elapsed>=300 and 'okx_perp' in tasks:
    v='okx_perp'
    tasks[v].cancel()
    await asyncio.gather(tasks[v],return_exceptions=True)
    for z in states[v].values():z.update(status='reset')
    print('reset',v,stats(),flush=True)
    tasks[v]=asyncio.create_task(venue(*configs[v]))
    reset=True
   for v,task in tasks.items():
    if task.done(): raise RuntimeError(v,str(task.exception()))
   if int(elapsed)//15!=getattr(main,'last',-1):
    main.last=int(elapsed)//15
    h=await asyncio.to_thread(health)
    bad=bad+1 if h else 0
    print('health',round(elapsed),h,stats(),flush=True)
    if bad>=3 or set(h)-{'meo_live'}:raise RuntimeError('health')
   row=stats()
   for v,d in states.items():save(v,[row,d])
   print(json.dumps([row,states]),file=f)
   await asyncio.sleep(1)
 print('end',stats(),flush=True)
 for task in tasks.values(): task.cancel()
 await asyncio.gather(*tasks.values(),return_exceptions=True)
asyncio.run(main())
