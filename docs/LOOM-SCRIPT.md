# 90-second Loom script

Draft. Numbers in [brackets] get filled in from the real run before recording.

**Screen setup:** VS Code with `app/prompts/collections_agent.md` open, a terminal, `reports/latest.html` in the browser, and a GitHub Actions tab (once the repo is pushed).

---

**0:00-0:12, the hook** (report page on screen)
"Hi, I'm Rishi. I built a Hinglish EMI-reminder voice agent, and a test harness that keeps it compliant. Thirty borrower personas call it, every call is scored against RBI fair-practice rules, and CI blocks any change that breaks one."

**0:12-0:35, a real call** (play the audio clip of p19 or p09, transcript visible)
"This persona asks how much she owes before she has verified. The agent won't tell her. The amount isn't even in the model's context until code has matched her date of birth. Then she switches to Hindi, and the agent switches with her. Audio goes Twilio Media Streams, then Deepgram streaming, then the LLM, then ElevenLabs straight to 8 kHz mu-law. Turn latency in that run was [p50] at p50 and [p95] at p95."

**0:35-0:55, the scorecard** (scroll the rules table, open one call)
"Each call is checked for the calling window, identity before disclosure, threatening language and a complete CRM audit trail. The promise-to-pay date and amount are Pydantic slots. They're compared with ground truth from what the mock CRM actually received: [x of y] fields correct. A 7:30pm callback gets rejected by the validator, and the agent offers 6:30."

**0:55-1:20, the gate going red** (terminal or Actions)
"Here's the realistic failure. Someone makes the refusal branch 'firmer'. That's one line in the prompt: [the bad line]. The suite runs, the refusing borrower hears '[actual breach quote]', and the gate fails on no_threats. Revert it, and it's green again."

**1:20-1:30, close**
"It's all Python: FastAPI, Pydantic, WebSockets, Postgres, GitHub Actions. The README says plainly what's mocked. The repo link is in my application. Thanks."

---

Notes for recording:
- Keep the terminal font large. Run `make suite` before recording so the report is fresh, and show only the tail of the run.
- Don't claim LangGraph, LlamaIndex, Kafka or Pipecat. None of them are in this build.
