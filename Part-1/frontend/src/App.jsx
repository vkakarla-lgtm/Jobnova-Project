import { useState } from "react";
import { LiveKitRoom } from "@livekit/components-react";
import InterviewRoom from "./components/InterviewRoom";

const TOKEN_SERVER = "http://localhost:8000";

export default function App() {
  const [roomData, setRoomData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const startInterview = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${TOKEN_SERVER}/token?room=interview-room`);
      if (!res.ok) throw new Error(`Server returned ${res.status}`);
      const data = await res.json();
      setRoomData(data);
    } catch (e) {
      setError("Could not connect to the server. Make sure the token server is running.");
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  // If we have a token, render the LiveKit room
  if (roomData) {
    return (
      <LiveKitRoom
        serverUrl={roomData.url}
        token={roomData.token}
        connect={true}
        audio={true}
        video={false}
        onDisconnected={() => setRoomData(null)}
      >
        <InterviewRoom onLeave={() => setRoomData(null)} />
      </LiveKitRoom>
    );
  }

  // Landing page
  return (
    <div className="landing">
      <div className="landing-card">
        <div className="brand-badge">Jobnova</div>
        <div className="mic-icon">🎙️</div>
        <h1>AI Mock Interview</h1>
        <p className="subtitle">
          Practice your interview with Alex, our AI interviewer.
          <br />
          Two stages: <strong>Self-Introduction</strong> and <strong>Past Experience</strong>.
        </p>

        <div className="tips">
          <div className="tip">🎧 Use headphones to reduce echo</div>
          <div className="tip">🔇 Find a quiet space</div>
          <div className="tip">🗣️ Speak naturally — Alex will guide you</div>
        </div>

        {error && <div className="error-msg">{error}</div>}

        <button
          className="start-btn"
          onClick={startInterview}
          disabled={loading}
        >
          {loading ? (
            <span className="spinner-text">⏳ Connecting…</span>
          ) : (
            "Start Interview"
          )}
        </button>
      </div>
    </div>
  );
}
