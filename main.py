import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import groq
from dotenv import load_dotenv
from groq import Groq
from youtube_transcript_api import YouTubeTranscriptApi

load_dotenv()
MODEL = "openai/gpt-oss-120b"

# Groq counts prompt + reserved reply against the 8000 tokens-per-minute limit
TPM_LIMIT = 8000
SAFE_REQUEST = 7500
CHUNK_BYTES = 6000       # about 2000 tokens
SUMMARY_BUDGET = 2500    # max tokens of summary text in the final prompt
CACHE_DIR = Path("cache")
SYSTEM = "You are a YouTube SEO strategist."

client = None


def estimate_tokens(text):
    """Rough and on the high side. Works for Hindi/Marathi too."""
    return len(text.encode("utf-8")) // 3 + 1


# ---------- Video ID ----------
def extract_video_id(url):
    url = url.strip().strip("\"'")
    if re.fullmatch(r"[\w-]{11}", url):
        return url
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").removeprefix("www.").removeprefix("m.")
    parts = [p for p in parsed.path.split("/") if p]
    video_id = None
    if host == "youtu.be" and parts:
        video_id = parts[0]
    elif host == "youtube.com":
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [None])[0]
        elif len(parts) >= 2 and parts[0] in ("live", "shorts", "embed"):
            video_id = parts[1]
    return video_id if video_id and re.fullmatch(r"[\w-]{11}", video_id) else None


# ---------- Transcript ----------
def fetch_transcript(video_id):
    try:
        transcripts = list(YouTubeTranscriptApi().list(video_id))
        # Manual captions first, then auto-generated
        transcripts.sort(key=lambda t: t.is_generated)
    except Exception as e:
        print("❌ Transcript not available:", e)
        return None

    for transcript in transcripts:
        try:
            text = " ".join(entry.text for entry in transcript.fetch()).strip()
            if text:
                return text
        except Exception as e:
            print(f"⚠ Could not fetch {transcript.language_code} captions: {e}")
    return None


def split_text(text, max_bytes=CHUNK_BYTES):
    """Split on word boundaries, measured in bytes so Hindi chunks aren't oversized."""
    chunks, current, size = [], [], 0
    for word in text.split():
        n = len(word.encode("utf-8")) + 1
        if current and size + n > max_bytes:
            chunks.append(" ".join(current))
            current, size = [], 0
        current.append(word)
        size += n
    if current:
        chunks.append(" ".join(current))
    return chunks


# ---------- LLM ----------
def call_llm(prompt, max_tokens=1500, retries=6):
    needed = estimate_tokens(SYSTEM + prompt)
    max_tokens = min(max_tokens, SAFE_REQUEST - needed)
    if max_tokens < 500:
        raise ValueError(f"Prompt too large (about {needed} tokens).")

    # Reuse earlier answers, so a crash doesn't waste the work already done
    key = hashlib.sha256(f"{MODEL}|{SYSTEM}|{prompt}".encode("utf-8")).hexdigest()
    cache_file = CACHE_DIR / f"{key}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))

    for attempt in range(1, retries + 1):
        wait = min(5 * 2 ** (attempt - 1), 60)
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_completion_tokens=max_tokens,
                reasoning_effort="low",
            )
            choice = response.choices[0]
            text = (choice.message.content or "").strip()
            if text and choice.finish_reason != "length":
                CACHE_DIR.mkdir(exist_ok=True)
                cache_file.write_text(json.dumps(text, ensure_ascii=False), encoding="utf-8")
                return text
            # gpt-oss spends part of the budget on reasoning, so give it more room
            max_tokens = min(max_tokens + 800, SAFE_REQUEST - needed)
            problem, wait = "Empty or cut-off reply", 2
        except groq.RateLimitError as e:
            header = e.response.headers.get("retry-after")
            try:
                wait = float(header) + 1
            except (TypeError, ValueError):
                wait = 60
            if wait > 300:
                raise RuntimeError(
                    f"Groq limit reached; try again in about {wait / 60:.0f} minutes."
                ) from e
            problem = "Rate limited"
        except groq.APIConnectionError:
            problem = "Connection problem"
        except groq.InternalServerError:
            problem = "Groq server error"

        if attempt < retries:
            print(f"   ⏳ {problem}, retrying in {wait:.0f}s ({attempt}/{retries})...")
            time.sleep(wait)

    raise RuntimeError(f"Groq call failed after {retries} attempts: {problem}")


# ---------- Summaries ----------
def summarize_chunks(chunks):
    summaries = []
    for i, chunk in enumerate(chunks, 1):
        print(f"🧠 Summarizing chunk {i}/{len(chunks)}")
        summaries.append(call_llm(
            "Summarize this transcript section in 3-4 short English bullet points "
            "(under 100 words). Only the most important ideas.\n\nTEXT:\n" + chunk,
            max_tokens=1200,
        ))
    return summaries


def condense(summaries):
    """Merge summaries in small groups until they fit in the final prompt."""
    text = "\n".join(summaries)
    while estimate_tokens(text) > SUMMARY_BUDGET:
        print("🧩 Condensing summaries...")
        groups = split_text(text, max_bytes=CHUNK_BYTES * 2)
        merged = "\n".join(
            call_llm(
                "Condense these notes into English bullet points, at most 200 words. "
                "Keep names and key points, remove repetition.\n\n" + group,
                max_tokens=2000,
            )
            for group in groups
        )
        if len(merged) >= len(text):
            raise RuntimeError("Summaries are not getting shorter.")
        text = merged
    return text


def build_final_prompt(summary):
    return f"""You are an expert YouTube SEO strategist and Hindi content writer.
Analyze this summarized transcript. Use only facts found in it.

TRANSCRIPT SUMMARY
{summary}

TASK 1: 10 highly clickable titles in natural Hindi, 5-10 words, curiosity driven, no colon.
TASK 2: A 4-6 line summary in English.
TASK 3: A compelling 3 line YouTube description in Hindi.
TASK 4: 6 SEO hashtags.

FORMAT:
TITLES:
(numbered 1 to 10)

SUMMARY:

DESCRIPTION:

HASHTAGS:
"""


# ---------- Main ----------
def main():
    global client
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        print("❌ GROQ_API_KEY is missing. Add it to your .env file.")
        return 1
    client = Groq(api_key=api_key, max_retries=0, timeout=120)  # retries handled above

    print("\n🚀 AI YouTube Metadata Generator\n")
    video_id = extract_video_id(input("Enter YouTube URL or ID: "))
    if not video_id:
        print("❌ Invalid URL")
        return 1

    print("📥 Fetching transcript...")
    transcript = fetch_transcript(video_id)
    if not transcript:
        print("❌ Transcript unavailable")
        return 1

    try:
        print("✂ Splitting transcript...")
        summary = condense(summarize_chunks(split_text(transcript)))
        print("🤖 Generating SEO metadata...")
        result = call_llm(build_final_prompt(summary), max_tokens=3000)
    except (groq.APIError, RuntimeError, ValueError) as e:
        print(f"❌ {e}\nRun again to resume; finished steps are saved in '{CACHE_DIR}'.")
        return 1

    output_path = Path(f"output_{video_id}.txt")
    output_path.write_text(result, encoding="utf-8")
    print(f"✅ Saved to {output_path}")
    if hasattr(os, "startfile"):  # Windows only
        os.startfile(output_path)
    return 0


if __name__ == "__main__":
    code = main()
    input("\nPress Enter to exit...")
    sys.exit(code)