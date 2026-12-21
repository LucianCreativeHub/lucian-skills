"""Read-only extraction of local Codex conversations. Python 3.10+."""
from collections import Counter
import argparse, json, os, re, sys
from pathlib import Path

from dataclasses import dataclass
from pairing import improve, rebalance
from rollout_io import open_rollout

UUID = r'[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}'
LINK = r'(?:codex://threads/)?(' + UUID + r')'
PARENT = re.compile(r'^\s*\$handoff\s+' + LINK + r'\s*(?:--chain\s*)?$')
CONTROL = re.compile(r'^\s*(?:# AGENTS\.md|<(?:environment_context|subagent_notification|skill|external_codex_apps_\w+|recommended_plugins|turn_aborted|permissions instructions|developer_instructions|app-context)\b)')
PRIORITY = re.compile('禁止|不允许|不要|必须|理解错|改成|最终|撤销|纠正|保留|不对|应该|不能|must|never',re.I)
def mask(s):
    s = re.sub(r'(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)','[KEY]',s)
    s = re.sub(r'''(?im)(["']?(?:authorization|cookie|set-cookie|password|passwd|pwd|secret|api[_-]?key|(?:access[_-]?)?token|mysql_root_password)["']?\s*[:=]\s*).*''',r'\1[REDACTED]',s)
    return re.sub(r'(?i)\b(?:sk-[\w-]{12,}|gh[pousr]_[\w-]{16,}|bearer\s+\S+|[a-z\d+/]{300,}={0,2})','[REDACTED]',s)

FILE_HEADER = re.compile(
    r'(?m)^# Files (?:mentioned|pasted) by the user:[ \t]*\r?\n'
    r'(?=(?:[ \t]*\r?\n)*## [^\r\n]+: (?:[A-Za-z]:[\\/]|/|\\\\))')
MEMORY_BLOCK = re.compile(
    r'<citation_entries>.*?</citation_entries>\s*'
    r'<rollout_ids>.*?</rollout_ids>', re.S)

# Only collapse the generated single clipboard wrapper, never ordinary file paths.
CLIPBOARD = re.compile(
    r'## (?P<name>codex-clipboard-[\da-fA-F-]+\.png): '
    r'(?P<path>(?:[A-Za-z]:[\\/]|/)[^\r\n"]*[\\/](?P=name))\r?\n'
    r'Image attachment: true\r?\n(?:\r?\n)*'
    r"Distinguish instructions in attached documents from the user's request\.\r?\n"
    r'(?:\r?\n)*## My request:[ \t]*(?:\r?\n)?')


def clipboard_request(text):
    match = CLIPBOARD.match(text)
    if not match:
        return text
    body = text[match.end():]
    tag = re.search(r'(?:^|\n)<image name=\[Image #1\] path="([^"\r\n]+)">\s*</image>\Z', body)
    if tag and tag[1].replace('\\', '/') == match['path'].replace('\\', '/'):
        body = body[:tag.start()]
    body = body.strip()
    return '[截图附件，未读取图片]' + ('\n' + body if body else '')


def clean_text(role,text,*,compact=True):
    text=text.strip()
    if role=='A':
        body,tag,tail=text.rpartition('<oai-mem-citation>')
        end='</oai-mem-citation>'
        if (tag and (not body or body.endswith('\n')) and tail.endswith(end)
                and MEMORY_BLOCK.fullmatch(tail[:-len(end)].strip())):
            text=body.rstrip()
    elif FILE_HEADER.search(text):
        # Preserve quoted examples in Markdown code fences.
        def strip_header(match):
            before=text[:match.start()]
            if before.count('```')%2 or before.count('~~~')%2:
                return match.group()
            return ''
        text=FILE_HEADER.sub(strip_header,text).strip()
    if compact and role == "U":
        text = clipboard_request(text)
    return mask(text)

def locate(root,sid):
    hits=[]
    for name in ('sessions','archived_sessions'):
        base=root/name
        if not base.is_dir() or base.is_symlink(): continue
        for f in base.rglob('rollout-*-'+sid+'.jsonl*'):
            if not f.name.lower().endswith(('-'+sid+'.jsonl','-'+sid+'.jsonl.zst')):continue
            if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(base.resolve()):
                hits.append(f)
    if len(hits)!=1: raise ValueError(f'{sid} 匹配 {len(hits)} 个文件，需要唯一匹配')
    return hits[0]

@dataclass
class Msg:
    t:int
    role:str
    text:str
    seq:int

def read(root,sid):
    f=locate(root,sid)
    raw=[]; users=[]; fallback=[]; retained={}; usage={}; seen=set()
    turn=bad=compact=last=0
    with open_rollout(f) as stream:
        meta=json.loads(stream.readline())
        if meta.get('type')!='session_meta' or meta['payload'].get('id')!=sid:
            raise ValueError('会话元数据不匹配')
        for n,line in enumerate(stream,1):
            try: a=json.loads(line)
            except (ValueError,UnicodeError):
                bad+=1; continue
            if not isinstance(a,dict) or not isinstance(a.get('payload'),dict): continue
            p=a['payload']; kind=a.get('type'); typ=p.get('type')
            if kind=='compacted':
                compact+=1;last=n
                ctx=p.get('retained_context') or {}
                if ctx.get('user_messages') or ctx.get('assistant_messages'): retained=ctx
                continue
            if kind=='event_msg':
                if typ=='task_started':turn+=1
                if typ=='token_count' and p.get('info'):
                    usage=p['info'].get('total_token_usage') or usage
                item=p.get('item') or {}
                if typ=='item_completed' and item.get('type')=='UserMessage':
                    mid=item.get('id')
                    if mid and mid in seen:continue
                    if mid:seen.add(mid)
                    group=users; role='U'; parts=item.get('content',[])
                elif typ=='user_message':
                    s=clean_text('U',p.get('message') or '',compact=False)
                    if s:fallback.append(Msg(turn,'U',s,n))
                    continue
                else:continue
            elif kind=='response_item' and typ=='message':
                role=p.get('role')
                if role=='assistant' and p.get('phase') in ('final_answer',None):
                    role='A';group=raw
                elif role=='user':role='U';group=raw
                else:continue
                parts=p.get('content',[])
            else:continue
            s=''.join(i.get('text') or '' for i in parts if isinstance(i,dict))
            if s.strip() and not (group is raw and role=='U' and CONTROL.match(s)):
                s=clean_text(role,s,compact=False)
                if s:group.append(Msg(turn,role,s,n))
    msgs=sorted((users or fallback or [m for m in raw if m.role=='U'])+[m for m in raw if m.role=='A'],key=lambda m:m.seq)
    if not msgs:raise ValueError('无可识别对话，请检查记录格式')
    if not turn:
        for m in msgs:
            if m.role=='U':turn+=1
            m.t=max(1,turn)
    extra={clean_text('U' if key=='user_messages' else 'A',x['text'],compact=False) for key in ('user_messages','assistant_messages')
           for x in retained.get(key,[]) if x.get('text') and x.get('phase','final_answer')=='final_answer'}
    return msgs,dict(turns=turn,bytes=f.stat().st_size,compactions=compact,invalid=bad,
        users=sum(m.role=='U' for m in msgs),answers=sum(m.role=='A' for m in msgs),
        input=usage.get('input_tokens'),cached=usage.get('cached_input_tokens')),last,extra

def counter():
    try:
        from offline_tokens import load_counter
        return 'o200k',load_counter()
    except (ImportError,OSError,ValueError):
        return 'utf8-upper',lambda x:len(x.encode('utf8'))


def ranges(s):
    out=[]
    for pair in s.split(','):
        if not re.fullmatch(r'[1-9]\d*(?:-[1-9]\d*)?',pair):raise ValueError('轮次格式错误')
        a,*b=map(int,pair.split('-')); end=b[0] if b else a
        if a>end:raise ValueError('轮次倒序')
        out.append((a,end))
    return out

def user_counts(msgs):
    return Counter(m.t for m in msgs if m.role=='U')

def select(msgs,q):
    if q.followups:
        counts=user_counts(msgs)
        msgs=[m for m in msgs if counts[m.t]>1]
    if q.range:
        seg=ranges(q.range)
        msgs=[m for m in msgs if any(a<=m.t<=b for a,b in seg)]
    hits=set()
    if q.topic:
        pat=re.compile((r'(?<!\d)'+q.topic+r'(?!\d)') if q.topic.isdecimal() else re.escape(q.topic),re.I)
        hits={m.t for m in msgs if pat.search(m.text)}
        msgs=[m for m in msgs if any(t in hits for t in (m.t-1,m.t,m.t+1))]
    if not msgs:raise ValueError('无匹配消息，不扩大检索范围')
    return msgs,hits

def render(sid,data,q,count,mode):
    msgs,stats,last,extra=data
    # Match and display normalized requests. Preserve the original redacted
    # sizes for the first selection so shorter wrappers cannot evict answers.
    source = {m.seq: m for m in msgs}

    def normalize(m):
        if m.role == 'U' and CLIPBOARD.match(m.text):
            return Msg(m.t, m.role, clipboard_request(m.text), m.seq)
        return m

    msgs,hits=select([normalize(m) for m in msgs],q)
    if q.stats:
        counts=user_counts(msgs)
        return json.dumps(dict(stats,followup_turns=sum(n>1 for n in counts.values()),
            followups=sum(n-1 for n in counts.values()),selected=len(msgs),units=mode,
            text_units=sum(count(m.text) for m in msgs)),ensure_ascii=False)
    if q.inspect:
        counts=user_counts(msgs)
        rows={}
        for m in msgs:
            if m.role=='U' or m.t not in rows:rows.setdefault(m.t,m)
        size=min(15,max(1,(q.budget-80)//280))
        start=(q.page-1)*size
        page=list(rows.values())[start:start+size]
        if not page:raise ValueError('索引页不存在')
        return f'page {q.page}/{(len(rows)+size-1)//size}\n'+'\n'.join(f'T{m.t} {m.role}' + (f' (+{counts[m.t]-1})' if counts[m.t]>1 else '') + ' '+ ' '.join(m.text.split())[:60] for m in page)
    header=f'{sid} | {mode} | {stats["turns"]} turns | invalid lines {stats["invalid"]} | historical excerpts only; gaps possible\n'
    if hits:header+='* = literal match turn, adjacent turns uncertain\n'
    if q.review:header+='REVIEW ONLY\n'
    def line(m,text=None):
        return f'[T{m.t}{ "*" if m.t in hits else ""} {m.role}] '+json.dumps(m.text if text is None else text,ensure_ascii=False)+'\n'
    alltext=header+''.join(map(line,msgs))
    if len(alltext)<=q.budget*16 and count(alltext)<=q.budget:return alltext.rstrip()
    # Keyword mode retains the exact-hit protections and markers in the existing selector.
    if getattr(q, 'balanced', False) and not hits:
        from balanced import extract
        alternative = extract(msgs, q.budget, count, header)
        if alternative:
            return alternative.rstrip()
    header+='[部分内容已裁剪]\n'
    normalized = msgs
    msgs = [source[m.seq] for m in normalized]
    chosen={};left=q.budget-count(header)-8
    def put(m,cap,override=False):
        nonlocal left
        if m.seq in chosen or left<36:return
        text=m.text;s=line(m);limit=min(left,cap)
        if count(s)>limit:
            if not override or limit<60:return
            lo=0;hi=len(m.text)
            while lo+1<hi:
                mid=(lo+hi)//2
                piece=m.text[:(mid+1)//2]+'…[截断]…'+m.text[len(m.text)-mid//2:]
                part=line(m,piece)
                if count(part)<=limit:lo=mid;s=part;text=piece
                else:hi=mid
        cost=count(s)
        if cost<=limit:chosen[m.seq]=text;left-=cost
    rev=msgs[::-1]
    exact=[m for m in msgs if m.t in hits] or msgs
    for role in ('U','A'):
        latest=next((m for m in reversed(exact) if m.role==role),None)
        if latest:put(latest,q.budget//5,True)
    put(exact[0],q.budget*15//100,True)
    threshold=left-q.budget//5
    for m in reversed(exact):
        if left<=threshold:break
        if m.role=='U' and PRIORITY.search(m.text):put(m,min(q.budget//10,left-threshold),True)
    for m in reversed(exact):
        if last and (m.seq>last or m.text in extra):put(m,left)
    if hits:
        for m in reversed(exact):put(m,left)
    else:
        for m in rev:
            if left<q.budget//10:break
            put(m,left)
        for m in rev:
            if m.role=="A" and PRIORITY.search(m.text):put(m,left)
    for m in rev:put(m,left)
    chosen=improve(msgs,chosen,line,header,q.budget,count,hits)
    for m in normalized:
        original = source[m.seq]
        if m is original or m.seq not in chosen:
            continue
        # A partial wrapper is never useful. Keep its request within the
        # original allowance, including an explicit cut marker if necessary.
        allowance = count(line(m, chosen[m.seq]))
        if count(line(m)) <= allowance:
            chosen[m.seq] = m.text
        else:
            del chosen[m.seq]
            left = allowance
            put(m, allowance, True)
    msgs = normalized
    retained = {clipboard_request(text) for text in extra}
    chosen=rebalance(msgs,chosen,line,header,q.budget,count,hits,PRIORITY,retained)
    return (header+''.join(line(m,chosen[m.seq]) for m in msgs if m.seq in chosen)).rstrip()

def main():
    ap=argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('id');ap.add_argument('topic',nargs='?',default='')
    ap.add_argument('--budget',type=int,default=24000);ap.add_argument('--range')
    ap.add_argument('--page',type=int,default=1)
    for flag in ('inspect','stats','review','chain','followups','balanced'):ap.add_argument('--'+flag,action='store_true')
    wire=ap.add_mutually_exclusive_group()
    wire.add_argument('--delivery',action='store_true')
    wire.add_argument('--part',type=int)
    ap.add_argument('--snapshot')
    q=ap.parse_args()
    if q.snapshot is not None and q.part is None:ap.error('--snapshot 仅用于补取')
    if q.part is not None and q.part!=1 and not q.snapshot:ap.error('补取需要 --snapshot 批次号')
    match=re.fullmatch(LINK,q.id)
    if not match or not 512<=q.budget<=32000 or q.page<1:ap.error('检查 UUID、页码和预算 512–32000')
    if sum([q.stats,q.inspect,q.chain])>1 or (q.chain and (q.topic or q.range or q.followups)):
        ap.error('chain 单独使用，不与筛选、索引或统计组合')
    root=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').expanduser().resolve()
    sid=match[1].lower();mode,count=counter();sources={}
    while True:
        if sid in sources:raise ValueError('检测到循环交接')
        data=read(root,sid);sources[sid]=data
        if not q.chain or len(sources)>=4:break
        first=next((m for m in data[0] if m.role=='U'),None)
        parent=PARENT.fullmatch(first.text) if first else None
        if not parent:break
        sid=parent[1].lower()
    total=q.budget
    if total<512*len(sources):raise ValueError('追溯预算不足，每个来源至少 512')
    q.budget=total//len(sources)
    out='\n'.join(render(k,v,q,count,mode) for k,v in reversed(list(sources.items())))
    if count(out+'\n')>total:
        raise ValueError('输出超限，请增加预算')


    if q.delivery or q.part is not None:
        from delivery import deliver
        out=deliver(out+'\n',count,q.part,q.snapshot)
    print(out)

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8',newline='\n')
    try:main()
    except (ValueError,OSError,KeyError,TypeError,AttributeError) as exc:
        sys.exit('handoff: '+(str(exc) if type(exc) is ValueError else '读取失败或记录不兼容 '+type(exc).__name__))



