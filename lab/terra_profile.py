"""One isolated Freefall screen request per setting. Never dispatch its reply."""
import asyncio, json, sys, time, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'gui'))
import first, conversation, spend, standby, usage
from freefall.providers import get_provider
from freefall.providers.chatgpt import close_all
from freefall.types import Message

async def main():
    with tempfile.TemporaryDirectory() as root:
        conversation.FAST = Path(root)/'fast'
        config=first.load_config()
        provider=get_provider('chatgpt:gpt-6.1-terra', config)
        await provider.warm()
        text=first.CONTEXT.format(ask='Which plan is cheapest for eight people? Basic is $12 per person, Team is $76 for ten and Premium is $100. Give the price and savings against Basic in one sentence.',state=first.NONE)
        messages=[Message('system',first.native.planner_prompt(config,'drive')),Message('user',text)]
        async def meter():
            d=await usage.codex_usage()
            print(json.dumps(d),flush=True)
            return d['windows'][0]['used']
        start=await meter()
        for fast,effort,case in [(True,'low','wake')]+[(True,e,'screen') for e in usage.EFFORTS]+[(False,'low','screen')]:
            if start>=94: break
            if fast: conversation.FAST.touch()
            else: conversation.FAST=Path(root)/'standard'
            provider.effort=effort
            chat=conversation.Conversation(provider)
            spend.report=lambda d: print(json.dumps(dict(d,effort=effort,fast=fast,case=case)),flush=True)
            try:
                async with asyncio.timeout(30):
                    if case=='wake':
                        await standby.judge(lambda m: chat.stream(m),True,"I'm working on this Freefall thing.")
                    else:
                        print(' '.join([x async for x in chat.stream(messages,images=[first.FRAME])])[:160],flush=True)
            except Exception as exc: print(str(exc)[:160],flush=True)
            if await meter()>=min(96,start+4): break
        await close_all()
if __name__=='__main__': asyncio.run(main())
