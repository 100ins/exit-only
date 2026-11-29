const themeInput = document.querySelector('#theme');
const themeOptions = document.querySelector('[data-theme-options]');

if (themeInput && themeOptions) {
  const buttons = Array.from(themeOptions.querySelectorAll('button[data-theme]'));
  const syncTheme = () => {
    for (const button of buttons) {
      button.setAttribute('aria-pressed', String(button.dataset.theme === themeInput.value));
    }
  };

  for (const button of buttons) {
    button.addEventListener('click', () => {
      themeInput.value = button.dataset.theme;
      syncTheme();
    });
  }
  themeInput.addEventListener('input', syncTheme);
  syncTheme();
  themeOptions.hidden = false;
}

const requestInput = document.querySelector('#requests');
const counter = document.querySelector('[data-count-for="requests"]');
if (requestInput && counter) {
  const updateCounter = () => {
    counter.textContent = `${requestInput.value.length} / ${requestInput.maxLength}`;
  };
  requestInput.addEventListener('input', updateCounter);
  updateCounter();
  counter.hidden = false;
}
