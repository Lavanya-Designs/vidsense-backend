# VidSense — Local AI Video Analysis API

No OpenAI. No Gemini. 100% local LLM via Ollama.

---

## 1. SETUP STEPS

### Step 1 — Install Python dependencies

```bash
pip install -r requirements.txt
```

### Step 2 — Install Ollama (Windows)

1. Go to https://ollama.com/download
2. Download and run the Windows installer
3. After install, open a terminal and verify:

```bash
ollama --version
```

### Step 3 — Start the Ollama server

```bash
ollama serve
```

Keep this terminal open. Ollama listens on http://localhost:11434

### Step 4 — Download the AI model

In a NEW terminal:

```bash
# Option A — Gemma 2B (lightweight, recommended for low RAM)
ollama pull gemma:2b

# Option B — Mistral (stronger, needs more RAM)
ollama pull mistral

# Option C — Llama 3 (best quality, needs highest RAM)
ollama pull llama3
```

Wait for the download to finish. Then verify:

```bash
ollama list
```

### Step 5 — Install local Whisper ASR dependency

```bash
pip install faster-whisper
```

Optional environment tuning:

```bash
set WHISPER_MODEL_SIZE=small
set WHISPER_DEVICE=cpu
set WHISPER_COMPUTE_TYPE=int8
```

---

## 2. FULL CODE

See `main.py` — complete, no partial code.

To change the model, edit this line in `main.py`:

```python
MODEL_NAME = "llama3"   # change to "mistral" or "gemma:2b"
```

---

## 3. HOW TO RUN

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8001
```

Open browser: http://localhost:8001/docs

---

## 4. HOW TO TEST

### Health Check

```bash
curl http://localhost:8001/health
```

Expected:

```json
{"status":"ok","ollama_reachable":true,"model":"gemma:2b"}
```

### Analyze a YouTube URL

```bash
curl -X POST http://localhost:8001/analyze \
  -H "Content-Type: application/json" \
  -d "{
    \"url\": \"https://www.youtube.com/watch?v=dQw4w9WgXcQ\",
    \"category\": \"Cooking\",
    \"language\": \"English\"
  }"
```

### Chat with Transcript

```bash
curl -X POST http://localhost:8001/chat \
  -H "Content-Type: application/json" \
  -d "{
    \"transcript\": \"In this video we discuss the impact of artificial intelligence on modern healthcare. AI is being used to detect cancer earlier, predict patient outcomes, and automate repetitive tasks for doctors. However, concerns around data privacy and bias in AI models are growing. Experts say regulation is needed.\",
    \"question\": \"What are the concerns mentioned about AI?\"
  }"
```

---

## 5. ERROR REFERENCE

| Error | Cause | Fix |
|-------|-------|-----|
| 503 Cannot reach Ollama | Ollama not running | Run `ollama serve` |
| 504 Timeout | Model too slow | Use smaller model like `gemma:2b` |
| 400 Bad request | Missing/invalid URL | Send a valid YouTube URL |
| 502 Ollama error | Model not downloaded / low RAM | Run `ollama pull gemma:2b` |

---

## 6. PROJECT STRUCTURE

```text
vidsense/
├── main.py
├── requirements.txt
└── README.md
```

---

## 7. PERFORMANCE TIPS

- `/analyze` uses one structured Ollama call for faster response
- Captions are capped to reduce latency on long videos
- If captions are missing, backend now falls back to local Whisper ASR
- Use `mistral` or `gemma:2b` if `llama3` feels slow on your machine

---

## 8. PHONE ACCESS (SAME WIFI)

1. Start backend on your laptop:
```bash
uvicorn main:app --host 0.0.0.0 --port 8001 --reload
```
2. Find laptop IP (Windows):
```bash
ipconfig
```
3. On your phone browser open:
```text
http://<YOUR_LAPTOP_IP>:8001/
```
4. Keep `ollama serve` running on laptop.
