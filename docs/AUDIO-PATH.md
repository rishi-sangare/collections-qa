# How audio moves through a call

Status: built, not yet measured in this repo. Every number in the README comes from the text
channel. An audio run needs Deepgram and ElevenLabs keys in `.env`.

```
borrower's phone
   │  PSTN / mobile network
Twilio (outbound call placed by POST /dial with place_call=true)
   │  TwiML <Connect><Stream url="wss://<host>/media"> with call_id as a custom parameter
   │  WebSocket, JSON events: connected, start, media (base64 mu-law, 8 kHz mono, 20 ms frames), mark, stop
FastAPI /media  (app/main.py, _audio_loop)
   ├─ every inbound media frame → Deepgram streaming WebSocket (nova-3, language=multi, endpointing 300 ms)
   │     interim results ≥ 2 words while the agent is talking → send Twilio "clear" (barge-in) and cancel TTS
   │     speech_final / UtteranceEnd → one borrower turn
   ├─ CallSession.handle(text)  (app/agent.py)
   │     LLM call with JSON output → action + slots → Pydantic validation → optional second LLM call
   │     (identity result, or a slot that broke a rule, comes back as a SYSTEM NOTE)
   ├─ TTS: ElevenLabs streaming, output_format=ulaw_8000 (no resampling needed), or macOS `say` + ffmpeg
   │     chunks are cut to 160-byte frames and sent back as Twilio media events
   └─ after each agent line: a Twilio "mark"; Twilio echoes it when the audio has played
```

## What is timed

For every agent turn the server records:

| field | from | to |
|---|---|---|
| `stt_ms` | end of the borrower's last word (Deepgram word timestamp mapped to wall clock) | Deepgram final transcript |
| `llm_ms` | first LLM request | last LLM response in the turn |
| `tts_first_ms` | text ready | first audio byte from TTS |
| `turn_ms` | end of the borrower's last word | first agent audio frame sent |

The persona simulator also measures, from its side of the socket, the gap between the last
speech frame it sent and the first agent audio frame it received (`sim_mouth_to_ear`).
Neither number includes the phone network's own delay, which a real call adds on top and
which is not measured here.

## The persona simulator over audio

`sim/run.py --channel audio` behaves like Twilio: it opens the same WebSocket, sends `connected`
and `start`, then a media frame every 20 ms. When a persona speaks the frames are its line,
synthesised once with a macOS voice (Aman, Tara or Lekha) and converted to mu-law with ffmpeg.
Otherwise the frames are silence. It plays the agent's audio for its real duration before
echoing the mark, then waits 350 ms before answering.

The simulator picks its next scripted line from the `asks` tag carried in the mark name. The tag
is the agent's own structured output, so the simulator never has to parse speech to keep its
place. What the agent hears is still real: Deepgram transcribes the persona audio, so the slot
accuracy in an audio run includes STT errors.
