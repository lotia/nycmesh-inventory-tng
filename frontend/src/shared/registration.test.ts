import { describe, expect, test } from "vitest";
import { answering, json } from "../testing/fetch";
import { HTTP_STATUS } from "./http-status";
import { say } from "./i18n";
import { refusalMessage, register } from "./registration";

const reasons = [
  "unknown",
  "expired",
  "used_up",
  "revoked",
  "rate_limited",
] as const;

describe("register", () => {
  test("posts the phrase as JSON to /api/devices", async () => {
    const { api, sent } = answering(() =>
      json({ deviceId: 7 }, HTTP_STATUS.created),
    );
    expect(await register(api, "a-b-c-d-e")).toEqual({
      kind: "registered",
      deviceId: 7,
    });
    const [request] = sent;
    expect(request?.method).toBe("POST");
    expect(new URL(request?.url ?? "").pathname).toBe("/api/devices");
    expect(request?.headers.get("Content-Type")).toBe("application/json");
    expect(await request?.json()).toEqual({ code: "a-b-c-d-e" });
  });

  test.each(reasons)("a refusal for %s says why", async (reason) => {
    const status =
      reason === "rate_limited"
        ? HTTP_STATUS.tooManyRequests
        : HTTP_STATUS.badRequest;
    const { api } = answering(() => json({ reason }, status));
    expect(await register(api, "x")).toEqual({ kind: "refused", reason });
  });

  test("each refusal has words of its own", () => {
    const words = reasons.map((reason) => say(refusalMessage(reason)));
    expect(new Set(words).size).toBe(reasons.length);
  });

  test("a 503 from the database is worth trying again", async () => {
    const { api } = answering(() =>
      json({ reason: "database_unavailable" }, HTTP_STATUS.serviceUnavailable),
    );
    expect(await register(api, "x")).toEqual({ kind: "unavailable" });
  });

  test.each([
    HTTP_STATUS.badGateway,
    HTTP_STATUS.serviceUnavailable,
    HTTP_STATUS.gatewayTimeout,
  ])("a %i from a proxy is too", async (status) => {
    const { api } = answering(
      () => new Response("<html>Bad gateway</html>", { status }),
    );
    expect(await register(api, "x")).toEqual({ kind: "unavailable" });
  });

  test.each([
    [
      "a server error",
      () =>
        new Response("<html>500</html>", {
          status: HTTP_STATUS.internalServerError,
        }),
    ],
    [
      "a reason this build does not know",
      () => json({ reason: "frozen" }, HTTP_STATUS.badRequest),
    ],
    ["a refusal with no reason", () => json({}, HTTP_STATUS.badRequest)],
    [
      "a rate limit as a 400",
      () => json({ reason: "rate_limited" }, HTTP_STATUS.badRequest),
    ],
    [
      "a bad phrase as a 429",
      () => json({ reason: "unknown" }, HTTP_STATUS.tooManyRequests),
    ],
    [
      "a validation error",
      () =>
        json(
          { detail: [{ type: "missing" }] },
          HTTP_STATUS.unprocessableContent,
        ),
    ],
    [
      "a success that is not JSON",
      () => new Response("<html>ok</html>", { status: HTTP_STATUS.created }),
    ],
    [
      "a success with no body",
      () => new Response(null, { status: HTTP_STATUS.created }),
    ],
    [
      "a success without a device",
      () => json({ deviceId: "7" }, HTTP_STATUS.created),
    ],
    [
      "a status nobody declared",
      () => json({ deviceId: 7 }, HTTP_STATUS.imATeapot),
    ],
  ])("%s is a failure, not a crash", async (_name, reply) => {
    const { api } = answering(reply);
    expect(await register(api, "x")).toEqual({ kind: "failed" });
  });

  test.each(["", "   ", "\n\t"])(
    "a blank phrase (%j) is not sent",
    async (typed) => {
      const { api, sent } = answering(() =>
        json({ deviceId: 1 }, HTTP_STATUS.created),
      );
      expect(await register(api, typed)).toEqual({ kind: "blank" });
      expect(sent).toEqual([]);
    },
  );

  test("no answer at all is a failure", async () => {
    const { api } = answering(() => {
      throw new TypeError("Failed to fetch");
    });
    expect(await register(api, "x")).toEqual({ kind: "failed" });
  });
});
