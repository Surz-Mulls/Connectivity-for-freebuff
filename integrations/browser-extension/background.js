// Sends the active tab to the phone via the native messaging host.
// Only http(s) is accepted here and by the native host/receiving phone.
const HOST = "dev.continuity.handoff";

function notify(title, message) {
  chrome.notifications.create("", {
    type: "basic",
    iconUrl: "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=",
    title,
    message
  });
}

function sendUrl(url, title, respond) {
  const finish = typeof respond === "function" ? respond : () => {};
  const rawUrl = typeof url === "string" ? url : "";
  if (!/^https?:\/\//i.test(rawUrl)) {
    const error = "Only http(s) pages can be sent.";
    notify("Continuity", error);
    finish({ ok: false, error });
    return;
  }

  chrome.runtime.sendNativeMessage(HOST, { url: rawUrl, title: title || "" }, (reply) => {
    if (chrome.runtime.lastError) {
      const error = "Daemon/host unavailable: " + chrome.runtime.lastError.message;
      notify("Continuity", error);
      finish({ ok: false, error });
      return;
    }

    // The native host's accepted flag is authoritative. A well-formed response with
    // accepted:false must never be surfaced as a successful handoff.
    const ok = !!(reply && reply.ok === true && reply.accepted === true);
    if (ok) {
      notify("Continuity", "Sent to phone: " + rawUrl.slice(0, 80));
      finish({ ok: true });
    } else {
      const error = (reply && reply.error) ||
        (reply && reply.accepted === false ? "Phone did not accept the handoff." : "Invalid native-host response.");
      notify("Continuity", "Not sent: " + error);
      finish({ ok: false, error });
    }
  });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "continuity-send-tab",
    title: "Send tab to phone",
    contexts: ["page", "link"]
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const url = info.linkUrl || (tab && tab.url) || "";
  sendUrl(url, (tab && tab.title) || "");
});

chrome.action.onClicked.addListener((tab) => {
  if (tab) sendUrl(tab.url, tab.title);
});

chrome.runtime.onMessage.addListener((message, _sender, respond) => {
  if (message && message.type === "sendTab") {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      const tab = tabs && tabs[0];
      if (!tab) {
        respond({ ok: false, error: "no active tab" });
        return;
      }
      sendUrl(tab.url, tab.title, respond);
    });
    // Keep the message channel open until the native-messaging callback has completed.
    return true;
  }
  return false;
});
