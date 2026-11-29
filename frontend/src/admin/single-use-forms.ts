/**
 * A form that makes something shown once (backend web/single_use_forms.py) is
 * sent once: a double-click would show only the second answer, "Already
 * sent". So is one marked data-send-once, which spends something the first
 * answer alone carries, such as a password link's cookie. The flag stops
 * it; disabling the buttons shows it, once the form's data is taken, so a
 * named button still sends its value. Back to a kept page, its spent key is
 * useless, so the page is fetched again.
 */

/** The field such a form carries its key in (backend single_use_forms.FIELD). */
export const SINGLE_USE_FIELD = "single_use";

function sendsOnce(form: HTMLFormElement): boolean {
  return (
    form.hasAttribute("data-send-once") ||
    form.querySelector(`input[name="${SINGLE_USE_FIELD}"]`) !== null
  );
}

export function sendOnce(window: Window): void {
  // On the window, after the document's listeners, such as the retire
  // guard's, which may stop the form being sent.
  window.addEventListener("submit", (event) => {
    const form = event.target;
    if (
      event.defaultPrevented ||
      !(form instanceof HTMLFormElement) ||
      !sendsOnce(form)
    ) {
      return;
    }
    if (form.dataset.sent) {
      event.preventDefault();
      return;
    }
    form.dataset.sent = "yes";
    window.setTimeout(() => {
      for (const control of form.elements) {
        if (
          (control instanceof HTMLButtonElement ||
            control instanceof HTMLInputElement) &&
          control.type === "submit"
        ) {
          control.disabled = true;
        }
      }
    });
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted && window.document.querySelector("form[data-sent]")) {
      window.location.reload();
    }
  });
}
