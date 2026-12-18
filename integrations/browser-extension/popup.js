document.getElementById("send").addEventListener("click", () => {
  const result = document.getElementById("result");
  result.textContent = "Sending…";
  chrome.runtime.sendMessage({ type: "sendTab" }, (reply) => {
    if (chrome.runtime.lastError) {
      result.textContent = "Not sent: " + chrome.runtime.lastError.message;
      return;
    }
    result.textContent = reply && reply.ok
      ? "Sent."
      : "Not sent: " + ((reply && reply.error) || "unknown error");
  });
});
