/**
 * InterviewRoom
 * =============
 * The main in-call screen. Responsibilities:
 *   - Render the agent's audio so the user can hear Alex
 *   - Listen for data-channel stage_change messages from the agent
 *   - Show the StageProgress stepper
 *   - Provide mic mute/unmute and leave controls
 *   - Display a "speaking" indicator when the agent is talking
 */

import { useCallback, useEffect, useState } from "react";
import {
  useLocalParticipant,
  useRemoteParticipants,
  useRoomContext,
  RoomAudioRenderer,
} from "@livekit/components-react";
import { RoomEvent, Track } from "livekit-client";
import StageProgress from "./StageProgress";

// Maps stage name → instructional copy shown below the avatar
const STAGE_COPY = {
  INTRO: {
    heading: "Introduce yourself",
    body: "Share your name, background, and what brings you here. Alex will listen and ask a follow-up if needed.",
  },
  EXPERIENCE: {
    heading: "Talk about your experience",
    body: "Walk Alex through your most recent or most relevant role — responsibilities, achievements, challenges.",
  },
  DONE: {
    heading: "Interview complete 🎉",
    body: "Great work! You've completed both stages. You'll hear Alex's closing remarks shortly.",
  },
};

export default function InterviewRoom({ onLeave }) {
  const room = useRoomContext();
  const { localParticipant } = useLocalParticipant();
  const remoteParticipants = useRemoteParticipants();

  const [stage, setStage] = useState("INTRO");
  const [micMuted, setMicMuted] = useState(false);
  const [agentSpeaking, setAgentSpeaking] = useState(false);
  const [agentConnected, setAgentConnected] = useState(false);

  // Detect if the agent participant is present
  useEffect(() => {
    const agent = remoteParticipants.find(
      (p) => p.identity !== localParticipant?.identity
    );
    setAgentConnected(!!agent);

    // Track speaking state via the agent participant's isSpeaking flag
    if (agent) {
      const handleSpeaking = () => setAgentSpeaking(agent.isSpeaking);
      agent.on("isSpeakingChanged", handleSpeaking);
      return () => agent.off("isSpeakingChanged", handleSpeaking);
    }
  }, [remoteParticipants, localParticipant]);

  // Listen for stage_change data messages sent by the Python agent
  useEffect(() => {
    if (!room) return;

    const handleData = (payload) => {
      try {
        const msg = JSON.parse(new TextDecoder().decode(payload));
        if (msg.type === "stage_change" && msg.stage) {
          console.log("[STAGE]", msg.stage);
          setStage(msg.stage);
        }
      } catch {
        // ignore malformed messages
      }
    };

    room.on(RoomEvent.DataReceived, handleData);
    return () => room.off(RoomEvent.DataReceived, handleData);
  }, [room]);

  // Mic mute toggle
  const toggleMic = useCallback(async () => {
    if (!localParticipant) return;
    const muted = !micMuted;
    await localParticipant.setMicrophoneEnabled(!muted);
    setMicMuted(muted);
  }, [localParticipant, micMuted]);

  const copy = STAGE_COPY[stage] ?? STAGE_COPY.INTRO;

  return (
    <div className="interview-room">
      {/* Hidden audio renderer — the LiveKit component handles remote audio playback */}
      <RoomAudioRenderer />

      {/* Header */}
      <header className="room-header">
        <div className="brand-badge small">Jobnova</div>
        <div className={`agent-pill ${agentConnected ? "online" : "offline"}`}>
          <span className="status-dot" />
          {agentConnected ? "Alex is live" : "Waiting for Alex…"}
        </div>
      </header>

      {/* Stage stepper */}
      <StageProgress stage={stage} />

      {/* Agent avatar + speaking ring */}
      <div className="agent-section">
        <div className={`avatar-ring ${agentSpeaking ? "speaking" : ""}`}>
          <div className="avatar">AI</div>
        </div>
        <div className="agent-label">Alex</div>
        <div className="agent-title">AI Interviewer · Jobnova</div>

        {agentSpeaking && (
          <div className="speaking-badge">
            <span className="dot" /> Speaking…
          </div>
        )}
      </div>

      {/* Stage instructions */}
      <div className="stage-instructions">
        <h2>{copy.heading}</h2>
        <p>{copy.body}</p>
      </div>

      {/* Controls */}
      <div className="controls">
        <button
          className={`ctrl-btn mic ${micMuted ? "muted" : ""}`}
          onClick={toggleMic}
          title={micMuted ? "Unmute microphone" : "Mute microphone"}
        >
          {micMuted ? "🔇" : "🎙️"}
          <span>{micMuted ? "Unmute" : "Mute"}</span>
        </button>

        <button
          className="ctrl-btn leave"
          onClick={onLeave}
          title="Leave interview"
        >
          📴
          <span>Leave</span>
        </button>
      </div>

      {/* Fallback: agent hasn't joined yet */}
      {!agentConnected && (
        <div className="connecting-overlay">
          <div className="connecting-spinner" />
          <p>Alex is joining the room…</p>
          <p className="connecting-sub">This usually takes 5–10 seconds.</p>
        </div>
      )}
    </div>
  );
}
