"""
Jobnova AI Mock Interview Agent
================================
Two-stage interview flow (Self-Introduction → Past Experience) using
LiveKit Agents 1.x with AgentSession + Agent (STT → LLM → TTS pipeline).

Stage transition logic:
  1. NLP trigger   — keyword/word-count heuristic on user transcripts
  2. Timer fallback — asyncio timer fires if NLP trigger doesn't fire in time

An asyncio.Lock prevents both triggers from firing simultaneously.
Stage metadata is broadcast to the frontend via LiveKit data messages.
"""

import asyncio
import json
import logging
import os
from enum import Enum, auto

from dotenv import load_dotenv
from livekit.agents import AutoSubscribe, JobContext, WorkerOptions, cli
from livekit.agents.voice import Agent, AgentSession
from livekit.plugins import deepgram, openai, silero

from prompts import (
    DONE_PROMPT,
    EXPERIENCE_PROMPT,
    INTRO_COMPLETION_SIGNALS,
    INTRO_PROMPT,
    TRANSITION_PHRASES,
)

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("jobnova.interview")


# ---------------------------------------------------------------------------
# Stage definitions
# ---------------------------------------------------------------------------

class Stage(Enum):
    INTRO = auto()
    EXPERIENCE = auto()
    DONE = auto()


STAGE_PROMPTS = {
    Stage.INTRO: INTRO_PROMPT,
    Stage.EXPERIENCE: EXPERIENCE_PROMPT,
    Stage.DONE: DONE_PROMPT,
}

STAGE_TIMEOUTS: dict[Stage, float] = {
    Stage.INTRO: 90.0,
    Stage.EXPERIENCE: 180.0,
}

NEXT_STAGE: dict[Stage, Stage] = {
    Stage.INTRO: Stage.EXPERIENCE,
    Stage.EXPERIENCE: Stage.DONE,
}


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------

class InterviewSession:
    def __init__(self, ctx: JobContext, agent_session: AgentSession):
        self.ctx = ctx
        self.agent_session = agent_session
        self.stage = Stage.INTRO
        self._stage_word_count: int = 0
        self._stage_user_turns: int = 0
        self._lock = asyncio.Lock()
        self._timer_task: asyncio.Task | None = None

    def start_stage_timer(self, stage: Stage) -> None:
        timeout = STAGE_TIMEOUTS.get(stage)
        next_stage = NEXT_STAGE.get(stage)
        if timeout is None or next_stage is None:
            return
        self._cancel_timer()
        logger.info(f"[TIMER] Starting {timeout}s fallback for stage {stage.name}")
        self._timer_task = asyncio.create_task(
            self._fallback_timer(timeout, next_stage)
        )

    async def on_user_speech(self, transcript: str) -> None:
        if self.stage != Stage.INTRO:
            return

        words = transcript.strip().split()
        self._stage_word_count += len(words)
        self._stage_user_turns += 1

        logger.info(
            f"[USER] turn={self._stage_user_turns} "
            f"words_this_stage={self._stage_word_count} "
            f"utterance='{transcript[:80]}...'"
        )

        lower = transcript.lower()
        matched_phrase = next(
            (p for p in INTRO_COMPLETION_SIGNALS if p in lower), None
        )
        if matched_phrase:
            logger.info(f"[NLP] Completion phrase matched: '{matched_phrase}'")
            await self.transition_to(Stage.EXPERIENCE, triggered_by="phrase")
            return

        if self._stage_word_count >= 60 and self._stage_user_turns >= 2:
            logger.info(
                f"[NLP] Word-count threshold reached ({self._stage_word_count} words)"
            )
            await self.transition_to(Stage.EXPERIENCE, triggered_by="word-count")

    async def transition_to(
        self,
        new_stage: Stage,
        triggered_by: str = "unknown",
    ) -> None:
        async with self._lock:
            if new_stage.value <= self.stage.value:
                return

            old_stage = self.stage
            self.stage = new_stage
            self._stage_word_count = 0
            self._stage_user_turns = 0

            logger.info(
                f"[STAGE] {old_stage.name} → {new_stage.name}  (trigger={triggered_by})"
            )

            self._cancel_timer()

            phrase_key = f"{old_stage.name}_TO_{new_stage.name}"
            phrase = TRANSITION_PHRASES.get(phrase_key)
            if phrase:
                await self.agent_session.say(phrase, allow_interruptions=False)

            new_prompt = STAGE_PROMPTS.get(new_stage)
            if new_prompt and self.agent_session.current_agent:
                self.agent_session.current_agent.update_instructions(new_prompt)

            await self._broadcast_stage(new_stage)
            self.start_stage_timer(new_stage)

    def _cancel_timer(self) -> None:
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
            self._timer_task = None

    async def _fallback_timer(self, delay: float, next_stage: Stage) -> None:
        try:
            await asyncio.sleep(delay)
            logger.info(
                f"[TIMER] Fallback fired after {delay}s — forcing transition to {next_stage.name}"
            )
            await self.transition_to(next_stage, triggered_by="timer-fallback")
        except asyncio.CancelledError:
            logger.debug("[TIMER] Fallback cancelled (normal stage transition occurred)")

    async def _broadcast_stage(self, stage: Stage) -> None:
        payload = json.dumps({"type": "stage_change", "stage": stage.name}).encode()
        try:
            await self.ctx.room.local_participant.publish_data(payload, reliable=True)
            logger.debug(f"[DATA] Broadcast stage: {stage.name}")
        except Exception as exc:
            logger.warning(f"[DATA] Failed to broadcast stage: {exc}")


# ---------------------------------------------------------------------------
# Agent definition
# ---------------------------------------------------------------------------

class InterviewAgent(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=INTRO_PROMPT,
            stt=deepgram.STT(model="nova-2", language="en-US"),
            llm=openai.LLM(model="gpt-4o"),
            tts=openai.TTS(voice="alloy"),
            vad=silero.VAD.load(),
            allow_interruptions=True,
            min_endpointing_delay=0.5,
        )

    async def on_user_turn_completed(
        self, turn_ctx, new_message
    ) -> None:
        interview: InterviewSession | None = self.session.userdata
        if interview is None:
            return
        transcript = (
            new_message.content
            if isinstance(new_message.content, str)
            else ""
        )
        if transcript.strip():
            asyncio.ensure_future(interview.on_user_speech(transcript))


# ---------------------------------------------------------------------------
# Agent entrypoint
# ---------------------------------------------------------------------------

async def entrypoint(ctx: JobContext) -> None:
    logger.info(f"Interview session starting — room: {ctx.room.name}")
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    agent = InterviewAgent()
    session = AgentSession()

    interview = InterviewSession(ctx, session)
    session.userdata = interview

    await session.start(agent, room=ctx.room)

    await interview._broadcast_stage(Stage.INTRO)
    interview.start_stage_timer(Stage.INTRO)

    await asyncio.sleep(1.2)

    await session.say(
        "Hello and welcome! I'm Alex, your AI interviewer from Jobnova. "
        "There's no pressure here — this is a safe space to practice. "
        "To kick things off, could you please introduce yourself? "
        "Tell me your name, a bit about your background, and what brings you here today.",
        allow_interruptions=False,
    )

    logger.info("Opening greeting delivered — interview underway")


# ---------------------------------------------------------------------------
# Worker bootstrap
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
        )
    )
