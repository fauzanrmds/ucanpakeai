const promptEnglish = document.documentElement.lang === "en";
for (const prompt of document.querySelectorAll(".prompt-text")) {
  const actions = document.createElement("div");
  actions.className = "prompt-actions";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = promptEnglish ? "Copy prompt" : "Salin prompt";
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  actions.append(button, status);
  prompt.after(actions);

  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(prompt.textContent);
      status.textContent = promptEnglish ? "Copied. Paste it into your AI chat." : "Tersalin. Tinggal tempel di chat AI lo.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(prompt);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = promptEnglish ? "Text selected. Use Copy on your device." : "Teks sudah dipilih. Pakai menu Salin di perangkat lo.";
    }
  });
}

// Buka juga koleksi kerja kalau tautan lama menuju salah satu isinya.
function openLinkedPrompt() {
  const id = decodeURIComponent(location.hash.slice(1));
  const target = document.getElementById(id);
  if (!target) return;
  let revealed = false;
  for (let box = target.closest("details"); box; box = box.parentElement.closest("details")) {
    if (!box.open) {
      box.open = true;
      revealed = true;
    }
  }
  if (revealed) target.scrollIntoView();
}
openLinkedPrompt();
window.addEventListener("hashchange", openLinkedPrompt);
