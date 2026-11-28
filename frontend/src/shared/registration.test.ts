import { describe, expect, test } from "vitest";
import { answering, json } from "../testing/fetch";
import { HTTP_STATUS } from "./http-status";
import { REFUSALS, register } from "./registration";

describe("register", () => {
  test("posts the phrase as JSON to /api/devices", async () => {
    const { api, sent } = answering(() =>
      json({ device_id: 7 }, HTTP_STATUS.CREATED),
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

  test.each(Object.keys(REFUSALS))(
    "a refusal for %s says why",
    async (reason) => {
      const status =
        reason === "rate_limited"
          ? HTTP_STATUS.TOO_MANY_REQUESTS
          : HTTP_STATUS.BAD_REQUEST;
      const { api } = answering(() => json({ reason }, status));
      expect(await register(api, "x")).toEqual({ kind: "refused", reason });
    },
  );

  test("a 503 from the database is worth trying again", async () => {
    const { api } = answering(() =>
      json({ reason: "database_unavailable" }, HTTP_STATUS.SERVICE_UNAVAILABLE),
    );
    expect(await register(api, "x")).toEqual({ kind: "unavailable" });
  });

  test.each([
    HTTP_STATUS.BAD_GATEWAY,
    HTTP_STATUS.SERVICE_UNAVAILABLE,
    HTTP_STATUS.GATEWAY_TIMEOUT,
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
          status: HTTP_STATUS.INTERNAL_SERVER_ERROR,
        }),
    ],
    [
      "a reason this build does not know",
      () => json({ reason: "frozen" }, HTTP_STATUS.BAD_REQUEST),
    ],
    ["a refusal with no reason", () => json({}, HTTP_STATUS.BAD_REQUEST)],
    [
      "a rate limit as a 400",
      () => json({ reason: "rate_limited" }, HTTP_STATUS.BAD_REQUEST),
    ],
    [
      "a bad phrase as a 429",
      () => json({ reason: "unknown" }, HTTP_STATUS.TOO_MANY_REQUESTS),
    ],
    [
      "a validation error",
      () =>
        json(
          { detail: [{ type: "missing" }] },
          HTTP_STATUS.UNPROCESSABLE_CONTENT,
        ),
    ],
    [
      "a success that is not JSON",
      () => new Response("<html>ok</html>", { status: HTTP_STATUS.CREATED }),
    ],
    [
      "a success with no body",
      () => new Response(null, { status: HTTP_STATUS.CREATED }),
    ],
    [
      "a success without a device",
      () => json({ device_id: "7" }, HTTP_STATUS.CREATED),
    ],
    [
      "a status nobody declared",
      () => json({ device_id: 7 }, HTTP_STATUS.IM_A_TEAPOT),
    ],
  ])("%s is a failure, not a crash", async (_name, reply) => {
    const { api } = answering(reply);
    expect(await register(api, "x")).toEqual({ kind: "failed" });
  });

  test.each(["", "   ", "\n\t"])(
    "a blank phrase (%j) is not sent",
    async (typed) => {
      const { api, sent } = answering(() =>
        json({ device_id: 1 }, HTTP_STATUS.CREATED),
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
