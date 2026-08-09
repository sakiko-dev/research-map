
from flask import Flask, render_template, request, jsonify, send_file
from pathlib import Path
import sqlite3, json, re, math, os, urllib.parse, urllib.request
from collections import Counter, defaultdict
from pypdf import PdfReader


app = Flask(__name__)
OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
ROOT = Path(__file__).parent
DB_PATH = ROOT / "research_map.db"
UPLOAD_DIR = ROOT / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

STOPWORDS = set("""
the a an and or of to in for on with by from as at is are was were be been being this that these those
we our they their it its can may might using use used study studies result results method methods
について により における ため 及び および また その この こと もの する した して され ある いる から
""".split())

KEYWORD_GROUPS = {
    "ゼオライト": ["zeolite","clinoptilolite","mordenite","ゼオライト","クリノプチロライト","モルデナイト"],
    "土壌微生物": ["microbiome","microbial","bacteria","bacterial","fungi","fungal","16s","rrna","microorganism","微生物","微生物相","菌叢","菌相","細菌","真菌","細菌叢"],
    "植物生育": ["plant growth","biomass","yield","shoot","root","leaf","growth","plant","生育","生長","成長","植物","収量","重量","乾物重","新鮮重","根","葉","小松菜"],
    "土壌": ["soil","rhizosphere","土壌","根圏"],
    "ホルモン": ["auxin","iaa","cytokinin","gibberellin","aba","jasmon","salicylic","hormone","ホルモン"],
    "水分・保水": ["water retention","water holding","moisture","water content","保水","保水性","水分","含水率","土壌水分"],
    "pH・EC": ["ph","electrical conductivity","ec","cation exchange","cec"],
    "窒素・養分": ["nitrogen","nitrate","ammonium","phosphorus","phosphate","potassium","nutrient","窒素","硝酸","アンモニウム","リン","リン酸","カリウム","養分","栄養塩"]
}

def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with get_db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            card_type TEXT NOT NULL DEFAULT 'paper',
            summary TEXT NOT NULL DEFAULT '',
            details TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            filename TEXT NOT NULL DEFAULT '',
            x REAL NOT NULL DEFAULT 100,
            y REAL NOT NULL DEFAULT 100
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            score REAL NOT NULL DEFAULT 0
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS paper_text (
            card_id INTEGER PRIMARY KEY,
            text TEXT NOT NULL DEFAULT ''
        )""")

        # v3 AI fields (safe migration from older DB)
        cols={r["name"] for r in con.execute("PRAGMA table_info(cards)").fetchall()}
        for name in ["purpose","methods","results","conclusion","relation","ai_status","title_en","title_ja","authors","year",
                         "color","shape"]:
            if name not in cols:
                con.execute(f"ALTER TABLE cards ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")

def norm_text(s):
    return re.sub(r"\s+", " ", s or "").strip()

def extract_pdf_text(path):
    """
    pypdfで埋め込みテキストを抽出。
    日本語PDFもUnicodeテキストとして保持する。
    英語PDFは翻訳せず原文のまま保持する。
    ※画像だけのスキャンPDFはOCRなしでは読めない。
    """
    reader = PdfReader(str(path))
    chunks = []
    for page in reader.pages[:60]:
        try:
            txt = page.extract_text(extraction_mode="layout") or ""
        except TypeError:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        if txt:
            chunks.append(txt)
    return norm_text("\n".join(chunks))

def is_mostly_japanese(text):
    if not text:
        return False
    jp = len(re.findall(r"[一-龠ぁ-んァ-ヶ]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return jp > 30 and jp >= latin * 0.15

def clean_title_candidate(s):
    s=re.sub(r"\s+"," ",s or "").strip(" -|")
    return s[:300]

def extract_basic_metadata(text, filename):
    raw_lines=[x.strip() for x in (text or "").splitlines() if x.strip()]
    title=re.sub(r"\s+"," ",guess_title(text,filename)).strip()
    year=""
    m=re.search(r"\b(19|20)\d{2}\b",(text or "")[:8000])
    if m: year=m.group(0)
    authors=""
    for i,line in enumerate(raw_lines[:25]):
        if re.sub(r"\s+"," ",line).strip()==title and i+1<len(raw_lines):
            cand=re.sub(r"\s+"," ",raw_lines[i+1]).strip()
            if 3<len(cand)<220 and not re.match(r"^(abstract|summary|keywords|introduction)\b",cand,re.I): authors=cand
            break
    return title,authors,year

def looks_like_filename_title(s):
    s=(s or "").strip()
    stem=Path(s).stem.lower()
    patterns=[
        r"^plants-\d",r"^microorganisms-\d",r"^fmicb-\d",r"^fpls-\d",
        r"^pone\.\d",r"^msystems\.",r"^1-s2\.0-",r"^s\d{5,}-",r"^advpub_",
        r"^mbt\d",r"^mpp-\d"
    ]
    return any(re.search(p,stem,re.I) for p in patterns)

def guess_title(text, filename):
    """Extract a likely article title from the first page while avoiding the PDF filename."""
    lines=[re.sub(r"\s+"," ",x).strip() for x in (text or "").splitlines()]
    lines=[x for x in lines if x]
    bad=re.compile(r"^(abstract|introduction|keywords?|doi:|https?://|www\.|received|accepted|published|citation:|copyright|editor:|academic editor|article|research article)$",re.I)
    candidates=[]
    # first-page-ish region only
    for i,line in enumerate(lines[:55]):
        if len(line)<18 or len(line)>260 or bad.search(line): continue
        if looks_like_filename_title(line): continue
        low=line.lower()
        if any(x in low for x in ["volume ","issue ","issn ","creativecommons","mdpi","frontiers in","plos one"]): continue
        # Join title wrapped over up to 3 consecutive lines.
        joined=line
        for j in range(i+1,min(i+3,len(lines))):
            nxt=lines[j]
            if len(joined)<65 and 8<len(nxt)<180 and not bad.search(nxt):
                joined+=" "+nxt
            else: break
        # Prefer substantial early lines with title-like alphabetic content.
        alpha=sum(c.isalpha() for c in joined)
        score=alpha + min(len(joined),180)*0.25 - i*1.8
        if 35<=len(joined)<=300 and alpha>=20:
            candidates.append((score,joined))
    if candidates:
        return max(candidates,key=lambda x:x[0])[1]
    # Last resort: filename, clearly marked so it can be repaired later.
    return Path(filename).stem


def sentence_split(text):
    return [x.strip() for x in re.split(r'(?<=[.!?。！？])\s+', text) if len(x.strip()) > 30]

SCI_TRANSLATIONS = [
    ("soil microbial community", "土壌微生物群集"),
    ("soil microbial communities", "土壌微生物群集"),
    ("microbial community", "微生物群集"),
    ("plant growth", "植物生育"),
    ("plant growth promotion", "植物生育促進"),
    ("water retention", "保水性"),
    ("water holding capacity", "保水力"),
    ("soil moisture", "土壌水分"),
    ("soil properties", "土壌特性"),
    ("soil property", "土壌特性"),
    ("bacterial community", "細菌群集"),
    ("fungal community", "真菌群集"),
    ("rhizosphere", "根圏"),
    ("zeolite", "ゼオライト"),
    ("clinoptilolite", "クリノプチロライト"),
    ("biochar", "バイオ炭"),
    ("biomass", "バイオマス"),
    ("yield", "収量"),
    ("nitrogen", "窒素"),
    ("phosphorus", "リン"),
    ("potassium", "カリウム"),
    ("nitrate", "硝酸"),
    ("ammonium", "アンモニウム"),
    ("diversity", "多様性"),
    ("abundance", "存在量"),
    ("increase", "増加"),
    ("increased", "増加した"),
    ("decrease", "減少"),
    ("decreased", "減少した"),
    ("effect", "影響"),
    ("effects", "影響"),
]

def simple_ja_translate(sentence):
    """無料ローカル版の簡易科学日本語化。外部APIは使わない。"""
    s = re.sub(r"\s+", " ", sentence).strip()
    low = s.lower()
    # Common result constructions first.
    replacements = [
        (r"significantly increased", "有意に増加させた"),
        (r"significantly decreased", "有意に減少させた"),
        (r"was significantly increased", "は有意に増加した"),
        (r"was significantly decreased", "は有意に減少した"),
        (r"showed that", "～を示した："),
        (r"results showed", "結果は～を示した："),
        (r"the results indicate that", "結果から～が示唆された："),
        (r"we found that", "本研究では～が認められた："),
    ]
    for pat, rep in replacements:
        s = re.sub(pat, rep, s, flags=re.I)
    for en, ja in sorted(SCI_TRANSLATIONS, key=lambda x: len(x[0]), reverse=True):
        s = re.sub(r"\b"+re.escape(en)+r"\b", ja, s, flags=re.I)
    # If much English remains, label it as a local simplified rendering rather than pretend full MT.
    return s

def japanese_summary(text, groups):
    raw = summarize(text, groups)
    lines=[]
    for line in raw.splitlines():
        body=line.lstrip("・").strip()
        if is_mostly_japanese(body):
            lines.append("・"+body)
        else:
            lines.append("・"+simple_ja_translate(body))
    return "\n".join(lines)

def bilingual_title(original_title):
    if is_mostly_japanese(original_title):
        return original_title
    ja = simple_ja_translate(original_title)
    # If dictionary substitution made no meaningful Japanese, use a clear Japanese topic label.
    if not re.search(r"[一-龠ぁ-んァ-ヶ]", ja):
        return original_title + "\n【日本語】" + " / ".join(classify(original_title)[:3] or ["英語原題"])
    return original_title + "\n【日本語】" + ja

def classify(text):
    low = text.lower()
    found = []
    for group, kws in KEYWORD_GROUPS.items():
        count = sum(low.count(k.lower()) for k in kws)
        if count:
            found.append((count, group))
    found.sort(reverse=True)
    return [g for _, g in found[:5]]

def summarize(text, groups):
    sents = sentence_split(text)
    if not sents:
        return "PDFから本文を十分抽出できませんでした。"
    kws = []
    for g in groups:
        kws += KEYWORD_GROUPS.get(g, [])
    scored = []
    for i,s in enumerate(sents[:350]):
        low=s.lower()
        score = sum(low.count(k.lower()) for k in kws)
        if re.search(r"\b(result|conclusion|significant|increase|decrease|effect|showed|demonstrated)\b", low):
            score += 2
        if re.search(r"(結果|結論|有意|増加|減少|促進|抑制|影響|示した|認められ|明らか)", s):
            score += 2
        if 60 <= len(s) <= 320:
            score += 1
        scored.append((score, -i, s))
    top = [s for sc,_,s in sorted(scored, reverse=True)[:4] if sc>0]
    if not top:
        top = sents[:3]
    return "\n".join("・"+s[:280] for s in top[:4])

def tokenize(text):
    words = re.findall(r"[A-Za-z][A-Za-z\-]{2,}|[一-龠ぁ-んァ-ン]{2,}", text.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 2]

def tfidf_vectors(texts):
    docs = [Counter(tokenize(t)) for t in texts]
    n = len(docs)
    df = Counter()
    for d in docs:
        for w in d: df[w]+=1
    vecs=[]
    for d in docs:
        v={}
        for w,c in d.items():
            if df[w] > max(1, int(n*0.85)): 
                continue
            idf = math.log((n+1)/(df[w]+1))+1
            v[w]=(1+math.log(c))*idf
        norm=math.sqrt(sum(x*x for x in v.values())) or 1
        vecs.append({k:x/norm for k,x in v.items()})
    return vecs

def cosine(a,b):
    if len(a)>len(b): a,b=b,a
    return sum(v*b.get(k,0) for k,v in a.items())

def rebuild_auto_links():
    with get_db() as con:
        rows = con.execute("""
            SELECT c.id,c.title,c.summary,c.tags,COALESCE(p.text,'') AS text
            FROM cards c LEFT JOIN paper_text p ON p.card_id=c.id
            WHERE c.card_type='paper' AND p.text IS NOT NULL
            ORDER BY c.id
        """).fetchall()
        con.execute("DELETE FROM links WHERE label='AI類似'")
        if len(rows) < 2: return
        texts=[f"{r['title']} {r['summary']} {r['tags']} {r['text'][:18000]}" for r in rows]
        vecs=tfidf_vectors(texts)
        pairs=[]
        for i in range(len(rows)):
            for j in range(i+1,len(rows)):
                s=cosine(vecs[i],vecs[j])
                pairs.append((s, rows[i]["id"], rows[j]["id"]))
        pairs.sort(reverse=True)
        degree=defaultdict(int)
        for s,a,b in pairs:
            if s < 0.08: 
                continue
            if degree[a] >= 4 or degree[b] >= 4:
                continue
            con.execute("INSERT INTO links(source_id,target_id,label,score) VALUES(?,?,?,?)",(a,b,"AI類似",float(s)))
            degree[a]+=1; degree[b]+=1



DOI_RE = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b', re.I)

def clean_doi(doi):
    if not doi: return ""
    return doi.rstrip(".,;:)\\]}>").strip()

def doi_url(doi):
    doi=clean_doi(doi)
    return "https://doi.org/" + doi if doi else ""

def find_doi_in_text(text):
    # Prefer DOI occurrences from the first part of a paper where metadata normally appears.
    m=DOI_RE.search((text or "")[:25000])
    if not m:
        m=DOI_RE.search(text or "")
    return clean_doi(m.group(0)) if m else ""

def crossref_doi_by_title(title):
    """Free Crossref title lookup. Returns DOI URL only for a reasonably close title match."""
    if not title or len(title) < 8: return ""
    try:
        q=urllib.parse.urlencode({"query.title":title,"rows":3,"select":"DOI,title,URL"})
        req=urllib.request.Request(
            "https://api.crossref.org/works?"+q,
            headers={"User-Agent":"ResearchMap/3.1 (mailto:local-user@example.invalid)"}
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            data=json.load(r)
        target=re.sub(r"[^a-z0-9]+"," ",title.lower()).strip()
        target_words=set(target.split())
        best=(0,"")
        for item in data.get("message",{}).get("items",[]):
            cand=" ".join(item.get("title") or [])
            cw=set(re.sub(r"[^a-z0-9]+"," ",cand.lower()).strip().split())
            if not target_words or not cw: continue
            score=len(target_words & cw)/max(1,len(target_words | cw))
            if score>best[0] and item.get("DOI"):
                best=(score,doi_url(item["DOI"]))
        return best[1] if best[0] >= 0.55 else ""
    except Exception:
        return ""

def resolve_paper_url(text, title):
    doi=find_doi_in_text(text)
    if doi: return doi_url(doi)
    return crossref_doi_by_title(title)

def ai_available():
    """True only when a local Ollama server is reachable. No paid API is used."""
    try:
        req=urllib.request.Request("http://127.0.0.1:11434/api/tags")
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False

def extract_relevant_sections(text, max_chars=18000):
    text=text or ""
    m=re.search(r"\n\s*(references|bibliography|literature cited)\s*\n", text, re.I)
    body=text[:m.start()] if m else text
    if len(body)<=max_chars: return body
    chunks=[body[:7000]]
    used=[]
    for pat in [r"\n\s*(results(?: and discussion)?)\s*\n",r"\n\s*(discussion)\s*\n",r"\n\s*(conclusions?|summary)\s*\n",r"\n\s*(materials? and methods?|methods?)\s*\n"]:
        mm=re.search(pat,body,re.I)
        if mm and all(abs(mm.start()-u)>1500 for u in used):
            chunks.append(body[mm.start():mm.start()+3500]); used.append(mm.start())
    return "\n\n--- SECTION ---\n\n".join(chunks)[:max_chars]

def parse_json_response(raw):
    raw=(raw or "").strip()
    if not raw: raise ValueError("ローカルAIから空の応答が返りました")
    raw=re.sub(r"^```(?:json)?\s*","",raw,flags=re.I)
    raw=re.sub(r"\s*```$","",raw)
    try: return json.loads(raw)
    except Exception: pass
    a,b=raw.find("{"),raw.rfind("}")
    if a>=0 and b>a: return json.loads(raw[a:b+1])
    raise ValueError("ローカルAIのJSON形式を読み取れませんでした")

def analyze_with_ai(text, original_title):
    base_sample=extract_relevant_sections(text,14000)
    instruction="""/no_think
論文本文を本文に書かれていることだけに基づいて整理してください。推測は禁止。不明なら「不明」。
タイトルはPDFから取得してアプリ側で固定します。タイトルを生成・翻訳・変更しないでください。
思考過程は出力せず、JSONオブジェクトだけを返してください。
JSONキー: summary_ja, purpose, methods, results, conclusion, relation, tags, doi
summary_ja, purpose, methods, results, conclusion, relation は自然な日本語。
tagsは最大8個の配列。doiは本文に明記されたものだけ。不明なら空文字。
固定タイトル:
""" + original_title + "\n\n本文:\n"

    last_error=None
    # progressively shorten input if the small local model runs out of output/context room
    for attempt,limit in enumerate((14000,9000,5500)):
        sample=base_sample[:limit]
        payload=json.dumps({
            "model":OLLAMA_MODEL,
            "prompt":instruction+sample+"\n\nJSONだけを返してください。",
            "stream":False,
            "format":"json",
            "think":False,
            "options":{"temperature":0.0,"num_ctx":8192,"num_predict":1800}
        }).encode("utf-8")
        try:
            req=urllib.request.Request(OLLAMA_URL,data=payload,headers={"Content-Type":"application/json"},method="POST")
            with urllib.request.urlopen(req,timeout=900) as r:
                out=json.load(r)
            raw=(out.get("response") or "").strip()
            # Some Ollama/Qwen builds may place content in thinking despite think:false.
            if not raw:
                thinking=(out.get("thinking") or "").strip()
                a,b=thinking.find("{"),thinking.rfind("}")
                if a>=0 and b>a:
                    raw=thinking[a:b+1]
            if not raw:
                raise ValueError("ローカルAIから回答本文が返りませんでした")
            d=parse_json_response(raw)
            if not isinstance(d,dict):
                raise ValueError("ローカルAIの回答がJSONオブジェクトではありません")
            return d
        except Exception as e:
            last_error=e
    raise ValueError("ローカルAI解析に3回失敗しました: "+str(last_error))

def run_ai_for_card(cid):
    with get_db() as con:
        r=con.execute("""SELECT c.*, COALESCE(p.text,'') fulltext FROM cards c LEFT JOIN paper_text p ON p.card_id=c.id WHERE c.id=?""",(cid,)).fetchone()
    if not r: raise ValueError("カードが見つかりません")
    if not r["fulltext"]: raise ValueError("PDF本文がありません")
    if not ai_available(): raise ValueError("ローカルAI（Ollama）が起動していません")
    fixed_title=(r["title_en"] or r["title"] or "").strip()
    d=analyze_with_ai(r["fulltext"],fixed_title)
    tags=d.get("tags",[])
    if isinstance(tags,str): tags=[x.strip() for x in re.split(r"[,、]",tags) if x.strip()]
    ai_doi=clean_doi(d.get("doi",""))
    url=doi_url(ai_doi) if ai_doi else (r["url"] or resolve_paper_url(r["fulltext"],fixed_title))
    with get_db() as con:
        con.execute("""UPDATE cards SET title=?,title_en=?,title_ja='',summary=?,tags=?,purpose=?,methods=?,results=?,conclusion=?,relation=?,url=?,ai_status='ローカルAI解析済み' WHERE id=?""",
                    (fixed_title,fixed_title,d.get("summary_ja",""),", ".join(tags[:8]),d.get("purpose",""),d.get("methods",""),d.get("results",""),d.get("conclusion",""),d.get("relation",""),url,cid))
    return d

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/state")
def state():
    with get_db() as con:
        cards=[dict(r) for r in con.execute("SELECT * FROM cards ORDER BY id")]
        links=[dict(r) for r in con.execute("SELECT * FROM links ORDER BY id")]
    return jsonify({"cards":cards,"links":links})

@app.route("/api/upload_pdfs", methods=["POST"])
def upload_pdfs():
    files = request.files.getlist("files")
    results=[]
    with get_db() as con:
        for f in files:
            if not f.filename.lower().endswith(".pdf"):
                continue
            safe = re.sub(r"[^A-Za-z0-9._\-ぁ-んァ-ン一-龠 ]","_",Path(f.filename).name)
            path = UPLOAD_DIR / safe
            n=1
            while path.exists():
                path = UPLOAD_DIR / f"{Path(safe).stem}_{n}.pdf"; n+=1
            f.save(path)
            text = extract_pdf_text(path)
            original_title, authors, year = extract_basic_metadata(text, f.filename)
            groups = classify(text[:50000])
            title_en = original_title if not is_mostly_japanese(original_title) else ""
            title_ja = original_title if is_mostly_japanese(original_title) else ""
            # Never hide the original title. AI can add Japanese later.
            title = original_title
            summary = japanese_summary(text[:60000], groups)
            paper_url = resolve_paper_url(text, original_title)
            cur=con.execute("""INSERT INTO cards(title,card_type,summary,details,tags,url,filename,x,y,title_en,title_ja,authors,year)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (title,"paper",summary,"PDFから自動取り込み",", ".join(groups),paper_url,path.name,400,400,
                             title_en,title_ja,authors,year))
            cid=cur.lastrowid
            con.execute("INSERT OR REPLACE INTO paper_text(card_id,text) VALUES(?,?)",(cid,text))
            results.append({"id":cid,"filename":path.name,"title":title,"tags":groups})
    rebuild_auto_links()
    return jsonify({"ok":True,"imported":results})

@app.route("/api/auto_analyze", methods=["POST"])
def auto_analyze():
    with get_db() as con:
        rows=con.execute("""SELECT c.id,c.filename,COALESCE(p.text,'') text
                            FROM cards c LEFT JOIN paper_text p ON p.card_id=c.id
                            WHERE c.card_type='paper'""").fetchall()
        for r in rows:
            text=r["text"] or ""
            if not text and r["filename"]:
                p=UPLOAD_DIR/r["filename"]
                if p.exists():
                    text=extract_pdf_text(p)
                    con.execute("INSERT OR REPLACE INTO paper_text(card_id,text) VALUES(?,?)",(r["id"],text))
            if text:
                groups=classify(text[:50000])
                summ=japanese_summary(text[:60000],groups)
                con.execute("UPDATE cards SET summary=?,tags=? WHERE id=?",(summ,", ".join(groups),r["id"]))
    rebuild_auto_links()
    return jsonify({"ok":True})

@app.route("/api/cards/<int:cid>", methods=["PUT"])
def update_card(cid):
    d=request.get_json(force=True)
    with get_db() as con:
        cur=con.execute("SELECT * FROM cards WHERE id=?",(cid,)).fetchone()
        if not cur: return jsonify({"error":"not found"}),404
        m=dict(cur); m.update(d)
        con.execute("""UPDATE cards SET title=?,card_type=?,summary=?,details=?,tags=?,url=?,filename=?,x=?,y=? WHERE id=?""",
                    (m["title"],m["card_type"],m["summary"],m["details"],m["tags"],m["url"],m["filename"],
                     float(m["x"]),float(m["y"]),cid))
        row=con.execute("SELECT * FROM cards WHERE id=?",(cid,)).fetchone()
    return jsonify(dict(row))

@app.route("/api/cards/<int:cid>", methods=["DELETE"])
def delete_card(cid):
    with get_db() as con:
        r=con.execute("SELECT filename FROM cards WHERE id=?",(cid,)).fetchone()
        con.execute("DELETE FROM links WHERE source_id=? OR target_id=?",(cid,cid))
        con.execute("DELETE FROM paper_text WHERE card_id=?",(cid,))
        con.execute("DELETE FROM cards WHERE id=?",(cid,))
        if r and r["filename"]:
            p=UPLOAD_DIR/r["filename"]
            try: p.unlink(missing_ok=True)
            except Exception: pass
    return jsonify({"ok":True})

@app.route("/api/links/<int:lid>", methods=["DELETE"])
def del_link(lid):
    with get_db() as con: con.execute("DELETE FROM links WHERE id=?",(lid,))
    return jsonify({"ok":True})



@app.route("/api/resolve_urls", methods=["POST"])
def resolve_urls():
    updated=0
    with get_db() as con:
        rows=con.execute("""SELECT c.id,c.title,c.url,COALESCE(p.text,'') fulltext
                            FROM cards c LEFT JOIN paper_text p ON p.card_id=c.id
                            WHERE c.card_type='paper'""").fetchall()
        for r in rows:
            if r["url"]: continue
            original=r["title"].split("\n【日本語】")[0].strip()
            url=resolve_paper_url(r["fulltext"],original)
            if url:
                con.execute("UPDATE cards SET url=? WHERE id=?",(url,r["id"]))
                updated+=1
    return jsonify({"ok":True,"updated":updated})

@app.route("/api/ai_status")
def ai_status():
    return jsonify({"connected":ai_available(),"model":OLLAMA_MODEL,"local":True,"paid_api":False})

@app.route("/api/ai_analyze/<int:cid>", methods=["POST"])
def ai_analyze_one(cid):
    if not ai_available():
        return jsonify({"error":"ローカルAI（Ollama）が起動していません"}),400
    ok,msg=run_ai_for_card(cid)
    if not ok: return jsonify({"error":msg}),500
    return jsonify({"ok":True})

@app.route("/api/ai_analyze_all", methods=["POST"])
def ai_analyze_all():
    if not ai_available():
        return jsonify({"error":"ローカルAI（Ollama）が起動していません"}),400
    force=bool((request.get_json(silent=True) or {}).get("force",False))
    with get_db() as con:
        if force:
            ids=[r["id"] for r in con.execute("SELECT id FROM cards WHERE card_type='paper'")]
        else:
            ids=[r["id"] for r in con.execute("SELECT id FROM cards WHERE card_type='paper' AND COALESCE(ai_status,'')!='AI解析済み'")]
    done=[]; failed=[]
    for cid in ids:
        ok,msg=run_ai_for_card(cid)
        (done if ok else failed).append(cid if ok else {"id":cid,"error":msg[:120]})
    rebuild_auto_links()
    return jsonify({"ok":True,"done":done,"failed":failed})

@app.route("/api/export")
def export_data():
    with get_db() as con:
        cards=[dict(r) for r in con.execute("SELECT * FROM cards ORDER BY id")]
        links=[dict(r) for r in con.execute("SELECT * FROM links ORDER BY id")]
    out=ROOT/"research_map_export.json"
    out.write_text(json.dumps({"cards":cards,"links":links},ensure_ascii=False,indent=2),encoding="utf-8")
    return send_file(out,as_attachment=True,download_name="research_map_export.json")

@app.route("/api/cards/<int:cid>/fields",methods=["PUT"])
def card_fields_edit(cid):
    d=request.get_json(force=True)
    editable=["title_en","authors","year","summary","tags","purpose","methods","results","conclusion","relation"]
    with get_db() as con:
        row=con.execute("SELECT * FROM cards WHERE id=?",(cid,)).fetchone()
        if not row: return jsonify({"error":"カードが見つかりません"}),404
        vals=[]
        for k in editable:
            vals.append(d.get(k,row[k] if k in row.keys() else ""))
        # title_en is the bibliographic English original title only.
        # The visible card title (title) is edited separately and is not overwritten here.
        con.execute("""UPDATE cards SET title_en=?, authors=?, year=?, summary=?, tags=?, purpose=?, methods=?,
                       results=?, conclusion=?, relation=? WHERE id=?""",
                    (vals[0],vals[1],vals[2],vals[3],vals[4],vals[5],vals[6],vals[7],vals[8],vals[9],cid))
    return jsonify({"ok":True})

@app.route("/api/repair_titles",methods=["POST"])
def repair_titles():
    fixed=[]; skipped=[]; failed=[]
    with get_db() as con:
        rows=con.execute("SELECT id,title,title_en,filename FROM cards WHERE card_type='paper'").fetchall()
    for r in rows:
        try:
            current=(r["title_en"] or r["title"] or "").strip()
            suspicious=looks_like_filename_title(current) or current==Path(r["filename"] or "").stem
            if not suspicious:
                skipped.append(r["id"]); continue
            p=UPLOAD_DIR/(r["filename"] or "")
            if not p.exists():
                failed.append({"id":r["id"],"error":"PDFが見つかりません"}); continue
            text=extract_pdf_text(p)
            title=guess_title(text,r["filename"])
            if title and not looks_like_filename_title(title) and title!=Path(r["filename"]).stem:
                with get_db() as con:
                    con.execute("UPDATE cards SET title=?,title_en=?,title_ja='' WHERE id=?",(title,title,r["id"]))
                fixed.append({"id":r["id"],"title":title})
            else:
                failed.append({"id":r["id"],"error":"タイトルを特定できませんでした"})
        except Exception as e:
            failed.append({"id":r["id"],"error":str(e)})
    return jsonify({"fixed":fixed,"skipped":skipped,"failed":failed})


@app.route("/api/edges/<int:eid>",methods=["PUT","DELETE"])
def edge_edit(eid):
    with get_db() as con:
        if request.method=="DELETE":
            con.execute("DELETE FROM edges WHERE id=?",(eid,))
            return jsonify({"ok":True})
        d=request.get_json(force=True)
        old=con.execute("SELECT * FROM edges WHERE id=?",(eid,)).fetchone()
        if not old: return jsonify({"error":"線が見つかりません"}),404
        con.execute("UPDATE edges SET label=?,color=?,style=?,arrow=? WHERE id=?",
                    (d.get("label",old["label"] or ""),d.get("color",old["color"] or "#666666"),
                     d.get("style",old["style"] or "solid"),d.get("arrow",old["arrow"] or "end"),eid))
    return jsonify({"ok":True})


@app.route("/api/add_free_node",methods=["POST"])
def add_free_node():
    d=request.get_json(force=True)
    kind=d.get("card_type","note")
    with get_db() as con:
        cur=con.execute("""INSERT INTO cards(title,card_type,summary,details,tags,url,filename,x,y,color,shape)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (d.get("title","メモ" if kind=="note" else "図形"),kind,d.get("summary",""),
                         d.get("details",""),d.get("tags",""),"", "",d.get("x",500),d.get("y",350),
                         d.get("color","#fff1a8"),d.get("shape","sticky" if kind=="note" else "rounded")))
        cid=cur.lastrowid
    return jsonify({"id":cid})


@app.route("/api/export_render",methods=["GET"])
def export_render():
    """Export the whole map DB plus PDFs as one portable ZIP."""
    mem=io.BytesIO()
    with zipfile.ZipFile(mem,"w",zipfile.ZIP_DEFLATED) as z:
        if DB_PATH.exists():
            z.write(DB_PATH,"research_map.db")
        for p in UPLOAD_DIR.glob("*.pdf"):
            z.write(p,"uploads/"+p.name)
    mem.seek(0)
    return send_file(mem,as_attachment=True,download_name="research_map_render_data.zip",
                     mimetype="application/zip")

@app.route("/api/import_render",methods=["POST"])
def import_render():
    """Restore a portable map ZIP. Intended for the Render/viewer copy."""
    f=request.files.get("file")
    if not f: return jsonify({"error":"ZIPファイルを選択してください"}),400
    raw=io.BytesIO(f.read())
    try:
        with zipfile.ZipFile(raw) as z:
            names=z.namelist()
            if "research_map.db" not in names:
                return jsonify({"error":"research_map.db が入っていません"}),400
            # basic zip-slip protection
            if any(".." in Path(n).parts or Path(n).is_absolute() for n in names):
                return jsonify({"error":"不正なZIPです"}),400
            DB_PATH.write_bytes(z.read("research_map.db"))
            UPLOAD_DIR.mkdir(exist_ok=True)
            for n in names:
                if n.startswith("uploads/") and n.lower().endswith(".pdf"):
                    (UPLOAD_DIR/Path(n).name).write_bytes(z.read(n))
        return jsonify({"ok":True})
    except zipfile.BadZipFile:
        return jsonify({"error":"正しいResearch Map ZIPではありません"}),400

if __name__=="__main__":
    init_db()
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT","5000")),debug=False)
else:
    init_db()
