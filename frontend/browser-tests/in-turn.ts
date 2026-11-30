/**
 * Steps of a test that no other test may run at once, in any worker or
 * browser of the run, such as those that change a row each browser's copy
 * of the test reads. A test takes its turn by listening on the run's turn
 * port (playwright.config.ts), which only one process can do at a time.
 * The system frees the port when the steps end or the worker dies, so no
 * turn outlives its test, and the next run has a port of its own.
 */
import { createServer, type Server } from "node:net";
import { setTimeout } from "node:timers/promises";

/** How often a test waiting its turn looks again. */
const WAIT_MS = 100;

/** The run's turn port, chosen by playwright.config.ts. */
export function turnPort(): number {
  const port = Number(process.env.BROWSER_TURN_PORT);
  if (!Number.isInteger(port) || port <= 0) {
    throw new Error("BROWSER_TURN_PORT is not set: run through Playwright");
  }
  return port;
}

/** The turn taken, or null while another process holds it. */
function take(port: number): Promise<Server | null> {
  return new Promise((done, fail) => {
    const turn = createServer();
    turn.once("error", (error: NodeJS.ErrnoException) =>
      error.code === "EADDRINUSE" ? done(null) : fail(error),
    );
    turn.listen(port, "127.0.0.1", () => done(turn));
  });
}

/** The turn, once no other process holds it. */
async function waitTurn(port: number): Promise<Server> {
  for (;;) {
    const turn = await take(port);
    if (turn !== null) {
      return turn;
    }
    await setTimeout(WAIT_MS);
  }
}

/** Runs `steps` once no other test is running steps in turn. */
export async function inTurn<T>(
  steps: () => Promise<T>,
  port = turnPort(),
): Promise<T> {
  const turn = await waitTurn(port);
  try {
    return await steps();
  } finally {
    await new Promise((done) => turn.close(done));
  }
}
