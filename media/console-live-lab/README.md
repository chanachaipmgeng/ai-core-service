# Ops Console live labs (screenshots)

Captured against local Docker stack (`:8092` console + `:8093` mgmt BFF).

| File | Lab |
|------|-----|
| `01-overview.png` | Overview + live lab cards + process health |
| `02-face-enroll.png` | Face enroll (detect boxes + gallery) |
| `03-face-scan.png` | Face scan / match |
| `04-voice-lab.png` | Voice converse (mic → STT → LLM → TTS) |
| `05-train-lab.png` | Train job create / poll / metrics |
| `06-vision-detect.png` | Vision detect with boxes |

Voice STT/LLM/TTS and Nano Banana 3 images need `GOOGLE_API_KEY` on the gateway container for live Gemini;
console falls back to browser `speechSynthesis` for speak when server TTS is unavailable.
