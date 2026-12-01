/** The browser showing the page: a pageshow on the window, kept by Back
 * (persisted) or loaded afresh. happy-dom's PageTransitionEvent has no
 * persisted, so it is assigned. Tests only, never bundled. */
export function pageShown(persisted: boolean) {
  window.dispatchEvent(Object.assign(new Event("pageshow"), { persisted }));
}
