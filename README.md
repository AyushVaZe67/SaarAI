# 🚀 SaarAI

**From long videos to clickable metadata.**

SaarAI is a Python command-line tool that reads a YouTube video's transcript and writes titles, a summary, a description and hashtags for it. *Saar* (सार) means "essence" in Sanskrit.

## ✨ What you get

- 🎯 10 clickable titles in Hindi
- 📝 A short summary in English
- 📄 A 3-line description in Hindi
- #️⃣ 6 SEO hashtags

## ⚙️ How it works

1. Fetches the video's transcript
2. Splits it into smaller chunks
3. Summarizes each chunk
4. Condenses the summaries
5. Generates the metadata and saves it to a text file

## 🛠️ Built with

- Python 3.9+
- [Groq API](https://console.groq.com) with the `openai/gpt-oss-120b` model
- [youtube-transcript-api](https://pypi.org/project/youtube-transcript-api/)
- [python-dotenv](https://pypi.org/project/python-dotenv/)

## 📦 Installation

```bash
git clone https://github.com/AyushVaZe67/SaarAI.git
cd SaarAI
pip install -r requirements.txt
```

Create a `.env` file in the project folder:

```env
GROQ_API_KEY=your_groq_api_key_here
```

You can get a key from the [Groq console](https://console.groq.com/keys). Never commit this file.

## ▶️ Usage

```bash
python main.py
```

Paste a YouTube URL or video ID when asked:

```text
Enter YouTube URL or ID: https://www.youtube.com/watch?v=VIDEO_ID
```

Regular videos, live streams, Shorts and `youtu.be` links are supported.

## ⚠️ Limitations

- The video must have captions (manual or auto-generated).
- Long videos take a few minutes on Groq's free tier because of rate limits.
- YouTube may block transcript requests from some networks, especially cloud servers.
- Review the AI-generated text before publishing it.

## 👤 Author

[AyushVaZe67](https://github.com/AyushVaZe67)