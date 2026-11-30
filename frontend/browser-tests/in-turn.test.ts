import { spawn } from "node:child_process";
import { once } from "node:events";
import { createServer, Server } from "node:net";
import { afterEach, describe, expect, it, vi } from "vitest";
import { inTurn, turnPort } from "./in-turn";

/** A port nothing listens on now. */
async function freePort(): Promise<number> {
  const server = createServer().listen(0, "127.0.0.1");
  await once(server, "listening");
  const { port } = server.address() as { port: number };
  await new Promise((done) => server.close(done));
  return port;
}

/** Steps that note when they start and end, and end when `ended` is called. */
function noted(name: string, log: string[]) {
  let ended = () => {};
  const steps = async () => {
    log.push(`${name} starts`);
    await new Promise<void>((done) => {
      ended = done;
    });
    log.push(`${name} ends`);
    return name;
  };
  return { steps, end: () => ended() };
}

describe("inTurn", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("runs another test's steps only once the first's have ended", async () => {
    const port = await freePort();
    const log: string[] = [];
    const first = noted("first", log);
    const second = noted("second", log);
    const firstDone = inTurn(first.steps, port);
    await vi.waitFor(() => expect(log).toEqual(["first starts"]));
    const secondDone = inTurn(second.steps, port);
    // Long enough for the second to have looked a few times.
    await new Promise((done) => setTimeout(done, 300));
    expect(log).toEqual(["first starts"]);
    first.end();
    await expect(firstDone).resolves.toBe("first");
    await vi.waitFor(() =>
      expect(log).toEqual(["first starts", "first ends", "second starts"]),
    );
    second.end();
    await expect(secondDone).resolves.toBe("second");
  });

  it("gives the turn up when the steps fail", async () => {
    const port = await freePort();
    await expect(
      inTurn(() => Promise.reject(new Error("failed")), port),
    ).rejects.toThrow("failed");
    await expect(inTurn(async () => "next", port)).resolves.toBe("next");
  });

  it("takes the turn once a process holding it is killed", async () => {
    const port = await freePort();
    const holder = spawn(
      process.execPath,
      [
        "-e",
        `require("node:net").createServer().listen(${port}, "127.0.0.1", () => console.log("held"));`,
      ],
      { stdio: ["ignore", "pipe", "inherit"] },
    );
    await once(holder.stdout, "data");
    const log: string[] = [];
    const waiting = inTurn(async () => {
      log.push("ran");
    }, port);
    await new Promise((done) => setTimeout(done, 300));
    expect(log).toEqual([]);
    holder.kill("SIGKILL");
    await waiting;
    expect(log).toEqual(["ran"]);
  });

  it("fails, rather than waits, when the port can't be listened on", async () => {
    const port = await freePort();
    vi.spyOn(Server.prototype, "listen").mockImplementationOnce(function (
      this: Server,
    ) {
      const refused = Object.assign(new Error("refused"), { code: "EACCES" });
      queueMicrotask(() => this.emit("error", refused));
      return this;
    });
    await expect(inTurn(async () => "ran", port)).rejects.toThrow("refused");
  });

  it("reads the run's port, set by playwright.config.ts", () => {
    vi.stubEnv("BROWSER_TURN_PORT", "41234");
    expect(turnPort()).toBe(41234);
    vi.stubEnv("BROWSER_TURN_PORT", "");
    expect(() => turnPort()).toThrow("BROWSER_TURN_PORT is not set");
  });
});
