const storyForm = document.querySelector(".story-generation-form");
if (storyForm) {
  const submit = storyForm.querySelectorAll("button[type=submit]");
  const status = storyForm.querySelector(".story-loading");
  let pending = false;
  storyForm.addEventListener("submit", (event) => {
    if (pending) {
      event.preventDefault();
      return;
    }
    pending = true;
    if (event.submitter?.hasAttribute("data-picture")) {
      status.textContent = "배경을 그린 뒤 그림 속 물건에 조사 단서를 연결하고 있어요.";
    }
    for (const button of submit) button.disabled = true;
    status.hidden = false;
  });
  window.addEventListener("pageshow", () => {
    pending = false;
    for (const button of submit) button.disabled = false;
    status.hidden = true;
  });
}
