// ASTRA (plan 74, the user: «trace once what it presses, where it clicks -- many extra actions, it misses»): every step of an order with
// its time, one JSON line each in steps.log of this account's flow-mcp home -- steps and times only (no e-mail, no token)
import { appendFileSync } from "node:fs";
import { join } from "node:path";
import { HOME_DIR } from "./chrome.js";

const STEPS_LOG = join(HOME_DIR, "steps.log");
// the step going on now (its order and name), read by the page's own events (a move to another address)
export let currentStep = "";

export function trace(job: { id: string } | null, what: string, extra: Record<string, unknown> = {}): void {
  try {
    appendFileSync(STEPS_LOG, JSON.stringify({ t: new Date().toISOString(), job: job?.id ?? "", what, ...extra }) + "\n");
  } catch {
    // a log that cannot be written never stops a picture
  }
}

export async function timed<T>(job: { id: string } | null, what: string, work: () => Promise<T>,
  extra: Record<string, unknown> = {}): Promise<T> {
  const start = Date.now();
  const before = currentStep;
  currentStep = `${job?.id ?? ""} ${what}`.trim();
  try {
    const value = await work();
    trace(job, what, { ms: Date.now() - start, ...extra });
    return value;
  } catch (err) {
    trace(job, what, { ms: Date.now() - start, error: (err instanceof Error ? err.message : String(err)).slice(0, 200), ...extra });
    throw err;
  } finally {
    currentStep = before;
  }
}
