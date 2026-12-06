
### 3g. ChatGPT-style assistant (v8)
- Ask in your own words (English / Hindi / Hinglish). The reply now: acknowledges the situation, explains your rights in plain language, gives ordered steps with the reason for each, what to avoid, where to report, and asks 1–2 follow-up questions.
- It remembers the conversation: answers like "2 hours ago, ₹25,000, I shared the OTP" tailor the advice (amount, time window, OTP shared, no agreement, cheque bounced, etc.).
- Follow-ups understood: "draft a complaint letter" (copyable letter with [placeholders]), "how long will it take", "what will it cost", "do I need a lawyer", "what if they ignore me".
- Answers appear block by block (click to skip), with Copy and Listen on every reply.
- With the backend + `ANTHROPIC_API_KEY`, `/api/guidance` also receives the last ~10 messages (`history`) and replies conversationally; markdown is rendered in the chat.

### 3h. Friend-style assistant + 17 extra topics (v9)
- Friendly, human tone: it reacts to how you feel (scared / angry / worried), gives an "In short" line, explains in plain words, lists steps, things to avoid, and closes with encouragement. Replies in Hindi for Devanagari, friendly Hinglish framing when you write Hinglish.
- New topics beyond the complaint categories: property/land, family & divorce, inheritance/will, road accident/challan, arrest & bail, legal notice/summons, loan-app harassment, job/overseas fraud, medical negligence/overbilling, neighbour/noise, lost phone/documents (CEIR), builder/RERA, school/college/ragging, senior citizens, electricity/telecom/gas, PF/gratuity, cheating/forgery, travel refunds, defamation.
- Small talk (how are you, who are you, thanks, bye), emotional check-in with Tele-MANAS 14416, and a smart fallback that asks the right questions and gives universal first steps instead of "no match".
- Server prompt (`GUIDE_SYSTEM`) updated: warm friend persona, any Indian legal problem, Hinglish in = Hinglish out.
