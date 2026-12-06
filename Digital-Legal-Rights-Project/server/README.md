# Digital Legal Rights and Awareness — Backend + App

Ek hi server app (frontend) aur API dono chalata hai.

## 0. Sabse aasaan tareeka (computer par)
1. `start-local.bat` (Windows) ya `./start-local.sh` (Mac/Linux) chalao — ye sab install karke server shuru kar deta hai.
2. Browser mein http://127.0.0.1:8000 kholo. **Login / Register** button sidebar, top bar aur mobile bar mein hamesha dikhta hai.
3. Saari services check karo: `ADMIN_TOKEN=admin123 python3 selfcheck.py` (37 live checks; PASS/FAIL dikhata hai).
4. Sirf HTML file kholne par bhi app apne-aap `http://127.0.0.1:8000` par server dhoondhti hai. Hosted server ho to Account page par uska address daalo.
5. AI guidance ke liye `ANTHROPIC_API_KEY` set karo; asli SMS ke liye Twilio keys (`.env.example` dekho).

## 1. Local par chalana (manual)
```bash
pip install -r requirements.txt
export DEV_OTP=1 ADMIN_TOKEN=admin123 JWT_SECRET=kuch-bhi-lamba-random-string
# optional (AI guidance ke liye): export ANTHROPIC_API_KEY=...
uvicorn main:app --reload
```
- App: http://127.0.0.1:8000   |   Admin panel: http://127.0.0.1:8000/admin.html
- `DEV_OTP=1` mein OTP screen par dikh jata hai (SMS nahi jata). **Production mein kabhi mat rakhna** (ENV=production par apne-aap band ho jata hai).

## 2. Asli use (production)
1. `.env.example` ko `.env` banao aur bharo: `ENV=production`, `JWT_SECRET`, `ADMIN_TOKEN`, `ANTHROPIC_API_KEY`, SMS (Twilio) keys.
2. `docker compose up -d --build`  (database `/data` volume mein save hota hai)
3. HTTPS lagao (Render / Railway / nginx + Let's Encrypt). PWA install aur mic sirf HTTPS par chalte hain.
4. India mein OTP SMS ke liye provider par **DLT registration** chahiye hoti hai — iske bina SMS block ho sakte hain.
5. `ALLOWED_ORIGINS` mein sirf apni site ka address rakho.

## 3. Kya kya kaam karta hai
| Cheez | Kaise |
|---|---|
| Login | Phone OTP (5 min valid, max 5 galat try, rate limit). Password nahi. |
| Roles | User, Lawyer (admin approve kare), Admin (`X-Admin-Token`) |
| Lawyer verification | Bar Council number ke saath register -> *pending* -> admin approve -> directory mein "Verified" |
| Private consultation | User lawyer chunta hai -> lawyer accept/decline -> chat. Sirf dono dekh sakte hain; phone number kabhi share nahi hota |
| Public question board | Phone/email/Aadhaar likhne par block; 3 reports par auto-hide; admin review |
| Complaint tracker | Login ho to account mein sync, warna sirf device par |
| Privacy | Data export (`/api/me/export`), account delete (`DELETE /api/me`) |
| AI guidance | Server proxy — API key browser mein kabhi nahi jati; rate limited |
| Admin panel | Stats, pending lawyers, reports (keep / hide / delete), user ban API |

## 3b. Complaint system (naya)
- **Register / Login:** naam, phone, state, district, pincode, bhasha ke saath register -> OTP. Login sirf registered number par.
- **Complaint file karna:** 11 categories (online fraud, harassment, consumer, bank/insurance, unpaid money, tenant, wages/workplace, police, govt office, women/child, other). Har category ke apne fields, evidence checklist aur file upload (PNG/JPG/WEBP/PDF, 5 MB, max 10).
- **Tracking:** har complaint ko ID milti hai (`DLRA-2026-000123`), status (prepared -> filed -> in progress -> escalated -> resolved/closed), timeline, notes, follow-up date, escalation ladder.
- **Complaint pack:** official portal/helpline par bharne ke liye taiyaar text (copy / print / WhatsApp).
- **Reminders:** `/api/reminders` due/overdue follow-ups deta hai (home par banner). SMS reminders ke liye ek cron job se is endpoint ko call karke SMS bhej sakte ho.
- **Privacy:** complaint sirf uske maalik ko dikhti hai. Admin ko sirf gine hue aankde milte hain (category/status/state), complaint ka text nahi. Lawyer tabhi dekhta hai jab user khud summary consultation mein bhejta hai.
- **Official Services Hub / Nearby Offices:** sarkari portals aur helplines ki jaankari app ke andar; nearby offices ke liye map search (location kabhi save nahi hoti).

> **Zaroori sach:** sarkari portal par asli *registration* sirf unke apne system se hota hai — koi private app unke naam se shikayat register nahi kar sakta. Ye app shikayat taiyaar karta, guide karta, official reference number lekar poori tracking karta hai. Official reference "I have filed it" mein daalte hi tracking aage chalti hai.

## 3c. Scam & Fraud Library aur Women Safety Centre
- Library mein 55 online scam/fraud prakar hain (UPI/OTP, digital arrest, investment, job, loan app, sextortion, deepfake, stalking, romance fraud, hidden camera, stalkerware...). Har ek: kaise hota hai, abhi kya karein, kahan report karein, aur ek tap mein complaint.
- Women Safety Centre: step-by-step guides, safety checklist, quick-exit button (ya Esc teen baar), anonymous reporting ki jaankari, apne adhikar.
- Complaint categories mein "Online abuse (women)" alag se hai; scam type chunte hi form mein pehle se bhar jata hai.
- StopNCII.org aur Take It Down **bahri, gair-sarkari** seva hain — khud verify karo.

## 3d. Website structure (official-style)
- Upar: utility strip (skip link, A-/A/A+, high contrast, English/हिंदी, Login/Register, Quick exit), brand + search, aur mega-menu (File & Track / Know your rights / Get help / Learn / Tools / About). Mobile par drawer menu.
- Har page par breadcrumb, neeche footer (services, about, helplines, "sarkari website nahi" notice).
- Naye pages: Search, Sitemap, FAQ & Help, Contact & Grievance (backend: `/api/contact`, admin panel mein *Messages* tab).
- Home: scam-alert ticker, emergency helplines, persona filter (Women / Consumers / Workers / Seniors / Students / Online safety), dashboard (aapki shikayatein).
- **Dhyan:** design jaan-boojhkar "official jaisa professional" hai, lekin sarkari emblem ya gov.in jaisa nahi — kyunki ye private project hai aur nakli sarkari sites khud ek scam type hain.

## 3e. Govt-portal style, free legal aid, tracking
- Menu/theme: sarkari-portal jaisa neela menu, narangi accent, upar utility bar, formal sans-serif fonts, saada (flat) cards; decorative emoji hata diye (tiles ke icons grey mein). Tricolor patti sirf ek patli line hai; koi sarkari emblem ya gov.in jaisa naam nahi, aur har page par "sarkari website nahi" notice hai.
- **Free Legal Aid Directory:** 37 State/UT Legal Services Authority ke office (address, phone, email, website) — NALSA directory (nalsa.gov.in/directory, 16 Oct 2026) se. Eligibility (Section 12), apply kaise karein, Tele-Law (14454) aur Nyaya Bandhu, panel lawyers aur defence counsel ki jaankari, DLSA khojne ka button. Vyaktigat vakeelon ke naam/number nahi diye gaye (authority khud vakeel assign karti hai).
- **Track Complaint Status:** tracking ID + registered mobile se public lookup (`POST /api/track`); sirf status/tarikh dikhti hain, notes nahi.
- **Acts & Rules:** 19 mukhya kanoon aasaan bhasha mein.
- **Trusted-contact location:** SOS mein bharosemand vyakti ko SMS/WhatsApp se location bhejna (number sirf device par).
- Demo mode mein ab koi nakli vakeel profile nahi dikhta.

## 4. Tests
```bash
pip install -r requirements-dev.txt && python -m pytest -q
```

## 5. Launch se pehle zaroori (code se nahi hota)
- Kisi **vakeel se poora legal content aur policies review** karwao.
- Har lawyer ka **Bar Council number official records se khud verify** karo, tabhi approve karo.
- DPDP Act 2023 ke hisaab se privacy policy final karo; data retention tay karo.
- Backups, logging/monitoring, HTTPS, aur ek abuse/grievance contact lagao.
- Abhi **nahi hai**: payments, video/voice call, lawyer documents upload, Bar Council ka automatic check, email notifications.

## 3e. v6 update (search, feedback, dark theme)
- **Search** ab desktop aur mobile dono par chalta hai (mobile par upar sticky bar mein). Suggestions dropdown, Hindi/Hinglish shabd (nakli, thagi, paisa...), spelling-galti sudhar, aur har page ke andar ke section tak khoj. Link / phone / UPI ID likhne par turant safety-check.
- **Scam Library** mein 25 naye "nakli / online fake" entries (fake website, APK, payment screenshot, fake news, fake review, deepfake ad, ...). Scam Checker mein naye patterns.
- **👍/👎** ab SVG buttons hain (pehle emoji-stripper unhe hata deta tha), vote dikhta hai.
- **Dark theme**: header/menu ke chand wale button se; choice yaad rehti hai aur phone ki setting follow karta hai.

## 3f. v7 update (chat assistant)
- **Ask & Get Guidance** ab ek chat hai jo bina server/AI ke bhi chalta hai: aapki samasya (English / Hindi / Hinglish) se sahi complaint category, scam type, guide aur helpline dhoondhta hai aur steps, zaroori documents, kahan report karein, escalation ladder aur "File this complaint" button deta hai. Link / phone / UPI ID, suspicious message, glossary sawal ("What is Zero FIR?"), state-wise legal-aid office, helpline number aur emergency (112 / 181 / 1098 / Tele-MANAS 14416) bhi samajhta hai.
- Server chalu ho to uske niche AI ka jawab bhi alag card me aata hai.
- **Search bar**: mic (bolkar khoj), `/` dabane par search par focus, "Ask the assistant" row, lambe sentence se khoj, har state ke legal-aid office searchable.


## Twilio Verify OTP configuration

Set `SMS_PROVIDER=twilio_verify`, `TWILIO_SID` (Account SID), `TWILIO_TOKEN` (Auth Token), and `TWILIO_VERIFY_SERVICE_SID` (Verify Service SID beginning with `VA`) in the server environment. The existing `/api/auth/request-otp` and `/api/auth/verify-otp` routes then use Twilio Verify. `TWILIO_FROM` is not required in Verify mode. Keep credentials server-side and never commit `.env`. Trial accounts can send only to verified recipient numbers; public use requires appropriate account access and local SMS compliance.
