/**
 * Builds the scan page, the registration page and the stylesheet every page
 * shares (docs/decisions/0010 and 0014). Tailwind's plugin also reloads the
 * pages open on the dev server when a template it reads is saved.
 *
 * The backend serves the output under /static and reads the manifest to
 * write each page's tags, so the entries' names below are the ones the
 * backend asks for. In development the backend points at this dev server
 * instead, which serves the same paths.
 */
import { existsSync, readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import { lingui } from "@lingui/vite-plugin";
import preact from "@preact/preset-vite";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";
import { LIMITS } from "./src/api/openapi-limits.ts";

// Each page's entry: what the build bundles. admin.ts is the server-rendered
// pages' script (backend web/frontend_bundle.py).
const pages = ["src/scan.tsx", "src/register.tsx", "src/admin.ts"];
// This build's id: when it was made, in UTC, so a later build's sorts after
// (backend frontend_bundle.BUILD_ID). The pages stamp it on what they keep
// and send it with each batch (src/shared/build.ts); the backend reads it
// from dist.
const build = new Date().toISOString();
/**
 * A setting as the backend reads it: from the shell, else from the
 * repository's .env and no other file, wherever Vite is started from.
 */
function setting(key: string): string {
  const value = process.env[key];
  if (value !== undefined) return value.trim();
  const file = new URL("../.env", import.meta.url);
  if (!existsSync(file)) return "";
  return (parseEnv(readFileSync(file, "utf8"))[key] ?? "").trim();
}

// This checkout's port for Vite, which mise run setup chooses (CONTRIBUTING.md,
// Local settings), else 5173, its default in backend/devtools/stack.py.
const defaultOrigin = `http://localhost:${setting("INVENTORY_VITE_PORT") || "5173"}`;
const url = new URL(setting("VITE_DEV_SERVER") || defaultOrigin);
// Only the origin, as the backend keeps it.
const { origin, hostname, port } = url;
if (!port || port === "0") {
  // The backend requires one too, and neither counts a scheme's default
  // port, so both always agree on the address.
  throw new Error(
    `VITE_DEV_SERVER needs a port, such as ${defaultOrigin}, not ${origin}`,
  );
}

export default defineConfig({
  plugins: [
    preact(),
    // Each catalogue compiled as it is imported, and Lingui's macros
    // turned into plain descriptors, without Babel (docs/decisions/0022).
    lingui({ macroTransform: true, failOnCompileError: true }),
    tailwindcss(),
    {
      name: "build-id",
      apply: "build",
      // Beside the manifest, which only the backend reads
      // (web/frontend_bundle.py).
      generateBundle() {
        this.emitFile({
          type: "asset",
          fileName: ".vite/build.json",
          source: JSON.stringify({ build }),
        });
      },
    },
  ],
  define: {
    // biome-ignore lint/style/useNamingConvention: the global Vite puts in, declared in src/shared/build.ts
    __BUILD__: JSON.stringify(build),
    // The server's limits, read from its schema here so the pages carry
    // only the numbers (src/api/limits.ts): the build puts each in where
    // it is read, and the dev server sets them on the page before it runs.
    ...Object.fromEntries(
      Object.entries(LIMITS).map(([name, limit]) => [
        `__LIMITS__.${name}`,
        JSON.stringify(limit),
      ]),
    ),
  },
  base: "/static/",
  // No public/ directory: the backend serves only the hashed files Vite
  // writes to assets/, so a file copied as it is would be found by the dev
  // server and missing from the build.
  publicDir: false,
  build: {
    manifest: true,
    rolldownOptions: {
      input: [...pages, "src/styles.css"],
    },
  },
  server: {
    // The pages come from the backend on another port, so assets that CSS
    // names must be fetched from here, not from the page's origin.
    origin,
    // An IPv6 address without the brackets a URL needs.
    host: hostname.replace(/^\[(.*)\]$/, "$1"),
    port: Number(port),
    strictPort: true,
  },
  test: {
    // Unit tests only: browser-tests/*.spec.ts are Playwright's
    // (playwright.config.ts); its *.test.ts test its reporter and turns.
    include: ["src/**/*.test.{ts,tsx}", "browser-tests/**/*.test.ts"],
    environment: "happy-dom",
    setupFiles: ["src/testing/setup.ts"],
    // Files and tests in a random order, its seed printed, so none can
    // depend on another (CONTRIBUTING.md, Running the checks).
    sequence: { shuffle: true },
    // The floors and how they are measured: CONTRIBUTING.md, Coverage.
    coverage: {
      provider: "v8",
      // The browser tests' reporter and turns, which their own tests run,
      // with the app.
      include: [
        "src/**/*.{ts,tsx}",
        "browser-tests/skip-reasons.ts",
        "browser-tests/in-turn.ts",
      ],
      exclude: [
        // Test helpers, not the app.
        "src/testing/**",
        // Generated from the backend's schema (npm run api).
        "src/api/generated/**",
        // Type tests: tsc reads them, nothing runs them.
        "src/api/types.typecheck.ts",
        // Pages' entries: wiring that runs only in a browser.
        ...pages,
        // The camera itself: browser-tests/camera.spec.ts runs it.
        "src/scan/camera.ts",
      ],
      reporter: ["text-summary", "cobertura"],
      // A point below what is reached, never lowered (autoUpdate).
      thresholds: {
        autoUpdate: (reached: number, previous: number) =>
          Math.max(previous, Math.floor(reached) - 1),
        statements: 99,
        branches: 99,
        functions: 99,
        lines: 99,
      },
    },
  },
});
