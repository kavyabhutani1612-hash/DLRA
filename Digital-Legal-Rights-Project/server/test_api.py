import os, tempfile
os.environ.update(ADMIN_TOKEN="adm", DEV_OTP="1", JWT_SECRET="s" * 32, DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"), UPLOAD_DIR=tempfile.mkdtemp())
from fastapi.testclient import TestClient
import main
c = TestClient(main.app)

import pytest


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    main._hits.clear()
    yield

ADM = {"X-Admin-Token": "adm"}


def login(phone, name=""):
    code = c.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    t = c.post("/api/auth/verify-otp", json={"phone": phone, "code": code, "name": name}).json()["token"]
    return {"Authorization": "Bearer " + t}


def test_otp_rules():
    assert c.post("/api/auth/request-otp", json={"phone": "12345"}).status_code == 400
    c.post("/api/auth/request-otp", json={"phone": "9000000001"})
    assert c.post("/api/auth/verify-otp", json={"phone": "9000000001", "code": "000000"}).status_code == 400
    assert c.get("/api/me").status_code == 401


def test_full_flow():
    user, law, other = login("9111111111", "Asha"), login("9222222222", "Ravi"), login("9333333333", "Eve")
    assert c.get("/api/me", headers=user).json()["phone_masked"].startswith("+91")
    L = {"name": "Adv. Ravi", "spec": "Consumer", "city": "Delhi", "exp": "5", "bio": "b", "enrollment_no": "D/1/2020"}
    assert c.post("/api/lawyers/register", json=L, headers=law).json()["status"] == "pending"
    assert c.post("/api/lawyers/register", json=L, headers=law).status_code == 409
    assert c.get("/api/lawyers").json()["lawyers"] == []
    assert c.get("/api/admin/lawyers").status_code == 401
    lid = c.get("/api/admin/lawyers", headers=ADM).json()["lawyers"][0]["id"]
    assert c.post("/api/consultations", json={"lawyer_id": lid, "subject": "Refund", "message": "Shop refuses refund"}, headers=user).status_code == 404  # not approved yet
    c.post(f"/api/admin/lawyers/{lid}/approve", headers=ADM)
    assert c.get("/api/lawyers").json()["lawyers"][0]["verified"]
    cid = c.post("/api/consultations", json={"lawyer_id": lid, "subject": "Refund", "message": "Shop refuses refund"}, headers=user).json()["id"]
    assert c.post(f"/api/consultations/{cid}/messages", json={"text": "hello"}, headers=law).status_code == 400   # must accept first
    assert c.get(f"/api/consultations/{cid}", headers=other).status_code == 404                                  # privacy
    assert c.post(f"/api/consultations/{cid}/status", json={"action": "accept"}, headers=user).status_code == 400
    assert c.post(f"/api/consultations/{cid}/status", json={"action": "accept"}, headers=law).json()["status"] == "accepted"
    c.post(f"/api/consultations/{cid}/messages", json={"text": "Send a written demand first."}, headers=law)
    t = c.get(f"/api/consultations/{cid}", headers=user).json()
    assert t["role"] == "client" and t["messages"][-1]["text"].startswith("Send") and not t["messages"][-1]["mine"]
    assert c.get("/api/consultations", headers=law).json()["consultations"][0]["other"] == "Asha"
    assert "9111111111" not in str(c.get("/api/consultations", headers=law).json())                            # phone never leaks
    c.post(f"/api/consultations/{cid}/status", json={"action": "close"}, headers=user)
    assert c.post(f"/api/consultations/{cid}/messages", json={"text": "x"}, headers=user).status_code == 400


def test_board_pii_reports_reply():
    assert c.post("/api/cases", json={"text": "Call me on 98765 43210 please help"}).status_code == 400
    assert c.post("/api/cases", json={"text": "write to me at a.b@mail.com about my case"}).status_code == 400
    case = c.post("/api/cases", json={"text": "Landlord is not returning my deposit"}).json()
    user = login("9444444444")
    assert c.post(f"/api/cases/{case['id']}/replies", json={"text": "hi"}, headers=user).status_code == 403   # not a lawyer
    for _ in range(3):
        c.post(f"/api/cases/{case['id']}/report", json={"reason": "spam"})
    assert all(x["id"] != case["id"] for x in c.get("/api/cases").json()["cases"])                             # auto-hidden
    assert c.get("/api/admin/reports", headers=ADM).json()["reports"]
    c.post(f"/api/admin/cases/{case['id']}/restore", headers=ADM)
    assert any(x["id"] == case["id"] for x in c.get("/api/cases").json()["cases"])


def test_tracker_export_delete_ban():
    u = login("9555555555", "Tina")
    tid = c.post("/api/tracker", json={"title": "Phone refund", "due": "2026-12-01"}, headers=u).json()["id"]
    c.patch(f"/api/tracker/{tid}", json={"status": "Filed"}, headers=u)
    assert c.get("/api/tracker", headers=u).json()["items"][0]["status"] == "Filed"
    assert login("9666666666") and c.get("/api/tracker", headers=login("9666666666")).json()["items"] == []     # isolated
    assert c.get("/api/me/export", headers=u).json()["tracker"][0]["title"] == "Phone refund"
    uid = c.get("/api/me", headers=u).json()["id"]
    c.post(f"/api/admin/users/{uid}/ban", headers=ADM)
    assert c.get("/api/me", headers=u).status_code == 403
    c.post(f"/api/admin/users/{uid}/unban", headers=ADM)
    assert c.delete("/api/me", headers=u).json()["ok"]
    assert c.get("/api/me", headers=u).status_code == 401


def test_misc():
    assert c.get("/api/health").json()["ok"]
    assert c.post("/api/guidance", json={"issue": "UPI money deducted after fraud call"}).status_code == 503
    assert c.post("/api/feedback", json={"up": True}).json()["ok"]
    assert c.get("/api/admin/stats", headers=ADM).json()["users"] >= 1
    assert c.get("/").status_code == 200 and c.get("/admin.html").status_code == 200


def test_register_login_modes_and_profile():
    assert c.post("/api/auth/request-otp", json={"phone": "9700000001", "mode": "login"}).status_code == 404
    code = c.post("/api/auth/request-otp", json={"phone": "9700000001", "mode": "register"}).json()["dev_code"]
    t = c.post("/api/auth/verify-otp", json={"phone": "9700000001", "code": code, "name": "Meena", "state": "Haryana", "district": "Panipat", "lang": "hi"}).json()["token"]
    H = {"Authorization": "Bearer " + t}
    me = c.get("/api/me", headers=H).json()
    assert me["state"] == "Haryana" and me["district"] == "Panipat" and me["lang"] == "hi"
    assert c.post("/api/auth/request-otp", json={"phone": "9700000001", "mode": "register"}).status_code == 409
    c.patch("/api/me", json={"district": "Karnal"}, headers=H)
    assert c.get("/api/me", headers=H).json()["district"] == "Karnal"
    assert c.post("/api/auth/request-otp", json={"phone": "9700000001", "mode": "login"}).status_code == 200


def test_complaint_lifecycle_evidence_reminders_delete():
    u, other = login("9700000002", "Ravi"), login("9700000003")
    r = c.post("/api/complaints", json={"category": "cyber_fin", "title": "UPI fraud", "description": "Lost money after a fraud call today",
                                        "fields": {"txn": "123"}, "state": "Haryana", "amount": "5000", "next_followup": "2020-01-01"}, headers=u).json()
    cid = r["id"]
    assert r["ref"].startswith("DLRA-")
    assert c.get(f"/api/complaints/{cid}", headers=other).status_code == 404                      # private
    assert c.get("/api/complaints", headers=other).json()["complaints"] == []
    rem = c.get("/api/reminders", headers=u).json()["reminders"]
    assert rem and rem[0]["overdue"]
    c.post(f"/api/complaints/{cid}/filed", json={"channel": "cybercrime.gov.in", "official_ref": "ACK123", "filed_on": "2026-10-01", "next_followup": "2099-01-01"}, headers=u)
    d = c.get(f"/api/complaints/{cid}", headers=u).json()
    assert d["status"] == "filed" and d["official_ref"] == "ACK123" and d["fields"]["txn"] == "123" and any(e["kind"] == "filed" for e in d["events"])
    assert c.get("/api/reminders", headers=u).json()["reminders"] == []
    c.post(f"/api/complaints/{cid}/events", json={"text": "Called 1930, got docket"}, headers=u)
    assert c.patch(f"/api/complaints/{cid}", json={"status": "bogus"}, headers=u).status_code == 400
    c.patch(f"/api/complaints/{cid}", json={"status": "resolved", "outcome": "Money frozen"}, headers=u)
    d = c.get(f"/api/complaints/{cid}", headers=u).json()
    assert d["status"] == "resolved" and d["outcome"] == "Money frozen" and len(d["events"]) >= 4
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
    up = c.post(f"/api/complaints/{cid}/evidence", files={"file": ("proof.png", png, "image/png")}, headers=u)
    assert up.status_code == 200
    assert c.post(f"/api/complaints/{cid}/evidence", files={"file": ("x.exe", b"MZ" + b"0" * 20, "application/octet-stream")}, headers=u).status_code == 400
    assert c.post(f"/api/complaints/{cid}/evidence", files={"file": ("big.pdf", b"%PDF" + b"0" * (5 * 1024 * 1024), "application/pdf")}, headers=u).status_code == 413
    eid = up.json()["id"]
    assert c.get(f"/api/complaints/{cid}/evidence/{eid}", headers=u).content == png
    assert c.get(f"/api/complaints/{cid}/evidence/{eid}", headers=other).status_code == 404
    st = c.get("/api/admin/complaint-stats", headers=ADM).json()
    assert st["by_category"]["cyber_fin"] >= 1 and "description" not in str(st)
    assert c.delete(f"/api/complaints/{cid}", headers=u).json()["ok"]
    assert c.get(f"/api/complaints/{cid}", headers=u).status_code == 404


def test_account_delete_removes_complaints_and_files():
    u = login("9700000004", "Zed")
    cid = c.post("/api/complaints", json={"category": "consumer", "title": "Phone", "description": "Seller refuses refund for phone"}, headers=u).json()["id"]
    c.post(f"/api/complaints/{cid}/evidence", files={"file": ("a.png", b"\x89PNG\r\n\x1a\n" + b"1" * 20, "image/png")}, headers=u)
    with main.db() as cx:
        path = cx.execute("SELECT path FROM evidence").fetchone()["path"]
    assert os.path.exists(path)
    c.delete("/api/me", headers=u)
    assert not os.path.exists(path)
    with main.db() as cx:
        assert cx.execute("SELECT COUNT(*) FROM complaints WHERE title='Phone'").fetchone()[0] == 0


def test_contact_grievance_form():
    assert c.post("/api/contact", json={"kind": "Grievance", "message": "short"}).status_code == 422
    assert c.post("/api/contact", json={"kind": "Report incorrect information", "name": "A", "message": "The helpline listed for X seems outdated."}).json()["ok"]
    assert c.get("/api/admin/contacts").status_code == 401
    msgs = c.get("/api/admin/contacts", headers=ADM).json()["messages"]
    assert msgs and msgs[0]["kind"] == "Report incorrect information"
    c.post(f"/api/admin/contacts/{msgs[0]['id']}/resolve", headers=ADM)
    assert c.get("/api/admin/contacts", headers=ADM).json()["messages"] == []


def test_public_track_status_needs_matching_phone_and_hides_notes():
    u = login("9700000010", "Track")
    r = c.post("/api/complaints", json={"category": "consumer", "title": "Phone refund", "description": "Seller refuses the refund for a phone"}, headers=u).json()
    c.post(f"/api/complaints/{r['id']}/events", json={"text": "PRIVATE NOTE do not leak"}, headers=u)
    c.post(f"/api/complaints/{r['id']}/filed", json={"channel": "NCH 1915", "official_ref": "NCH123", "filed_on": "2026-10-25", "next_followup": "2099-01-01"}, headers=u)
    ok = c.post("/api/track", json={"ref": r["ref"].lower(), "phone": "97000 00010"})
    assert ok.status_code == 200 and ok.json()["status"] == "filed" and ok.json()["official_ref"] == "NCH123"
    assert "PRIVATE NOTE" not in ok.text
    assert c.post("/api/track", json={"ref": r["ref"], "phone": "9700000011"}).status_code == 404       # wrong phone
    assert c.post("/api/track", json={"ref": "DLRA-2026-999999", "phone": "9700000010"}).status_code == 404
