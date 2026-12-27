"""Original user captures and provenance-separated Dot follow-ups."""
import json
import re
import sys
from html import escape
from urllib.parse import urlencode
from db import connect, dump, idea_get, idea_save, now

KEY=re.compile(r"^[a-zA-Z0-9_-]{16,80}$")
FIELDS={"question":"研究问题","expansion":"怎么展开","check":"已做的核验或目前不能核验的原因","next_step":"下一步","limits":"结论边界"}

def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS quick_capture (
         idea_id TEXT PRIMARY KEY REFERENCES ideas(id) ON DELETE CASCADE,
         original TEXT NOT NULL, submitted TEXT NOT NULL,
         analysis TEXT, processed TEXT)""")

def record(db,raw,nonce):
    raw=raw.strip()
    if not 1<=len(raw)<=12000 or not KEY.fullmatch(nonce):
        raise ValueError("请输入 1 至 12,000 字；如果凭证过期，请刷新。")
    setup(db)
    title=re.sub(r"\s+"," ",raw).strip()
    if len(title)>68:
        title=title[:67]+"…"
    iid=idea_save(db,{"title":title,"full_content":raw,"source_refs":["Ideas · 用户手动随手记录"],
        "source_excerpts":[raw],"author_type":"用户明确提出","idea_type":"未解决问题",
        "research_status":"初步灵感"},"Ideas 快速录入，保留原话",dedup="ideas-quick:"+nonce)
    db.execute("INSERT OR IGNORE INTO quick_capture (idea_id,original,submitted) VALUES (?,?,?)",(iid,raw,now()))
    return iid

def finish(db,iid,data):
    if not isinstance(data,dict):raise ValueError("JSON must be an object")
    out={}
    for k in FIELDS:
        v=data.get(k,"")
        if not isinstance(v,str) or len(v)>9000 or not v.strip():raise ValueError("Missing or invalid field: "+k)
        out[k]=v.strip()
    sources=data.get("sources",[])
    if not isinstance(sources,list) or len(sources)>16 or any(not isinstance(s,str) or not s.strip() or len(s)>1000 for s in sources):
        raise ValueError("Invalid sources")
    out["sources"]=[s.strip() for s in sources]
    setup(db)
    return db.execute("UPDATE quick_capture SET analysis=?, processed=? WHERE idea_id=? AND analysis IS NULL",
                      (dump(out),now(),iid)).rowcount==1

def esc(s):return escape(s,quote=True)
def link(iid):return "/idea?"+urlencode({"id":iid})

def capture_panel(db,guard,nonce,saved=""):
    setup(db)
    rows=db.execute("SELECT * FROM quick_capture ORDER BY submitted DESC,rowid DESC LIMIT 12").fetchall()
    notice=""
    if saved and db.execute("SELECT 1 FROM quick_capture WHERE idea_id=?",(saved,)).fetchone():
        notice=f'<p class="notice" role="status">原话已保存，已加入 AI 整理队列。<a href="{esc(link(saved))}">查看这条记录</a></p>'
    recent=""
    if rows:
        recent='<details><summary>最近记录与 AI 进度</summary><ul>'+''.join(
            f'<li><a href="{esc(link(r["idea_id"]))}">{esc(idea_get(db,r["idea_id"])["title"])}</a> <small>· {"已整理" if r["analysis"] else "待 AI 整理"}</small></li>' for r in rows
        )+'</ul></details>'
    return ('<section id="quick-capture" class="ideas-capture">'+notice+
        '<details><summary class="capture-button">＋ 记个研究想法</summary>'
        '<form method="post" action="/idea/quick">'+guard+
        f'<input type="hidden" name="nonce" value="{esc(nonce)}">'
        '<label for="capture-text">写下一个问题或一个还没想完的思路</label>'
        '<textarea id="capture-text" name="text" placeholder="直接写，标题和分类不用填。" rows="4" maxlength="12000" required></textarea>'
        '<button type="submit">保存并交给 AI</button>'
        '<small>原话先保存。Dot 会整理可研究的问题、能做的检验和下一步，单独标注 AI 的判断。</small></form></details>'+recent+'</section>')

def review_panel(db,iid):
    setup(db)
    row=db.execute("SELECT analysis,processed FROM quick_capture WHERE idea_id=?",(iid,)).fetchone()
    if not row:return ""
    if not row["analysis"]:
        return '<section class="ideas-capture"><h2>AI 研究整理</h2><p>原话已收录，待 Dot 处理。</p></section>'
    d=json.loads(row["analysis"])
    parts=''.join(f'<dt>{label}</dt><dd data-markdown>{esc(d[k])}</dd>' for k,label in FIELDS.items())
    citations=('<h3>核对过的出处</h3><ul>'+''.join(f'<li data-markdown>{esc(s)}</li>' for s in d["sources"])+'</ul>') if d["sources"] else ''
    return '<section class="ideas-capture"><h2>AI 研究整理</h2><p class="muted">以下是 Dot 的分析，不是你的原话。</p><dl>'+parts+'</dl>'+citations+'</section>'

def main():
    action=sys.argv[1]
    with connect() as db:
        if action=="list":
            setup(db)
            rows=db.execute("SELECT idea_id,original,submitted FROM quick_capture WHERE analysis IS NULL ORDER BY submitted LIMIT 12").fetchall()
            print(dump([dict(r) for r in rows]))
        elif action=="finish":
            print(dump({"written":finish(db,sys.argv[2],json.load(sys.stdin))}))
        elif action=="status":
            setup(db)
            row=db.execute("SELECT idea_id,processed FROM quick_capture WHERE idea_id=?",(sys.argv[2],)).fetchone()
            print(dump(dict(row) if row else None))
        else: raise ValueError("Use list, finish, or status")
if __name__=="__main__":main()
