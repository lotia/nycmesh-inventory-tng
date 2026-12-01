const IME_KEY_CODE = 229;

/**
 * Whether `event` is a key an input method (IME) takes while composing
 * text, such as Japanese or Chinese: its arrows choose a candidate and its
 * Enter commits it, so a text box's own key handler leaves it alone.
 *
 * Chrome, Firefox and Safari give such a key keyCode 229, Safari's Enter
 * that commits too, though it comes after composition ends. keyCode is
 * deprecated, but isComposing cannot stand in: an Android keyboard composes
 * each word as it is typed, so its Enter or Go comes isComposing with
 * keyCode 13, and is the person's Enter.
 */
export function composing(event: KeyboardEvent): boolean {
  return event.keyCode === IME_KEY_CODE;
}
