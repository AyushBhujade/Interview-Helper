# Interview Practice Assistant

A Windows app for mock interviews. It listens to your system audio (Google Meet, Zoom, a video
and so on), transcribes it with Deepgram and streams a suggested answer from a Groq LLM.

The window is an ordinary window and appears in screen shares and recordings. Tell the other
participants that the call is being transcribed, because the audio is sent to Deepgram and the
transcript to Groq.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # then add DEEPGRAM_API_KEY and GROQ_API_KEY
.\.venv\Scripts\python.exe main.py
```

## Use

1. Optionally add your resume and job description: upload a PDF (DOCX and TXT also work) or
   paste the text. Scanned PDFs have no readable text, so paste those. Both are sent to Groq,
   and changes apply the next time you click **Start listening**.
2. Pick the output device you hear the interviewer through.
3. Click **Start listening**. Raise the pause setting if questions get cut off.

Only system output is captured, not your microphone. Other sounds playing on the same device
are transcribed too.

Follow-up questions are answered using a memory of the interview: the latest 6 exchanges in
full and up to 30 older ones condensed. It holds the suggested answers, not what you actually
said. It lasts until you click **Clear conversation** or close the app.

If the Groq API reports that a model is blocked, enable `openai/gpt-oss-120b` for your
organization and project at <https://console.groq.com/settings/limits>.

## Editing the prompt

The LLM instructions are in [prompt.md](prompt.md). Edit the text, keep the
`<!-- section: name -->` lines and restart the app.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```
