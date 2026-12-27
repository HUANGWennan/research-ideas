"""Read-only Research Radar presentation; intake records are not trusted markup."""
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import urlencode, urlsplit
import json
import re

MAX_BYTES=8 * 1024 * 1024
DEFAULT_DIRECTIONS=3
HREF_CONTROLS=re.compile(r"[\x00-\x20\x7f\\]")
STATUS={
    "待分诊": ("待分诊", "原始记录尚待判断是否构成可检验问题。"),
    "待对照": ("待对照", "问题已纳入候选，还未和足够接近的研究对照。"),
    "局部对照": ("局部对照", "已找到可比资料，但覆盖、正文或对应结论仍不完整。"),
    "已有直接覆盖": ("已有直接覆盖", "目前已找到直接覆盖的研究，先厘清已有答案，不重复主张。"),
    "可推进": ("可推进", "问题、现有证据和下一步足够明确，可以开展验证；不代表已经确认原创。"),
    "搁置": ("搁置", "关键前提、证据或可检验性不足，暂不推进。"),
}
PIPELINE_LABELS={"reviewed":"已初筛","provisional":"暂列候选","excluded":"未纳入","duplicate":"重复合并"}

def esc(value):
    return escape("" if value is None else str(value),quote=True)

def text(value):
    if isinstance(value,str): return value
    if isinstance(value,(int,float)) and not isinstance(value,bool): return str(value)
    if isinstance(value,list): return "；".join(str(x) for x in value if isinstance(x,str))
    return ""

def field(record,*keys):
    for key in keys:
        v=record.get(key)
        if v is not None and v != "":
            return v
    return ""

def safe_href(value):
    if not isinstance(value,str) or not value or len(value)>2500 or HREF_CONTROLS.search(value): return ""
    try: u=urlsplit(value)
    except ValueError: return ""
    if u.scheme=="https" and u.hostname and not u.username and not u.password:
        return value
    if u.scheme=="zotero" and u.netloc in ("select","open-pdf") and re.fullmatch(r"/(?:library|groups/\d+)/(?:items|collections)/[A-Z0-9]{8}",u.path):
        return value
    if not u.scheme and not u.netloc and value.startswith("/") and not value.startswith("//") and u.path in ("/","/source","/idea","/search","/reviews","/topics","/radar","/overview"):
        return value
    return ""

def references(value):
    if not isinstance(value,list): value=[value]
    result=[]
    for ref in value:
        if isinstance(ref,str):
            ref={"url":ref} if safe_href(ref) else {"title":ref}
        if not isinstance(ref,dict): continue
        title=text(field(ref,"title","label","name"))
        target=safe_href(field(ref,"url","link","href","locator","source_url","source_link"))
        sid=field(ref,"source_id","sid")
        if not target and isinstance(sid,str) and re.fullmatch(r"[A-Za-z0-9_:.\-]{1,180}",sid):
            q={"id":sid}
            p=field(ref,"passage_id","pid")
            if str(p).isdigit(): q["p"]=str(p)
            target="/source?"+urlencode(q)
        if target:
            result.append(f'<a href="{esc(target)}" rel="noopener noreferrer"{" target=_blank" if target.startswith("https:") else ""}>{esc(title or "查看原文")}</a>')
        elif title: result.append(esc(title))
    return " · ".join(result)

def load(state):
    path=Path(state)/"research-radar.json"
    if not path.is_file(): return None
    try:
        with open(path, "rb") as source: raw=source.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES: return None
        payload=json.loads(raw)
        return payload if isinstance(payload,dict) else None
    except (OSError,UnicodeError,ValueError):
        return None

def select(name, caption, choices, selected):
    opt=['<option value="">全部</option>']
    for key,label in choices:
        opt.append(f'<option value="{esc(key)}"{" selected" if selected==key else ""}>{esc(label)}</option>')
    return f'<label><span>{esc(caption)}</span><select name="{esc(name)}">{"".join(opt)}</select></label>'

def details(label,value):
    return f'<dt>{esc(label)}</dt><dd>{esc(text(value))}</dd>' if text(value) else ""

def anchor_for(record):
    rid=text(record.get("id"))
    return f' id="radar-{esc(rid)}"' if re.fullmatch(r"[a-zA-Z0-9_-]{1,96}",rid) else ""

def supporting_rows(record):
    return (details("命题与文献的区别",field(record,"claim_delta"))+
            details("算例、设定或限制",field(record,"boundary"))+
            details("待检验的设计",field(record,"proposed_test","ai_test","test","validation"))+
            details("检索范围",field(record,"search_scope","coverage","literature_coverage"))+
            details("核对日期",field(record,"compared_at")))

def record_html(record,status,project):
    title=text(field(record,"title","hypothesis","direction","question")) or "未命名候选"
    hypothesis=text(field(record,"hypothesis","direction","question"))
    quote=field(record,"user_quote","quote","origin","original_quote")
    if isinstance(quote,dict):
        quote_html=references([quote,*([record["source"]] if "source" in record else [])])
        quote=text(field(quote,"text","quote","excerpt","verbatim"))
    else:
        quote_html=references(field(record,"user_source","quote_source","source","source_ref","user_refs","quote_url","source_url"))
    original=(f'<blockquote>{esc(quote)}</blockquote>'+f'<p>{quote_html or "原话位置待补"}</p>') if quote else f'<p class="muted">未记录可核对的用户原话。 {quote_html}</p>'
    near=field(record,"comparison","nearest_evidence","evidence","nearest_established")
    if not isinstance(near,list): near=[near]
    evidence=[]
    for ev in near:
        if isinstance(ev,dict):
            citation=references(field(ev,"sources","source","reference","refs") or ev)
            finding=text(field(ev,"summary","finding","text","statement","title"))
            coverage=text(field(ev,"coverage","scope","sample"))
            if finding or citation or coverage:
                evidence.append(f'<li>{esc(finding)}'+(f' <span class="muted">覆盖：{esc(coverage)}</span>' if coverage else "")+(f'<br>{citation}' if citation else "")+'</li>')
        elif text(ev): evidence.append(f'<li>{esc(text(ev))}</li>')
    origin=text(field(record,"source_kind"))
    author=f'<p class="muted">{esc(origin)}</p>' if origin else ""
    normalized=references(record.get("note_sources",[]))
    scholarly=text(record.get("research_note"))
    source_label="用户原话与来源" if quote else "来源与文献"
    sourcelist="<ul>"+"".join(evidence)+"</ul>" if evidence else ""
    supporting=(f'<h4>{source_label}</h4>{original if quote else ""}'
        + (f'<h4>所核文献</h4>{sourcelist}' if sourcelist else "")
        +f'<dl>{supporting_rows(record)}</dl>')
    if scholarly:
        lead=text(record.get("one_sentence"))
        illustration=text(record.get("example_summary"))
        body=f'<div class="prose" data-markdown>{esc(scholarly)}</div>'
        if lead:
            body=(f'<p class="radar-brief" data-radar-result>{esc(lead)}</p>'
                  +(f'<div class="prose" data-markdown data-radar-example>{esc(illustration)}</div>' if illustration else "")
                  +'<details class="radar-evidence" data-radar-derivation><summary>看公式和推导</summary>'+body+'</details>')
        return (f'<article class="item radar-card research-note"{anchor_for(record)}><div class="radar-card-meta">{esc(project)}</div>'
                f'<h2>{esc(title)}</h2>'+body
                +'<details class="radar-evidence"><summary>原话、文献和算例参数</summary>'+author
                +(f'<p>原文：{normalized}</p>' if normalized else "")+supporting+'</details></article>')
    state_label=STATUS.get(status,(status,""))[0]
    statement=field(record,"research_abstract","claim_delta")
    action=field(record,"next_action","next_step","next_steps")
    return (f'<article class="item radar-card"{anchor_for(record)}><div class="radar-card-meta">{esc(project)} · {esc(state_label)}</div>'
            f'<h3>{esc(title)}</h3>{author}'+(f'<p>{esc(text(statement))}</p>' if text(statement) else "")
            +(f'<p>{esc(text(action))}</p>' if text(action) else "")
            +'<details class="radar-evidence"><summary>原话与依据</summary>'+supporting+'</details></article>')

def concise(value, limit=230):
    value=" ".join(text(value).split())
    return value if len(value)<=limit else value[:limit-1].rstrip()+"…"

def direction_row(label,value,fallback=""):
    shown=concise(value) or fallback
    if not shown: return ""
    return f'<dt>{esc(label)}</dt><dd>{esc(shown)}</dd>'

def direction_card(record,status,project):
    provided=record.get("direction")
    if not isinstance(provided,dict): provided={}
    title=concise(record.get("title"),110) or "未命名方向"
    question=provided.get("question") or field(record,"research_question","hypothesis") or title
    prior=provided.get("prior") or field(record,"claim_delta")
    trial=provided.get("trial") or field(record,"one_sentence","preliminary_result")
    decision=provided.get("decision") or field(record,"next_action","next_step")
    level=concise(provided.get("evidence_level"),105)
    line=direction_row("问题",question)+direction_row("我的思路与已有研究",prior,"尚待厘清")         +direction_row("初步核验",trial,"尚未记录可核验结果")         +direction_row("下一步",decision,"先补齐证据，再判断是否推进")
    safe_record=dict(record)
    safe_record.pop("id",None) # only the outer card owns the deep-link fragment
    return (f'<article class="item workbench-direction"{anchor_for(record)}>'
            f'<p class="radar-card-meta">{esc(project)}'+(f' · {esc(level)}' if level else "")+'</p>'
            f'<h3>{esc(title)}</h3><dl class="radar-action">{line}</dl>'
            '<details class="radar-evidence"><summary>展开来源、算例与推导</summary>'
            +record_html(safe_record,status,project)+'</details></article>')

def coverage_details(payload):
    coverage=payload.get("coverage")
    if not isinstance(coverage,dict): return ""
    labels={"indexed":"冻结存量索引","readable":"其中：有可读正文","metadata_only":"其中：仅元数据","missing":"另计：当前缺失或读取失败"}
    shown=[]
    for key,label in labels.items():
        value=coverage.get(key)
        if isinstance(value,int) and not isinstance(value,bool) and value>=0:
            shown.append(f'<dt>{label}</dt><dd>{value:,}</dd>')
    statistics=payload.get("corpus_process")
    if isinstance(statistics,dict):
        for key,label in (("unique_evidence_sampled","机器初筛的代表段落"),("groups_with_packets","待分批核查的主题")):
            value=statistics.get(key)
            if isinstance(value,int) and not isinstance(value,bool) and value>=0:
                shown.append(f'<dt>{label}</dt><dd>{value:,}</dd>')
    if not shown: return ""
    at=concise(coverage.get("counted_at"),80)
    when=f'（{esc(at)}）' if at else ''
    return ('<details class="radar-administration"><summary>资料覆盖'+when+'</summary>'
            '<p class="muted">前两类正文与元数据使用冻结存量口径；当前缺失／失败另计，不与冻结数相加。机器初筛不代表已读全文或确认研究价值。</p><dl class="radar-action">'
            +''.join(shown)+'</dl></details>')

def radar_page(state,args):
    payload=load(state)
    if payload is None:
        return ('<section class="empty">暂无可读取的研究方向。'
                '可从上方“资料与工具”查看现有研究思想、资料和专题综述。</section>')
    rows=field(payload,"opportunities","cards","candidates","records")
    rows=[x for x in rows if isinstance(x,dict)] if isinstance(rows,list) else []
    inbox=args.get("inbox")=="1"
    hidden_count=sum(r.get("display") is False for r in rows)
    rows=[r for r in rows if (r.get("display") is False)==inbox]
    projects=payload.get("projects")
    names={}; scopes={}
    if isinstance(projects,dict):
        for k,v in projects.items():
            names[k]=text(field(v,"name","title","label") if isinstance(v,dict) else v) or k
    elif isinstance(projects,list):
        for v in projects:
            if isinstance(v,dict):
                k=text(field(v,"id","slug","key","name"))
                if k:
                    names[k]=text(field(v,"name","title","label")) or k
                    scope=text(v.get("scope"))
                    if scope: scopes[k]=scope
            elif isinstance(v,str): names[v]=v
    project_of=lambda row:text(field(row,"project","project_id","project_slug")) or "未指定项目"
    status_of=lambda row:text(field(row,"status","admission_status")) or "待分诊"
    statuses=Counter(status_of(r) for r in rows)
    for r in rows:
        project=project_of(r); names.setdefault(project,project)
    project=args.get("project","")
    status=args.get("status","") if inbox else ""
    actual=[r for r in rows if (not project or project==project_of(r)) and (not status or status==status_of(r))]
    reset="/?inbox=1" if inbox else "/"
    selected=select("project","研究项目",list(names.items()),project)
    if inbox:
        status_labels=[(k,STATUS.get(k,(k,""))[0]) for k in statuses]
        selected+=select("status","状态",status_labels,status)
    filt=('<form action="/" method="get" class="filters workbench-filter">'
          +('<input type="hidden" name="inbox" value="1">' if inbox else '')+selected
          +'<button type="submit" class="quiet">查看</button>'
          +(f'<a href="{reset}">清除筛选</a>' if project or status else '')+'</form>')
    scope=f'<p class="muted">项目范围：{esc(scopes[project])}</p>' if project in scopes else ""
    if inbox:
        listing=''.join(record_html(r,status_of(r),names[project_of(r)]) for r in actual)
        return ('<p><a href="/">‹ 返回研究方向</a></p><h2>候选收件箱</h2>'
                '<p class="muted">此处是未纳入主页面的候选。保留来源以便核对，但不把候选当成已核结论。</p>'
                +filt+scope+f'<p class="muted">当前 {len(actual):,} 项</p>'
                +(listing or '<section class="empty">当前没有匹配候选。</section>'))
    def is_direction(r):
        return isinstance(r.get("direction"),dict) and any(text(r["direction"].get(k)) for k in ("question","prior","trial","decision")) or bool(text(r.get("research_note")))
    directions=[r for r in actual if is_direction(r)]
    rest=[r for r in actual if not is_direction(r)]
    show_all=args.get("all")=="1"
    current=directions if show_all else directions[:DEFAULT_DIRECTIONS]
    more=""
    if len(directions)>DEFAULT_DIRECTIONS:
        params={"project":project} if project else {}
        if not show_all: params["all"]="1"
        href="/"+("?"+urlencode(params) if params else "")
        more=f'<p><a href="{esc(href)}">'+("仅显示前三项" if show_all else f"查看全部 {len(directions):,} 个研究方向")+'</a></p>'
    listing=''.join(direction_card(r,status_of(r),names[project_of(r)]) for r in current)
    later=""
    if rest:
        later=('<details class="radar-administration"><summary>其他核对材料与待检验设计</summary>'
               +''.join(record_html(r,status_of(r),names[project_of(r)]) for r in rest)+'</details>')
    return ('<div class="workbench-controls">'+filt+f'<a href="/?inbox=1">候选收件箱{f" · {hidden_count:,}" if hidden_count else ""}</a></div>'
            +scope+'<section class="workbench-directions" aria-label="研究方向">'
            +(listing or '<section class="empty">本范围暂没有已整理的研究方向。</section>')
            +more+'</section>'+later+coverage_details(payload))
