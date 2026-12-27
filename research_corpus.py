"""Offline retrospective triage. No model, external requests, or writes to corpus."""
import argparse
from collections import Counter,defaultdict
from datetime import datetime,timedelta,timezone
import json, os,re,sqlite3,tempfile
from pathlib import Path

FROZEN="topic_baseline_sources"
QUESTION=re.compile(r'能否|是否|哪[种些]|为何|为什么|如何|怎样|会不会|能不能|可否|怎么解释|whether|\bhow (?:do|does|can)|what if|why (?:do|does)',re.I)
DISCRIM=re.compile(r'反例|例外|有待|尚未|不能解释|不一致|矛盾|区分|条件|识别|反事实|稳健性|敏感性|内生|符号|冲突|对照|相反|归一化|counterexample|contradict|inconsisten|counterfactual|identif|sensitivity|depends on|competing',re.I)
OP=re.compile(r'下载|上传|同步|安装|替换字体|重启|改脚本|帮我翻译|github|订阅|报销|tell me the time',re.I)
FEEDS={'ai','curated','course','feishu','idea','research','zotero','zotero-ocr'}
ROLES={'文献作者','文献高亮','文件原文','Zotero 笔记 · 归属待确认','Zotero 评论','飞书原文 · 归属待确认','飞书正文 · 归属待确认','PDF 文字层 · 式子待核对','图像 OCR（待人工核对）'}
USER_ROLES={'用户原话','用户原话（历史补录）'}
AI_ROLES={'AI 回复','AI 研究成果','历史 AI 摘录（待复核）','历史 AI 摘录（待验证）','AI 旧答（仅讨论记录）'}
OTHER_TOPICS=('待归主题','仅检索')
def read_json(path,default):
    if not path.exists():return default
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict):raise ValueError('unexpected ledger format')
    return data
def user_role(role,feed):
    return feed in {'ai','curated'} and role in USER_ROLES
def write_json(path,obj):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            tmp=Path(f.name);json.dump(obj,f,ensure_ascii=False,indent=2);f.write('\n')
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp and tmp.exists():tmp.unlink()
def plan(db,seed,ledger,guard=None):
    recent=(datetime.now(timezone.utc)-timedelta(days=14)).isoformat(timespec="seconds")
    reviewed={int(x) for x in ledger.get('passages',{}) if str(x).isdigit()}
    for c in seed.get('cards',[]):
        q=c.get('quote') or {}
        if str(q.get('passage_id','')).isdigit():reviewed.add(int(q['passage_id']))
    with sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as con:
        con.execute('PRAGMA query_only=ON')
        current=con.execute("""SELECT s.feed,s.state,coalesce(t.text_quality,''),count(*)
            FROM sources s LEFT JOIN topic_sources t ON t.source=s.id
            GROUP BY s.feed,s.state,coalesce(t.text_quality,'')""").fetchall()
        snapshot=con.execute("""SELECT count(*),sum(text_quality='substantive'),sum(text_quality='metadata_only')
            FROM topic_baseline_sources""").fetchone()
        by_feed=defaultdict(Counter)
        for feed,state,quality,n in current:
            by_feed[feed][state]+=n
            if state=='indexed' and quality:by_feed[feed][quality]+=n
        entries=con.execute("""SELECT p.id,p.source,p.role,p.anchor,e.excerpt,e.topic,e.score,s.feed,s.kind,s.title,s.locator,s.meta,
                     (b.source IS NOT NULL) frozen, s.modified
              FROM topic_evidence e JOIN passages p ON p.id=e.passage JOIN sources s ON s.id=e.source
              LEFT JOIN topic_baseline_sources b ON b.source=s.id
              JOIN topic_sources ts ON ts.source=s.id
              WHERE s.state='indexed' AND ts.text_quality='substantive'
              ORDER BY p.id, e.score DESC, e.topic""").fetchall()
        # Existing evidence only samples a few paragraphs. Include verifiable
        # user-authored dialogue turns omitted from that index, never AI paraphrases.
        utterances=con.execute("""SELECT p.id,p.source,p.role,p.anchor,substr(p.text,1,1300),
                         '',0,s.feed,s.kind,s.title,s.locator,s.meta,(b.source IS NOT NULL),s.modified
                   FROM passages p JOIN sources s ON s.id=p.source
                   LEFT JOIN topic_baseline_sources b ON b.source=s.id
                   WHERE s.state='indexed' AND s.feed IN ('ai','curated')
                         AND p.role IN ('用户原话','用户原话（历史补录）')""").fetchall()
    source_to_groups=defaultdict(set)
    for _,sid,*rest in entries:
        topic=rest[3]
        if topic and not topic.startswith(OTHER_TOPICS):source_to_groups[sid].add(topic)
    pools=defaultdict(list); fresh=defaultdict(list); inspected=set();eligible_sources=set(); eligible_passages=0;sum_topics=Counter(); valid_sources=set()
    for pid,sid,role,anchor,excerpt,topic,score,feed,kind,title,locator,meta,frozen,modified in entries+utterances:
        if pid in inspected:continue
        inspected.add(pid)
        if feed not in FEEDS or role not in ROLES|USER_ROLES|AI_ROLES:continue
        if guard and guard(title,feed,kind,meta,excerpt):continue
        if len(excerpt.strip())<37:continue
        valid_sources.add(sid)
        q=bool(QUESTION.search(excerpt));m=bool(DISCRIM.search(excerpt))
        if not (q or m) or (OP.search(excerpt) and not m):continue
        s_auth=user_role(role,feed)
        if role in AI_ROLES and not (q and m):continue
        # Raw question > own project file or curated excerpt > literature or background;
        # topic score is only tie-breaking and never a research verdict.
        weight=(8 if s_auth else 0)+(4 if q else 0)+(3 if m else 0)+(2 if feed in {'idea','research','curated'} else 0)+min(2,score/5)
        if s_auth and not (q or m):continue
        groups=sorted(source_to_groups.get(sid,()))
        if topic and not topic.startswith(OTHER_TOPICS): group=topic
        elif groups:group=groups[0]
        else:group='需核对主题'
        eligible_sources.add(sid);eligible_passages+=1;sum_topics[group]+=1
        if pid in reviewed:continue
        item=dict(passage_id=pid,source_id=sid,topic=group,feed=feed,role=role,anchor=anchor,title=title,
                  source_url=locator,modified=modified,scope='冻结材料' if frozen else '当前增量',user_quote=s_auth)
        pools[group].append((weight,item))
        # Modified dates are source-level only, not author/date of a specific claim.
        # A source recorded as part of the baseline may still have been edited later.
        if isinstance(modified,str) and modified[:10]>=recent[:10] and feed not in {"zotero-ocr"}:
            fresh[group].append((weight,item))
    # Keep modest, diverse samples from every theme; subsequent runs skip
    # only explicitly dispositioned passages. Selection isn't "read" or reviewed.
    packets={}
    for group,items in sorted(pools.items()):
        choice=[]; used=set();feeds=Counter()
        for _,item in sorted(items,key=lambda x:(-x[0],x[1]['passage_id'])):
            if len(choice)>=5:break
            s=item['source_id'];feed=item['feed']
            if s in used or feeds[feed]>=2:continue
            used.add(s);feeds[feed]+=1;choice.append(item)
        if not choice: continue
        packets[group]=choice
    recent_packets={}
    for group,items in sorted(fresh.items()):
        choices=[];seen=set()
        for _,item in sorted(items,key=lambda x:(-x[0],x[1]["passage_id"])):
            source=item["source_id"]
            if source in seen: continue
            seen.add(source); choices.append(item)
            if len(choices)>=3:break
        if choices:recent_packets[group]=choices
    n,readable,meta=map(lambda x:int(x or 0),snapshot)
    return dict(counted_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
        coverage=dict(indexed=n,readable=readable,metadata_only=meta,missing=sum(x['missing']+x['failed'] for x in by_feed.values()),counted_at=datetime.now(timezone.utc).isoformat(timespec='minutes'),
            scope='固定存量口径；缺失数为当前登记的缺失及索引失败记录，不计为已读。'),
        process=dict(unique_evidence_sampled=len(inspected),source_candidates=len(valid_sources),signal_sources=len(eligible_sources),
                     signal_passages=eligible_passages,review_dispositions=len(reviewed),groups_with_packets=len(packets)),
        feeds={k:dict(v) for k,v in sorted(by_feed.items())},
        packets=packets,recent_packets=recent_packets,
        ledger_note="机器初筛只是排队，不代表已读全文、作者归属或确认学界空白。")

def main():
    c=argparse.ArgumentParser(description=__doc__)
    for a in ('db','seed','ledger','output'):c.add_argument('--'+a,type=Path,required=True)
    a=c.parse_args()
    if a.output.resolve() in [x.resolve() for x in (a.db,a.seed,a.ledger)]:c.error('output must be separate')
    from topic_extract import out_of_scope
    write_json(a.output,plan(a.db,read_json(a.seed,{}),read_json(a.ledger,{}),out_of_scope))
if __name__=='__main__':main()
