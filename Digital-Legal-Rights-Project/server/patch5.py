p='main.py'; s=open(p,encoding='utf8').read()
def rn(o,n):
    global s
    assert o in s,o[:70]; s=s.replace(o,n,1)
rn("import os, re, time,","import os, re, json, uuid, time,")
rn("from fastapi import FastAPI, HTTPException, Header, Request, Depends","from fastapi import FastAPI, HTTPException, Header, Request, Depends, UploadFile, File\nfrom fastapi.responses import FileResponse")
rn('ALLOWED_ORIGINS =','UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")\nALLOWED_ORIGINS =')
rn("name TEXT DEFAULT '', created INTEGER, banned INTEGER DEFAULT 0);","name TEXT DEFAULT '', created INTEGER, banned INTEGER DEFAULT 0, state TEXT DEFAULT '', district TEXT DEFAULT '', pincode TEXT DEFAULT '', lang TEXT DEFAULT 'en', email TEXT DEFAULT '');")
rn('''CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, up INTEGER, ts INTEGER);
        """)''','''CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, up INTEGER, ts INTEGER);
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
            pass''')
rn("class PhoneIn(BaseModel):\n    phone: str","class PhoneIn(BaseModel):\n    phone: str\n    mode: str = \"\"          # 'register' | 'login' | '' (either)")
rn('''    code: str = Field(min_length=6, max_length=6)
    name: str = Field(default="", max_length=60)''','''    code: str = Field(min_length=6, max_length=6)
    name: str = Field(default="", max_length=60)
    state: str = Field(default="", max_length=40)
    district: str = Field(default="", max_length=60)
    pincode: str = Field(default="", max_length=6)
    lang: str = Field(default="en", max_length=2)''')
rn("class NameIn(BaseModel):\n    name: str = Field(max_length=60)","class NameIn(BaseModel):\n    name: Optional[str] = Field(default=None, max_length=60)\n    state: Optional[str] = Field(default=None, max_length=40)\n    district: Optional[str] = Field(default=None, max_length=60)\n    pincode: Optional[str] = Field(default=None, max_length=6)\n    lang: Optional[str] = Field(default=None, max_length=2)\n    email: Optional[str] = Field(default=None, max_length=80)")
rn('''    phone = norm_phone(b.phone)
    rate_limit("otp-ip:" + ip(request), 8, 600)''','''    phone = norm_phone(b.phone)
    with db() as c:
        exists = c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone()
    if b.mode == "register" and exists:
        raise HTTPException(409, "This number is already registered. Please log in.")
    if b.mode == "login" and not exists:
        raise HTTPException(404, "This number is not registered. Please register first.")
    rate_limit("otp-ip:" + ip(request), 8, 600)''')
rn('INSERT INTO users(phone,name,created) VALUES(?,?,?)", (phone, b.name.strip(), int(time.time())))','INSERT INTO users(phone,name,created,state,district,pincode,lang) VALUES(?,?,?,?,?,?,?)", (phone, b.name.strip(), int(time.time()), b.state, b.district, b.pincode, b.lang))')
rn('"lawyer_id": l["id"] if l else None, "lawyer_status": l["status"] if l else None}','"state": u["state"], "district": u["district"], "pincode": u["pincode"], "lang": u["lang"], "email": u["email"],\n            "lawyer_id": l["id"] if l else None, "lawyer_status": l["status"] if l else None}')
rn('''    with db() as c:
        c.execute("UPDATE users SET name=? WHERE id=?", (b.name.strip(), u["id"]))
    return {"ok": True}''','''    with db() as c:
        for col in ("name", "state", "district", "pincode", "lang", "email"):
            v = getattr(b, col)
            if v is not None:
                c.execute(f"UPDATE users SET {col}=? WHERE id=?", (v.strip(), u["id"]))
    return {"ok": True}''')
rn('                "messages_sent": q(','                "complaints": q("SELECT ref,category,title,description,status,created FROM complaints WHERE user_id=?", u["id"]),\n                "messages_sent": q(')
rn('        c.execute("DELETE FROM tracker WHERE user_id=?", (uid,))\n        c.execute("DELETE FROM lawyers','''        for e in c.execute("SELECT e.path FROM evidence e JOIN complaints k ON k.id=e.complaint_id WHERE k.user_id=?", (uid,)).fetchall():
            try:
                os.remove(e["path"])
            except OSError:
                pass
        c.execute("DELETE FROM evidence WHERE complaint_id IN (SELECT id FROM complaints WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM complaint_events WHERE complaint_id IN (SELECT id FROM complaints WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM complaints WHERE user_id=?", (uid,))
        c.execute("DELETE FROM tracker WHERE user_id=?", (uid,))
        c.execute("DELETE FROM lawyers''')
NEW='''# ---------------- complaints: in-app case file + tracking ----------------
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
    ext = ".png" if data.startswith(b"\\x89PNG") else ".jpg" if data.startswith(b"\\xff\\xd8\\xff") else ".pdf" if data.startswith(b"%PDF") else ".webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None
    if not ext:
        raise HTTPException(400, "Only PNG, JPG, WEBP images or PDF files are allowed.")
    name = re.sub(r"[^\\w.\\- ]", "_", file.filename or "file")[:80]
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


'''
rn('# ---------------- admin ----------------',NEW+'# ---------------- admin ----------------')
rn('@app.get("/api/admin/lawyers", dependencies','''@app.get("/api/admin/complaint-stats", dependencies=[Depends(admin_required)])
def admin_complaint_stats():          # aggregate counts only: admins cannot read complaint contents
    with db() as c:
        g = lambda col: {r[0] or "unknown": r[1] for r in c.execute(f"SELECT {col}, COUNT(*) FROM complaints GROUP BY {col}")}
        return {"by_category": g("category"), "by_status": g("status"), "by_state": g("state")}


@app.get("/api/admin/lawyers", dependencies''')
open(p,'w',encoding='utf8').write(s)
