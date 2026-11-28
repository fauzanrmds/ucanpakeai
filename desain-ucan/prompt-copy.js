for (const prompt of document.querySelectorAll(".prompt-text")) {
  const actions = document.createElement("div");
  actions.className = "prompt-actions";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Salin prompt";
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  actions.append(button, status);
  prompt.after(actions);

  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(prompt.textContent);
      status.textContent = "Tersalin. Tinggal tempel di chat AI lo.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(prompt);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = "Teks sudah dipilih. Pakai menu Salin di perangkat lo.";
    }
  });
}

// Link ke prompt tertentu (mis. #prompt-cek-sql) langsung buka kotaknya.
function openLinkedPrompt() {
  const id = decodeURIComponent(location.hash.slice(1));
  const target = id && document.getElementById(id);
  if (target instanceof HTMLDetailsElement) target.open = true;
}
openLinkedPrompt();
window.addEventListener("hashchange", openLinkedPrompt);
