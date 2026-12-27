"""Local research-question triage; never assigns novelty or accepts AI paraphrases."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

STATES = {'待分诊','待对照','局部对照','已有直接覆盖','可推进','搁置'}
QUESTION = re.compile(r'[?？]|能否|是否|什么|怎么|为什么|如何|会不会|是不是|可否|\b(?:whether|how|why|does|could|what if)\b', re.I)
CHANGE = re.compile(r'我猜|我认为|我主张|我现在认为|假说|假设|我的猜想|反而|\b(?:I hypothesi[sz]e|I conjecture|my hypothesis|predicts?)\b', re.I)
OP = re.compile(r'飞书|同步|插件|修复|安装|数据库|脚本|按钮|工作流|截图|导入|导出|打开文件|上传|下载|转为|字体|改写|翻译|润色|排版|README|插件|\b(?:debug|install|implementation|plugin|automation|download|upload|format|formatting)\b',re.I)
DEFAULT = {'id':'demo','title':'示例 / Demo','scope':'Sample queries',
           'anchors':[r'sample|样本'], 'exclude':[], 'mechanisms':[r'size|大小']}

def dt(s):
    v=datetime.fromisoformat(s.replace('Z','+00:00'))
    if v.utcoffset() is None:
        raise ValueError('Explicit UTC offset required')
    return v.astimezone(timezone.utc)

def classify(quote, project):
    if not 12 <= len(quote.strip()) <= 1800 or OP.search(quote) or '```' in quote:
        return None
    if re.match(r'^\s*(?:>|\[Current|\[Start of|<quoted)',quote,re.I):
        return None
    if any(re.search(pattern,quote,re.I) for pattern in project.get('exclude',[])):
        return None
    if not all(any(re.search(pattern,quote,re.I) for pattern in project[k])
               for k in ('anchors','mechanisms')):
        return None
    if QUESTION.search(quote):
        return 'question'
    if CHANGE.search(quote):
        return 'hypothesis'
    return None

def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold()
                   if c.isalnum() or c in '=<>≤≥≠+-−*/×÷^%')
def fingerprint(s):
    return hashlib.sha256(norm(s).encode()).hexdigest()

def build(db, seed, now, since, max_rows=500, max_cards=20):
    projects=seed.get('projects',[DEFAULT])
    reviewed=list(seed.get('cards',[]))
    if len({p['id'] for p in projects}) != len(projects) or len({r['id'] for r in reviewed}) != len(reviewed):
        raise ValueError('Duplicate reviewed identifiers')
    if any(r['project'] not in {p['id'] for p in projects} or r['status'] not in STATES for r in reviewed):
        raise ValueError('Unknown reviewed status or project')
    seen={fingerprint(r.get('quote',{}).get('text','')) for r in reviewed}
    seen_ids={r['id'] for r in reviewed}
    counts=Counter(reviewed=len(reviewed),provisional=0,excluded=0,duplicate=0,deferred=0)
    cards=list(reviewed)
    with sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro',uri=True,timeout=3) as c:
        c.execute('PRAGMA query_only=ON')
        query="""SELECT p.id,p.text,s.id,s.kind,s.locator,s.modified,s.meta,p.anchor
          FROM sources s JOIN passages p ON p.source=s.id
          WHERE s.feed='ai' AND (
          (s.kind='AI 对话' AND (s.id LIKE 'ai:chat-capture:%' OR s.id LIKE 'ai:ChatGPT Work:%'))
          OR (s.kind='GPT 历史学术补录' AND s.id LIKE 'ai:chatgpt-delta:%'))
          AND p.role='用户原话' AND julianday(s.modified)>julianday(?)
          AND julianday(s.modified)<=julianday(?)
          ORDER BY julianday(s.modified) DESC,p.id DESC LIMIT ?"""
        rows=c.execute(query,(since.isoformat(),now.isoformat(),max_rows+1)).fetchall()
    counts['scan_truncated']=int(len(rows)>max_rows)
    sources=Counter()
    accepted=Counter()
    for pid,quote,sid,kind,loc,modified,meta,anchor in rows[:max_rows]:
        origin = ('live_capture' if sid.startswith('ai:chat-capture:') else
                  'indexed_work' if sid.startswith('ai:ChatGPT Work:') else 'indexed_chat_export')
        sources[origin]+=1
        timing='captured_at'
        try:
            metadata=json.loads(meta)
            if origin=='live_capture':
                captured=dt(metadata['captured_at'])
            elif origin=='indexed_work':
                path=re.search(r'/sessions/(\d{4})/(\d{2})/(\d{2})/rollout-',metadata['local_history_path'])
                if (not path or metadata.get('platform')!='ChatGPT Work'
                    or not re.fullmatch(r'JSONL 行 \d+(?: · \d+)?',anchor or '')
                    or not loc.startswith('file:///')
                    or metadata['local_history_path'] != loc.removeprefix('file://')
                    or datetime(*map(int,path.groups()),tzinfo=timezone.utc).date()<=since.date()):
                    raise ValueError('No safely recent Work session/anchor')
                captured=dt(modified)
                timing='session_snapshot_at'
            else:
                found=[m for m in metadata['messages'] if m.get('anchor')==anchor and m.get('role')=='user']
                if (metadata.get('platform')!='ChatGPT 官方导出' or metadata.get('reviewed') is not True
                    or len(found)!=1 or not re.fullmatch(r'消息 [0-9a-f-]+',anchor or '',re.I)
                    or found[0].get('excerpt_sha256')!=hashlib.sha256(quote.encode()).hexdigest()):
                    raise ValueError('Export lacks verified user passage evidence')
                captured=dt(found[0]['time'])
                timing='message_at'
        except (TypeError,ValueError,KeyError,AttributeError):
            counts['excluded']+=1
            continue
        if not since < captured <= now:
            counts['excluded']+=1
            continue
        matches=[(p,classify(quote,p)) for p in projects]
        matches=[(p,k) for p,k in matches if k]
        if len(matches)!=1:
            counts['excluded']+=1
            continue
        p,k=matches[0]
        sig=fingerprint(quote)
        ident=f'intake:{p["id"]}:{sig[:24]}'
        if sig in seen or ident in seen_ids:
            counts['duplicate']+=1
            continue
        seen.add(sig)
        if counts['provisional']>=max_cards:
            counts['deferred']+=1
            continue
        url=loc if re.fullmatch(r'https://chatgpt\.com/c/[0-9a-f-]+(?:\?messageId=[0-9a-f-]+)?',loc or '',re.I) else ''
        cards.append(dict(id=ident,project=p['id'],title='用户问题待分诊' if k=='question' else '用户假说待分诊',
            status='待分诊',quote=dict(text=quote,url=url,passage_id=pid,label='用户原话',source_id=sid,anchor=anchor,source_locator=loc if origin=='indexed_work' else url),
            claim_delta='',hypothesis='',comparison=[],boundary='',test='',next_action='核对上下文并与已有卡片对照',
            source_kind=kind,compared_at=None,search_scope=[],priority='low',display=False,source_time=captured.isoformat(),source_time_kind=timing,captured_at=captured.isoformat() if origin=='live_capture' else None))
        counts['provisional']+=1
        accepted[origin]+=1
    return dict(generated_at=now.isoformat(),inputs={**counts,'source_rows':dict(sources),'source_candidates':dict(accepted)},projects=projects,cards=cards)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for arg in ('db','seed','output'):
        cli.add_argument('--'+arg,type=Path,required=True)
    cli.add_argument('--since',type=dt)
    cli.add_argument('--now',type=dt)
    cli.add_argument('--max-rows',type=int,default=500)
    cli.add_argument('--max-candidates',type=int,default=20)
    a=cli.parse_args()
    if a.output.resolve() in {a.db.resolve(),a.seed.resolve()}:
        cli.error('output must not replace inputs')
    now=a.now or datetime.now(timezone.utc)
    since=a.since or now-timedelta(days=30)
    if not now-timedelta(days=30)<=since<=now or not 1<=a.max_rows<=5000 or not 0<=a.max_candidates<=100:
        cli.error('invalid bounds: max 30-day window, 5000 rows, 100 candidates')
    result=build(a.db,json.loads(a.seed.read_text(encoding='utf-8')),now,since,a.max_rows,a.max_candidates)
    # The scheduled corpus scan writes a separate ledger. A normal intake run
    # carries safe coverage counts forward without rescanning or copying packets.
    coverage=a.output.parent/'research-workbench-corpus.json'
    if coverage.is_file():
        try:
            with coverage.open('rb') as raw:
                packet=json.loads(raw.read(2_000_000))
            if isinstance(packet.get('coverage'),dict):
                result['coverage']=packet['coverage']
            if isinstance(packet.get('process'),dict):
                result['corpus_process']=packet['process']
        except (OSError,ValueError,TypeError,AttributeError):
            pass
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=a.output.parent,delete=False) as f:
            tmp=Path(f.name)
            json.dump(result,f,ensure_ascii=False,indent=2)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,a.output)
    finally:
        if tmp and tmp.exists(): tmp.unlink()

if __name__=='__main__':
    main()
