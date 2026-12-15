"""Capture one significant Chat turn, with a verbatim user excerpt and separate summary."""
import json
import re
import sys
import unicodedata
from urllib.parse import urlsplit

from db import CLOSED_STATUSES, connect, digest, dump, idea_get, idea_save, now, store_source
from external_sources import PRIVATE, clean_turn

PLATFORMS=["ChatGPT Chat","ChatGPT Work","DeepSeek Harness","Codex"]
FIELDS={
    "platform":{"type":"string","enum":PLATFORMS,"description":"Actual conversation platform; omitted only for legacy Chat calls."},
    "title":{"type":"string","maxLength":160},
    "quote":{"type":"string","maxLength":6000,
             "description":"Verbatim excerpt of the user's message. Never use assistant text."},
    "summary":{"type":"string","maxLength":1200,"description":"Assistant-written synopsis, separately labeled."},
    "resolution":{"type":"string","maxLength":1200,"description":"Conclusion explicitly confirmed by the user in the conversation. Omit for tentative or assistant-only conclusions."},
    "open_question":{"type":"boolean","description":"True only when the user identifies an unresolved research question to pursue. Omit for ordinary questions during a discussion."},
    "url":{"type":"string","description":"Observed original ChatGPT conversation URL, if available."},
    "idea_type":{"type":"string","enum":["理论观点","理论批判","数学模型","数学证明","研究假说","实证构思","方法论","未解决问题","论文选题"]},
}

def capture(db, args):
    def string(name, maximum, required=False):
        value=args.get(name,"")
        if not isinstance(value,str) or len(value)>maximum or (required and not value.strip()):
            raise ValueError(f"invalid {name}")
        value=value.strip()
        if PRIVATE.search(value):
            raise ValueError("内容可能含私人信息，未写入")
        return value

    platform=args.get("platform","ChatGPT Chat")
    if platform not in PLATFORMS: raise ValueError("无效来源平台")
    title=string("title",160,True)
    quote=string("quote",6000,True)
    summary=string("summary",1200)
    resolution=string("resolution",1200)
    source_url=string("url",300)
    if not clean_turn(quote) or len(quote)<8:
        raise ValueError("请提供可辨认的学术原话")
    if source_url:
        url=urlsplit(source_url)
        if platform not in ("ChatGPT Chat","ChatGPT Work") or (url.scheme,url.netloc)!=("https","chatgpt.com") or not re.fullmatch(r"(?:/g/[A-Za-z0-9_-]+)?/c/[A-Za-z0-9-]{12,80}/?",url.path):
            raise ValueError("只接收实际看到的 ChatGPT 对话链接")
        source_url="https://chatgpt.com"+url.path.rstrip("/")
    kind=args.get("idea_type","理论观点")
    if kind not in FIELDS["idea_type"]["enum"]:
        raise ValueError("无效的思想类型")
    open_question=args.get("open_question",False)
    if not isinstance(open_question,bool) or (open_question and (kind!="未解决问题" or resolution)):
        raise ValueError("确认待研究的问题需要未解决问题类别且没有已确认结论")
    status="已解决" if resolution else "待研究" if open_question else "初步灵感"
    key=digest(re.sub(r"\s+"," ",unicodedata.normalize("NFC",quote)))
    sid="ai:chat-capture:"+key if platform=="ChatGPT Chat" else "ai:chat-capture:"+key+":"+digest(platform)[:12]
    db.execute("BEGIN IMMEDIATE")
    existing=db.execute("SELECT locator FROM sources WHERE id=?",(sid,)).fetchone()
    if not existing or (source_url and not existing["locator"]):
        stamp=now()
        store_source(db,sid,"ai","AI 对话",platform+" · "+title,source_url,stamp,
                     digest(dump([title,quote,source_url])),[(platform+" 消息摘录","用户原话",quote,[])],
                     meta={"platform":platform,"capture_mode":"live-user-quote",
                           "captured_at":stamp,"reference_type":"原会话" if source_url else "当轮摘录"})
    ref={"source_id":sid,"label":"当轮用户原话","url":source_url}
    existing_idea=db.execute("SELECT id FROM ideas WHERE dedup=?",("chat-capture:"+key,)).fetchone()
    if existing_idea:
        existing_value=idea_get(db,existing_idea["id"])
        refs=list(existing_value["source_refs"])
        changes={}
        if not any(r.get("source_id")==sid for r in refs if isinstance(r,dict)):
            changes["source_refs"]=refs+[ref]
        elif source_url:
            updated=[{**r,"url":source_url} if isinstance(r,dict) and r.get("source_id")==sid and not r.get("url") else r for r in refs]
            if updated!=refs: changes["source_refs"]=updated
        if resolution and existing_value["research_status"] not in CLOSED_STATUSES:
            changes.update(research_status="已解决",conclusions=resolution)
        if changes: idea_save(db,changes,platform+" 补充来源或用户确认结论",existing_value["idea_id"],existing_value["version"])
    iid=idea_save(db,{"title":title,"summary":"AI 摘要："+summary if summary else "",
                      "full_content":quote,"idea_type":kind,
                      "author_type":"用户明确提出","research_status":status,
                      "conclusions":resolution,
                      "confidence":"当轮原话摘录；分类及归属可复核",
                      "source_refs":[ref],"source_excerpts":[quote]},
                  platform+" 当轮学术思想归档",dedup="chat-capture:"+key)
    return {"idea_id":iid,"source_id":sid,"status":"已入库","local_url":"http://127.0.0.1:8767/idea?id="+iid}

PROGRESS_FIELDS={
    "platform":{"type":"string","enum":PLATFORMS,"description":"Actual research platform; required."},
    "title":FIELDS["title"],
    "content":{"type":"string","maxLength":12000,"description":"Concise AI-written research result; include assumptions, reasoning and limits. Never present as a user quotation."},
    "idea_type":FIELDS["idea_type"],
    "user_quote":FIELDS["quote"],
    "summary":FIELDS["summary"],
    "evidence":{"type":"string","maxLength":2400,"description":"Actually observed proof/check, artifact or evidence locator; distinguish unverified claims."},
    "next_steps":{"type":"string","maxLength":1200},
    "url":FIELDS["url"],
}
def capture_progress(db,args):
    if set(args)-set(PROGRESS_FIELDS): raise ValueError("未知研究成果字段")
    def string(name,maximum,required=False):
        v=args.get(name,"")
        if not isinstance(v,str) or len(v)>maximum or (required and not v.strip()):
            raise ValueError("invalid "+name)
        if PRIVATE.search(v): raise ValueError("内容可能含私人信息，未写入")
        return v.strip()
    platform=args.get("platform")
    if platform not in PLATFORMS: raise ValueError("必须明确实际来源平台")
    title=string("title",160,True)
    content=string("content",12000,True)
    quote=string("user_quote",6000)
    summary=string("summary",1200)
    evidence=string("evidence",2400)
    next_steps=string("next_steps",1200)
    source_url=string("url",300)
    if len(content)<20 or not clean_turn(content): raise ValueError("研究成果内容不足")
    if quote and (len(quote)<8 or not clean_turn(quote)): raise ValueError("用户原话不可辨认")
    if source_url:
        u=urlsplit(source_url)
        if platform not in ("ChatGPT Chat","ChatGPT Work") or (u.scheme,u.netloc)!=("https","chatgpt.com") or not re.fullmatch(r"(?:/g/[A-Za-z0-9_-]+)?/c/[A-Za-z0-9-]{12,80}/?",u.path):
            raise ValueError("仅接收实际看到的 ChatGPT 会话链接；其他平台可在 evidence 中记录定位")
        source_url="https://chatgpt.com"+u.path.rstrip("/")
    kind=args.get("idea_type","方法论")
    if kind not in FIELDS["idea_type"]["enum"]: raise ValueError("无效思想类型")
    normalized=re.sub(r"\s+"," ",unicodedata.normalize("NFC",content))
    key=digest(dump([normalized,quote]))
    sid="ai:research-progress:"+key+":"+digest(platform)[:12]
    db.execute("BEGIN IMMEDIATE")
    existing=db.execute("SELECT locator FROM sources WHERE id=?",(sid,)).fetchone()
    if not existing or (source_url and not existing["locator"]):
        passages=[("研究成果摘要","AI 研究成果",content,[])]
        if quote: passages.append(("用户消息摘录","用户原话",quote,[]))
        if evidence: passages.append(("验证或出处说明","AI 证据说明",evidence,[]))
        stamp=now()
        store_source(db,sid,"ai","AI 对话",platform+" · "+title,source_url,stamp,
                     digest(dump([title,content,quote,evidence,source_url])),passages,
                     meta={"platform":platform,"capture_mode":"research-milestone","captured_at":stamp,
                           "reference_type":"原会话" if source_url else "阶段成果摘录"})
    ref={"source_id":sid,"label":"AI 阶段成果（另列用户原话）" if quote else "AI 阶段成果","url":source_url}
    dedup="research-progress:"+key
    row=db.execute("SELECT id FROM ideas WHERE dedup=?",(dedup,)).fetchone()
    if row:
        old=idea_get(db,row["id"])
        refs=list(old["source_refs"])
        if not any(isinstance(r,dict) and r.get("source_id")==sid for r in refs):
            idea_save(db,{"source_refs":refs+[ref]},platform+" 补充成果来源",old["idea_id"],old["version"])
        iid=old["idea_id"]
    else:
        iid=idea_save(db,{"title":title,"summary":"AI 摘要："+summary if summary else "",
            "full_content":content,"idea_type":kind,
            "author_type":"用户与 AI 共同发展" if quote else "AI 建议",
            "research_status":"待验证","verification_status":"尚未验证",
            "confidence":"阶段性成果；不等同于用户确认或独立验证",
            "evidence":evidence,"next_steps":next_steps,"source_refs":[ref],
            "source_excerpts":[quote] if quote else []},
            platform+" 研究阶段成果归档",dedup=dedup)
    return {"idea_id":iid,"source_id":sid,"status":"已入库","local_url":"http://127.0.0.1:8767/idea?id="+iid}

def main():
    try:
        raw=sys.stdin.read(40_001)
        if len(raw)>40_000: raise ValueError("内容超过单次归档上限")
        args=json.loads(raw)
        if not isinstance(args,dict): raise ValueError("需要 JSON 对象")
        with connect() as db:
            saved=capture_progress(db,args) if "--progress" in sys.argv[1:] else capture(db,args)
        print(dump(saved))
    except (TypeError,ValueError) as exc:
        print(str(exc),file=sys.stderr)
        return 2
    return 0
if __name__=="__main__": raise SystemExit(main())
