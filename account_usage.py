"""Account usage: read from the paired app-server, never forward account identifiers."""
import asyncio as aio
import math
import re
import time


PRO_PLANS = {'pro','prolite','promax'}


def limits(result, account_plan=None):
    main=result.get('rateLimits') or {}
    buckets=result.get('rateLimitsByLimitId') or {}
    default=main.get('limitId') or 'codex'
    if isinstance(buckets.get(default),dict):main={**main,**{k:v for k,v in buckets[default].items() if v is not None}}
    plan=main.get('planType')
    if not plan or plan=='unknown':plan=account_plan or ''
    if not isinstance(plan,str) or not re.fullmatch('[a-z0-9_]{1,48}',plan) or plan=='unknown':plan=''
    groups=[]
    for name,item in {default:main,**buckets}.items():
        if not isinstance(item,dict):continue
        if name==default:item=main
        windows=[]
        for key in ('primary','secondary'):
            w=item.get(key) or {};used=w.get('usedPercent')
            if type(used) not in (int,float) or not math.isfinite(used) or used<0:continue
            mins=w.get('windowDurationMins');reset=w.get('resetsAt')
            # Pro's shared Codex pool is weekly. Do not hide model-specific limits.
            if plan in PRO_PLANS and name=='codex' and mins==300:continue
            windows.append(dict(used=min(used,100),kind=key,
                minutes=mins if type(mins)==int and 0<mins<10000000 else None,
                reset=reset if type(reset)==int and 0<reset<32503680000 else None))
        if windows:
            label='Codex' if name=='codex' else str(item.get('limitName') or name)[:48]
            groups.append(dict(label=label,windows=windows))
        if len(groups)>=10:break
    credits=main.get('credits') or {};balance=credits.get('balance')
    return dict(groups=groups,plan=plan,
        balance=balance if isinstance(balance,str) and re.fullmatch(r'[0-9]{1,12}(?:[.][0-9]{1,8})?',balance) else None,
        unlimited=credits.get('unlimited') is True,blocked=result.get('ordinaryUsageAllowed') is False,
        checked=int(time.time()))


class AccountUsage:
    def reset_quota(self):
        job=getattr(self,'quota_job',None)
        if job and not job.done():job.cancel()
        self.quota_job=None;self.quota_cache=None;self.quota_time=0

    def request_quota(self):
        if self.quota_job and not self.quota_job.done():return
        if self.quota_cache and time.monotonic()-self.quota_time<6:
            self.emit('quota',**self.quota_cache);return
        self.quota_job=aio.create_task(self.read_quota(self.session))

    async def quota_snapshot(self):
        # Classify the active connection without forwarding identity or reading provider keys.
        try:
            info=await aio.wait_for(self.rpc('account/read',refreshToken=False),2)
        except (RuntimeError,TimeoutError):
            # Older servers may only implement the limits method.
            info={}
        account=info.get('account') or {}
        kind=account.get('type')
        if info.get('requiresOpenaiAuth') is False or kind in ('apiKey','amazonBedrock','gcp'):
            relay=getattr(self,'relay',None)
            if relay is not None:
                result=await aio.to_thread(relay.read)
                if result:return result
            return {'unavailable':True,'reason':'apiKey' if kind=='apiKey' else 'external'}
        if info.get('requiresOpenaiAuth') is True and info.get('account') is None:
            return {'unavailable':True,'reason':'signedOut'}
        data=await self.rpc('account/rateLimits/read',excludeResetCreditDetails=True)
        return limits(data, account.get('planType'))

    async def read_quota(self,session):
        try:
            payload=await aio.wait_for(self.quota_snapshot(),12)
        except Exception:
            payload={'unavailable':True}
        if self.session is session and self.quota_job is aio.current_task():
            self.quota_cache=payload;self.quota_time=time.monotonic();self.emit('quota',**payload)
