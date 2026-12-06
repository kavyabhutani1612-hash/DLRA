"""Digital Legal Rights and Awareness — backend (FastAPI + SQLite).

Features: phone-OTP login, lawyer verification (admin), private user<->lawyer
consultations with chat, public question board with PII filter + reports,
complaint-tracker sync, account export/delete, AI proxy, admin APIs.
Run: pip install -r requirements.txt && uvicorn main:app --reload
"""
import os, re, json, uuid, time, sqlite3, secrets, hashlib, hmac, collections, logging
from contextlib import contextmanager
from typing import Optional
import jwt, httpx
from fastapi import FastAPI, HTTPException, Header, Request, Depends, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

log = logging.getLogger("dlra")
ENV = os.getenv("ENV", "development")
PROD = ENV == "production"
DB_PATH = os.getenv("DB_PATH", "app.db")
JWT_SECRET = os.getenv("JWT_SECRET")
if PROD and not JWT_SECRET:
    raise RuntimeError("Set JWT_SECRET in production.")
JWT_SECRET = JWT_SECRET or secrets.token_hex(32)       # dev only: tokens reset on restart
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")      # server-side only
MODEL = os.getenv("MODEL", "claude-sonnet-4-6")
DEV_OTP = os.getenv("DEV_OTP") == "1" and not PROD      # returns the OTP in the API response (testing only)
SMS_PROVIDER = os.getenv("SMS_PROVIDER", "")            # "twilio_verify", "twilio" (legacy SMS), or ""
TWILIO_SID = os.getenv("TWILIO_SID") or os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_TOKEN = os.getenv("TWILIO_TOKEN") or os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_FROM = os.getenv("TWILIO_FROM")
TWILIO_VERIFY_SERVICE_SID = os.getenv("TWILIO_VERIFY_SERVICE_SID")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
ALLOWED_ORIGINS = [o for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o]

app = FastAPI(title="Digital Legal Rights and Awareness API")
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    r = await call_next(request)
    r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN", "Referrer-Policy": "same-origin"})
    return r


@contextmanager
def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT UNIQUE, name TEXT DEFAULT '', created INTEGER, banned INTEGER DEFAULT 0, state TEXT DEFAULT '', district TEXT DEFAULT '', pincode TEXT DEFAULT '', lang TEXT DEFAULT 'en', email TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS otps(phone TEXT PRIMARY KEY, code_hash TEXT, expires INTEGER, attempts INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS lawyers(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER UNIQUE, name TEXT, spec TEXT, city TEXT, exp TEXT, contact TEXT DEFAULT '', bio TEXT, enrollment_no TEXT, status TEXT DEFAULT 'pending', created INTEGER);
        CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, text TEXT, category TEXT, ts INTEGER, hidden INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, lawyer_user_id INTEGER, author TEXT, text TEXT, ts INTEGER);
        CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, reason TEXT, ts INTEGER, resolved INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS consultations(id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER, lawyer_id INTEGER, subject TEXT, status TEXT DEFAULT 'requested', created INTEGER);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, consultation_id INTEGER, sender_id INTEGER, text TEXT, ts INTEGER, read INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS tracker(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, title TEXT, ref TEXT, due TEXT, note TEXT, status TEXT, updated INTEGER);
        CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, up INTEGER, ts INTEGER);
        CREATE TABLE IF NOT EXISTS contact_messages(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, name TEXT, contact TEXT, message TEXT, ts INTEGER, status TEXT DEFAULT 'open');
        CREATE TABLE IF NOT EXISTS complaints(id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT, user_id INTEGER, category TEXT, title TEXT, description TEXT, fields TEXT, incident_date TEXT, amount TEXT, state TEXT, district TEXT, relief TEXT, status TEXT DEFAULT 'prepared', official_channel TEXT DEFAULT '', official_ref TEXT DEFAULT '', filed_on TEXT DEFAULT '', next_followup TEXT DEFAULT '', outcome TEXT DEFAULT '', created INTEGER, updated INTEGER);
        CREATE TABLE IF NOT EXISTS complaint_events(id INTEGER PRIMARY KEY AUTOINCREMENT, complaint_id INTEGER, kind TEXT, text TEXT, ts INTEGER);
        CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY AUTOINCREMENT, complaint_id INTEGER, filename TEXT, size INTEGER, path TEXT, ts INTEGER);
        """)
        for col in ("state", "district", "pincode", "email"):          # migrate databases created by an older version
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
        try:
            c.execute("ALTER TABLE users ADD COLUMN lang TEXT DEFAULT 'en'")
        except sqlite3.OperationalError:
            pass


init_db()

# ---------------- helpers ----------------
_hits = collections.defaultdict(collections.deque)


def rate_limit(key: str, limit: int, per: int = 60):
    q, now = _hits[key], time.time()
    while q and now - q[0] > per:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests. Please wait a little and try again.")
    q.append(now)


def ip(request: Request):
    return request.client.host if request.client else "x"


def norm_phone(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    if d.startswith("91") and len(d) == 12:
        d = d[2:]
    if d.startswith("0") and len(d) == 11:
        d = d[1:]
    if not re.fullmatch(r"[6-9]\d{9}", d):
        raise HTTPException(400, "Enter a valid 10-digit Indian mobile number.")
    return "+91" + d


def otp_hash(phone, code):
    return hashlib.sha256(f"{code}:{phone}:{JWT_SECRET}".encode()).hexdigest()


def twilio_verify_request(path: str, data: dict):
    if not (TWILIO_SID and TWILIO_TOKEN and TWILIO_VERIFY_SERVICE_SID):
        raise HTTPException(503, "Twilio Verify is not fully configured on the server.")
    url = f"https://verify.twilio.com/v2/Services/{TWILIO_VERIFY_SERVICE_SID}/{path}"
    try:
        response = httpx.post(url, auth=(TWILIO_SID, TWILIO_TOKEN), data=data, timeout=15)
    except httpx.RequestError:
        log.exception("Twilio Verify request failed")
        raise HTTPException(502, "Could not contact the SMS provider. Please try again.")
    if response.status_code >= 300:
        # Do not expose provider response bodies or credentials to the client.
        log.error("Twilio Verify returned HTTP %s", response.status_code)
        raise HTTPException(502, "SMS verification provider rejected the request. Check server configuration and provider logs.")
    try:
        return response.json()
    except ValueError:
        raise HTTPException(502, "Unexpected response from SMS verification provider.")


def send_sms(phone: str, text: str):
    if SMS_PROVIDER == "twilio" and TWILIO_SID and TWILIO_TOKEN and TWILIO_FROM:
        r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}/Messages.json",
                       auth=(TWILIO_SID, TWILIO_TOKEN), data={"To": phone, "From": TWILIO_FROM, "Body": text}, timeout=15)
        if r.status_code >= 300:
            log.error("SMS failed: HTTP %s", r.status_code)
            raise HTTPException(502, "Could not send the SMS. Try again.")
    elif DEV_OTP:
        log.warning("DEV OTP for %s: %s", phone, text)
    else:
        raise HTTPException(503, "SMS is not configured on the server.")


def make_token(uid: int) -> str:
    return jwt.encode({"sub": str(uid), "exp": int(time.time()) + 14 * 86400}, JWT_SECRET, algorithm="HS256")


def optional_user(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        uid = int(jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])["sub"])
    except Exception:
        raise HTTPException(401, "Session expired. Please log in again.")
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise HTTPException(401, "Account not found.")
    if u["banned"]:
        raise HTTPException(403, "This account has been suspended.")
    return u


def user_required(u=Depends(optional_user)):
    if not u:
        raise HTTPException(401, "Please log in with your phone number.")
    return u


def approved_lawyer(u=Depends(user_required)):
    with db() as c:
        l = c.execute("SELECT * FROM lawyers WHERE user_id=? AND status='approved'", (u["id"],)).fetchone()
    if not l:
        raise HTTPException(403, "Only verified lawyers can do this.")
    return l


def admin_required(x_admin_token: Optional[str] = Header(None)):
    if not ADMIN_TOKEN:
        raise HTTPException(503, "Admin is disabled: set ADMIN_TOKEN on the server.")
    if not x_admin_token or not hmac.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(401, "Wrong admin token.")


PII = [re.compile(r"[6-9]\d{9}"), re.compile(r"\d{12}"), re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")]


def check_pii(text: str):
    flat = re.sub(r"[\s\-]", "", text)
    if any(p.search(flat) for p in PII):
        raise HTTPException(400, "Please remove phone numbers, email IDs and Aadhaar numbers from public posts.")


# ---------------- models ----------------
class PhoneIn(BaseModel):
    phone: str
    mode: str = ""          # 'register' | 'login' | '' (either)


class VerifyIn(BaseModel):
    phone: str
    code: str = Field(min_length=6, max_length=6)
    name: str = Field(default="", max_length=60)
    state: str = Field(default="", max_length=40)
    district: str = Field(default="", max_length=60)
    pincode: str = Field(default="", max_length=6)
    lang: str = Field(default="en", max_length=2)


class NameIn(BaseModel):
    name: Optional[str] = Field(default=None, max_length=60)
    state: Optional[str] = Field(default=None, max_length=40)
    district: Optional[str] = Field(default=None, max_length=60)
    pincode: Optional[str] = Field(default=None, max_length=6)
    lang: Optional[str] = Field(default=None, max_length=2)
    email: Optional[str] = Field(default=None, max_length=80)


class LawyerIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    spec: str = Field(max_length=60)
    city: str = Field(default="", max_length=60)
    exp: str = Field(default="", max_length=30)
    contact: str = Field(default="", max_length=80)
    bio: str = Field(default="", max_length=400)
    enrollment_no: str = Field(min_length=3, max_length=40)


class CaseIn(BaseModel):
    text: str = Field(min_length=10, max_length=1500)
    category: str = Field(default="General", max_length=60)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)


class ReportIn(BaseModel):
    reason: str = Field(default="", max_length=200)


class ConsultIn(BaseModel):
    lawyer_id: int
    subject: str = Field(min_length=3, max_length=120)
    message: str = Field(min_length=5, max_length=1500)


class ActionIn(BaseModel):
    action: str


class TrackerIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    ref: str = Field(default="", max_length=60)
    due: str = Field(default="", max_length=12)
    note: str = Field(default="", max_length=300)
    status: str = Field(default="Preparing", max_length=20)


class TrackerPatch(BaseModel):
    status: Optional[str] = Field(default=None, max_length=20)
    note: Optional[str] = Field(default=None, max_length=300)
    due: Optional[str] = Field(default=None, max_length=12)


class GuidanceMsg(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=2500)


class GuidanceIn(BaseModel):
    issue: str = Field(min_length=2, max_length=2000)
    lang: str = "en"
    history: list[GuidanceMsg] = Field(default_factory=list, max_length=12)


class FeedbackIn(BaseModel):
    up: bool


# ---------------- auth ----------------
@app.get("/api/health")
def health():
    return {"ok": True, "ai": bool(ANTHROPIC_API_KEY), "sms": bool(SMS_PROVIDER) or DEV_OTP, "dev_otp": DEV_OTP}


@app.post("/api/auth/request-otp")
def request_otp(b: PhoneIn, request: Request):
    phone = norm_phone(b.phone)
    with db() as c:
        exists = c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone()
    if b.mode == "register" and exists:
        raise HTTPException(409, "This number is already registered. Please log in.")
    if b.mode == "login" and not exists:
        raise HTTPException(404, "This number is not registered. Please register first.")
    rate_limit("otp-ip:" + ip(request), 8, 600)
    rate_limit("otp-ph:" + phone, 3, 600)
    if SMS_PROVIDER == "twilio_verify":
        result = twilio_verify_request("Verifications", {"To": phone, "Channel": "sms"})
        if result.get("status") not in ("pending", "approved"):
            raise HTTPException(502, "The SMS verification could not be started.")
        return {"ok": True, "status": result.get("status")}

    # Legacy direct-SMS mode (or local development OTP mode).
    code = f"{secrets.randbelow(10**6):06d}"
    send_sms(phone, f"Your Digital Legal Rights & Awareness OTP is {code}. Valid for 5 minutes. Do not share it.")
    with db() as c:
        c.execute("INSERT OR REPLACE INTO otps(phone,code_hash,expires,attempts) VALUES(?,?,?,0)", (phone, otp_hash(phone, code), int(time.time()) + 300))
    return {"ok": True, "dev_code": code if DEV_OTP else None}


@app.post("/api/auth/verify-otp")
def verify_otp(b: VerifyIn, request: Request):
    phone = norm_phone(b.phone)
    rate_limit("ver-ip:" + ip(request), 20, 600)
    if SMS_PROVIDER == "twilio_verify":
        result = twilio_verify_request("VerificationCheck", {"To": phone, "Code": b.code})
        if result.get("status") != "approved":
            raise HTTPException(400, "Wrong or expired OTP. Request a new code.")
        with db() as c:
            u = c.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
            if not u:
                cur = c.execute("INSERT INTO users(phone,name,created,state,district,pincode,lang) VALUES(?,?,?,?,?,?,?)", (phone, b.name.strip(), int(time.time()), b.state, b.district, b.pincode, b.lang))
                u = c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
            elif u["banned"]:
                raise HTTPException(403, "This account has been suspended.")
            elif b.name.strip() and not u["name"]:
                c.execute("UPDATE users SET name=? WHERE id=?", (b.name.strip(), u["id"]))
        return {"token": make_token(u["id"])}

    with db() as c:
        o = c.execute("SELECT * FROM otps WHERE phone=?", (phone,)).fetchone()
        if not o or o["expires"] < time.time():
            raise HTTPException(400, "OTP expired. Request a new one.")
        if o["attempts"] >= 5:
            raise HTTPException(429, "Too many wrong attempts. Request a new OTP.")
        if not hmac.compare_digest(o["code_hash"], otp_hash(phone, b.code)):
            c.execute("UPDATE otps SET attempts=attempts+1 WHERE phone=?", (phone,))
            c.commit()
            raise HTTPException(400, "Wrong OTP.")
        c.execute("DELETE FROM otps WHERE phone=?", (phone,))
        u = c.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
        if not u:
            cur = c.execute("INSERT INTO users(phone,name,created,state,district,pincode,lang) VALUES(?,?,?,?,?,?,?)", (phone, b.name.strip(), int(time.time()), b.state, b.district, b.pincode, b.lang))
            u = c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        elif u["banned"]:
            raise HTTPException(403, "This account has been suspended.")
        elif b.name.strip() and not u["name"]:
            c.execute("UPDATE users SET name=? WHERE id=?", (b.name.strip(), u["id"]))
    return {"token": make_token(u["id"])}


def me_dict(u):
    with db() as c:
        l = c.execute("SELECT id,status FROM lawyers WHERE user_id=?", (u["id"],)).fetchone()
    return {"id": u["id"], "name": u["name"], "phone_masked": u["phone"][:3] + "XXXXX" + u["phone"][-3:],
            "state": u["state"], "district": u["district"], "pincode": u["pincode"], "lang": u["lang"], "email": u["email"],
            "lawyer_id": l["id"] if l else None, "lawyer_status": l["status"] if l else None}


@app.get("/api/me")
def me(u=Depends(user_required)):
    return me_dict(u)


@app.patch("/api/me")
def me_name(b: NameIn, u=Depends(user_required)):
    with db() as c:
        for col in ("name", "state", "district", "pincode", "lang", "email"):
            v = getattr(b, col)
            if v is not None:
                c.execute(f"UPDATE users SET {col}=? WHERE id=?", (v.strip(), u["id"]))
    return {"ok": True}


@app.get("/api/me/export")
def me_export(u=Depends(user_required)):
    with db() as c:
        q = lambda sql, *a: [dict(r) for r in c.execute(sql, a)]
        return {"profile": {"name": u["name"], "phone": u["phone"], "created": u["created"]},
                "lawyer_profile": q("SELECT name,spec,city,exp,bio,enrollment_no,status FROM lawyers WHERE user_id=?", u["id"]),
                "tracker": q("SELECT title,ref,due,note,status FROM tracker WHERE user_id=?", u["id"]),
                "public_questions": q("SELECT text,category,ts FROM cases WHERE user_id=?", u["id"]),
                "consultations": q("SELECT c.id,c.subject,c.status,c.created FROM consultations c LEFT JOIN lawyers l ON l.id=c.lawyer_id WHERE c.client_id=? OR l.user_id=?", u["id"], u["id"]),
                "complaints": q("SELECT ref,category,title,description,status,created FROM complaints WHERE user_id=?", u["id"]),
                "messages_sent": q("SELECT consultation_id,text,ts FROM messages WHERE sender_id=?", u["id"])}


@app.delete("/api/me")
def me_delete(u=Depends(user_required)):
    uid = u["id"]
    with db() as c:
        lw = c.execute("SELECT id FROM lawyers WHERE user_id=?", (uid,)).fetchone()
        ids = [r["id"] for r in c.execute("SELECT id FROM consultations WHERE client_id=? OR lawyer_id=?", (uid, lw["id"] if lw else -1))]
        for cid in ids:
            c.execute("DELETE FROM messages WHERE consultation_id=?", (cid,))
            c.execute("DELETE FROM consultations WHERE id=?", (cid,))
        for e in c.execute("SELECT e.path FROM evidence e JOIN complaints k ON k.id=e.complaint_id WHERE k.user_id=?", (uid,)).fetchall():
            try:
                os.remove(e["path"])
            except OSError:
                pass
        c.execute("DELETE FROM evidence WHERE complaint_id IN (SELECT id FROM complaints WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM complaint_events WHERE complaint_id IN (SELECT id FROM complaints WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM complaints WHERE user_id=?", (uid,))
        c.execute("DELETE FROM tracker WHERE user_id=?", (uid,))
        c.execute("DELETE FROM lawyers WHERE user_id=?", (uid,))
        c.execute("UPDATE cases SET user_id=NULL WHERE user_id=?", (uid,))   # public posts stay, anonymous
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


# ---------------- lawyers ----------------
@app.post("/api/lawyers/register")
def register_lawyer(b: LawyerIn, u=Depends(user_required)):
    rate_limit("lreg:" + str(u["id"]), 3, 3600)
    with db() as c:
        if c.execute("SELECT 1 FROM lawyers WHERE user_id=?", (u["id"],)).fetchone():
            raise HTTPException(409, "You already submitted a lawyer profile.")
        c.execute("INSERT INTO lawyers(user_id,name,spec,city,exp,contact,bio,enrollment_no,status,created) VALUES(?,?,?,?,?,?,?,?,'pending',?)",
                  (u["id"], b.name, b.spec, b.city, b.exp, b.contact, b.bio, b.enrollment_no, int(time.time())))
        if not u["name"]:
            c.execute("UPDATE users SET name=? WHERE id=?", (b.name, u["id"]))
    return {"ok": True, "status": "pending"}


@app.get("/api/lawyers")
def list_lawyers():
    with db() as c:
        rows = c.execute("SELECT id,name,spec,city,exp,contact,bio FROM lawyers WHERE status='approved' ORDER BY name").fetchall()
    return {"lawyers": [dict(r, verified=True) for r in rows]}


# ---------------- public question board ----------------
@app.get("/api/cases")
def list_cases():
    with db() as c:
        cases = [dict(r) for r in c.execute("SELECT id,text,category,ts FROM cases WHERE hidden=0 ORDER BY ts DESC LIMIT 100")]
        for cs in cases:
            cs["replies"] = [dict(r) for r in c.execute("SELECT author,text,ts FROM replies WHERE case_id=? ORDER BY ts", (cs["id"],))]
            cs["id"] = str(cs["id"])
    return {"cases": cases[::-1]}


@app.post("/api/cases")
def post_case(b: CaseIn, request: Request, u=Depends(optional_user)):
    rate_limit("case:" + ip(request), 5)
    check_pii(b.text)
    ts = int(time.time() * 1000)
    with db() as c:
        cur = c.execute("INSERT INTO cases(user_id,text,category,ts) VALUES(?,?,?,?)", (u["id"] if u else None, b.text, b.category, ts))
    return {"id": str(cur.lastrowid), "text": b.text, "category": b.category, "ts": ts, "replies": []}


@app.post("/api/cases/{case_id}/replies")
def reply_case(case_id: int, b: TextIn, lawyer=Depends(approved_lawyer)):
    check_pii(b.text)
    ts = int(time.time() * 1000)
    with db() as c:
        if not c.execute("SELECT 1 FROM cases WHERE id=? AND hidden=0", (case_id,)).fetchone():
            raise HTTPException(404, "Question not found.")
        c.execute("INSERT INTO replies(case_id,lawyer_user_id,author,text,ts) VALUES(?,?,?,?,?)", (case_id, lawyer["user_id"], lawyer["name"], b.text, ts))
    return {"author": lawyer["name"], "text": b.text, "ts": ts}


@app.post("/api/cases/{case_id}/report")
def report_case(case_id: int, b: ReportIn, request: Request):
    rate_limit("rep:" + ip(request), 10)
    with db() as c:
        if not c.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
            raise HTTPException(404, "Question not found.")
        c.execute("INSERT INTO reports(case_id,reason,ts) VALUES(?,?,?)", (case_id, b.reason, int(time.time())))
        n = c.execute("SELECT COUNT(*) n FROM reports WHERE case_id=? AND resolved=0", (case_id,)).fetchone()["n"]
        if n >= 3:                                                   # auto-hide until admin reviews
            c.execute("UPDATE cases SET hidden=1 WHERE id=?", (case_id,))
    return {"ok": True}


# ---------------- private consultations ----------------
def my_consult(c, cid, u):
    row = c.execute("SELECT c.*, l.user_id lawyer_user, l.name lawyer_name FROM consultations c JOIN lawyers l ON l.id=c.lawyer_id WHERE c.id=?", (cid,)).fetchone()
    if not row or u["id"] not in (row["client_id"], row["lawyer_user"]):
        raise HTTPException(404, "Consultation not found.")       # same error for 'not yours' -> no leaking
    return row, ("client" if u["id"] == row["client_id"] else "lawyer")


@app.post("/api/consultations")
def start_consult(b: ConsultIn, u=Depends(user_required)):
    rate_limit("cons:" + str(u["id"]), 5)
    now = int(time.time())
    with db() as c:
        l = c.execute("SELECT * FROM lawyers WHERE id=? AND status='approved'", (b.lawyer_id,)).fetchone()
        if not l:
            raise HTTPException(404, "Lawyer not found.")
        if l["user_id"] == u["id"]:
            raise HTTPException(400, "You cannot consult yourself.")
        cur = c.execute("INSERT INTO consultations(client_id,lawyer_id,subject,status,created) VALUES(?,?,?,'requested',?)", (u["id"], l["id"], b.subject, now))
        c.execute("INSERT INTO messages(consultation_id,sender_id,text,ts) VALUES(?,?,?,?)", (cur.lastrowid, u["id"], b.message, now * 1000))
    return {"id": cur.lastrowid}


@app.get("/api/consultations")
def list_consults(u=Depends(user_required)):
    out = []
    with db() as c:
        rows = c.execute("""SELECT c.*, l.user_id lawyer_user, l.name lawyer_name, u.name client_name FROM consultations c
            JOIN lawyers l ON l.id=c.lawyer_id JOIN users u ON u.id=c.client_id
            WHERE c.client_id=? OR l.user_id=? ORDER BY c.created DESC""", (u["id"], u["id"])).fetchall()
        for r in rows:
            role = "client" if r["client_id"] == u["id"] else "lawyer"
            unread = c.execute("SELECT COUNT(*) n FROM messages WHERE consultation_id=? AND sender_id!=? AND read=0", (r["id"], u["id"])).fetchone()["n"]
            last = c.execute("SELECT text FROM messages WHERE consultation_id=? ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
            out.append({"id": r["id"], "subject": r["subject"], "status": r["status"], "role": role, "unread": unread,
                        "other": r["lawyer_name"] if role == "client" else (r["client_name"] or "Client"), "last": (last["text"][:80] if last else "")})
    return {"consultations": out}


@app.get("/api/consultations/{cid}")
def get_consult(cid: int, u=Depends(user_required)):
    with db() as c:
        row, role = my_consult(c, cid, u)
        c.execute("UPDATE messages SET read=1 WHERE consultation_id=? AND sender_id!=?", (cid, u["id"]))
        msgs = [{"mine": m["sender_id"] == u["id"], "text": m["text"], "ts": m["ts"]} for m in c.execute("SELECT * FROM messages WHERE consultation_id=? ORDER BY id", (cid,))]
        other = row["lawyer_name"] if role == "client" else (c.execute("SELECT name FROM users WHERE id=?", (row["client_id"],)).fetchone()["name"] or "Client")
    return {"id": cid, "subject": row["subject"], "status": row["status"], "role": role, "other": other, "messages": msgs}


@app.post("/api/consultations/{cid}/messages")
def send_msg(cid: int, b: TextIn, u=Depends(user_required)):
    rate_limit("msg:" + str(u["id"]), 20)
    with db() as c:
        row, role = my_consult(c, cid, u)
        if row["status"] in ("declined", "closed"):
            raise HTTPException(400, "This consultation is closed.")
        if role == "lawyer" and row["status"] == "requested":
            raise HTTPException(400, "Accept the request first.")
        ts = int(time.time() * 1000)
        c.execute("INSERT INTO messages(consultation_id,sender_id,text,ts) VALUES(?,?,?,?)", (cid, u["id"], b.text, ts))
    return {"mine": True, "text": b.text, "ts": ts}


@app.post("/api/consultations/{cid}/status")
def consult_status(cid: int, b: ActionIn, u=Depends(user_required)):
    with db() as c:
        row, role = my_consult(c, cid, u)
        if b.action in ("accept", "decline"):
            if role != "lawyer" or row["status"] != "requested":
                raise HTTPException(400, "Only the lawyer can accept or decline a new request.")
            new = "accepted" if b.action == "accept" else "declined"
        elif b.action == "close":
            if row["status"] in ("declined", "closed"):
                raise HTTPException(400, "Already closed.")
            new = "closed"
        else:
            raise HTTPException(400, "Unknown action.")
        c.execute("UPDATE consultations SET status=? WHERE id=?", (new, cid))
    return {"status": new}


# ---------------- tracker sync ----------------
@app.get("/api/tracker")
def tracker_list(u=Depends(user_required)):
    with db() as c:
        return {"items": [dict(r) for r in c.execute("SELECT id,title,ref,due,note,status FROM tracker WHERE user_id=? ORDER BY id", (u["id"],))]}


@app.post("/api/tracker")
def tracker_add(b: TrackerIn, u=Depends(user_required)):
    with db() as c:
        if c.execute("SELECT COUNT(*) n FROM tracker WHERE user_id=?", (u["id"],)).fetchone()["n"] >= 100:
            raise HTTPException(400, "Tracker limit reached.")
        cur = c.execute("INSERT INTO tracker(user_id,title,ref,due,note,status,updated) VALUES(?,?,?,?,?,?,?)", (u["id"], b.title, b.ref, b.due, b.note, b.status, int(time.time())))
    return {"id": cur.lastrowid}


@app.patch("/api/tracker/{tid}")
def tracker_patch(tid: int, b: TrackerPatch, u=Depends(user_required)):
    with db() as c:
        if not c.execute("SELECT 1 FROM tracker WHERE id=? AND user_id=?", (tid, u["id"])).fetchone():
            raise HTTPException(404, "Not found.")
        for col in ("status", "note", "due"):
            v = getattr(b, col)
            if v is not None:
                c.execute(f"UPDATE tracker SET {col}=?, updated=? WHERE id=?", (v, int(time.time()), tid))
    return {"ok": True}


@app.delete("/api/tracker/{tid}")
def tracker_del(tid: int, u=Depends(user_required)):
    with db() as c:
        c.execute("DELETE FROM tracker WHERE id=? AND user_id=?", (tid, u["id"]))
    return {"ok": True}


# ---------------- AI proxy + feedback ----------------
GUIDE_SYSTEM = """You are the legal-rights assistant inside "Digital Legal Rights and Awareness", an Indian civic app. People describe real problems: online fraud, consumer, bank/UPI, loan apps, unpaid money, tenancy, salary and workplace, police/FIR/arrest, government delay, women and child safety, family, property, inheritance, traffic, medical, builders, education, lost phone or documents, and anything else legal in India. Even if the problem is not in the app, still help fully with general Indian-law guidance. Talk like a warm, street-smart friend who happens to know the law, the way a good chat assistant does: natural, caring, never robotic or preachy. If the person writes Hinglish (Hindi in Roman letters), reply in friendly Hinglish; if they write Hindi, reply in Hindi.
How to answer:
- Start with one short, human sentence acknowledging the feeling and the situation (scared, angry, cheated, worried). If it is a real emergency, say 112 first. Then explain in plain words what is going on and what the person's rights are.
- Give the next steps in order, each with a short reason why it matters. Name real Indian helplines and portals where useful: 1930 and cybercrime.gov.in (cyber fraud), 1915 and e-Jagriti (consumer), 15100 NALSA (free legal aid), 181 (women), 1098 (child), 112 (emergency), 14448 (RBI complaints), 14567 (Elderline), Labour Commissioner (wages), e-Courts (case status).
- Say what to avoid (for example paying a "fee" to recover money, sharing OTP, deleting chats or evidence).
- If important details are missing (amount, dates, whether something is in writing, whether money was already paid), ask one or two specific questions at the end. Use the earlier conversation; do not repeat advice already given, build on it.
- If they ask for a draft complaint or notice, write it ready to copy with placeholders in [brackets].
- Name laws only when you are confident; never invent section numbers; never promise outcomes. If someone is in danger, tell them to call 112 first.
- Simple words, short paragraphs, light markdown only (**bold**, "-" bullets, numbered steps). Usually 120-250 words. End a first answer with one line: general information, not legal advice from a lawyer."""


@app.post("/api/guidance")
def guidance(b: GuidanceIn, request: Request, u=Depends(optional_user)):
    rate_limit("ai:" + (str(u["id"]) if u else ip(request)), 20)
    if not ANTHROPIC_API_KEY:
        raise HTTPException(503, "AI guidance is not configured on the server.")
    lang = "simple Hindi in Devanagari script" if b.lang == "hi" else "the same language the user wrote in (English, Hindi or Hinglish)"
    msgs = [{"role": m.role, "content": m.content} for m in b.history[-10:]]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    clean = []
    for m in msgs:  # the API needs alternating roles
        if clean and clean[-1]["role"] == m["role"]:
            clean[-1]["content"] += "\n" + m["content"]
        else:
            clean.append(dict(m))
    msgs = clean
    if msgs and msgs[-1]["role"] == "user":
        msgs.pop()
    msgs.append({"role": "user", "content": b.issue})
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages",
                       headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                       json={"model": MODEL, "max_tokens": 1200, "system": GUIDE_SYSTEM + "\nReply language: " + lang,
                             "messages": msgs}, timeout=45)
        r.raise_for_status()
        text = "".join(x.get("text", "") for x in r.json().get("content", []) if x.get("type") == "text").strip()
    except Exception:
        raise HTTPException(502, "Could not reach the AI service. Please try again.")
    if not text:
        raise HTTPException(502, "Empty answer from the AI service.")
    return {"answer": text}


@app.post("/api/feedback")
def feedback(b: FeedbackIn):
    with db() as c:
        c.execute("INSERT INTO feedback(up,ts) VALUES(?,?)", (int(b.up), int(time.time())))
    return {"ok": True}


# ---------------- complaints: in-app case file + tracking ----------------
CP_STATUS = {"prepared", "filed", "in_progress", "escalated", "resolved", "closed"}


class ComplaintIn(BaseModel):
    category: str = Field(min_length=2, max_length=30)
    title: str = Field(min_length=3, max_length=150)
    description: str = Field(min_length=10, max_length=4000)
    fields: dict = Field(default_factory=dict)
    incident_date: str = Field(default="", max_length=25)
    amount: str = Field(default="", max_length=20)
    state: str = Field(default="", max_length=40)
    district: str = Field(default="", max_length=60)
    relief: str = Field(default="", max_length=500)
    next_followup: str = Field(default="", max_length=12)


class ComplaintPatch(BaseModel):
    status: Optional[str] = Field(default=None, max_length=20)
    next_followup: Optional[str] = Field(default=None, max_length=12)
    outcome: Optional[str] = Field(default=None, max_length=500)
    relief: Optional[str] = Field(default=None, max_length=500)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class FiledIn(BaseModel):
    channel: str = Field(default="", max_length=80)
    official_ref: str = Field(default="", max_length=80)
    filed_on: str = Field(default="", max_length=12)
    next_followup: str = Field(default="", max_length=12)


def add_event(c, cid, kind, text):
    c.execute("INSERT INTO complaint_events(complaint_id,kind,text,ts) VALUES(?,?,?,?)", (cid, kind, text, int(time.time() * 1000)))


def my_complaint(c, cid, u):
    row = c.execute("SELECT * FROM complaints WHERE id=? AND user_id=?", (cid, u["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Complaint not found.")
    return row


def complaint_dict(c, row, full=False):
    d = {k: row[k] for k in ("id", "ref", "category", "title", "status", "next_followup", "state", "district", "created", "updated")}
    if full:
        d.update({k: row[k] for k in ("description", "incident_date", "amount", "relief", "official_channel", "official_ref", "filed_on", "outcome")})
        d["fields"] = json.loads(row["fields"] or "{}")
        d["events"] = [dict(r) for r in c.execute("SELECT kind,text,ts FROM complaint_events WHERE complaint_id=? ORDER BY id", (row["id"],))]
        d["evidence"] = [dict(r) for r in c.execute("SELECT id,filename,size FROM evidence WHERE complaint_id=? ORDER BY id", (row["id"],))]
    return d


@app.post("/api/complaints")
def create_complaint(b: ComplaintIn, u=Depends(user_required)):
    rate_limit("cmp:" + str(u["id"]), 10, 3600)
    fj = json.dumps(b.fields, ensure_ascii=False)
    if len(fj) > 6000:
        raise HTTPException(400, "Too much data in the form fields.")
    now = int(time.time())
    with db() as c:
        cur = c.execute("INSERT INTO complaints(user_id,category,title,description,fields,incident_date,amount,state,district,relief,status,next_followup,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,'prepared',?,?,?)",
                        (u["id"], b.category, b.title, b.description, fj, b.incident_date, b.amount, b.state, b.district, b.relief, b.next_followup, now, now))
        cid = cur.lastrowid
        ref = f"DLRA-{time.strftime('%Y')}-{cid:06d}"
        c.execute("UPDATE complaints SET ref=? WHERE id=?", (ref, cid))
        add_event(c, cid, "created", "Complaint prepared in the app.")
    return {"id": cid, "ref": ref}


@app.get("/api/complaints")
def list_complaints(u=Depends(user_required)):
    with db() as c:
        rows = c.execute("SELECT * FROM complaints WHERE user_id=? ORDER BY updated DESC", (u["id"],)).fetchall()
        return {"complaints": [complaint_dict(c, r) for r in rows]}


@app.get("/api/complaints/{cid}")
def get_complaint(cid: int, u=Depends(user_required)):
    with db() as c:
        return complaint_dict(c, my_complaint(c, cid, u), True)


@app.patch("/api/complaints/{cid}")
def patch_complaint(cid: int, b: ComplaintPatch, u=Depends(user_required)):
    with db() as c:
        row = my_complaint(c, cid, u)
        if b.status is not None:
            if b.status not in CP_STATUS:
                raise HTTPException(400, "Unknown status.")
            if b.status != row["status"]:
                add_event(c, cid, "status", "Status changed to " + b.status)
            c.execute("UPDATE complaints SET status=? WHERE id=?", (b.status, cid))
        for col in ("next_followup", "outcome", "relief"):
            v = getattr(b, col)
            if v is not None:
                c.execute(f"UPDATE complaints SET {col}=? WHERE id=?", (v, cid))
        c.execute("UPDATE complaints SET updated=? WHERE id=?", (int(time.time()), cid))
    return {"ok": True}


@app.post("/api/complaints/{cid}/events")
def complaint_note(cid: int, b: NoteIn, u=Depends(user_required)):
    with db() as c:
        my_complaint(c, cid, u)
        add_event(c, cid, "note", b.text)
        c.execute("UPDATE complaints SET updated=? WHERE id=?", (int(time.time()), cid))
    return {"ok": True}


@app.post("/api/complaints/{cid}/filed")
def complaint_filed(cid: int, b: FiledIn, u=Depends(user_required)):
    with db() as c:
        my_complaint(c, cid, u)
        c.execute("UPDATE complaints SET status='filed', official_channel=?, official_ref=?, filed_on=?, next_followup=?, updated=? WHERE id=?",
                  (b.channel, b.official_ref, b.filed_on, b.next_followup, int(time.time()), cid))
        add_event(c, cid, "filed", f"Registered with {b.channel or 'the official channel'}" + (f" — reference {b.official_ref}" if b.official_ref else ""))
    return {"ok": True}


@app.delete("/api/complaints/{cid}")
def delete_complaint(cid: int, u=Depends(user_required)):
    with db() as c:
        my_complaint(c, cid, u)
        for e in c.execute("SELECT path FROM evidence WHERE complaint_id=?", (cid,)).fetchall():
            try:
                os.remove(e["path"])
            except OSError:
                pass
        for t in ("evidence", "complaint_events"):
            c.execute(f"DELETE FROM {t} WHERE complaint_id=?", (cid,))
        c.execute("DELETE FROM complaints WHERE id=?", (cid,))
    return {"ok": True}


@app.post("/api/complaints/{cid}/evidence")
async def upload_evidence(cid: int, file: UploadFile = File(...), u=Depends(user_required)):
    rate_limit("up:" + str(u["id"]), 10)
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "File is larger than 5 MB.")
    ext = ".png" if data.startswith(b"\x89PNG") else ".jpg" if data.startswith(b"\xff\xd8\xff") else ".pdf" if data.startswith(b"%PDF") else ".webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None
    if not ext:
        raise HTTPException(400, "Only PNG, JPG, WEBP images or PDF files are allowed.")
    name = re.sub(r"[^\w.\- ]", "_", file.filename or "file")[:80]
    with db() as c:
        my_complaint(c, cid, u)
        if c.execute("SELECT COUNT(*) FROM evidence WHERE complaint_id=?", (cid,)).fetchone()[0] >= 10:
            raise HTTPException(400, "Maximum 10 files per complaint.")
        d = os.path.join(UPLOAD_DIR, str(u["id"]))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, uuid.uuid4().hex + ext)
        with open(path, "wb") as f:
            f.write(data)
        cur = c.execute("INSERT INTO evidence(complaint_id,filename,size,path,ts) VALUES(?,?,?,?,?)", (cid, name, len(data), path, int(time.time())))
        add_event(c, cid, "evidence", "Evidence added: " + name)
    return {"id": cur.lastrowid, "filename": name, "size": len(data)}


@app.get("/api/complaints/{cid}/evidence/{eid}")
def download_evidence(cid: int, eid: int, u=Depends(user_required)):
    with db() as c:
        my_complaint(c, cid, u)
        e = c.execute("SELECT * FROM evidence WHERE id=? AND complaint_id=?", (eid, cid)).fetchone()
    if not e or not os.path.exists(e["path"]):
        raise HTTPException(404, "File not found.")
    return FileResponse(e["path"], filename=e["filename"])


@app.delete("/api/complaints/{cid}/evidence/{eid}")
def delete_evidence(cid: int, eid: int, u=Depends(user_required)):
    with db() as c:
        my_complaint(c, cid, u)
        e = c.execute("SELECT * FROM evidence WHERE id=? AND complaint_id=?", (eid, cid)).fetchone()
        if e:
            try:
                os.remove(e["path"])
            except OSError:
                pass
            c.execute("DELETE FROM evidence WHERE id=?", (eid,))
    return {"ok": True}


@app.get("/api/reminders")
def reminders(u=Depends(user_required)):
    soon, today = time.strftime("%Y-%m-%d", time.localtime(time.time() + 2 * 86400)), time.strftime("%Y-%m-%d")
    with db() as c:
        rows = c.execute("SELECT id,ref,title,status,next_followup FROM complaints WHERE user_id=? AND status NOT IN ('resolved','closed') AND next_followup!='' AND next_followup<=? ORDER BY next_followup", (u["id"], soon)).fetchall()
    return {"reminders": [dict(r, overdue=r["next_followup"] < today) for r in rows]}


# ---------------- public complaint status lookup (tracking ID + registered mobile) ----------------
class TrackIn(BaseModel):
    ref: str = Field(min_length=6, max_length=30)
    phone: str = Field(min_length=10, max_length=20)


@app.post("/api/track")
def track_status(b: TrackIn, request: Request):
    rate_limit("track:" + ip(request), 10, 600)
    phone = norm_phone(b.phone)
    with db() as c:
        row = c.execute("SELECT k.* FROM complaints k JOIN users u ON u.id=k.user_id WHERE k.ref=? AND u.phone=?", (b.ref.strip().upper(), phone)).fetchone()
        if not row:
            raise HTTPException(404, "No complaint found for this tracking ID and mobile number.")
        events = [dict(r) for r in c.execute("SELECT kind,text,ts FROM complaint_events WHERE complaint_id=? AND kind IN ('created','status','filed') ORDER BY id", (row["id"],))]
    return {"ref": row["ref"], "category": row["category"], "title": row["title"], "status": row["status"], "state": row["state"], "district": row["district"],
            "official_channel": row["official_channel"], "official_ref": row["official_ref"], "filed_on": row["filed_on"], "next_followup": row["next_followup"], "created": row["created"], "events": events}   # private notes are never returned


# ---------------- contact / grievance form ----------------
class ContactIn(BaseModel):
    kind: str = Field(default="Feedback", max_length=40)
    name: str = Field(default="", max_length=60)
    contact: str = Field(default="", max_length=80)
    message: str = Field(min_length=10, max_length=2000)


@app.post("/api/contact")
def contact(b: ContactIn, request: Request):
    rate_limit("contact:" + ip(request), 3, 600)
    with db() as c:
        c.execute("INSERT INTO contact_messages(kind,name,contact,message,ts) VALUES(?,?,?,?,?)", (b.kind, b.name, b.contact, b.message, int(time.time())))
    return {"ok": True}


@app.get("/api/admin/contacts", dependencies=[Depends(admin_required)])
def admin_contacts(status: str = "open"):
    with db() as c:
        return {"messages": [dict(r) for r in c.execute("SELECT id,kind,name,contact,message,ts,status FROM contact_messages WHERE status=? ORDER BY id DESC LIMIT 200", (status,))]}


@app.post("/api/admin/contacts/{mid}/resolve", dependencies=[Depends(admin_required)])
def admin_contact_resolve(mid: int):
    with db() as c:
        c.execute("UPDATE contact_messages SET status='resolved' WHERE id=?", (mid,))
    return {"ok": True}


# ---------------- admin ----------------
@app.get("/api/admin/stats", dependencies=[Depends(admin_required)])
def admin_stats():
    with db() as c:
        n = lambda sql: c.execute(sql).fetchone()[0]
        return {"users": n("SELECT COUNT(*) FROM users"), "lawyers_pending": n("SELECT COUNT(*) FROM lawyers WHERE status='pending'"),
                "lawyers_approved": n("SELECT COUNT(*) FROM lawyers WHERE status='approved'"), "cases": n("SELECT COUNT(*) FROM cases"),
                "hidden_cases": n("SELECT COUNT(*) FROM cases WHERE hidden=1"), "open_reports": n("SELECT COUNT(*) FROM reports WHERE resolved=0"),
                "consultations": n("SELECT COUNT(*) FROM consultations"), "feedback_up": n("SELECT COUNT(*) FROM feedback WHERE up=1"),
                "feedback_down": n("SELECT COUNT(*) FROM feedback WHERE up=0")}


@app.get("/api/admin/complaint-stats", dependencies=[Depends(admin_required)])
def admin_complaint_stats():          # aggregate counts only: admins cannot read complaint contents
    with db() as c:
        g = lambda col: {r[0] or "unknown": r[1] for r in c.execute(f"SELECT {col}, COUNT(*) FROM complaints GROUP BY {col}")}
        return {"by_category": g("category"), "by_status": g("status"), "by_state": g("state")}


@app.get("/api/admin/lawyers", dependencies=[Depends(admin_required)])
def admin_lawyers(status: str = "pending"):
    with db() as c:
        rows = c.execute("SELECT id,name,spec,city,exp,bio,enrollment_no,status FROM lawyers WHERE status=? ORDER BY created", (status,)).fetchall()
    return {"lawyers": [dict(r) for r in rows]}


@app.post("/api/admin/lawyers/{lid}/{action}", dependencies=[Depends(admin_required)])
def admin_lawyer_set(lid: int, action: str):
    if action not in ("approve", "reject"):
        raise HTTPException(400, "Action must be approve or reject.")
    with db() as c:
        c.execute("UPDATE lawyers SET status=? WHERE id=?", ("approved" if action == "approve" else "rejected", lid))
    return {"ok": True}


@app.get("/api/admin/reports", dependencies=[Depends(admin_required)])
def admin_reports():
    with db() as c:
        rows = c.execute("SELECT r.id rid, r.reason, c.id cid, c.text, c.hidden FROM reports r JOIN cases c ON c.id=r.case_id WHERE r.resolved=0 ORDER BY r.ts").fetchall()
    return {"reports": [dict(r) for r in rows]}


@app.post("/api/admin/cases/{cid}/{action}", dependencies=[Depends(admin_required)])
def admin_case(cid: int, action: str):
    with db() as c:
        if action == "delete":
            c.execute("DELETE FROM replies WHERE case_id=?", (cid,))
            c.execute("DELETE FROM reports WHERE case_id=?", (cid,))
            c.execute("DELETE FROM cases WHERE id=?", (cid,))
        elif action in ("hide", "restore"):
            c.execute("UPDATE cases SET hidden=? WHERE id=?", (1 if action == "hide" else 0, cid))
            if action == "restore":
                c.execute("UPDATE reports SET resolved=1 WHERE case_id=?", (cid,))
        else:
            raise HTTPException(400, "Action must be delete, hide or restore.")
    return {"ok": True}


@app.post("/api/admin/users/{uid}/{action}", dependencies=[Depends(admin_required)])
def admin_user(uid: int, action: str):
    if action not in ("ban", "unban"):
        raise HTTPException(400, "Action must be ban or unban.")
    with db() as c:
        c.execute("UPDATE users SET banned=? WHERE id=?", (1 if action == "ban" else 0, uid))
    return {"ok": True}


_static = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(_static):
    app.mount("/", StaticFiles(directory=_static, html=True), name="static")   # keep LAST
