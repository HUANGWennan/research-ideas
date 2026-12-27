"""Immutable baseline + content-addressed changed blocks. No live database sync."""
import contextlib, gzip, hashlib, json, os, re, shutil, sqlite3, tempfile, time, zipfile
from pathlib import Path
BLOCK=1024*1024
HEX=re.compile(r'[0-9a-f]{64}')
DBS=['research.sqlite3']
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def dump(p,d):
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=p.parent,delete=False,suffix='.tmp') as f:
        json.dump(d,f,ensure_ascii=False,separators=(',',':'));f.flush();os.fsync(f.fileno());name=f.name
    os.replace(name,p)
def chunks(f):
    return [sha(b) for b in iter(lambda:f.read(BLOCK),b'')]
def ident(base,files):return sha(json.dumps([base,files],sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf-8'))
def safe(n):
    p=Path(n)
    if p.is_absolute() or '..' in p.parts or '\\' in n or ':' in n or not p.parts or (len(p.parts)!=1 and (len(p.parts)!=2 or p.parts[0] not in ('cache','batches'))):raise ValueError('unsafe snapshot path')
    return p
def base_files(share,local):
    m=read(share/'snapshot.json'); bp=local/'base-chunks.json'
    if bp.exists():
        b=read(bp)
        if b['base']==m['sha256']:return b
    with (share/'snapshot.zip').open('rb') as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(BLOCK),b''):h.update(b)
    if h.hexdigest()!=m['sha256']:raise ValueError('baseline hash mismatch')
    files={}
    with zipfile.ZipFile(share/'snapshot.zip') as z:
        for i in z.infolist():
            safe(i.filename)
            with z.open(i) as f:files[i.filename]=[i.file_size,chunks(f)]
    b={'base':m['sha256'],'files':files}
    dump(bp,b)
    return b
def publish_delta(root,share,local,pdf_keys,cache_keys):
    base=base_files(share,local)
    objects=share/'changed-blocks';objects.mkdir(exist_ok=True)
    files={};count=0;size=0
    for p in sorted(root.rglob('*')):
        if p.is_symlink():raise ValueError('symlink in snapshot')
        if not p.is_file():continue
        n=p.relative_to(root).as_posix();safe(n)
        old=base['files'].get(n,[0,[]])[1];new=[]
        with p.open('rb') as f:
            for ix,b in enumerate(iter(lambda:f.read(BLOCK),b'')):
                h=sha(b);new.append(h)
                if ix<len(old) and old[ix]==h:continue
                dst=objects/(h+'.gz')
                if dst.exists():continue
                packed=gzip.compress(b,compresslevel=3,mtime=0)
                with tempfile.NamedTemporaryFile(dir=objects,delete=False,suffix='.tmp') as out:out.write(packed);tmp=out.name
                os.replace(tmp,dst);count+=1;size+=len(packed)
        files[n]=[p.stat().st_size,new]
    sid=ident(base['base'],files)
    new={'format':2,'base':base['base'],'sha256':sid,'created_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'files':files,'pdf_keys':pdf_keys,'cache_keys':cache_keys,'new_blocks':count,'new_block_bytes':size}
    before=share/'incremental.json'
    if before.exists() and read(before)['sha256']==sid:return {'unchanged':True,'sha256':sid,'new_blocks':0,'new_block_bytes':0}
    dump(before,new)
    return {k:v for k,v in new.items() if k!='files'}
def hydrate(m,share,local,base_root,previous=None):
    if m['format']!=2 or not HEX.fullmatch(m['base']) or not HEX.fullmatch(m['sha256']) or ident(m['base'],m['files'])!=m['sha256']:raise ValueError('incremental manifest invalid')
    dst=local/m['sha256']
    if dst.exists():return dst
    with tempfile.TemporaryDirectory(dir=local) as temp:
        dest=Path(temp)/'content';dest.mkdir()
        for n,(size,hs) in m['files'].items():
            p=safe(n)
            if not isinstance(size,int) or size<0 or len(hs)!=(size+BLOCK-1)//BLOCK or any(not HEX.fullmatch(h) for h in hs):raise ValueError('invalid block list')
            out=dest/p;out.parent.mkdir(parents=True,exist_ok=True)
            candidates=[r/p for r in (previous,base_root) if r is not None and (r/p).is_file()]
            matched=False
            for c in candidates:
                if c.stat().st_size==size:
                    with c.open('rb') as f:equal=chunks(f)==hs
                    if equal:
                        try:os.link(c,out)
                        except OSError:shutil.copyfile(c,out)
                        matched=True;break
            if matched:continue
            with contextlib.ExitStack() as stack, out.open('wb') as g:
                fs=[stack.enter_context(c.open('rb')) for c in candidates]
                for ix,h in enumerate(hs):
                    for f in fs:
                        f.seek(ix*BLOCK);b=f.read(BLOCK)
                        if sha(b)==h:break
                    else:
                        with gzip.open(share/'changed-blocks'/(h+'.gz'),'rb') as f:b=f.read(BLOCK+1)
                        if sha(b)!=h:raise ValueError('corrupt or unavailable block '+h)
                    if len(b)!=min(BLOCK,size-ix*BLOCK):raise ValueError('block length')
                    g.write(b)
        for n in DBS:
            with contextlib.closing(sqlite3.connect((dest/n).as_uri()+'?mode=ro&immutable=1',uri=True)) as c:
                if c.execute('pragma quick_check').fetchone()[0]!='ok':raise ValueError('database integrity '+n)
        os.replace(dest,dst)
    return dst
