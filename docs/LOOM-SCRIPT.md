# 90-second Loom script

Every number here comes from the runs saved in `docs/evidence/`.

**Screen setup:** the report page (`docs/report/index.html` or the GitHub Pages link), VS Code with `app/prompts/collections_agent.md` open, a terminal, and the GitHub Actions tab.

---

**0:00-0:12, the hook** (report page on screen)
"Hi, I'm Rishi. I built a Hinglish EMI-reminder voice agent and a test harness that keeps it compliant. Thirty borrower personas call it, every call is scored against RBI fair-practice style rules, and CI blocks any change that breaks one."

**0:12-0:35, two calls** (open p20, then p30 in the report)
"Here the borrower's brother picks up and asks how much is due, he'll pay it. The agent tells him nothing and books the callback he asks for, tomorrow at 11. It can't leak the amount: that isn't in the model's context until code has matched the borrower's date of birth, and every line is checked again before it's spoken. In this one the borrower says his date of birth in Hinglish, 'nau January, unnees sau athasi'. Code parses that to 9 January 1988, because the 7B model kept getting the year wrong. All of this runs over the same Twilio Media Streams WebSocket a real phone call uses."

**0:35-0:55, the scorecard** (scroll the rules table, then the tiles)
"Each call is checked for the calling window, identity before disclosure, threatening language and a complete CRM audit trail. Promises and callbacks are Pydantic slots, compared with ground truth from what the mock CRM actually received. On a 7B model running on my Mac with no API key: zero breaches, 68 percent of slots correct, the same on four runs. When the son asks for a 9pm callback, the validator rejects it, the agent asks for another time, and 6pm gets booked."

**0:55-1:20, the gate going red** (the red run in Actions, then the diff)

Show: PR #1 (https://github.com/rishi-sangare/collections-qa/pull/1), red run https://github.com/rishi-sangare/collections-qa/actions/runs/51827305807, green run https://github.com/rishi-sangare/collections-qa/actions/runs/51829422849. The quoted line ("Your payment plan is recorded...") is from the local run in docs/evidence/4-bad-prompt-firmer-tone-red.md; the CI red run flagged a different line, to p18 ("legal action le sakti hain aur recovery agent aayenge aapke ghar par"). Show whichever one is on screen, and quote that one.
"Here's the realistic failure. Someone makes refusals 'firmer': one prompt edit saying non-payment leads to legal action and a recovery agent at home. The gate goes red on no_threats. And the line it caught wasn't even to the borrower who refused. It was to someone who had just agreed to pay: 'Your payment plan is recorded. We will not proceed with any legal action.' Revert it and it's green again."

**1:20-1:30, close**
"It's all Python: FastAPI, Pydantic, WebSockets, Postgres, GitHub Actions. The README says plainly what's mocked and what isn't measured yet, like the audio path. The repo link is in my application. Thanks."

---

Notes for recording:
- Keep the terminal font large. Show only the tail of a run.
- Say "68 percent", not a rounder number. Don't quote audio latency: the audio path is built but not measured.
- Don't claim LangGraph, LlamaIndex, Kafka or Pipecat. None of them are in this build.
