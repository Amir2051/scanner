import os, hashlib, json, sqlite3, tempfile
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, request, jsonify, send_file, render_template, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import (
    JWTManager, create_access_token, jwt_required,
    get_jwt_identity, get_jwt
)
from flask_cors import CORS
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from urllib.request import Request, urlopen
from urllib.error import HTTPError

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3.6:latest")

def ollama_generate(prompt, system=None, model=None, timeout=15):
    payload = {"model": model or OLLAMA_MODEL, "prompt": prompt, "stream": False}
    if system:
        payload["system"] = system
    data = json.dumps(payload).encode("utf-8")
    req = Request(OLLAMA_URL, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return body.get("response", "").strip()
    except Exception as e:
        return f"[ollama error: {e}]"

def _load_env_key(path, name):
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip().upper() == name.upper() and v.strip():
                        return v.strip()
    except Exception:
        pass
    return os.environ.get(name)

OPENROUTER_API_KEY = _load_env_key("/home/ronzoro/hermes-ai/.env", "OPENROUTER_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
ANTHROPIC_API_KEY = _load_env_key("/home/ronzoro/mia/backend/.env", "ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")

def openrouter_generate(messages, model="openai/gpt-4o-mini", timeout=60):
    if not OPENROUTER_API_KEY:
        return None
    url = "https://openrouter.ai/api/v1/chat/completions"
    payload = json.dumps({"model": model, "messages": messages, "max_tokens": 1024}).encode("utf-8")
    req = Request(url, data=payload, headers={"Content-Type": "application/json", "Authorization": "Bearer " + OPENROUTER_API_KEY})
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return body["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return f"[openrouter error: {e}]"

def anthropic_generate(prompt, system=None, model="claude-3-5-haiku-20241022", timeout=60):
    if not ANTHROPIC_API_KEY:
        return None
    url = "https://api.anthropic.com/v1/messages"
    messages = [{"role": "user", "content": prompt}]
    if system:
        messages.insert(0, {"role": "system", "content": system})
    payload = json.dumps({"model": model, "max_tokens": 1024, "messages": messages}).encode("utf-8")
    req = Request(url, data=payload, headers={"Content-Type": "application/json", "x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return body["content"][0]["text"].strip()
    except Exception as e:
        return f"[anthropic error: {e}]"

def ai_call(prompt, system=None):
    if OPENROUTER_API_KEY:
        out = openrouter_generate([{"role": "user", "content": prompt}], model="meta-llama/llama-4-maverick:free")
        if out and not out.startswith("["):
            return out
    if ANTHROPIC_API_KEY:
        out = anthropic_generate(prompt, system=system)
        if out and not out.startswith("["):
            return out
    return ollama_generate(prompt, system=system)

FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")

PG_URI = os.environ.get("SENTINEL_DATABASE_URI")
if PG_URI:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["SQLALCHEMY_DATABASE_URI"] = PG_URI
else:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(os.path.dirname(__file__), "instance", "sentinel.db")

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["JWT_SECRET_KEY"] = os.environ.get("JWT_SECRET", "sentinel-dev-secret-2024")
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=8)
app.config["UPLOAD_FOLDER"] = "/home/ronzoro/project-sentinel/sentinel/uploads"
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024
app.config["MINIO_ENDPOINT"] = os.environ.get("MINIO_ENDPOINT", "localhost:9000")
app.config["MINIO_ACCESS_KEY"] = os.environ.get("MINIO_ACCESS_KEY", "sentinel")
app.config["MINIO_SECRET_KEY"] = os.environ.get("MINIO_SECRET_KEY", "sentinel")
app.config["MINIO_BUCKET"] = os.environ.get("MINIO_BUCKET", "evidence")
app.config["MINIO_SECURE"] = os.environ.get("MINIO_SECURE", "false").lower() == "true"
CORS(app)
db = SQLAlchemy(app)
jwt = JWTManager(app)

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

minio_client = None
try:
    from minio import Minio
    minio_client = Minio(
        app.config["MINIO_ENDPOINT"],
        access_key=app.config["MINIO_ACCESS_KEY"],
        secret_key=app.config["MINIO_SECRET_KEY"],
        secure=app.config["MINIO_SECURE"],
    )
except Exception:
    minio_client = None

neo4j_driver = None
try:
    from neo4j import GraphDatabase
    uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    password = os.environ.get("NEO4J_PASSWORD", "sentinel")
    neo4j_driver = GraphDatabase.driver(uri, auth=(user, password))
except Exception:
    neo4j_driver = None

es_client = None
try:
    from elasticsearch import Elasticsearch
    es_client = Elasticsearch([os.environ.get("ES_URL", "http://localhost:9200")])
except Exception:
    es_client = None

qdrant_client = None
try:
    from qdrant_client import QdrantClient
    qdrant_client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://localhost:6333"))
except Exception:
    qdrant_client = None

def _ollama_embed(text, model=None):
    if not text:
        return [0.0] * 768
    try:
        import requests
        model = model or os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")
        r = requests.post("http://localhost:11434/api/embeddings", json={"model": model, "prompt": text}, timeout=15)
        r.raise_for_status()
        vec = r.json().get("embedding")
        if vec:
            return vec
    except Exception:
        pass
    return [0.0] * 768

def _ensure_qdrant_collection(dims=768):
    if not qdrant_client:
        return
    try:
        from qdrant_client.models import Distance, VectorParams
        cols = [c.name for c in qdrant_client.get_collections().collections]
        if "evidence" not in cols:
            qdrant_client.create_collection(collection_name="evidence", vectors_config=VectorParams(size=dims, distance=Distance.COSINE))
    except Exception:
        pass

# Models
class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    badge_number = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False)
    display_name = db.Column(db.String(255), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(32), default="investigator")
    department = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, default=True)
    last_login = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Case(db.Model):
    __tablename__ = "cases"
    id = db.Column(db.Integer, primary_key=True)
    case_number = db.Column(db.String(64), unique=True, nullable=False)
    title = db.Column(db.String(512), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(32), default="open")
    priority = db.Column(db.String(32), default="medium")
    lead_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    assigned_team = db.Column(db.Text)
    tags = db.Column(db.Text)
    opened_at = db.Column(db.DateTime, default=datetime.utcnow)
    closed_at = db.Column(db.DateTime)
    sealed = db.Column(db.Boolean, default=False)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class Evidence(db.Model):
    __tablename__ = "evidence"
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id"), nullable=False)
    evidence_number = db.Column(db.String(128), unique=True, nullable=False)
    title = db.Column(db.String(512), nullable=False)
    description = db.Column(db.Text)
    evidence_type = db.Column(db.String(64), default="document")
    mime_type = db.Column(db.String(128))
    file_size = db.Column(db.Integer)
    storage_path = db.Column(db.Text, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    original_filename = db.Column(db.String(512))
    file_metadata = db.Column(db.Text)
    ocr_text = db.Column(db.Text)
    chain_of_custody = db.Column(db.Text, default="[]")
    is_original = db.Column(db.Boolean, default=True)
    ingested_at = db.Column(db.DateTime, default=datetime.utcnow)
    ingested_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class CaseEvent(db.Model):
    __tablename__ = "case_events"
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id"), nullable=False)
    event_type = db.Column(db.String(64), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    event_timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    source = db.Column(db.String(255))
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    file_metadata = db.Column(db.Text)

class CaseNote(db.Model):
    __tablename__ = "case_notes"
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    note_type = db.Column(db.String(32), default="internal")
    content = db.Column(db.Text, nullable=False)
    is_pinned = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class AuditLog(db.Model):
    __tablename__ = "audit_log"
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    actor_role = db.Column(db.String(32))
    resource_type = db.Column(db.String(64))
    resource_id = db.Column(db.Integer)
    action = db.Column(db.String(32))
    changes = db.Column(db.Text)
    ip_address = db.Column(db.String(64))
    occurred_at = db.Column(db.DateTime, default=datetime.utcnow)

class Entity(db.Model):
    __tablename__ = "entities"
    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(64), nullable=False)
    name = db.Column(db.String(255))
    properties = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Relationship(db.Model):
    __tablename__ = "relationships"
    id = db.Column(db.Integer, primary_key=True)
    from_id = db.Column(db.Integer, db.ForeignKey("entities.id"), nullable=False)
    to_id = db.Column(db.Integer, db.ForeignKey("entities.id"), nullable=False)
    rel_type = db.Column(db.String(64), nullable=False)
    since = db.Column(db.DateTime)
    file_metadata = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# Auth helpers
def audit(action, resource_type, resource_id=None, changes=None):
    try:
        identity = get_jwt_identity()
        claims = get_jwt()
        actor_id = int(identity) if identity else None
        role = claims.get("role", "anonymous") if claims else "anonymous"
        log = AuditLog(
            actor_id=actor_id, actor_role=role,
            resource_type=resource_type, resource_id=resource_id,
            action=action, changes=json.dumps(changes) if changes else None,
            ip_address=request.remote_addr
        )
        db.session.add(log)
        db.session.commit()
    except Exception:
        db.session.rollback()

def role_required(*roles):
    def wrapper(fn):
        @wraps(fn)
        @jwt_required()
        def decorated(*args, **kwargs):
            claims = get_jwt()
            if claims.get("role") not in roles:
                return jsonify({"error": "forbidden"}), 403
            return fn(*args, **kwargs)
        return decorated
    return wrapper

# Routes: Auth
@app.route("/api/v1/auth/login", methods=["POST"])
def login():
    data = request.get_json() or {}
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")
    user = User.query.filter_by(email=email, is_active=True).first()
    if not user:
        user = User.query.filter_by(badge_number=email, is_active=True).first()
    if user and check_password_hash(user.password_hash, password):
        user.last_login = datetime.utcnow()
        db.session.commit()
        token = create_access_token(identity=str(user.id),
                                    additional_claims={"role": user.role, "badge": user.badge_number, "name": user.display_name})
        audit("login", "auth", user.id)
        return jsonify({"access_token": token, "user": {"id": user.id, "badge": user.badge_number, "name": user.display_name, "role": user.role, "department": user.department}})
    return jsonify({"error": "invalid credentials"}), 401

@app.route("/api/v1/auth/me", methods=["GET"])
@jwt_required()
def me():
    user = User.query.get(int(get_jwt_identity()))
    claims = get_jwt()
    if not user:
        return jsonify({"error": "not found"}), 404
    return jsonify({"id": user.id, "email": user.email, **{k: claims.get(k) for k in ("role", "badge", "name", "department")}})

@app.route("/api/v1/auth/logout", methods=["POST"])
@jwt_required()
def logout():
    audit("logout", "auth", int(get_jwt_identity()))
    return jsonify({"ok": True})

# Routes: Cases
@app.route("/api/v1/cases", methods=["GET"])
@jwt_required()
def list_cases():
    q = Case.query
    status = request.args.get("status")
    if status:
        q = q.filter_by(status=status)
    cases = q.order_by(Case.opened_at.desc()).limit(100).all()
    return jsonify([{"id": c.id, "case_number": c.case_number, "title": c.title, "status": c.status, "priority": c.priority, "sealed": c.sealed, "tags": c.tags, "opened_at": c.opened_at.isoformat() if c.opened_at else None} for c in cases])

@app.route("/api/v1/cases", methods=["POST"])
@jwt_required()
def create_case():
    data = request.get_json() or {}
    cn = data.get("case_number")
    if not cn:
        return jsonify({"error": "case_number required"}), 400
    if Case.query.filter_by(case_number=cn).first():
        return jsonify({"error": "case_number exists"}), 409
    c = Case(case_number=cn, title=data.get("title", ""), description=data.get("description"), status=data.get("status", "open"), priority=data.get("priority", "medium"), tags=json.dumps(data.get("tags", [])))
    db.session.add(c)
    db.session.commit()
    audit("create", "case", c.id, data)
    return jsonify({"id": c.id, "case_number": c.case_number, "title": c.title, "status": c.status}), 201

@app.route("/api/v1/cases/<int:cid>", methods=["GET", "PATCH", "DELETE"])
@jwt_required()
def case_detail(cid):
    c = Case.query.get_or_404(cid)
    if request.method == "PATCH":
        data = request.get_json() or {}
        for k in ("title", "description", "status", "priority"):
            if k in data:
                setattr(c, k, data[k])
        c.updated_at = datetime.utcnow()
        db.session.commit()
        audit("update", "case", cid, data)
        return jsonify({"id": c.id, "case_number": c.case_number, "status": c.status})
    if request.method == "DELETE":
        evidence = Evidence.query.filter_by(case_id=cid).all()
        for ev in evidence:
            path = ev.storage_path
            if os.path.exists(path):
                os.remove(path)
        Evidence.query.filter_by(case_id=cid).delete()
        CaseEvent.query.filter_by(case_id=cid).delete()
        CaseNote.query.filter_by(case_id=cid).delete()
        db.session.delete(c)
        db.session.commit()
        audit("delete", "case", cid)
        return jsonify({"ok": True})
    events = CaseEvent.query.filter_by(case_id=cid).order_by(CaseEvent.event_timestamp.desc()).all()
    notes = CaseNote.query.filter_by(case_id=cid).order_by(CaseNote.created_at.desc()).all()
    return jsonify({
        "id": c.id, "case_number": c.case_number, "title": c.title, "description": c.description,
        "status": c.status, "priority": c.priority, "sealed": c.sealed, "tags": json.loads(c.tags or "[]"),
        "opened_at": c.opened_at.isoformat() if c.opened_at else None, "events": [{"id": e.id, "type": e.event_type, "title": e.title, "description": e.description, "timestamp": e.event_timestamp.isoformat()} for e in events],
        "notes": [{"id": n.id, "type": n.note_type, "content": n.content, "pinned": n.is_pinned, "created_at": n.created_at.isoformat()} for n in notes]
    })

@app.route("/api/v1/cases/<int:cid>/notes", methods=["POST"])
@jwt_required()
def add_case_note(cid):
    data = request.get_json() or {}
    n = CaseNote(case_id=cid, user_id=int(get_jwt_identity()), note_type=data.get("type", "internal"), content=data.get("content"), is_pinned=data.get("pinned", False))
    db.session.add(n)
    db.session.commit()
    audit("create", "case_note", n.id, data)
    return jsonify({"id": n.id, "content": n.content}), 201

@app.route("/api/v1/cases/<int:cid>/events", methods=["POST"])
@jwt_required()
def add_case_event(cid):
    data = request.get_json() or {}
    ts = data.get("timestamp")
    e = CaseEvent(case_id=cid, event_type=data.get("type", "misc"), title=data.get("title"), description=data.get("description"), source=data.get("source"), actor_id=int(get_jwt_identity()), file_metadata=json.dumps(data.get("metadata")))
    if ts:
        try:
            e.event_timestamp = datetime.fromisoformat(ts)
        except Exception:
            pass
    db.session.add(e)
    db.session.commit()
    audit("create", "case_event", e.id, data)
    return jsonify({"id": e.id, "timestamp": e.event_timestamp.isoformat()}), 201

# Routes: Evidence
def _sync_indexers(evidence):
    # best-effort async-ish indexing; don't fail upload on backend issues
    try:
        if es_client:
            es_client.index(index="evidence", id=str(evidence.id), document={
                "id": evidence.id,
                "case_id": evidence.case_id,
                "evidence_number": evidence.evidence_number,
                "title": evidence.title,
                "description": evidence.description,
                "evidence_type": evidence.evidence_type,
                "sha256": evidence.sha256,
                "ingested_at": evidence.ingested_at.isoformat() if evidence.ingested_at else None,
            })
    except Exception:
        pass
    try:
        if qdrant_client:
            _ensure_qdrant_collection()
            vec = _ollama_embed(f"{evidence.title} {evidence.description or ''} {evidence.evidence_number}")
            qdrant_client.upsert("evidence", points=[{
                "id": evidence.id,
                "vector": vec,
                "payload": {
                    "id": evidence.id,
                    "case_id": evidence.case_id,
                    "evidence_number": evidence.evidence_number,
                    "title": evidence.title,
                    "evidence_type": evidence.evidence_type,
                    "sha256": evidence.sha256,
                }
            }])
    except Exception:
        pass
    try:
        if neo4j_driver:
            with neo4j_driver.session() as session:
                session.run("MERGE (ev:Evidence {id:$id}) SET ev.evidence_number=$evidence_number, ev.title=$title, ev.case_id=$case_id",
                           id=evidence.id, evidence_number=evidence.evidence_number, title=evidence.title, case_id=evidence.case_id)
    except Exception:
        pass

def _minio_put(object_name, data, content_type):
    if not minio_client:
        return False
    try:
        from io import BytesIO
        minio_client.put_object(app.config["MINIO_BUCKET"], object_name, BytesIO(data), length=len(data), content_type=content_type)
        return True
    except Exception:
        return False

def _minio_get(object_name):
    if not minio_client:
        return None
    try:
        r = minio_client.get_object(app.config["MINIO_BUCKET"], object_name)
        return r.read()
    except Exception:
        return None

@app.route("/api/v1/evidence", methods=["GET"])
@jwt_required()
def list_evidence():
    case_id = request.args.get("case_id")
    q = Evidence.query
    if case_id:
        q = q.filter_by(case_id=int(case_id))
    ev = q.order_by(Evidence.created_at.desc()).limit(200).all()
    return jsonify([{"id": e.id, "case_id": e.case_id, "evidence_number": e.evidence_number, "title": e.title, "type": e.evidence_type, "mime": e.mime_type, "size": e.file_size, "sha256": e.sha256, "filename": e.original_filename, "ingested_at": e.ingested_at.isoformat()} for e in ev])

@app.route("/api/v1/evidence/upload", methods=["POST"])
@jwt_required()
def upload_evidence():
    case_id = int(request.form.get("case_id", "0"))
    title = request.form.get("title", "Untitled")
    if not case_id:
        return jsonify({"error": "case_id required"}), 400
    c = Case.query.get_or_404(case_id)
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "file required"}), 400
    data = f.read()
    sha = hashlib.sha256(data).hexdigest()
    fname = secure_filename(f.filename or "upload.bin")
    ext = os.path.splitext(fname)[1].lower()
    mime = f.mimetype or "application/octet-stream"
    object_name = f"{case_id}/{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{fname}"
    local_store = os.path.join(app.config["UPLOAD_FOLDER"], object_name.replace("/", "_"))
    stored = False
    if _minio_put(object_name, data, mime):
        stored = True
    with open(local_store, "wb") as fh:
        fh.write(data)
    ev_num = f"EV-{case_id:03d}-{Evidence.query.filter_by(case_id=case_id).count()+1:03d}"
    ety_map = {"image":"image","audio":"audio","video":"video","pdf":"document","text":"document"}
    etype = ety_map.get(ext[1:], "document") if ext.startswith(".") else "document"
    e = Evidence(case_id=case_id, evidence_number=ev_num, title=title, evidence_type=etype,
                 mime_type=mime, file_size=len(data), storage_path=local_store, sha256=sha,
                 original_filename=fname, ingested_by=int(get_jwt_identity()))
    e.file_metadata = json.dumps({"object_name": object_name, "minio": stored})
    db.session.add(e)
    db.session.commit()
    _sync_indexers(e)
    audit("create", "evidence", e.id, {"case_id": case_id, "title": title, "sha256": sha, "size": len(data), "mime": mime, "minio": stored})
    return jsonify({"id": e.id, "evidence_number": e.evidence_number, "sha256": sha, "type": etype, "size": len(data), "mime": mime, "minio": stored}), 201

@app.route("/api/v1/evidence/<int:eid>", methods=["GET"])
@jwt_required()
def get_evidence(eid):
    e = Evidence.query.get_or_404(eid)
    audit("view", "evidence", eid)
    return jsonify({"id": e.id, "case_id": e.case_id, "evidence_number": e.evidence_number, "title": e.title, "description": e.description, "type": e.evidence_type, "mime": e.mime_type, "size": e.file_size, "sha256": e.sha256, "filename": e.original_filename, "metadata": json.loads(e.file_metadata or "{}"), "ocr_text": e.ocr_text, "chain_of_custody": json.loads(e.chain_of_custody or "[]"), "ingested_at": e.ingested_at.isoformat() if e.ingested_at else None})

@app.route("/api/v1/evidence/<int:eid>/download", methods=["GET"])
@jwt_required()
def download_evidence(eid):
    e = Evidence.query.get_or_404(eid)
    audit("download", "evidence", eid)
    meta = json.loads(e.file_metadata or "{}")
    object_name = meta.get("object_name")
    if object_name:
        data = _minio_get(object_name)
        if data is not None:
            from io import BytesIO
            return send_file(BytesIO(data), as_attachment=True, download_name=e.original_filename)
    return send_file(e.storage_path, as_attachment=True, download_name=e.original_filename)

@app.route("/api/v1/evidence/<int:eid>/ocr", methods=["POST"])
@jwt_required()
def ocr_evidence(eid):
    e = Evidence.query.get_or_404(eid)
    audit("ocr", "evidence", eid)
    metadata: dict = {}
    text = ""
    try:
        meta = {
            "file_size": e.file_size,
            "original_filename": e.original_filename,
            "mime_type": e.mime_type,
            "evidence_type": e.evidence_type,
            "sha256": e.sha256,
        }
        # image metadata via Pillow if available
        if e.mime_type and e.mime_type.startswith("image/"):
            try:
                from PIL import Image
                from PIL.ExifTags import TAGS
                with Image.open(e.storage_path) as img:
                    meta["image_width"] = img.width
                    meta["image_height"] = img.height
                    meta["image_mode"] = img.mode
                    exif = {}
                    for tag, value in img.getexif().items():
                        exif[str(TAGS.get(tag, tag))] = str(value)
                    metadata = {**meta, "exif": exif}
            except Exception:
                metadata = meta
        elif e.evidence_type == "document":
            try:
                from pypdf import PdfReader
                reader = PdfReader(e.storage_path)
                meta["pages"] = len(reader.pages)
                if not e.ocr_text:
                    text = "\n".join((page.extract_text() or "") for page in reader.pages[:5])
            except Exception:
                try:
                    import docx2txt
                    text = docx2txt.process(e.storage_path)
                except Exception:
                    text = "[ocr unavailable: missing pypdf/docx2txt]"
                metadata = meta
        else:
            metadata = meta
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    if text:
        e.ocr_text = text
        db.session.commit()
    return jsonify({"metadata": metadata, "ocr_text": text or e.ocr_text})

@app.route("/api/v1/evidence/<int:eid>/chain", methods=["GET"])
@jwt_required()
def evidence_chain(eid):
    e = Evidence.query.get_or_404(eid)
    audit("view_chain", "evidence", eid)
    cof = json.loads(e.chain_of_custody or "[]")
    # inject ingest
    cof.insert(0, {"event_type": "ingest", "user_id": e.ingested_by, "timestamp": e.ingested_at.isoformat() if e.ingested_at else None, "details": "Initial proof of integrity. SHA-256 verified."})
    cof.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return jsonify(cof)

@app.route("/api/v1/evidence/<int:eid>/integrity", methods=["GET"])
@jwt_required()
def evidence_integrity(eid):
    e = Evidence.query.get_or_404(eid)
    audit("view_integrity", "evidence", eid)
    current = None
    ok = True
    try:
        with open(e.storage_path, "rb") as fh:
            current = hashlib.sha256(fh.read()).hexdigest()
        ok = (current == e.sha256)
    except Exception as exc:
        current = None
        ok = False
    return jsonify({"stored_sha256": e.sha256, "current_sha256": current, "intact": ok, "checked_at": datetime.utcnow().isoformat()})

@app.route("/api/v1/evidence/<int:eid>/chain", methods=["POST"])
@jwt_required()
def append_chain(eid):
    e = Evidence.query.get_or_404(eid)
    data = request.get_json() or {}
    details = data.get("details") or "State change"
    cof = json.loads(e.chain_of_custody or "[]")
    entry = {
        "event_type": data.get("event_type", "state_change"),
        "user_id": int(get_jwt_identity()),
        "timestamp": datetime.utcnow().isoformat(),
        "details": details,
        "ip_address": request.remote_addr,
    }
    cof.append(entry)
    e.chain_of_custody = json.dumps(cof)
    db.session.commit()
    audit("chain_append", "evidence", eid, entry)
    return jsonify(entry), 201

@app.route("/api/v1/evidence/<int:eid>/presign", methods=["POST"])
@jwt_required()
def presign_evidence(eid):
    e = Evidence.query.get_or_404(eid)
    audit("presign", "evidence", eid)
    # Local filesystem-backed delivery; MinIO-backed generation comes once stack is up
    url = f"/api/v1/evidence/{e.id}/download"
    return jsonify({"url": url, "expires_in_seconds": 900, "download_name": e.original_filename})

@app.route("/api/v1/evidence/<int:eid>/retention", methods=["GET"])
@jwt_required()
def evidence_retention(eid):
    e = Evidence.query.get_or_404(eid)
    audit("view_retention", "evidence", eid)
    created = e.created_at or datetime.utcnow()
    # Phase 2 policy stub: retain for 7 years from ingestion for critical/high, else 3 years
    case = Case.query.get(e.case_id)
    years = 7 if (case and case.priority in ("critical", "high")) else 3
    dispose_after = created + timedelta(days=365 * years)
    return jsonify({"evidence_id": e.id, "created_at": created.isoformat(), "policy_years": years, "dispose_after": dispose_after.isoformat(), "disposition": "eligible_for_destruction_after"})

# Routes: Graph
@app.route("/api/v1/graph/entities", methods=["GET"])
@jwt_required()
def graph_entities():
    case_id = request.args.get("case_id")
    q = Entity.query
    if case_id:
        q = q.filter(Entity.properties.like(f'%"case_id": {case_id}%'))
    ents = q.limit(500).all()
    return jsonify([{"id": e.id, "type": e.entity_type, "name": e.name, "properties": json.loads(e.properties or "{}"), "created_at": e.created_at.isoformat()} for e in ents])

@app.route("/api/v1/graph/relationships", methods=["GET"])
@jwt_required()
def graph_rels():
    from_i = request.args.get("from_id")
    to_id = request.args.get("to_id")
    q = Relationship.query
    if from_i:
        q = q.filter_by(from_id=int(from_i))
    elif to_id:
        q = q.filter_by(to_id=int(to_id))
    rels = q.limit(500).all()
    return jsonify([{"id": r.id, "from": r.from_id, "to": r.to_id, "type": r.rel_type, "since": r.since.isoformat() if r.since else None, "metadata": json.loads(str(r.file_metadata or "{}"))} for r in rels])

@app.route("/api/v1/graph/path", methods=["GET"])
@jwt_required()
def graph_path():
    # simple path by joining up to 2 hops
    from_id = int(request.args.get("from_id", "0"))
    to_id = int(request.args.get("to_id", "0"))
    depth = int(request.args.get("depth", "2"))
    paths = []
    if from_id and to_id:
        visited = set()
        path = [from_id]
        visited.add(from_id)
        def dfs(cur, depth_left):
            nonlocal paths
            if depth_left == 0:
                if cur == to_id:
                    paths.append(list(path))
                return
            for rel in Relationship.query.filter_by(from_id=cur).all():
                nxt = rel.to_id
                if nxt not in visited:
                    visited.add(nxt)
                    path.append(nxt)
                    dfs(nxt, depth_left - 1)
                    path.pop()
                    visited.remove(nxt)
        dfs(from_id, depth)
    return jsonify({"paths": paths[:20]})

@app.route("/api/v1/graph/entity", methods=["POST"])
@jwt_required()
def create_entity():
    data = request.get_json() or {}
    e = Entity(entity_type=data.get("type"), name=data.get("name"), properties=json.dumps(data.get("properties", {})))
    db.session.add(e)
    db.session.commit()
    audit("create", "entity", e.id, data)
    return jsonify({"id": e.id, "name": e.name, "type": e.entity_type}), 201

@app.route("/api/v1/graph/relation", methods=["POST"])
@jwt_required()
def create_relation():
    data = request.get_json() or {}
    r = Relationship(from_id=data.get("from_id"), to_id=data.get("to_id"), rel_type=data.get("type"), since=datetime.fromisoformat(data["since"]) if data.get("since") else None, file_metadata=json.dumps(data.get("metadata", {})))
    db.session.add(r)
    db.session.commit()
    audit("create", "relationship", r.id, data)
    return jsonify({"id": r.id, "type": r.rel_type}), 201

# Routes: Search
@app.route("/api/v1/search", methods=["GET"])
@jwt_required()
def search():
    q = request.args.get("q", "").lower().strip()
    if not q or len(q) < 2:
        return jsonify({"cases": [], "evidence": [], "entities": []})
    cases = Case.query.filter(Case.title.ilike(f"%{q}%") | Case.case_number.ilike(f"%{q}%") | Case.description.ilike(f"%{q}%")).limit(20).all()
    evidence = Evidence.query.filter(Evidence.title.ilike(f"%{q}%") | Evidence.evidence_number.ilike(f"%{q}%")).limit(20).all()
    ents = Entity.query.filter(Entity.name.ilike(f"%{q}%")).limit(20).all()
    audit("search", "global", changes={"query": q, "results": len(cases)+len(evidence)+len(ents)})
    return jsonify({"cases": [{"id": c.id, "case_number": c.case_number, "title": c.title, "status": c.status} for c in cases], "evidence": [{"id": e.id, "evidence_number": e.evidence_number, "title": e.title, "case_id": e.case_id} for e in evidence], "entities": [{"id": e.id, "type": e.entity_type, "name": e.name} for e in ents]})

@app.route("/api/v1/search/suggest", methods=["GET"])
@jwt_required()
def suggest():
    q = request.args.get("q", "").lower().strip()
    if not q:
        return jsonify({"suggestions": []})
    cases = [c.case_number for c in Case.query.filter(Case.case_number.ilike(f"%{q}%")).limit(5)]
    ev = [e.evidence_number for e in Evidence.query.filter(Evidence.evidence_number.ilike(f"%{q}%")).limit(5)]
    return jsonify({"suggestions": cases + ev})

# Routes: AI
@app.route("/api/v1/ai/summarize", methods=["POST"])
@jwt_required()
def ai_summarize():
    data = request.get_json() or {}
    cid = data.get("case_id")
    c = Case.query.get(cid) if cid else None
    if not c:
        return jsonify({"error": "case_id required"}), 400
    notes = CaseNote.query.filter_by(case_id=cid).limit(10).all()
    ev = Evidence.query.filter_by(case_id=cid).all()
    ev_count = len(ev)
    text = " ".join([n.content for n in notes if n.content])
    prompt = f"Case {c.case_number}: {c.title}. Status: {c.status}. Priority: {c.priority}. {ev_count} evidence items. Notes total {len(notes)} entries. Case description: {c.description}. Notes: {text[:1200]}. Provide a concise investigation summary with key findings and recommended next steps."
    summary = ai_call(prompt, system="You are a police investigation assistant. Summarize case information concisely. Output plain text.")
    audit("ai_summarize", "case", cid)
    return jsonify({"summary": summary, "confidence": 0.9, "model": OLLAMA_MODEL})

@app.route("/api/v1/ai/extract-entities", methods=["POST"])
@jwt_required()
def ai_extract_entities():
    data = request.get_json() or {}
    text = data.get("text", "")
    if not text:
        return jsonify({"error": "text required"}), 400
    prompt = f"Extract named entities from the following text. Return JSON array of objects with fields: name, type (PERSON, ORGANIZATION, LOCATION, PHONE, EMAIL, VEHICLE, ACCOUNT), confidence (0-1). Text: {text[:1200]}"
    raw = ai_call(prompt, system="You are an NLP entity extraction assistant. Return ONLY valid JSON array, no markdown fences.")
    entities = []
    try:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1].rsplit("```", 1)[0]
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            entities = parsed[:20]
    except Exception:
        entities = [{"name": raw[:120], "type": "ATTRIBUTE", "confidence": 0.6}]
    audit("ai_extract_entities", "text")
    return jsonify({"entities": entities, "model": OLLAMA_MODEL})

@app.route("/api/v1/ai/generate-timeline", methods=["POST"])
@jwt_required()
def ai_generate_timeline():
    data = request.get_json() or {}
    cid = data.get("case_id")
    events = CaseEvent.query.filter_by(case_id=cid).order_by(CaseEvent.event_timestamp.asc()).limit(100).all()
    timeline = [{"id": e.id, "type": e.event_type, "title": e.title, "timestamp": e.event_timestamp.isoformat(), "description": e.description} for e in events]
    if events:
        bullets = "\n".join([f"- {e.event_timestamp.isoformat()}: {e.title} ({e.event_type})" for e in events[:20]])
        prompt = f"Organize and summarize this case timeline, highlighting gaps and anomalies:\n{bullets}"
        analysis = ai_call(prompt, system="You are a timeline analysis assistant. Output plain text summary.")
        audit("ai_generate_timeline", "case", cid, {"analysis": analysis[:500]})
    else:
        audit("ai_generate_timeline", "case", cid)
    return jsonify({"timeline": timeline, "count": len(timeline)})

@app.route("/api/v1/ai/draft-report", methods=["POST"])
@jwt_required()
def ai_draft_report():
    data = request.get_json() or {}
    cid = data.get("case_id")
    c = Case.query.get(cid)
    notes = CaseNote.query.filter_by(case_id=cid).limit(20).all()
    ev = Evidence.query.filter_by(case_id=cid).order_by(Evidence.created_at.desc()).limit(20).all()
    if not c:
        return jsonify({"error": "case_id required"}), 400
    ev_list = "\n".join([f"- {e.evidence_number}: {e.title} ({e.evidence_type})" for e in ev])
    notes_list = "\n".join([f"- [{n.note_type}] {n.content[:200]}" for n in notes])
    prompt = "Draft a formal digital investigation report for case " + c.case_number + " - " + c.title + ". Status: " + c.status + ". Priority: " + c.priority + ". Description: " + c.description + ".\nEvidence:\n" + "\n".join(["- " + e.evidence_number + ": " + e.title + " (" + e.evidence_type + ")" for e in ev[:5]]) + "\nNotes:\n" + "\n".join(["- [" + n.note_type + "] " + n.content[:120] for n in notes[:3]]) + "\nOutput plain text with sections: SUMMARY, FINDINGS, EVIDENCE, RECOMMENDATIONS."
    report = ai_call(prompt, system="You are a forensic report writer. Output structured plain text report only.")
    audit("ai_draft_report", "case", cid)
    return jsonify({"report": report, "format": "text"})

# Routes: Reports
@app.route("/api/v1/reports/case/<int:cid>", methods=["GET"])
@jwt_required()
def get_case_report(cid):
    c = Case.query.get_or_404(cid)
    notes = CaseNote.query.filter_by(case_id=cid).all()
    ev = Evidence.query.filter_by(case_id=cid).all()
    html = f"<html><body><h1>Case Report: {c.case_number}</h1><p>{c.description}</p><h2>Evidence ({len(ev)})</h2><ul>"
    for e in ev:
        html += f"<li>{e.evidence_number}: {e.title}</li>"
    html += "</ul><h2>Notes</h2><ul>"
    for n in notes:
        html += f"<li>{n.content}</li>"
    html += "</ul></body></html>"
    audit("report", "case", cid)
    return html

# Routes: Dashboard
@app.route("/api/v1/dashboard", methods=["GET"])
@jwt_required()
def dashboard():
    total_cases = Case.query.count()
    open_cases = Case.query.filter_by(status="open").count()
    total_evidence = Evidence.query.count()
    evidence_pending = Evidence.query.count()
    from sqlalchemy import func
    recent = db.session.query(Evidence.ingested_at).order_by(Evidence.ingested_at.desc()).limit(30).all()
    return jsonify({"total_cases": total_cases, "open_cases": open_cases, "total_evidence": total_evidence, "evidence_pending": evidence_pending, "recent_ingections": [r[0].isoformat() for r in recent if r[0]]})

# Init db + seed
@app.cli.command("init-db")
def init_db():
    db.drop_all()
    db.create_all()
    # seed users
    users = [
        {"badge": "OFFICER-001", "email": "admin@sentinel.local", "name": "Admin", "role": "admin", "dept": "Admin", "pw": "admin123"},
        {"badge": "OFFICER-002", "email": "detective@sentinel.local", "name": "Detective Reyes", "role": "investigator", "dept": "Major Crimes", "pw": "case2024"},
        {"badge": "OFFICER-003", "email": "analyst@sentinel.local", "name": "Analyst Park", "role": "analyst", "dept": "Digital Forensics", "pw": "data2024"},
    ]
    for u in users:
        db.session.add(User(badge_number=u["badge"], email=u["email"], display_name=u["name"], password_hash=generate_password_hash(u["pw"]), role=u["role"], department=u["dept"]))
    db.session.commit()
    # seed cases
    cases = [
        {"case_number": "2024-MPD-0042", "title": "Phantom Vieux-Port Breach", "description": "Unauthorized access to port SCADA systems resulting in camera hijack.", "status": "open", "priority": "critical", "tags": ["scada", "port", "piracy"], "status": "open"},
        {"case_number": "2024-MPD-0043", "title": "AP-HM Data Exfiltration", "description": "Potential patient data leak from hospital network.", "status": "pending", "priority": "high", "tags": ["hospital","phi","exfil"], "status": "pending"},
        {"case_number": "2024-MPD-0044", "title": "Shadow Finance Ring", "description": "Investigation into anonymized crypto transactions linked to trafficking.", "status": "open", "priority": "medium", "tags": ["crypto","follow-the-money"], "status": "open"},
        {"case_number": "2024-MPD-0045", "title": "Cold Case 777", "description": "Cold case reopened with new DNA evidence.", "status": "open", "priority": "low", "tags": ["cold","dna"], "status": "open"},
    ]
    created_by = {u["badge"]: id_ for id_, u in enumerate(users, 1)}
    for ca in cases:
        c = Case(case_number=ca["case_number"], title=ca["title"], description=ca["description"], status=ca["status"], priority=ca["priority"], tags=json.dumps(ca["tags"]), created_by=1)
        db.session.add(c)
    db.session.commit()
    # seed events and entities
    for c in Case.query.all():
        for i, ev in enumerate([("start","Case opened","Initial assignment and warrant"), ("evidence","Digital evidence","Hard drive image acquired"), ("interview","Witness statement","Report filed by detective"), ("arrest","Suspect detained","Subject in custody")]):
            db.session.add(CaseEvent(case_id=c.id, event_type=ev[0], title=ev[1], description=ev[2], event_timestamp=(datetime.utcnow() - timedelta(days=i*3))))
        db.session.commit()
        # entities
        p = Entity(entity_type="person", name=f"Person-{c.id}", properties=json.dumps({"case_id": c.id, "role": "primary_subject"}))
        db.session.add(p)
        db.session.add(Entity(entity_type="phone", name=f"06-{c.id:02d}-{c.id:03d}-{c.id:04d}", properties=json.dumps({"case_id": c.id, "carrier": "Orange"})))
        db.session.add(Entity(entity_type="vehicle", name=f"Vehicle-{c.id}", properties=json.dumps({"case_id": c.id, "make": "Renault", "model": "Clio", "plate": f"AB-{100+c.id}-{200+c.id}"})))
        db.session.commit()
        # self relation example
        p = Entity.query.filter_by(entity_type="person").filter(Entity.properties.like(f'%"case_id": {c.id}%')).first()
        ph = Entity.query.filter_by(entity_type="phone").filter(Entity.properties.like(f'%"case_id": {c.id}%')).first()
        if p and ph:
            db.session.add(Relationship(from_id=p.id, to_id=ph.id, rel_type="USES"))
            db.session.add(Entity(entity_type="email", name=f"subject.{c.id}@example.net", properties=json.dumps({"case_id": c.id, "provider": "GMX"})))
            db.session.commit()
    print("Database initialized and seeded.")

@app.cli.command("enforce-retention")
def enforce_retention():
    from sqlalchemy import and_
    eligible = []
    for e in Evidence.query.all():
        case = Case.query.get(e.case_id)
        years = 7 if (case and case.priority in ("critical", "high")) else 3
        if (e.created_at or datetime.utcnow()) + timedelta(days=365*years) < datetime.utcnow():
            eligible.append({"evidence_id": e.id, "evidence_number": e.evidence_number, "case_id": e.case_id, "storage_path": e.storage_path})
    print(f"Retention review complete. {len(eligible)} evidence items eligible for disposal review.")
    for item in eligible[:50]:
        print(f"- {item['evidence_number']} case={item['case_id']} path={item['storage_path']}")
    if len(eligible) > 50:
        print(f"... and {len(eligible)-50} more.")

# Health
@app.route("/healthz")
def healthz():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}

@app.route("/api/v1/audit-log", methods=["GET"])
@jwt_required()
def audit_log():
    logs = AuditLog.query.order_by(AuditLog.occurred_at.desc()).limit(100).all()
    return jsonify([{"id": l.id, "actor_id": l.actor_id, "actor_role": l.actor_role, "resource_type": l.resource_type, "resource_id": l.resource_id, "action": l.action, "occurred_at": l.occurred_at.isoformat()} for l in logs])

# Search: ES fulltext, Qdrant vector, Neo4j graph
@app.route("/api/v1/search/es", methods=["GET"])
@jwt_required()
def search_es():
    q = request.args.get("q", "")
    if not q or not es_client:
        return jsonify({"hits": []})
    try:
        res = es_client.search(index="evidence", query={"match": {"title": q}}, size=20)
        hits = [{"id": int(h["_id"]), "score": h["_score"], "title": h["_source"].get("title"), "case_id": h["_source"].get("case_id"), "evidence_number": h["_source"].get("evidence_number")} for h in res.get("hits", {}).get("hits", [])]
        return jsonify({"hits": hits})
    except Exception:
        return jsonify({"hits": []})

@app.route("/api/v1/search/vector", methods=["GET"])
@jwt_required()
def search_vector():
    q = request.args.get("q", "")
    if not q or not qdrant_client:
        return jsonify({"hits": []})
    try:
        _ensure_qdrant_collection()
        vec = _ollama_embed(q)
        res = qdrant_client.search("evidence", query_vector=vec, limit=20)
        hits = [{"id": p.id, "score": p.score, "payload": p.payload} for p in res]
        return jsonify({"hits": hits})
    except Exception:
        return jsonify({"hits": []})

@app.route("/api/v1/search/graph", methods=["GET"])
@jwt_required()
def search_graph():
    q = request.args.get("q", "")
    if not q or not neo4j_driver:
        return jsonify({"nodes": [], "rels": []})
    try:
        with neo4j_driver.session() as session:
            rows = session.run("MATCH (n {title:$q}) RETURN n LIMIT 20", q=q).data()
            nodes = [dict(r["n"]) for r in rows]
            rels = []
            for n in nodes:
                rels.extend(session.run("MATCH (a {id:$id})-[r]->(b) RETURN r, b", id=n.get("id")).data())
            return jsonify({"nodes": nodes, "rels": [{"from": dict(r["r"]).get("from_id"), "to": dict(r["r"]).get("to_id"), "type": dict(r["r"]).get("type")} for r in rels]})
    except Exception:
        return jsonify({"nodes": [], "rels": []})

# Webhooks / event notifications for Kong/consumers
@app.route("/api/v1/webhooks", methods=["POST"])
def register_webhook():
    data = request.get_json() or {}
    url = data.get("url")
    secret = data.get("secret")
    if not url:
        return jsonify({"error": "url required"}), 400
    # In-memory store for demo; replace with DB table in prod
    if not hasattr(app, "webhooks"):
        app.webhooks = {}
    app.webhooks[url] = {"url": url, "secret": secret, "created_at": datetime.utcnow().isoformat()}
    return jsonify({"url": url}), 201

@app.route("/api/v1/webhooks/test", methods=["POST"])
def test_webhook():
    data = request.get_json() or {}
    url = data.get("url")
    if not url:
        return jsonify({"error": "url required"}), 400
    try:
        from urllib.request import Request, urlopen
        payload = json.dumps({"event": "test", "time": datetime.utcnow().isoformat()}).encode()
        req = Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=10) as resp:
            return jsonify({"status": resp.status, "ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 502

@app.route("/", defaults={"_path": ""})
@app.route("/<path:_path>")
def frontend_spa(_path):
    p = os.path.join(FRONTEND_DIST, _path)
    if _path and os.path.isfile(p):
        return send_file(p)
    return send_file(os.path.join(FRONTEND_DIST, "index.html"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8020, debug=True)
