from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path
import fitz, docx, uuid, re, json, os, urllib.request, urllib.error

BASE = Path(__file__).parent
DATA = Path("/tmp/law-ai-data")
DATA.mkdir(exist_ok=True)
app = FastAPI(title="LAW AI")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

# In-memory index for this starter. Uploaded originals remain in ./data.
documents = {}

def extract_file(path: Path, filename: str):
    ext = path.suffix.lower()
    pages = []
    if ext == ".pdf":
        pdf = fitz.open(path)
        pages = [(i + 1, page.get_text("text")) for i, page in enumerate(pdf)]
    elif ext == ".docx":
        d = docx.Document(path)
        pages = [(1, "\n".join(p.text for p in d.paragraphs))]
    elif ext in (".txt", ".md"):
        pages = [(1, path.read_text(encoding="utf-8", errors="ignore"))]
    else:
        raise HTTPException(400, "Поддерживаются PDF, DOCX, TXT и MD")
    return pages

def make_chunks(doc_id, filename, pages, size=1100, overlap=180):
    chunks = []
    for page_no, text in pages:
        clean = re.sub(r"\s+", " ", text).strip()
        if not clean:
            continue
        start = 0
        while start < len(clean):
            part = clean[start:start + size]
            if len(part.strip()) > 40:
                chunks.append({"doc_id": doc_id, "filename": filename, "page": page_no, "text": part})
            start += size - overlap
    return chunks

def terms(s):
    return set(re.findall(r"[а-яёa-z0-9]{2,}", s.lower()))

def retrieve(question, limit=5):
    q = terms(question)
    ranked = []
    for ch in (c for d in documents.values() for c in d["chunks"]):
        t = terms(ch["text"])
        if not t:
            continue
        overlap = len(q & t)
        # Normalize by query size and lightly reward exact phrase occurrences.
        score = overlap / max(1, len(q)) + (0.25 if question.lower() in ch["text"].lower() else 0)
        if score > 0:
            ranked.append((score, ch))
    ranked.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in ranked[:limit]]

class AskBody(BaseModel):
    question: str

@app.get("/")
def home():
    return FileResponse(BASE / "static" / "index.html")

@app.get("/api/documents")
def list_documents():
    return [{"id": k, "name": v["name"], "chunks": len(v["chunks"])} for k, v in documents.items()]

@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    added = []
    for f in files:
        ext = Path(f.filename).suffix.lower()
        if ext not in (".pdf", ".docx", ".txt", ".md"):
            continue
        doc_id = str(uuid.uuid4())[:8]
        path = DATA / f"{doc_id}_{Path(f.filename).name}"
        path.write_bytes(await f.read())
        pages = extract_file(path, f.filename)
        chunks = make_chunks(doc_id, f.filename, pages)
        documents[doc_id] = {"name": f.filename, "path": str(path), "chunks": chunks}
        added.append({"id": doc_id, "name": f.filename, "chunks": len(chunks)})
    if not added:
        raise HTTPException(400, "Не найдено файлов поддерживаемого формата")
    return {"added": added}

@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str):
    item = documents.pop(doc_id, None)
    if not item:
        raise HTTPException(404, "Документ не найден")
    try:
        Path(item["path"]).unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True}

@app.post("/api/ask")
def ask(body: AskBody):
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Введите вопрос")
    if not documents:
        raise HTTPException(400, "Сначала загрузите документ")
    sources = retrieve(question)
    if not sources:
        return {"answer": "В загруженных документах не найден подходящий фрагмент. Попробуйте переформулировать вопрос.", "sources": []}

    context = "\n\n".join(
        f"[Источник: {s['filename']}, стр. {s['page']}]\n{s['text']}" for s in sources
    )
    prompt = f"""Ты — LAW AI, помощник по анализу документов.
Отвечай кратко и только на основании контекста ниже.
Если контекст не содержит ответа, прямо скажи, что в документах это не найдено.
Не выдумывай нормы, факты, даты и номера статей.
В конце ответа не дублируй список источников — он будет показан отдельно.
Вопрос: {question}

Контекст:
{context}

Краткий ответ:"""

    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
    if api_key:
        payload = json.dumps({
            "system_instruction": {"parts": [{"text": "Ты — LAW AI. Отвечай кратко и только по контексту документов. Если ответа в контексте нет, прямо скажи об этом. Не выдумывай факты, статьи, даты и номера. Укажи, если фрагменты не дают однозначного ответа."}]},
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 700}
        }).encode()
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
            data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode())
            answer = result["candidates"][0]["content"]["parts"][0]["text"].strip()
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="ignore")[:500]
            answer = f"Ошибка Gemini API ({e.code}). Проверьте GEMINI_API_KEY и доступность модели. {detail}"
        except Exception as e:
            answer = f"Не удалось получить ответ от Gemini API: {e}"
    else:
        answer = ("ИИ ещё не подключён. Создайте ключ Gemini API в Google AI Studio "
                  "и добавьте его в Render как переменную GEMINI_API_KEY.")
    unique = []
    seen = set()
    for s in sources:
        key = (s["filename"], s["page"])
        if key not in seen:
            seen.add(key)
            unique.append({"file": s["filename"], "page": s["page"], "excerpt": s["text"][:360]})
    return {"answer": answer, "sources": unique}

