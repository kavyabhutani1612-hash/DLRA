#!/usr/bin/env python3
"""Live check of every backend service.
Usage:  python selfcheck.py [base_url]        e.g. python selfcheck.py http://127.0.0.1:8000
Tip:    set ADMIN_TOKEN (same as the server) to test the admin APIs too.
Needs the server started with DEV_OTP=1 (start-local scripts do this) so OTPs can be read automatically."""
import sys, os, random, httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
ADMIN = os.getenv("ADMIN_TOKEN", "")
res = {"pass": 0, "fail": 0, "skip": 0}
c = httpx.Client(base_url=BASE, timeout=30)


def check(name, ok, info=""):
    res["pass" if ok else "fail"] += 1
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"   ({info})" if info else ""))
    return ok


def skip(name, why):
    res["skip"] += 1
    print(f"  SKIP  {name}   ({why})")


def phone():
    return "9" + str(random.randint(10**8, 10**9 - 1))


def signup(name, state="Haryana"):
    p = phone()
    r = c.post("/api/auth/request-otp", json={"phone": p, "mode": "register"})
    code = r.json().get("dev_code") if r.status_code == 200 else None
    if not code:
        return None, p, r
    t = c.post("/api/auth/verify-otp", json={"phone": p, "code": code, "name": name, "state": state, "district": "Panipat"}).json().get("token")
    return ({"Authorization": "Bearer " + t} if t else None), p, r


print(f"\nChecking backend at {BASE}\n")
try:
    h = c.get("/api/health")
except Exception as e:
    print(f"  FAIL  Server is not reachable: {e}\n  -> Start it with start-local.bat / ./start-local.sh first.")
    sys.exit(1)
info = h.json()
check("Server reachable (/api/health)", h.status_code == 200)
print(f"        SMS: {'test mode (OTP returned by API)' if info.get('dev_otp') else 'configured' if info.get('sms') else 'NOT configured'} | AI guidance: {'configured' if info.get('ai') else 'NOT configured (needs ANTHROPIC_API_KEY)'}")
check("Frontend served at /", c.get("/").status_code == 200 and "Digital Legal Rights" in c.get("/").text)
check("Admin page served", c.get("/admin.html").status_code == 200)
check("PWA files (manifest.json, sw.js)", c.get("/manifest.json").status_code == 200 and c.get("/sw.js").status_code == 200)

A, pa, r = signup("Check User")
if not A:
    skip("All login-based checks", "server is not in OTP test mode (DEV_OTP=1) or SMS is not configured: " + r.text[:80])
    print(f"\nResult: {res['pass']} passed, {res['fail']} failed, {res['skip']} skipped")
    sys.exit(1 if res["fail"] else 0)
check("Register with phone OTP", True)
me = c.get("/api/me", headers=A).json()
check("Profile with location saved", me.get("state") == "Haryana" and me.get("district") == "Panipat")
check("Registering the same number again is refused", c.post("/api/auth/request-otp", json={"phone": pa, "mode": "register"}).status_code == 409)
code = c.post("/api/auth/request-otp", json={"phone": pa, "mode": "login"}).json().get("dev_code")
lt = c.post("/api/auth/verify-otp", json={"phone": pa, "code": code}).json().get("token") if code else None
check("Login with OTP (returning user)", bool(lt))
check("Unknown number cannot log in", c.post("/api/auth/request-otp", json={"phone": phone(), "mode": "login"}).status_code == 404)
check("Wrong OTP rejected", c.post("/api/auth/verify-otp", json={"phone": pa, "code": "000000"}).status_code == 400)
check("Profile update", c.patch("/api/me", json={"district": "Karnal"}, headers=A).status_code == 200 and c.get("/api/me", headers=A).json()["district"] == "Karnal")

# complaints
cid = c.post("/api/complaints", json={"category": "cyber_fin", "title": "UPI fraud", "description": "Lost money after a fraud call", "fields": {"txn": "T1"}, "state": "Haryana", "amount": "5000", "next_followup": "2020-01-01"}, headers=A).json()
check("Complaint created with tracking ID", str(cid.get("ref", "")).startswith("DLRA-"), cid.get("ref"))
cid = cid["id"]
check("Overdue follow-up shows in reminders", any(x["id"] == cid and x["overdue"] for x in c.get("/api/reminders", headers=A).json()["reminders"]))
c.post(f"/api/complaints/{cid}/filed", json={"channel": "cybercrime.gov.in", "official_ref": "ACK1", "filed_on": "2026-10-25", "next_followup": "2099-01-01"}, headers=A)
d = c.get(f"/api/complaints/{cid}", headers=A).json()
check("Official reference recorded, status = filed", d["status"] == "filed" and d["official_ref"] == "ACK1")
c.post(f"/api/complaints/{cid}/events", json={"text": "Called 1930"}, headers=A)
check("Timeline notes", any(e["kind"] == "note" for e in c.get(f"/api/complaints/{cid}", headers=A).json()["events"]))
png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
up = c.post(f"/api/complaints/{cid}/evidence", files={"file": ("proof.png", png, "image/png")}, headers=A)
check("Evidence upload", up.status_code == 200)
check("Evidence download", up.status_code == 200 and c.get(f"/api/complaints/{cid}/evidence/{up.json()['id']}", headers=A).content == png)
check("Bad file type blocked", c.post(f"/api/complaints/{cid}/evidence", files={"file": ("x.exe", b"MZ" + b"0" * 20, "application/octet-stream")}, headers=A).status_code == 400)
c.patch(f"/api/complaints/{cid}", json={"status": "resolved", "outcome": "Money frozen"}, headers=A)
check("Resolve with outcome", c.get(f"/api/complaints/{cid}", headers=A).json()["status"] == "resolved")

tk = c.post("/api/track", json={"ref": d["ref"], "phone": pa})
check("Public status lookup (tracking ID + mobile)", tk.status_code == 200 and tk.json()["official_ref"] == "ACK1")
check("Status lookup refuses a wrong mobile number", c.post("/api/track", json={"ref": d["ref"], "phone": phone()}).status_code == 404)

# tracker, board, misc
t = c.post("/api/tracker", json={"title": "Phone refund"}, headers=A).json()["id"]
c.patch(f"/api/tracker/{t}", json={"status": "Filed"}, headers=A)
check("Tracker sync", c.get("/api/tracker", headers=A).json()["items"][0]["status"] == "Filed")
check("Public board blocks phone numbers", c.post("/api/cases", json={"text": "Call me on 98765 43210 about my case"}).status_code == 400)
check("Public board accepts clean questions", c.post("/api/cases", json={"text": "Landlord is not returning my deposit"}, headers=A).status_code == 200)
g = c.post("/api/guidance", json={"issue": "UPI money deducted after a fraud call", "lang": "en"}, headers=A)
if info.get("ai"):
    check("AI guidance answers", g.status_code == 200 and len(g.json().get("answer", "")) > 20)
else:
    check("AI guidance reports 'not configured' cleanly (add ANTHROPIC_API_KEY to enable)", g.status_code == 503)
check("Feedback", c.post("/api/feedback", json={"up": True}).status_code == 200)
check("Contact & grievance form", c.post("/api/contact", json={"kind": "Feedback", "message": "Self-check message from the test script."}).status_code == 200)
check("Data export", "complaints" in c.get("/api/me/export", headers=A).json())

# lawyer + private consultation
B, pb, _ = signup("Adv. Check Lawyer")
O, po, _ = signup("Other User")
if B and O and ADMIN:
    check("Lawyer profile submitted (pending)", c.post("/api/lawyers/register", json={"name": "Adv. Check", "spec": "Consumer", "city": "Delhi", "exp": "5", "bio": "x", "enrollment_no": "D/1/2020"}, headers=B).status_code == 200)
    H = {"X-Admin-Token": ADMIN}
    pend = c.get("/api/admin/lawyers", headers=H)
    check("Admin sees pending lawyers", pend.status_code == 200 and len(pend.json()["lawyers"]) >= 1)
    lid = [x for x in pend.json()["lawyers"] if x["name"] == "Adv. Check"][-1]["id"]
    c.post(f"/api/admin/lawyers/{lid}/approve", headers=H)
    check("Approved lawyer listed as verified", any(x["id"] == lid and x["verified"] for x in c.get("/api/lawyers").json()["lawyers"]))
    k = c.post("/api/consultations", json={"lawyer_id": lid, "subject": "Refund", "message": "Shop refuses my refund"}, headers=A).json()["id"]
    check("Lawyer cannot reply before accepting", c.post(f"/api/consultations/{k}/messages", json={"text": "hi"}, headers=B).status_code == 400)
    c.post(f"/api/consultations/{k}/status", json={"action": "accept"}, headers=B)
    c.post(f"/api/consultations/{k}/messages", json={"text": "Send a written complaint first."}, headers=B)
    msgs = c.get(f"/api/consultations/{k}", headers=A).json()["messages"]
    check("Private chat works both ways", any("written complaint" in m["text"] for m in msgs))
    check("Other users cannot read the chat", c.get(f"/api/consultations/{k}", headers=O).status_code == 404)
    check("Admin stats", c.get("/api/admin/stats", headers=H).status_code == 200)
    check("Admin complaint stats (aggregates only)", "description" not in c.get("/api/admin/complaint-stats", headers=H).text)
elif not ADMIN:
    skip("Lawyer verification, consultation chat, admin APIs", "set ADMIN_TOKEN to the server's admin token to test these")
for hd in (A, B, O):
    if hd:
        c.delete("/api/me", headers=hd)
check("Account deletion", c.get("/api/me", headers=A).status_code == 401)
print(f"\nResult: {res['pass']} passed, {res['fail']} failed, {res['skip']} skipped")
sys.exit(1 if res["fail"] else 0)
