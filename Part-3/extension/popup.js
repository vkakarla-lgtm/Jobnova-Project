const ICONS = {
  init:      "🔌",
  waiting:   "⏳",
  loading:   "📂",
  filling:   "✍️",
  uploading: "📎",
  ready:     "🚀",
  submitted: "📤",
  done:      "🎉",
  error:     "❌",
  warn:      "⚠️",
};

const bar     = document.getElementById("status-bar");
const icon    = document.getElementById("status-icon");
const stage   = document.getElementById("stage-label");
const message = document.getElementById("status-message");
const log     = document.getElementById("log-entries");

function applyStatus({ stage: s, message: m, success, error }) {
  icon.textContent    = ICONS[s] || "⏳";
  stage.textContent   = s.toUpperCase();
  message.textContent = m;

  bar.className = "status-bar " + (success ? "success" : error ? "error" : "active");

  // Append to log
  const entry = document.createElement("div");
  entry.className = "log-entry" + (success ? " success" : error ? " error" : "");
  entry.innerHTML = `<div class="dot"></div><span>${m}</span>`;
  log.appendChild(entry);
  log.scrollTop = log.scrollHeight;
}

// Fetch current status when popup opens
chrome.runtime.sendMessage({ type: "GET_STATUS" }, resp => {
  if (resp && resp.stage !== "idle") applyStatus(resp);
});

// Listen for live updates
chrome.runtime.onMessage.addListener(msg => {
  if (msg.type === "STATUS_UPDATE") applyStatus(msg.payload);
});
