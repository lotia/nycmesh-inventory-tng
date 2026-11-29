// What refused-box.grit flags, each line marked "flagged", and what it
// leaves alone. plugins.test.ts lints this file with it.
const refused = true;
const problemId = "problem";

export const attribute = <input aria-invalid={refused} />; // flagged
export const bare = <input aria-invalid />; // flagged
export const quoted = <input aria-invalid="true" />; // flagged
export const key = { "aria-invalid": refused }; // flagged
export const spread = <input {...{ "aria-invalid": refused }} />; // flagged

export const described = <input aria-describedby={problemId} />;
export const other = <input aria-required={refused} />;
export const read = (box: HTMLElement) => box.getAttribute("aria-invalid");
export const camel = { ariaInvalid: refused };
