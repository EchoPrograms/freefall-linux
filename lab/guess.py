"""Requests without the name against other talk, by the main model alone. guess.py dev|held|new|ctx codex|claude [mine]"""
import asyncio,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"gui"))
import standby
from freefall.config import load_config
from freefall.providers import get_provider
from freefall.providers.chatgpt import close_all
part,brain=sys.argv[1],sys.argv[2]
D=json.loads(Path(__file__).with_name("standby_phrases.json").read_text())
rows=D["ctx"] if part=="ctx" else [(t,"",w) for w in("do","no") for t in D[part][w]]
async def main():
    sem=asyncio.Semaphore(8 if brain=="codex" else 3); out=[]
    if brain=="codex":
        from conversation import Conversation
        base=get_provider("chatgpt:gpt-6.1-terra",load_config()); await base.warm()
        make=lambda:Conversation(base)
    else:
        from claude_cli import Claude
        c=Claude(); make=lambda:c
    async def one(t,c,w):
        async with sem:
            p=make(); s=time.time()
            about=c+"\n" if c else "No exchange so far.\n"
            if 'mine' in sys.argv: about+="Only the user's own voice gets through to the microphone. So the user said it, but maybe to somebody else.\n"
            try: v=await asyncio.wait_for(standby.judge(lambda m:p.stream(m,images=[]),True,t,about,guess=True),15) or "no"
            except Exception as e: v="ERR "+repr(e)[:80]
            out.append((t,c,w,v,time.time()-s))
    await asyncio.gather(*(one(*r) for r in rows))
    ts=sorted(o[4] for o in out)
    print(part,brain,"median %.1f s max %.1f"%(ts[len(ts)//2],ts[-1]))
    for want in("do","stop","no"):
        x=[o for o in out if o[2]==want]
        if x: print(want,sum(o[3]==want for o in x),"/",len(x),[(o[0][:60],o[1][-40:],o[3]) for o in x if o[3]!=want])
    if brain=="codex": await close_all()
asyncio.run(main())
