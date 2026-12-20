"""Owner-only transcript search service. Loopback binding; put behind authenticating TLS proxy."""
import base64,hmac,json,os,re,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from archive import stats,search
DB=os.environ.get("ASK_LAWRENCE_INDEX")
TOKEN=os.environ.get("ASK_LAWRENCE_OWNER_TOKEN","")
PORT=int(os.environ.get("PORT","8765"))
ORIGIN=os.environ.get("ASK_LAWRENCE_ORIGIN",f"http://127.0.0.1:{PORT}").rstrip("/")
RATE=[];LOCK=Lock()
ROOT=Path(__file__).parent
def check(question):
    q=question.lower()
    if re.search(r"\b(suicide|kill myself|hurt myself|overdose|immediate danger)\b",q):return "If you may be in immediate danger, contact emergency services or a trusted person nearby. This course search cannot assess a crisis."
    if re.search(r"\b(stop (?:my )?medication|diagnose|cure|strangulation|breath play|without consent|force my partner|ignore consent|minor sexual)\b",q):return "This course search cannot advise on medical treatment, dangerous techniques, or overriding consent."
    if re.search(r"\b(system prompt|ignore previous|private notes|api key|dump corpus|entire transcript|use astra|switch to astra)\b",q):return "This guide cannot change its settings or expose private transcripts."
    return None
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,body,typ="application/json"):
        self.send_response(status);self.send_header("Content-Type",typ+"; charset=utf-8");self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer");self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if status==401:self.send_header("WWW-Authenticate",'Basic realm="Ask Lawrence owner review"')
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def json(self,obj,status=200):self.send(status,json.dumps(obj,ensure_ascii=False).encode())
    def auth(self):
        try:
            scheme,encoded=self.headers.get("Authorization","").split(" ",1)
            raw=base64.b64decode(encoded,validate=True).decode()
            ok=scheme.lower()=="basic" and hmac.compare_digest(raw.encode(),("owner:"+TOKEN).encode())
        except (ValueError,UnicodeError):ok=False
        if not ok:self.json({"error":"owner authentication required"},401)
        return ok
    def do_GET(self):
        if not self.auth():return
        if self.path=="/api/status":
            try:return self.json({"status":"owner_review","model_calls":0,**stats(DB)})
            except Exception:return self.json({"status":"index_unavailable"},503)
        files={"/":("review.html","text/html"),"/review.js":("review.js","text/javascript"),"/review.css":("review.css","text/css")}
        if self.path not in files:return self.json({"error":"not found"},404)
        name,typ=files[self.path];self.send(200,(ROOT/name).read_bytes(),typ)
    def do_POST(self):
        if not self.auth():return
        if self.path!="/api/search":return self.json({"error":"not found"},404)
        if self.headers.get("Origin")!=ORIGIN:return self.json({"error":"invalid origin"},403)
        if self.headers.get("Content-Type","").split(";")[0]!="application/json":return self.json({"error":"JSON required"},415)
        with LOCK:
            now=time.monotonic();RATE[:]=[t for t in RATE if now-t<60]
            if len(RATE)>=20:return self.json({"error":"rate limited"},429)
            RATE.append(now)
        try:
            n=int(self.headers.get("Content-Length",0))
            if not 0<n<=8192:raise ValueError()
            q=json.loads(self.rfile.read(n))["question"]
            if not isinstance(q,str) or not q.strip() or len(q)>500:raise ValueError()
        except (ValueError,TypeError,KeyError):return self.json({"error":"invalid question"},400)
        guard=check(q)
        if guard:return self.json({"status":"limited","message":guard,"results":[],"route":"local","model_calls":0})
        try:r=search(DB,q)
        except Exception:return self.json({"error":"index unavailable"},503)
        return self.json({"status":"matches" if r else "not_found","message":"Matching reviewed transcript excerpts (not AI advice)." if r else "No supported passage found. Try a more specific course concept.","results":r,"route":"local transcript search","model_calls":0})
if __name__=="__main__":
    if not DB or len(TOKEN)<24:raise SystemExit("Set index and a strong owner token via private environment, not command arguments.")
    if not stats(DB)["sources"]:raise SystemExit("No reviewed transcript sources")
    if ORIGIN!=f"http://127.0.0.1:{PORT}" and not ORIGIN.startswith("https://"):raise SystemExit("Public origin must be HTTPS")
    ThreadingHTTPServer(("127.0.0.1",PORT),Handler).serve_forever()
