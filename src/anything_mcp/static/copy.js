// "Copy for AI review" on a concept page. The text is in the page, so it can also be copied by hand.
const button = document.getElementById("copy-review");
const text = document.getElementById("review-text");
const status = document.getElementById("copy-status");

button.hidden = false;
button.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(text.value);
    status.textContent = "Copied. Paste it into an AI that can open web pages.";
  } catch {
    text.closest("details").open = true;
    text.select();
    status.textContent = "Your browser blocked copying. The text is selected below: press Ctrl+C, or Cmd+C on a Mac.";
  }
});
