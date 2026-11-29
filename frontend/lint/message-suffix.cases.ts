// What message-suffix.grit flags, each line marked "flagged", and what it
// leaves alone. plugins.test.ts lints this file with it.
import type { MessageDescriptor } from "@lingui/core";
import { defineMessage, msg } from "@lingui/core/macro";

const saveFailed = msg`Save failed`; // flagged
const fromObject = msg({ message: "From an object" }); // flagged
const defined = defineMessage({ message: "Defined" }); // flagged
const definedTag = defineMessage`Defined`; // flagged
const typed: MessageDescriptor = msg`Typed`; // flagged
const SHOUTED = msg`Shouted`; // flagged
export const exported = msg`Exported`; // flagged
const firstMessage = msg`First`,
  second = msg`Second`; // flagged
function inside() {
  const local = msg`Local`; // flagged
  return local;
}

const saveFailedMessage = msg`Save failed`;
const fromObjectMessage = msg({ message: "From an object" });
const definedMessage = defineMessage({ message: "Defined" });
const definedTagMessage = defineMessage`Defined`;
const raw = String.raw`a\b`;

export {
  defined,
  definedMessage,
  definedTag,
  definedTagMessage,
  firstMessage,
  fromObject,
  fromObjectMessage,
  inside,
  raw,
  SHOUTED,
  saveFailed,
  saveFailedMessage,
  second,
  typed,
};
