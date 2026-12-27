import json
import sqlite3
import urllib.parse
import urllib.request
import email
import uuid
import csv
import io
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
DB = ROOT / "workbench.sqlite3"
UPLOADS = ROOT / "library"
UPLOADS.mkdir(exist_ok=True)

PAPERS = [
    ("10.1093/jac/dkae001", "Carbapenem resistance in Pseudomonas aeruginosa is associated with a biofilm regulatory pathway", "Journal of Antimicrobial Chemotherapy", "铜绿假单胞菌", "耐药机制", "开放获取"),
    ("10.1016/j.cmi.2025.01.002", "Genomic epidemiology of multidrug-resistant Pseudomonas aeruginosa in intensive care units", "Clinical Microbiology and Infection", "铜绿假单胞菌", "ICU / 基因组流行病学", "开放获取"),
    ("10.1101/2024.06.12.598765", "Efflux pump regulation contributes to meropenem tolerance in Pseudomonas aeruginosa", "bioRxiv", "铜绿假单胞菌", "外排泵 / 美罗培南", "预印本"),
]

def init_db():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS papers (doi TEXT PRIMARY KEY, title TEXT, journal TEXT, organism TEXT, topic TEXT, access_status TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    con.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, doi TEXT, body TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    con.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS analyses (id INTEGER PRIMARY KEY AUTOINCREMENT, doi TEXT, status TEXT NOT NULL, summary TEXT, fields_json TEXT, model TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    con.executemany("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", [("project", "铜绿假单胞菌耐药"), ("provider", "OpenAI-compatible"), ("storage", "local"), ("full_text", "oa-and-user-pdf")])
    con.executemany("INSERT OR IGNORE INTO papers (doi,title,journal,organism,topic,access_status) VALUES (?,?,?,?,?,?)", PAPERS)
    con.commit(); con.close()

class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        query = urllib.parse.parse_qs(urlparse(self.path).query)
        if path == "/api/papers":
            con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
            data = [dict(r) for r in con.execute("SELECT * FROM papers ORDER BY created_at DESC")]; con.close()
            return self.send_json(data)
        if path == "/api/analyses":
            doi = query.get("doi", [""])[0]; con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
            rows = [dict(r) for r in con.execute("SELECT * FROM analyses WHERE doi=? ORDER BY id DESC", (doi,))]; con.close(); return self.send_json(rows)
        if path == "/api/health": return self.send_json({"ok": True, "database": str(DB.name)})
        if path == "/api/settings":
            con = sqlite3.connect(DB); data = dict(con.execute("SELECT key,value FROM settings").fetchall()); con.close(); return self.send_json(data)
        if path == "/api/export/papers.csv":
            con = sqlite3.connect(DB); rows = con.execute("SELECT doi,title,journal,organism,topic,access_status,created_at FROM papers").fetchall(); con.close(); out=io.StringIO(); w=csv.writer(out); w.writerow(["doi","title","journal","organism","topic","access_status","created_at"]); w.writerows(rows); raw=out.getvalue().encode(); self.send_response(200); self.send_header("Content-Type","text/csv; charset=utf-8"); self.send_header("Content-Disposition","attachment; filename=papers.csv"); self.send_header("Content-Length",str(len(raw))); self.end_headers(); self.wfile.write(raw); return
        if path == "/api/search":
            term = query.get("q", [""])[0].strip()
            source = query.get("source", ["pubmed"])[0]
            if not term: return self.send_json({"items": [], "message": "请输入检索词"})
            try:
                if source == "europepmc":
                    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&pageSize=10&query=" + urllib.parse.quote(term)
                    with urllib.request.urlopen(url, timeout=15) as response: raw = json.loads(response.read())
                    items = [{"doi": x.get("doi", ""), "title": x.get("title", ""), "journal": x.get("journalTitle", ""), "year": x.get("pubYear", ""), "source": "Europe PMC"} for x in raw.get("resultList", {}).get("result", [])]
                else:
                    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&retmode=json&retmax=10&term=" + urllib.parse.quote(term)
                    with urllib.request.urlopen(url, timeout=15) as response: raw = json.loads(response.read())
                    items = [{"pmid": x, "title": "PubMed result " + x, "source": "PubMed"} for x in raw.get("esearchresult", {}).get("idlist", [])]
                return self.send_json({"items": items, "source": source})
            except Exception as exc:
                return self.send_json({"items": [], "error": "文献源暂时不可用", "detail": str(exc)})
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/import-doi":
            length = int(self.headers.get("Content-Length", 0)); payload = json.loads(self.rfile.read(length) or b"{}")
            doi = payload.get("doi", "").strip()
            if not doi: return self.send_json({"ok": False, "error": "缺少 DOI"})
            con = sqlite3.connect(DB); con.execute("INSERT OR IGNORE INTO papers(doi,title,journal,organism,topic,access_status) VALUES(?,?,?,?,?,?)", (doi, doi, "待补充", "未解析", "待解析", "待核验")); con.commit(); con.close(); return self.send_json({"ok": True, "doi": doi})
        if path == "/api/ask":
            length = int(self.headers.get("Content-Length", 0)); payload=json.loads(self.rfile.read(length) or b"{}"); question=payload.get("question", "").strip()
            if not question: return self.send_json({"ok":False,"error":"请输入问题"})
            return self.send_json({"ok":True,"answer":"当前尚未配置 OpenAI 兼容模型，因此暂时不能生成回答。论文范围已锁定为本地论文库。","citations":[],"status":"needs_provider_config"})
        if path == "/api/upload":
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in content_type: return self.send_json({"ok": False, "error": "需要 multipart/form-data"})
            length = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(length)
            message = email.message_from_bytes((f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n").encode() + body)
            saved = []
            for part in message.walk():
                filename = part.get_filename()
                if filename and filename.lower().endswith(".pdf"):
                    safe = Path(filename).name
                    target = UPLOADS / f"{uuid.uuid4().hex[:8]}-{safe}"
                    target.write_bytes(part.get_payload(decode=True) or b"")
                    saved.append(str(target.relative_to(ROOT)))
                    con = sqlite3.connect(DB); con.execute("INSERT INTO analyses(doi,status,summary,model) VALUES(?,?,?,?)", ("local:"+target.name, "待解析", "已导入 PDF，等待文本解析和图表提取", "未运行")); con.commit(); con.close()
            return self.send_json({"ok": bool(saved), "files": saved, "message": "已导入，等待解析" if saved else "未找到 PDF 文件"})
        if path != "/api/notes": self.send_error(404); return
        length = int(self.headers.get("Content-Length", 0)); payload = json.loads(self.rfile.read(length) or b"{}")
        con = sqlite3.connect(DB); con.execute("INSERT INTO notes(doi,body) VALUES(?,?)", (payload.get("doi"), payload.get("body", ""))); con.commit(); con.close()
        self.send_json({"ok": True})

    def send_json(self, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

if __name__ == "__main__":
    init_db(); print("微生物研究工作台: http://127.0.0.1:8765/outputs/index.html")
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
