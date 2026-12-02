/**
 * The browser tests, in browser-tests/ (CONTRIBUTING.md, Running the checks),
 * in Chromium and Firefox. WebKit runs too in CI, and wherever
 * PLAYWRIGHT_WEBKIT=1: on this machine, or in Playwright's container when
 * PLAYWRIGHT_WEBKIT_SERVER names its server (mise run test-browser-webkit).
 */
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { defineConfig, type Project } from "@playwright/test";
import {
  adminState,
  baseOf,
  inRun,
  SERVERS,
  type Server,
  serverEnv,
} from "./browser-tests/prepared";

// Each server's folder (backend/tests/helpers/browser_database.py) and
// port, chosen once, here in the main process, for the backends and the
// workers to inherit (browser-tests/prepared.ts).
process.env.BROWSER_RUN ??= join(tmpdir(), `inventory-browser-${process.pid}`);
process.env.BROWSER_CRAWL_RUN ??= join(
  tmpdir(),
  `inventory-browser-${process.pid}-crawl`,
);
// And the port a test listens on while it runs steps in turn
// (browser-tests/in-turn.ts).
const ports = ["BROWSER_PORT", "BROWSER_CRAWL_PORT", "BROWSER_TURN_PORT"];
const unset = ports.filter((name) => !process.env[name]);
if (unset.length > 0) {
  const preset = ports.map((name) => process.env[name]);
  // As many as there are, so that enough are left besides the ports set
  // already, which the system may hand out again while nothing listens on
  // them.
  const free = freePorts(ports.length).filter((each) => !preset.includes(each));
  for (const [at, name] of unset.entries()) {
    process.env[name] = free[at];
  }
}
// A phone's width, the narrowest the pages are made for.
const phone = {
  viewport: { width: 360, height: 740 },
  isMobile: true,
  hasTouch: true,
};
const webkit = Boolean(process.env.CI) || process.env.PLAYWRIGHT_WEBKIT === "1";
const webkitServer = process.env.PLAYWRIGHT_WEBKIT_SERVER;
// The pages that follow every link (phone-width.spec.ts).
const CRAWL = /phone-width\.spec\.ts/;
// A server's address, with the administrator's session signed in there
// once (browser-tests/sign-in.setup.ts).
const signedIn = (server: Server) => ({
  // biome-ignore lint/style/useNamingConvention: Playwright's option, named by Playwright
  baseURL: baseOf(server),
  storageState: adminState(server),
});
// Each browser, at a server, signed in.
const browsers = (
  server: Server,
): { name: string; use: NonNullable<Project["use"]> }[] => [
  {
    name: "chromium",
    use: {
      browserName: "chromium",
      ...signedIn(server),
      // Full Chromium, headless: Playwright's lighter headless shell has
      // no camera, fake or not.
      channel: "chromium",
      permissions: ["camera"],
      launchOptions: {
        args: [
          "--use-fake-device-for-media-stream",
          // A label's QR code (browser_database.py).
          `--use-file-for-fake-video-capture=${inRun("camera.y4m", server)}`,
        ],
      },
    },
  },
  {
    name: "firefox",
    use: {
      browserName: "firefox",
      ...signedIn(server),
      // Playwright's Firefox takes no isMobile: a phone's width and touch.
      isMobile: false,
    },
  },
  ...(webkit
    ? [
        {
          name: "webkit",
          use: {
            browserName: "webkit" as const,
            ...signedIn(server),
            // In the container, the app on this machine's 127.0.0.1 is
            // reached through this connection.
            ...(webkitServer
              ? {
                  connectOptions: {
                    wsEndpoint: webkitServer,
                    exposeNetwork: "<loopback>",
                  },
                }
              : {}),
          },
        },
      ]
    : []),
];

export default defineConfig({
  testDir: "browser-tests",
  // Each server a database of its own, seeded, and the backend serving the
  // build from it (backend/tests/helpers/browser_database.py).
  webServer: SERVERS.map((server) => ({
    name: server,
    command: "uv run python -m helpers.browser_database serve",
    cwd: "../backend",
    // pytest's pythonpath (backend/pyproject.toml), so it imports the seed
    // from backend/devtools/ and the tests' helpers (CONTRIBUTING.md).
    // biome-ignore lint/style/useNamingConvention: an environment variable Python reads
    env: { PYTHONPATH: [".", "tests"].join(delimiter), ...serverEnv(server) },
    // Its log lines, a traceback among them, with the tests'.
    stdout: "pipe" as const,
    url: `${baseOf(server)}/api/healthz`,
    timeout: 60_000,
    gracefulShutdown: { signal: "SIGTERM" as const, timeout: 10_000 },
  })),
  forbidOnly: Boolean(process.env.CI),
  // Only *.spec.ts: browser-tests/*.test.ts are Vitest's.
  testMatch: /\.spec\.ts$/,
  // Every skip and why, after the run (browser-tests/skip-reasons.ts),
  // and every picture started again (browser-tests/frozen-pictures.ts).
  reporter: [
    [process.env.CI ? "github" : "list"],
    ["./browser-tests/skip-reasons.ts"],
    ["./browser-tests/frozen-pictures.ts"],
  ],
  use: phone,
  projects: [
    {
      name: "sign-in",
      testMatch: /sign-in\.setup\.ts/,
      use: { browserName: "chromium", channel: "chromium" },
    },
    // The crawl's pages, found once for every browser
    // (browser-tests/crawl-pages.ts).
    {
      name: "crawl pages",
      testMatch: /crawl-pages\.setup\.ts/,
      dependencies: ["sign-in"],
      use: {
        browserName: "chromium",
        channel: "chromium",
        ...signedIn("crawl"),
      },
    },
    // The crawl reads every row there is, so it has a server of its own,
    // whose rows no test changes (browser-tests/prepared.ts).
    ...browsers("crawl").map(({ name, use }) => ({
      name: `${name} crawl`,
      testMatch: CRAWL,
      dependencies: ["crawl pages"],
      use,
    })),
    ...browsers("shared").map(({ name, use }) => ({
      name,
      testIgnore: CRAWL,
      dependencies: ["sign-in"],
      use,
    })),
  ],
});

/**
 * Ports nothing listens on now, from the system, all held open together so
 * no two are the same. The config is read synchronously, so another Node
 * process asks for them.
 */
function freePorts(count: number): string[] {
  return execFileSync(
    process.execPath,
    [
      "-e",
      `const net = require("node:net");
       const servers = Array.from({ length: ${count} }, () => net.createServer());
       Promise.all(
         servers.map((s) => new Promise((done) => s.listen(0, "127.0.0.1", done))),
       ).then(() => {
         process.stdout.write(servers.map((s) => s.address().port).join(" "));
         for (const s of servers) s.close();
       });`,
    ],
    { encoding: "utf8" },
  ).split(" ");
}
