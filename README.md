# Interview Practice Assistant

A Windows app for mock interviews. It listens to your system audio (Google Meet, Zoom, a video
and so on), transcribes it with Deepgram and streams a suggested answer from a Groq LLM.

The window is visible in screen shares and recordings by default. Tell the other participants
that the call is being transcribed, because the audio is sent to Deepgram and the transcript to Groq.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # add DEEPGRAM_API_KEY, GROQ_API_KEY and APP_LOGIN_PASSWORD
.\.venv\Scripts\python.exe main.py
```

The login ID is `technetics`. Set `APP_LOGIN_PASSWORD` in the ignored `.env` or `.env.local`
file; `.env.local` takes precedence over `.env`, while existing environment variables take
precedence over both. This local login is a convenience gate, not protection against someone
who can access the files or modify the application on the computer.

## Backup API keys

`GROQ_API_KEY` and `DEEPGRAM_API_KEY` each accept several keys separated by commas:

```
GROQ_API_KEY=first_key,second_key
DEEPGRAM_API_KEY=first_key,second_key
```

If a key is invalid, expired, out of credit or rate limited, the same request is sent with the
next key, which stays in use until it fails or you click **Start listening** again. Network and
server errors do not switch keys. Groq applies rate limits per organization, so two keys from
one organization share the same limit. Follow each provider's terms on accounts and free credit.

## Build a Windows executable

The following Nuitka build embeds `.env` and `.env.local` along with the prompt and UI assets.
Both configuration files must exist before building. Run this from the project directory on
Windows with a supported C compiler installed:

```powershell
.\.venv\Scripts\python.exe -m pip install nuitka
.\.venv\Scripts\python.exe -m nuitka --onefile --onefile-no-compression --enable-plugin=pyside6 --windows-console-mode=disable --assume-yes-for-downloads --output-dir=dist --output-filename=InterviewHelper.exe --include-data-files=.env=.env --include-data-files=.env.local=.env.local --include-data-files=prompt.md=prompt.md --include-data-files=app\checkmark.svg=app\checkmark.svg main.py
```

The executable is `dist\InterviewHelper.exe`. Rebuild it after changing the bundled
configuration or prompt. Build intermediates can contain unencrypted copies of configuration
files and are ignored by Git.

**Security:** Anyone with the executable can extract its API keys and login password and use
them, potentially incurring charges. Only share it with people you trust. A backend or
user-provided API keys are safer for wider distribution.

## Use

1. Optionally add your resume and job description: upload a PDF (DOCX and TXT also work) or
   paste the text. Scanned PDFs have no readable text, so paste those. Both are sent to Groq,
   and changes apply the next time you click **Start listening**.
2. Pick the output device you hear the interviewer through.
3. Click **Start listening**. The app waits 0.6 seconds of silence by default before sending
   each speech segment to Deepgram. Raise the pause setting if questions get cut off;
   lower values respond sooner but can split a question.
4. Optionally select **Hide from screen share** (Windows 10 version 2004 or later). This asks
   Windows to exclude the main window from supported screen captures. It is not a guarantee:
   verify the result with your sharing or recording application before relying on it.
5. Optionally select **Hide from Alt+Tab** (Windows). This also removes the taskbar button.
   Keep the window open: if minimized, it may be difficult to restore until you restart the app.

Only system output is captured, not your microphone. Other sounds playing on the same device
are transcribed too. The transcript and answers automatically scroll to new content.

Deepgram transcription and Groq response generation happen after the pause. Their latency
depends on the audio length, network, selected model and service load.

**Filter non-questions** is enabled by default and can be changed before listening starts.
It skips clear greetings and fillers, and keeps up to three recognizable factual statements
for 30 seconds as context for the next question. Other ambiguous speech is sent to Groq to
avoid missing questions or requests; the filter cannot distinguish speakers or guarantee that
only questions are sent. All speech segments are still sent to Deepgram and shown in the
transcript. Turn the filter off to send every nonempty transcript to Groq.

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
