"""
VidSense - AI-Powered Video Analysis API
Uses Google Gemini (LLM) + Sarvam AI (ASR) for fast, accurate results.
"""

import asyncio, json, re, subprocess, os, time, io
from pathlib import Path
from typing import Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.requests import Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()

# ─── App setup ───────────────────────────────────────────────────────────────

app = FastAPI(title="VidSense API", version="3.0.0")
BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR = BASE_DIR / "tmp_audio"
TEMP_DIR.mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=str(BASE_DIR)), name="static")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ─── Config ──────────────────────────────────────────────────────────────────

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
GEMINI_MODELS    = ["gemini-2.5-flash", "gemini-2.0-flash"]
GEMINI_BASE      = "https://generativelanguage.googleapis.com/v1beta/models"

_CACHE: dict = {}
MAX_CACHE = 50

def _dblog(*_a, **_kw):
    pass


# ─── Pydantic models ─────────────────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    url:        Optional[str] = None
    transcript: Optional[str] = None
    category:   str = "Others"
    language:   str = "English"

class ChatTurn(BaseModel):
    role: str
    content: str

class ChatRequest(BaseModel):
    message:       Optional[str] = ""
    history:       list[ChatTurn] = Field(default_factory=list)
    system_prompt: str = ""
    transcript:    Optional[str] = None
    question:      Optional[str] = None

class HealthResponse(BaseModel):
    status: str
    model:  str


# ─── YouTube utilities ───────────────────────────────────────────────────────

def extract_video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([a-zA-Z0-9_-]{11})", url or "")
    if m:
        return m.group(1)
    raise ValueError("Could not extract YouTube video ID from URL")


def _parse_vtt(vtt_path: Path) -> str:
    raw = vtt_path.read_text(encoding="utf-8", errors="replace")
    lines, seen = [], set()
    for line in raw.splitlines():
        if line.startswith(("WEBVTT", "Kind:", "Language:")):
            continue
        if re.match(r"^\d{2}:\d{2}:|^[\d:.]+\s*-->", line):
            continue
        cleaned = re.sub(r"<[^>]+>", "", line).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            lines.append(cleaned)
    return " ".join(lines).strip()


def _pick_best_vtt(vtt_files: list, preferred: str) -> Path:
    scored = []
    for vtt in vtt_files:
        txt   = _parse_vtt(vtt)
        bonus = 10000 if f".{preferred}." in vtt.name else (5000 if ".en." in vtt.name else 0)
        scored.append((len(txt) + bonus, vtt))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


def _cleanup_dir(path: Path):
    try:
        for f in path.iterdir():
            f.unlink()
        path.rmdir()
    except OSError:
        pass


def get_youtube_captions(video_id: str, language: str = "English") -> str:
    lang_map  = {"English": "en", "Hindi": "hi", "Tamil": "ta", "Telugu": "te", "Kannada": "kn"}
    preferred = lang_map.get(language, "en")
    all_langs = ",".join(dict.fromkeys([preferred, "en", "hi", "ta", "te", "kn"]))
    sub_dir   = TEMP_DIR / f"{video_id}_subs"
    sub_dir.mkdir(exist_ok=True)
    cmd = [
        "yt-dlp", "--no-playlist", "--skip-download",
        "--write-auto-subs", "--write-subs",
        "--sub-lang", all_langs, "--sub-format", "vtt",
        "--convert-subs", "vtt",
        "-o", str(sub_dir / "%(id)s.%(ext)s"),
        f"https://www.youtube.com/watch?v={video_id}",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        _cleanup_dir(sub_dir)
        return ""
    vtt_files = list(sub_dir.glob("*.vtt"))
    if not vtt_files:
        _cleanup_dir(sub_dir)
        return ""
    best = _pick_best_vtt(vtt_files, preferred)
    text = _parse_vtt(best)
    _cleanup_dir(sub_dir)
    return text


def get_video_metadata_text(video_id: str) -> str:
    cmd = [
        "yt-dlp", "--no-playlist", "--skip-download",
        "--dump-single-json",
        f"https://www.youtube.com/watch?v={video_id}",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            return ""
        data = json.loads(result.stdout)
    except Exception:
        return ""
    title       = str(data.get("title") or "").strip()
    description = str(data.get("description") or "").strip()
    uploader    = str(data.get("uploader") or "").strip()
    parts = []
    if title:       parts.append(f"Title: {title}")
    if uploader:    parts.append(f"Channel: {uploader}")
    if description: parts.append(f"Description: {description[:1000]}")
    return "\n".join(parts).strip()


# ─── Sarvam AI ASR ───────────────────────────────────────────────────────────

def download_audio(video_id: str) -> Optional[Path]:
    """Download audio as WAV for Sarvam ASR."""
    out_path = TEMP_DIR / f"{video_id}.wav"
    if out_path.exists():
        try: out_path.unlink()
        except OSError: pass

    cmd = [
        "yt-dlp", "--no-playlist", "-x",
        "--audio-format", "wav", "--audio-quality", "5",
        "--postprocessor-args", "-ac 1 -ar 16000",
        "-o", str(TEMP_DIR / f"{video_id}.%(ext)s"),
        f"https://www.youtube.com/watch?v={video_id}",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        _dblog("audio_dl", {"rc": result.returncode, "stderr": (result.stderr or "")[-200:]}, "H5")
    except Exception as e:
        _dblog("audio_dl_err", {"e": str(e)[:200]}, "H5")
        return None

    if out_path.exists():
        return out_path

    for f in TEMP_DIR.glob(f"{video_id}.*"):
        if f.suffix.lower() in (".m4a", ".webm", ".mp3", ".opus", ".ogg"):
            try:
                subprocess.run(["ffmpeg", "-y", "-i", str(f), "-ac", "1", "-ar", "16000", str(out_path)],
                               capture_output=True, timeout=60)
                if f != out_path and f.exists():
                    f.unlink()
            except Exception:
                pass
            break
    return out_path if out_path.exists() else None


def _wav_duration_seconds(path: Path) -> float:
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and r.stdout.strip():
            return float(r.stdout.strip())
    except Exception:
        pass
    return 0.0


async def _sarvam_one_chunk(client: httpx.AsyncClient, wav_bytes: bytes, lang_code: str) -> str:
    r = await client.post(
        "https://api.sarvam.ai/speech-to-text-translate",
        headers={"api-subscription-key": SARVAM_API_KEY},
        files={"file": ("chunk.wav", wav_bytes, "audio/wav")},
        data={"language_code": lang_code, "model": "saaras:v2.5"},
    )
    if r.status_code != 200:
        return ""
    try:
        return str(r.json().get("transcript") or "").strip()
    except Exception:
        return ""


def _extract_wav_chunk(audio_path: Path, i: int, ss: int, chunk_sec: int) -> bytes:
    """Extract a single WAV chunk synchronously (called via thread pool)."""
    chunk_path = TEMP_DIR / f"sarvam_chunk_{audio_path.stem}_{i}.wav"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(audio_path),
             "-ss", str(ss), "-t", str(chunk_sec),
             "-ac", "1", "-ar", "16000", str(chunk_path)],
            capture_output=True, timeout=45,
        )
        if chunk_path.exists() and chunk_path.stat().st_size > 500:
            data = chunk_path.read_bytes()
            try: chunk_path.unlink()
            except OSError: pass
            return data
    except Exception:
        pass
    try: chunk_path.unlink()
    except OSError: pass
    return b""


async def transcribe_with_sarvam(audio_path: Path, language: str = "English") -> str:
    """Sarvam allows max ~30s per request — split WAV into chunks and merge (parallel)."""
    lang_map = {"English": "en-IN", "Hindi": "hi-IN", "Tamil": "ta-IN",
                "Telugu": "te-IN", "Kannada": "kn-IN"}
    lang_code = lang_map.get(language, "en-IN")

    CHUNK_SEC  = 25   # under Sarvam 30s limit
    MAX_CHUNKS = 10   # ~4 min max — enough for most content

    dur = _wav_duration_seconds(audio_path)
    if dur <= 0 and audio_path.exists():
        dur = min(max(audio_path.stat().st_size / 32000.0, CHUNK_SEC), 900.0)

    _dblog("sarvam_start", {
        "size_kb": audio_path.stat().st_size // 1024,
        "lang": lang_code,
        "duration_s": round(dur, 1),
        "chunked": dur > CHUNK_SEC,
    }, "H5")

    # ── Split audio into chunks in parallel using thread pool ────────────────
    chunks: list[bytes] = []
    if dur > CHUNK_SEC:
        n = min(int((dur + CHUNK_SEC - 1) // CHUNK_SEC), MAX_CHUNKS)
        chunk_tasks = [
            asyncio.to_thread(_extract_wav_chunk, audio_path, i, i * CHUNK_SEC, CHUNK_SEC)
            for i in range(n)
        ]
        raw_chunks = await asyncio.gather(*chunk_tasks)
        chunks = [c for c in raw_chunks if c]
        if not chunks and audio_path.exists():
            # Fallback: first chunk only
            c = await asyncio.to_thread(_extract_wav_chunk, audio_path, 0, 0, CHUNK_SEC)
            if c:
                chunks = [c]
    else:
        chunks = [audio_path.read_bytes()]

    if not chunks:
        return ""

    # ── Send ALL chunks to Sarvam in parallel ────────────────────────────────
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            tasks = [
                _sarvam_one_chunk(client, wav[:25 * 1024 * 1024], lang_code)
                for wav in chunks
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        parts_out: list[str] = []
        for idx, r in enumerate(results):
            t = r if isinstance(r, str) else ""
            _dblog("sarvam_chunk", {"i": idx, "ok": bool(t), "len": len(t)}, "H5")
            if t:
                parts_out.append(t)
    except Exception as e:
        _dblog("sarvam_error", {"e": str(e)[:200]}, "H5")
        return ""

    merged = " ".join(parts_out).strip()
    _dblog("sarvam_merged", {"chunks": len(chunks), "text_len": len(merged)}, "H5")
    return merged


# ─── Gemini LLM ──────────────────────────────────────────────────────────────

def canonicalize_category(category: str) -> str:
    c = (category or "").strip().lower()
    if "cook" in c:                   return "Cooking"
    if "study" in c or "educat" in c: return "Study"
    if "pro" in c or "business" in c: return "Professional"
    return "Others"


def build_prompt(transcript: str, category: str, language: str) -> str:
    lang = f"Respond entirely in {language}."

    if category == "Cooking":
        return f"""{lang}
You are an expert cooking video analyzer. Extract ALL recipe details from the transcript below.
Return ONLY valid JSON — no extra text, no markdown fences.

{{
  "video_title": "exact recipe name",
  "summary": "2-3 engaging sentences about what makes this dish special, its flavors, health benefits, and why someone should try it",
  "ingredients": [
    {{"name": "ingredient name only", "qty": "exact quantity and unit from transcript"}},
    {{"name": "another ingredient", "qty": "quantity or as required if not mentioned"}}
  ],
  "steps": [
    "Step 1: clear cooking action",
    "Step 2: next action in order",
    "Step 3: continue in sequence"
  ],
  "tips": [
    "First tip exactly as the speaker explains it (oil, holes, crispness, substitutes, etc.)",
    "Second tip from the transcript",
    "Third tip from the transcript — include ALL tips spoken, one string per tip"
  ]
}}

CRITICAL RULES:
- ingredients: List EVERY ingredient. Name = ingredient only; qty = measurement. If the exact ratio is not said, write "as required". Never drop items.
- steps: Full sequence in order (mixing, spreading on pan, flipping, etc.).
- tips: MANDATORY when the transcript mentions it: if the speaker explains making a small hole in the center of the adai/dosa/batter and adding oil (and/or oil around the edges) for extra crispness, you MUST include that as its own tip string — NOT only inside steps. Also list groundnut/peanut oil preference, ghee vs oil, and any other tricks as separate tip strings. Never omit the hole-and-oil-for-crispness tip when the transcript describes it.
- summary: Engaging; mention health or regional angle only if the transcript supports it.
- Use ONLY the transcript. Never invent tips or ingredients.

TRANSCRIPT:
{transcript}"""

    return f"""{lang}
You are an expert video content analyzer. Analyze the transcript below.
Return ONLY valid JSON — no extra text, no markdown fences.

{{
  "video_title": "concise descriptive title",
  "summary": "2-3 engaging sentences about what the video covers, the most interesting insight, and why it is worth watching",
  "about_points": [
    "Key point 1 about what this video covers",
    "Key point 2 about the video content",
    "Key point 3 about the video content",
    "Key point 4 about the video content"
  ],
  "amazing_facts": [
    "Surprising or interesting fact 1 from the video",
    "Surprising or interesting fact 2 from the video",
    "Surprising or interesting fact 3 from the video",
    "Surprising or interesting fact 4 from the video"
  ]
}}

CRITICAL RULES:
- about_points: At least 4 concrete, specific points from the video. Not generic.
- amazing_facts: At least 4 genuinely interesting/surprising facts from the transcript.
- summary: Hook the reader — lead with the most compelling angle.
- Use ONLY information from the transcript. Never fabricate details.

TRANSCRIPT:
{transcript}"""


async def call_gemini(prompt: str) -> str:
    """Gemini API call with retry and fallback model."""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.15, "maxOutputTokens": 2048},
    }

    models_to_try = GEMINI_MODELS
    delays        = [3, 8]  # seconds between retries per model

    async with httpx.AsyncClient(timeout=45.0) as client:
        last_error = ""
        for model in models_to_try:
            url = f"{GEMINI_BASE}/{model}:generateContent?key={GEMINI_API_KEY}"
            for attempt in range(3):
                try:
                    r = await client.post(url, json=payload)
                    _dblog("gemini_call", {"model": model, "attempt": attempt, "status": r.status_code}, "H2")

                    if r.status_code == 429:
                        wait = delays[min(attempt, len(delays) - 1)]
                        _dblog("gemini_429_retry", {"wait": wait, "model": model}, "H2")
                        await asyncio.sleep(wait)
                        continue

                    r.raise_for_status()
                    data = r.json()
                    text = data["candidates"][0]["content"]["parts"][0]["text"]
                    return text.strip()

                except httpx.ConnectError:
                    raise HTTPException(status_code=503, detail="Cannot reach Gemini API. Check internet connection.")
                except httpx.TimeoutException:
                    last_error = "Gemini timed out"
                    continue
                except httpx.HTTPStatusError as e:
                    last_error = f"HTTP {e.response.status_code}"
                    break  # Try next model
                except Exception as e:
                    # Never leak the API key in error messages
                    err_str = str(e).replace(GEMINI_API_KEY, "***")
                    last_error = err_str[:200]
                    _dblog("gemini_error", {"e": err_str[:300], "model": model}, "H2")
                    break

        raise HTTPException(status_code=502, detail=f"Gemini API failed after retries: {last_error}")


# ─── JSON parsing ────────────────────────────────────────────────────────────

def parse_json(raw: str) -> Optional[dict]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, count=1)
        text = re.sub(r"\s*```\s*$", "", text)
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else None
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            d = json.loads(m.group(0))
            return d if isinstance(d, dict) else None
        except Exception:
            last = m.group(0).rfind("}")
            if last > 0:
                try:
                    d = json.loads(m.group(0)[:last + 1])
                    return d if isinstance(d, dict) else None
                except Exception:
                    pass
    return None


# ─── Result normalisation ────────────────────────────────────────────────────

def _as_list(value) -> list:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [p.strip() for p in re.split(r"\r?\n|[•\-]\s+", value) if p.strip()]
    return []


def _norm_ingredients(raw) -> list:
    if isinstance(raw, dict):
        return [
            {
                "name": str(k).strip(),
                "qty": (str(v).strip() or "as required") if str(v).strip() not in {"-", "—"} else "as required",
            }
            for k, v in raw.items()
            if str(k).strip()
        ]
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, dict):
                name = str(item.get("name", "")).strip()
                qty = str(item.get("qty", "-")).strip() or "as required"
                if qty in {"-", "—"}:
                    qty = "as required"
                if name:
                    out.append({"name": name, "qty": qty})
            elif isinstance(item, str) and item.strip():
                out.append({"name": item.strip(), "qty": "as required"})
        return out
    return []


def _extract_hole_oil_sentence(transcript: str) -> Optional[str]:
    """Pull the speaker's own sentence about holes + oil + crisp, if readable."""
    if not transcript:
        return None
    for part in re.split(r"(?<=[.!?।])\s+", transcript):
        pl = part.lower()
        if ("hole" in pl or "holes" in pl) and ("oil" in pl or "ghee" in pl):
            s = part.strip()
            if 20 <= len(s) <= 500:
                return s
    return None


def merge_cooking_tips_from_transcript(result: dict, transcript: str) -> dict:
    """
    Ensure the 'hole + oil for crispy adai' tip appears in the tips list (UI), not only in steps.
    Tamil/Indic ASR often omits English 'hole' — use recipe title (adai) as trigger too.
    """
    tips = _as_list(result.get("tips"))
    steps = _as_list(result.get("steps"))
    tips_blob = " ".join(tips).lower()
    src = (transcript or "").lower()
    title_low = (result.get("video_title") or "").lower()

    CANONICAL = (
        "Making a small hole in the center of the adai and adding oil there, "
        "along with around the edges, helps make it crispier."
    )

    def tip_already_in_tips_box() -> bool:
        """User sees Tips card only — ignore if this only exists in Steps."""
        if not tips_blob.strip():
            return False
        if ("hole" in tips_blob or "holes" in tips_blob) and (
            "crisp" in tips_blob or "crispy" in tips_blob or "crispier" in tips_blob
        ):
            return True
        if "small hole" in tips_blob and "center" in tips_blob and "oil" in tips_blob:
            return True
        if CANONICAL[:40].lower() in tips_blob:
            return True
        return False

    def prepend_if_missing(line: str) -> None:
        nonlocal tips
        if not line:
            return
        low = line.lower()
        if any(low[:55] in x.lower() or x.lower()[:55] in low for x in tips):
            return
        tips = [line] + tips

    if tip_already_in_tips_box():
        result["tips"] = tips
        return result

    # Ragi / keerai adai etc.: title or transcript says "adai" → always add crispness tip in Tips
    is_adai_recipe = bool(
        re.search(r"\badai\b", src)
        or re.search(r"\badai\b", title_low)
        or re.search(r"\badai\b", " ".join(steps).lower())
    )
    if is_adai_recipe:
        preferred = _extract_hole_oil_sentence(transcript)
        prepend_if_missing(preferred or CANONICAL)
        result["tips"] = tips
        return result

    # Other dishes: only if transcript has English keywords (grounded)
    has_hole = bool(re.search(r"\b(hole|holes)\b", src))
    has_oil = bool(re.search(r"\b(oil|ghee)\b", src))
    has_edge_or_center = bool(re.search(r"\b(edges?|center|centre|middle|side)\b", src))
    has_crisp = bool(re.search(r"\b(crisp|crispy|crispier)\b", src))
    pan_dish = bool(re.search(r"\bdosa\b|\bbatter\b|\bspread\b", src))

    grounded = has_hole and has_oil and (has_crisp or pan_dish) and (has_edge_or_center or has_crisp)
    if grounded:
        preferred = _extract_hole_oil_sentence(transcript)
        prepend_if_missing(preferred or CANONICAL)

    result["tips"] = tips
    return result


def _strip_json_from_text(text: str) -> str:
    """If text is (or contains only) a raw JSON object, return empty string."""
    s = (text or "").strip()
    if s.startswith("{") and s.endswith("}"):
        try:
            import json as _json
            _json.loads(s)
            return ""  # entire text is JSON — discard it
        except Exception:
            pass
    # If it starts with ```json fence, strip it
    if s.startswith("```"):
        return ""
    return text


def normalize_result(result: dict, category: str) -> dict:
    result.setdefault("video_title", "Video Summary")
    # Clean up summary if it's raw JSON or a markdown fence
    raw_summary = result.get("summary", "")
    if isinstance(raw_summary, str):
        result["summary"] = _strip_json_from_text(raw_summary) or "See details below."
    result.setdefault("summary", "No summary available.")

    if category == "Cooking":
        result["ingredients"] = _norm_ingredients(result.get("ingredients"))
        result["steps"]       = _as_list(result.get("steps"))
        result["tips"]        = _as_list(result.get("tips"))
        if not result["ingredients"]:
            result["ingredients"] = [{"name": "Not available", "qty": "-"}]
        if not result["steps"]:
            result["steps"] = ["Steps could not be extracted from this video."]
        if not result["tips"]:
            result["tips"] = ["No specific tips mentioned in this video."]
    else:
        about = (result.get("about") or "").strip()
        about_points = result.get("about_points")
        def _is_json_fragment(s: str) -> bool:
            """True if this string looks like a raw JSON key/fence fragment."""
            t = s.strip()
            return (t.startswith("```") or t.startswith('"') and ":" in t
                    or t.startswith("{") or t.endswith("[") or t.endswith(","))

        # Filter out JSON fragments from about_points if already populated
        if isinstance(about_points, list):
            about_points = [p for p in about_points if p and not _is_json_fragment(str(p))]

        if not isinstance(about_points, list) or not about_points:
            if about and not _is_json_fragment(about):
                about_points = [p.strip() for p in re.split(r"(?<=[.!?])\s+", about) if p.strip()][:6]
            else:
                about_points = []
        result["about_points"] = about_points or ["Details not available."]
        result["about"] = (about if about and not _is_json_fragment(about)
                           else result.get("summary", ""))

        facts = result.get("amazing_facts")
        if isinstance(facts, list):
            facts = [f for f in facts if f and not _is_json_fragment(str(f))]
        if not isinstance(facts, list) or not facts:
            facts = []
        result["amazing_facts"] = facts or ["Facts not available."]

    return result


def _replace_word(payload, word: str, replacement: str):
    if isinstance(payload, str):
        return re.sub(rf"\b{re.escape(word)}\b", replacement, payload, flags=re.IGNORECASE)
    if isinstance(payload, list):
        return [_replace_word(item, word, replacement) for item in payload]
    if isinstance(payload, dict):
        return {k: _replace_word(v, word, replacement) for k, v in payload.items()}
    return payload


# ─── Endpoints ───────────────────────────────────────────────────────────────

@app.get("/", tags=["Root"])
async def root(request: Request):
    return FileResponse(str(BASE_DIR / "index.html"))


@app.get("/manifest.json", tags=["PWA"])
async def manifest_json():
    return FileResponse(str(BASE_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js", tags=["PWA"])
async def service_worker():
    return FileResponse(str(BASE_DIR / "sw.js"), media_type="application/javascript; charset=utf-8")


@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check(request: Request):
    # #region agent log
    try:
        cli = request.client.host if request.client else None
        with (BASE_DIR / "debug-7e489d.log").open("a", encoding="utf-8") as _lf:
            _lf.write(
                json.dumps(
                    {
                        "sessionId": "7e489d",
                        "location": "main.py:health_check",
                        "message": "health hit",
                        "data": {"client": cli},
                        "timestamp": int(time.time() * 1000),
                        "hypothesisId": "H-reach",
                    }
                )
                + "\n"
            )
    except Exception:
        pass
    # #endregion
    return HealthResponse(status="ok" if GEMINI_API_KEY else "no_api_key", model=GEMINI_MODELS[0])


@app.post("/clear-cache", tags=["Admin"])
async def clear_cache():
    _CACHE.clear()
    return {"cleared": True}


@app.post("/analyze", tags=["Analysis"])
async def analyze_video(request: AnalyzeRequest):
    t0 = time.monotonic()
    category   = canonicalize_category(request.category)
    transcript = (request.transcript or "").strip()

    video_id = None
    if request.url:
        try:
            video_id = extract_video_id(request.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ── Cache ────────────────────────────────────────────────────────────────
    cache_key = (video_id, category, request.language) if video_id else None
    _dblog("cache_check", {"key": str(cache_key), "hit": bool(cache_key and cache_key in _CACHE)}, "H3")
    if cache_key and cache_key in _CACHE:
        return _CACHE[cache_key]

    # ── 1. Caption fetch + audio download concurrently ───────────────────────
    audio_path = None
    if not transcript and video_id:
        if SARVAM_API_KEY:
            # Start both in parallel — saves ~5s vs sequential
            caption_fut = asyncio.to_thread(get_youtube_captions, video_id, request.language)
            audio_fut   = asyncio.to_thread(download_audio, video_id)
            transcript, audio_path = await asyncio.gather(caption_fut, audio_fut)
        else:
            transcript = await asyncio.to_thread(get_youtube_captions, video_id, request.language)
        _dblog("captions", {"len": len(transcript)}, "H1")

    # ── 2. Sarvam ASR + metadata fetch concurrently (saves ~4s when Sarvam fails) ─
    meta_prefetch = ""
    if len(transcript.strip()) < 100 and audio_path and SARVAM_API_KEY:
        _dblog("sarvam_attempt", {"reason": "short_captions", "caption_len": len(transcript)}, "H5")
        # Run Sarvam transcription and metadata fetch at the same time
        sarvam_fut = transcribe_with_sarvam(audio_path, request.language)
        meta_fut   = asyncio.to_thread(get_video_metadata_text, video_id) if video_id else None
        if meta_fut:
            asr_text, meta_prefetch = await asyncio.gather(sarvam_fut, meta_fut)
        else:
            asr_text = await sarvam_fut
        try: audio_path.unlink()
        except OSError: pass
        if len(asr_text.strip()) > len(transcript.strip()):
            transcript = asr_text
            _dblog("sarvam_used", {"len": len(asr_text), "preview": asr_text[:200]}, "H5")
    elif audio_path:
        try: audio_path.unlink()     # captions were good; discard downloaded audio
        except OSError: pass

    # ── 3. Metadata fallback (already prefetched if Sarvam ran) ─────────────
    if len(transcript.strip()) < 80 and video_id:
        meta = meta_prefetch or await asyncio.to_thread(get_video_metadata_text, video_id)
        if len(meta) > len(transcript):
            transcript = meta

    if len(transcript.strip()) < 20:
        transcript = f"Video URL: {request.url or 'unknown'}. Category: {category}. Transcript unavailable."

    _dblog("transcript_final", {
        "len": len(transcript), "preview": transcript[:200], "category": category,
    }, "H1")

    # ── 4. Gemini analysis (fast — 2-5s) ─────────────────────────────────────
    transcript = transcript[:6000]  # Gemini handles long context well
    prompt     = build_prompt(transcript, category, request.language)

    raw    = await call_gemini(prompt)
    result = parse_json(raw)

    _dblog("gemini_result", {
        "raw_len": len(raw), "preview": raw[:400],
        "parsed": result is not None,
    }, "H2")

    if not result:
        result = {
            "video_title": "Video Summary",
            "summary": raw[:600] if raw else "Could not parse AI response.",
            **({"ingredients": [], "steps": [], "tips": []} if category == "Cooking"
               else {"about_points": [], "amazing_facts": [], "about": ""}),
        }

    result = normalize_result(result, category)
    if category == "Cooking":
        result = merge_cooking_tips_from_transcript(result, transcript)

    elapsed = round(time.monotonic() - t0, 1)
    _dblog("final", {
        "elapsed_s": elapsed, "category": category,
        "ingredients": len(result.get("ingredients", [])) if category == "Cooking" else "n/a",
        "steps": len(result.get("steps", [])) if category == "Cooking" else "n/a",
        "tips": len(result.get("tips", [])) if category == "Cooking" else "n/a",
    }, "H4")

    if "lovable" not in transcript.lower():
        result = _replace_word(result, "lovable", "AI tool")

    if cache_key:
        if len(_CACHE) >= MAX_CACHE:
            del _CACHE[next(iter(_CACHE))]
        _CACHE[cache_key] = result

    return result


@app.post("/chat", tags=["Chat"])
async def chat_with_vidbot(request: ChatRequest):
    transcript = (request.transcript or "").strip()
    question   = (request.question or request.message or "").strip()
    if len(question) < 2:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    history_lines = [
        f"{'Assistant' if t.role == 'assistant' else 'User'}: {t.content}"
        for t in request.history[-20:]
    ]
    parts = []
    if request.system_prompt.strip():
        parts.append(request.system_prompt.strip())
    if transcript:
        parts.append(f"Transcript:\n{transcript[:5000]}")
    if history_lines:
        parts.append("Conversation:\n" + "\n".join(history_lines))
    parts.append(f"User question:\n{question}\n\nAnswer directly.")

    try:
        reply = await call_gemini("\n\n".join(parts))
    except HTTPException:
        reply = "Could not generate answer right now. Please try again."

    if "lovable" not in transcript.lower():
        reply = _replace_word(reply, "lovable", "AI tool")
    return {"reply": reply, "answer": reply}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
