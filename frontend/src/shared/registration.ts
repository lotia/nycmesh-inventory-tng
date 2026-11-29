/** Registering this browser with a phrase (docs/decisions/0009). */

import type { MessageDescriptor } from "@lingui/core";
import { msg } from "@lingui/core/macro";
import { type Api, check, type Schemas } from "../api/client";
import { CodeRefusedReply, RateLimitedReply, Registered } from "../api/replies";
import { HTTP_STATUS } from "./http-status";

type Rejection =
  | Schemas["CodeRefusedReply"]["reason"]
  | Schemas["RateLimitedReply"]["reason"];

export type Outcome =
  | { kind: "registered"; deviceId: number }
  // Nothing to send: a blank phrase would only count against the limit.
  | { kind: "blank" }
  | { kind: "refused"; reason: Rejection }
  // The database cannot answer just now: worth trying again soon.
  | { kind: "unavailable" }
  // No answer, or one this build does not understand.
  | { kind: "failed" };

/** Why this browser cannot save, in words, for every page that is told.
 * Typed by the schema, as refusalMessage is. */
export const NOT_REGISTERED: Record<
  Schemas["DeviceRefusedReply"]["reason"],
  MessageDescriptor
> = {
  unregistered: msg`This browser isn't registered yet.`,
  revoked: msg`This browser's registration was withdrawn.`,
};

/** What to tell a volunteer. Typed by the schema, so a new reason on the
 * server fails the type check until it has a message here. */
export function refusalMessage(reason: Rejection): MessageDescriptor {
  switch (reason) {
    case "unknown":
      return msg`That phrase isn't one we know. Check it word by word against the one you were given.`;
    case "expired":
      return msg`That phrase has expired. Ask for a new one.`;
    case "used_up":
      return msg`That phrase has registered all the devices it may. Ask for a new one.`;
    case "revoked":
      return msg`That phrase has been withdrawn. Ask for a new one.`;
    case "rate_limited":
      return msg`Too many tries from here. Wait a minute, then try again.`;
  }
}

/** Send the phrase, as typed or as the link carried it. */
export async function register(api: Api, typed: string): Promise<Outcome> {
  const code = typed.trim();
  if (code === "") {
    return { kind: "blank" };
  }
  const reply = await check(api.POST("/api/devices", { body: { code } }), {
    [HTTP_STATUS.created]: Registered,
    [HTTP_STATUS.badRequest]: CodeRefusedReply,
    [HTTP_STATUS.tooManyRequests]: RateLimitedReply,
  });
  switch (reply.status) {
    case HTTP_STATUS.created:
      return { kind: "registered", deviceId: reply.body.deviceId };
    case HTTP_STATUS.badRequest:
    case HTTP_STATUS.tooManyRequests:
      return { kind: "refused", reason: reply.body.reason };
    case "unavailable":
      return { kind: "unavailable" };
    default:
      return { kind: "failed" };
  }
}
