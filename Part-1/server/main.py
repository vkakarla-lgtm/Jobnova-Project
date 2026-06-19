"""
LiveKit Token Server
====================
Minimal FastAPI app that issues signed JWT tokens so the React frontend
can join a LiveKit room. In production this would add auth (e.g. check a
session cookie), but for the demo it issues tokens freely.
"""

import os
import ssl
import uuid

import certifi
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from livekit import api

_ssl_ctx = ssl.create_default_context(cafile=certifi.where())

load_dotenv()

app = FastAPI(title="Jobnova Interview Token Server")

# Allow the Vite dev server to call this endpoint.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://localhost:\d+",
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/token")
async def get_token(
    identity: str | None = None,
):
    """
    Creates a fresh interview room per session and returns a signed token.
    Each call gets a unique room name so stale dispatches never block a new session.
    """
    livekit_url = os.environ.get("LIVEKIT_URL")
    api_key = os.environ.get("LIVEKIT_API_KEY")
    api_secret = os.environ.get("LIVEKIT_API_SECRET")

    if not all([livekit_url, api_key, api_secret]):
        raise HTTPException(
            status_code=500,
            detail="LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET must be set in .env",
        )

    # Fresh room + identity per session — eliminates stale dispatch collisions.
    room = f"interview-{uuid.uuid4().hex[:12]}"
    if not identity:
        identity = f"candidate-{uuid.uuid4().hex[:8]}"

    token = (
        api.AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_name("Candidate")
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .to_jwt()
    )

    # Dispatch the agent to this fresh room.
    try:
        import aiohttp
        connector = aiohttp.TCPConnector(ssl=_ssl_ctx)
        async with aiohttp.ClientSession(connector=connector) as session:
            lk = api.LiveKitAPI(livekit_url, api_key, api_secret, session=session)
            await lk.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(room=room, agent_name="")
            )
            await lk.aclose()
    except Exception as e:
        print(f"[warn] agent dispatch: {e}")

    return {
        "token": token,
        "url": livekit_url,
        "room": room,
        "identity": identity,
    }


@app.get("/health")
async def health():
    return {"status": "ok"}
