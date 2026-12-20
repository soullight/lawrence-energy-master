"""Read-only transcript intake and local FTS5 retrieval; owner-reviewed manifest only."""
import argparse, hashlib, json, os, re, sqlite3, tempfile
from pathlib import Path

FORMATS={".txt",".md",".srt",".vtt"}
LIMIT=8*1024*1024
STOP=set("a an are as at be by can could did do does for from had has have how i in is it me my of on or our please should that the their them then this to was what when where which who why will with would you your".split())
def digest(p):
    if p.stat().st_size>LIMIT: raise ValueError("file exceeds size limit")
    return hashlib.sha256(p.read_bytes()).hexdigest()
def resolved(root, name):
    root=Path(root).resolve(); p=(root/name).resolve(strict=True)
    if not p.is_relative_to(root) or not p.is_file() or p.suffix.lower() not in FORMATS: raise ValueError("invalid source")
    return p
def discover(root):
    root=Path(root).resolve(strict=True); out=[]
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.is_file() or p.suffix.lower() not in FORMATS: continue
        try:
            r=resolved(root,str(p.relative_to(root)))
            out.append({"path":str(r.relative_to(root)),"sha256":digest(r),"course":"","lesson":"","speaker":"unverified","owner_reviewed":False,"rights_cleared":False,"access":"quarantine"})
        except (OSError,ValueError): continue
    return out
def chunks(text):
    # Preserve exact line ranges for text, Markdown and timestamped caption files.
    lines=text.splitlines(); start=0; buf=[]; size=0
    for i,line in enumerate(lines):
        if size+len(line)>1300 and buf:
            yield start+1,i,"\n".join(buf); start=i;buf=[];size=0
        if not buf:start=i
        buf.append(line);size+=len(line)+1
    if buf:yield start+1,len(lines),"\n".join(buf)
def build(root, manifest, destination):
    """Atomic replacement; invalid or changed approved entries fail entire build."""
    rows=json.loads(Path(manifest).read_text())
    if not isinstance(rows,list):raise ValueError("manifest must be a list")
    dest=Path(destination).resolve()
    if dest.is_relative_to(Path(root).resolve()):raise ValueError("index must be outside source tree")
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".ask-index-",dir=dest.parent);os.close(fd)
    sources=0; count=0; used=set()
    try:
        with sqlite3.connect(temp) as db:
            db.execute("CREATE TABLE source (id TEXT PRIMARY KEY, course TEXT NOT NULL, lesson TEXT NOT NULL, digest TEXT NOT NULL)")
            db.execute("CREATE VIRTUAL TABLE passage USING fts5(id UNINDEXED, course, lesson, first UNINDEXED, last UNINDEXED, body, tokenize='unicode61')")
            for row in rows:
                if row.get("owner_reviewed") is not True or row.get("rights_cleared") is not True or row.get("speaker")!="Lawrence Lanoff" or row.get("access")!="owner_preview":continue
                if not row.get("course") or not row.get("lesson"):raise ValueError("missing course/lesson")
                p=resolved(root,row["path"])
                if p in used:raise ValueError("duplicate approved source")
                used.add(p)
                if p.stat().st_size>LIMIT:raise ValueError("source too large")
                raw=p.read_bytes(); h=hashlib.sha256(raw).hexdigest()
                if h!=row["sha256"]:raise ValueError("reviewed source changed; re-review required")
                sid=hashlib.sha256((row["path"]+"\0"+h).encode()).hexdigest()[:20]
                db.execute("INSERT INTO source VALUES(?,?,?,?)",(sid,row["course"],row["lesson"],h));sources+=1
                for a,b,body in chunks(raw.decode("utf-8-sig")):
                    if not body.strip():continue
                    db.execute("INSERT INTO passage VALUES(?,?,?,?,?,?)",(sid,row["course"],row["lesson"],a,b,body));count+=1
        if not sources or not count:raise ValueError("no reviewed sources/passages; no index published")
        os.chmod(temp,0o600);os.replace(temp,dest)
        return {"sources":sources,"passages":count}
    finally:
        if os.path.exists(temp):os.unlink(temp)
def ro(db):return sqlite3.connect(Path(db).resolve().as_uri()+"?mode=ro",uri=True)
def stats(db):
    with ro(db) as c:return {"sources":c.execute("SELECT COUNT(*) FROM source").fetchone()[0],"courses":c.execute("SELECT COUNT(DISTINCT course) FROM source").fetchone()[0]}
def search(db, question):
    words=list(dict.fromkeys(w for w in re.findall(r"[a-z0-9]{3,}",question.lower()) if w not in STOP))[:12]
    if not words:return []
    expression=" OR ".join('"'+w+'"' for w in words)
    with ro(db) as c:
        rows=c.execute("SELECT id,course,lesson,first,last,body FROM passage WHERE passage MATCH ? ORDER BY bm25(passage) LIMIT 8",(expression,)).fetchall()
    results=[]
    for sid,course,lesson,a,b,body in rows:
        if not any(re.search(r"\b"+re.escape(w)+r"\b",body,re.I) for w in words):continue
        hit=next((line for line in body.splitlines() if any(re.search(r"\b"+re.escape(w)+r"\b",line,re.I) for w in words)),body)
        match=re.search(r"\b(?:"+"|".join(map(re.escape,words))+r")\b",hit,re.I)
        offset=max(0,match.start()-140) if match else 0
        # Only bounded excerpts. Never pass the entire transcript to a client or model.
        results.append({"source_id":sid,"course":course,"lesson":lesson,"line_start":a,"line_end":b,"excerpt":hit[offset:offset+360]})
        if len(results)==3:break
    return results
if __name__=="__main__":
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest="command",required=True)
    d=sub.add_parser("discover");d.add_argument("root");d.add_argument("manifest")
    b=sub.add_parser("build");b.add_argument("root");b.add_argument("manifest");b.add_argument("database")
    args=ap.parse_args()
    if args.command=="discover":
        # Exclusive create prevents accidental loss of reviewed manifest.
        fd=os.open(args.manifest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:json.dump(discover(args.root),f,indent=2)
        print("Candidate inventory created; entries quarantined until reviewed.")
    else:print(json.dumps(build(args.root,args.manifest,args.database)))
