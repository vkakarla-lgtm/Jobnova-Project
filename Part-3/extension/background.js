/**
 * Background Service Worker
 * ==========================
 * Keeps track of apply status across tabs and relays progress
 * messages from the content script to the popup.
 *
 * Message protocol (from content_lever.js):
 *   { type: "STATUS", payload: { stage, message, success?, error? } }
 *
 * The popup subscribes via chrome.runtime.onMessage to receive live updates.
 */

// Store the latest status so the popup can retrieve it when it opens.
let latestStatus = { stage: "idle", message: "Ready to apply." };

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "STATUS") {
    latestStatus = msg.payload;
    // Broadcast to any open popup windows.
    chrome.runtime.sendMessage({ type: "STATUS_UPDATE", payload: latestStatus })
      .catch(() => {}); // popup may not be open — ignore the error
  }

  if (msg.type === "GET_STATUS") {
    sendResponse(latestStatus);
  }

  return true; // keep the message channel open for async responses
});

// Log extension lifecycle events for debugging.
chrome.runtime.onInstalled.addListener(() => {
  console.log("[Jobnova] Extension installed.");
});
