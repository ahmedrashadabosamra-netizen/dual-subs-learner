const DEFAULTS = { enabled: true, showTranslation: true, waitForTranslation: false, youtubeFull: true };

chrome.storage.sync.get(DEFAULTS, (s) => {
  for (const [k, v] of Object.entries(s)) {
    const el = document.getElementById(k);
    if (!el) continue;
    el.checked = !!v;
    el.addEventListener("change", () => chrome.storage.sync.set({ [k]: el.checked }));
  }
});

chrome.runtime.sendMessage({ type: "api", path: "/api/status" }, (r) => {
  const box = document.getElementById("status");
  if (r && r.ok && r.data.ollama_ok) {
    box.className = "status ok";
    box.textContent = "التطبيق شغال ✓";
  } else if (r && r.ok) {
    box.className = "status bad";
    box.textContent = "التطبيق شغال بس Ollama لأ: " + (r.data.error || "");
  } else {
    box.className = "status bad";
    box.textContent = "التطبيق مش شغال. شغّله الأول (run.sh أو run.bat).";
  }
});
