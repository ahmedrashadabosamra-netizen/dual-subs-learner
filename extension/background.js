// Talks to the Dual Subs Learner app running on this computer. Requests go through here
// (not the page) so the sites' own security rules don't block them.
const SERVERS = ["http://127.0.0.1:8765", "http://localhost:8765"];

async function call(path, method = "GET", body) {
  let lastError = null;
  for (const base of SERVERS) {
    try {
      const res = await fetch(base + path, {
        method,
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) return { ok: false, error: (data && data.detail) || `HTTP ${res.status}` };
      return { ok: true, data };
    } catch (e) {
      lastError = e;
    }
  }
  return { ok: false, offline: true, error: "تطبيق Dual Subs Learner مش شغال على جهازك. شغّله الأول." + (lastError ? "" : "") };
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === "api") {
    call(msg.path, msg.method, msg.body).then(reply);
    return true; // async reply
  }
  return false;
});
