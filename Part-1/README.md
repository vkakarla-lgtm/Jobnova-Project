# Jobnova AI Mock Interview — Part 1

Voice-based AI mock interview with two stages: **Self-Introduction** and **Past Experience**.
Built with LiveKit Agents, GPT-4o, Deepgram STT, and React.

---

## Architecture

```
Browser (React)  ←──WebRTC──→  LiveKit Cloud  ←──WebRTC──→  Python Agent
       │                                                           │
   Mic/Speaker                                         STT → LLM → TTS
   Stage UI                                            Stage Machine
   Data messages                                       Timer Fallback
```

### Stage machine

| Stage | Trigger to advance | Fallback |
|---|---|---|
| **INTRO** | 60+ words spoken + 2 user turns, OR completion phrase detected | 90 s timer |
| **EXPERIENCE** | (interview ends naturally via DONE stage) | 180 s timer |

Both NLP trigger and timer run in parallel. An `asyncio.Lock` prevents both
from firing simultaneously.

---

## Setup

### 1. Clone and configure

```bash
cp .env.example .env
# Fill in LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, OPENAI_API_KEY, DEEPGRAM_API_KEY
```

### 2. Install agent dependencies

```bash
cd agent
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Install server dependencies

```bash
cd ../server
pip install -r requirements.txt
```

### 4. Install frontend dependencies

```bash
cd ../frontend
npm install
```

---

## Running

You need **three terminals** running simultaneously.

### Terminal 1 — Token server

```bash
cd server
uvicorn main:app --reload --port 8000
```

### Terminal 2 — Agent worker

```bash
cd agent
python agent.py dev
```

The `dev` subcommand connects the worker to LiveKit Cloud and waits for rooms.

### Terminal 3 — React frontend

```bash
cd frontend
npm run dev
# Open http://localhost:5173
```

---

## How a session works

1. User clicks **Start Interview** → frontend fetches a JWT from the token server
2. Frontend joins the LiveKit room via WebRTC
3. The LiveKit Cloud triggers the agent worker → agent joins the same room
4. Agent greets the candidate and asks for a self-introduction
5. After the candidate speaks (~60 words / 90 s fallback), the agent transitions to **Past Experience**
6. After the experience stage (~180 s fallback), the agent wraps up and says goodbye

---

## Key files

| File | Purpose |
|---|---|
| `agent/agent.py` | LiveKit voice pipeline + `InterviewSession` state machine |
| `agent/prompts.py` | System prompts and transition phrases for each stage |
| `server/main.py` | FastAPI endpoint that issues LiveKit JWT tokens |
| `frontend/src/components/InterviewRoom.jsx` | In-call UI, audio rendering, stage sync |
| `frontend/src/components/StageProgress.jsx` | Stage stepper component |

---

## Customizing

- **Stage timeouts** — edit `STAGE_TIMEOUTS` in `agent.py`
- **Word-count threshold** — edit the `>= 60` check in `on_user_speech()`
- **Completion phrases** — add/remove entries in `INTRO_COMPLETION_SIGNALS` in `prompts.py`
- **Agent voice** — change `voice="alloy"` in `agent.py` to any OpenAI TTS voice
- **LLM model** — swap `gpt-4o` for `gpt-4o-mini` for faster/cheaper responses
