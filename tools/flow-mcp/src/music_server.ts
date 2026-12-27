// ASTRA (plan 75 §5, our own file): the JSON API of Flow Music on localhost for the program, as server.ts is for Flow -- the Host check
// and a token of its own (in the home, `music-token`); the orders one by one (one tab of orders), each a ticket the program asks about.
import { randomBytes } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { join } from "node:path";
import { HOME_DIR } from "./chrome.js";
import { closeTabs, compose, latest, MUSIC_CDP_PORT, showWindow, status, type Track } from "./music.js";

export const MUSIC_PORT = Number(process.env.FLOW_MUSIC_PORT ?? 8790);
export const MUSIC_TOKEN_FILE = join(HOME_DIR, "music-token");

type Ticket = { state: "queued" | "running" | "done" | "error"; tracks: Track[]; error: string; at: number };
const tickets = new Map<string, Ticket>();
let chain: Promise<unknown> = Promise.resolve();
let busy = false;  // the window is in use (an order, a look): a second look waits in the chain too

const json = (res: ServerResponse, code: number, data: unknown) => {
  res.writeHead(code, { "content-type": "application/json", "cache-control": "no-store" });
  res.end(JSON.stringify(data));
};

function readBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((ok, fail) => {
    const chunks: Buffer[] = [];
    let size = 0;
    req.on("data", (c: Buffer) => {
      size += c.length;
      if (size > 64 * 1024) {
        fail(new Error("Body too large."));
        req.destroy();
      } else chunks.push(c);
    });
    req.on("end", () => {
      try {
        ok(JSON.parse(Buffer.concat(chunks).toString() || "{}"));
      } catch {
        fail(new Error("Bad JSON."));
      }
    });
    req.on("error", fail);
  });
}

// one at a time: a look or an order waits for the one before it
function inTurn<T>(work: () => Promise<T>): Promise<T> {
  const next = chain.then(async () => {
    busy = true;
    try {
      return await work();
    } finally {
      busy = false;
    }
  });
  chain = next.catch(() => {});
  return next;
}

function order(body: Record<string, unknown>): string {
  const prompt = String(body.prompt ?? "").trim().slice(0, 1000);
  if (!prompt) throw new Error("Опишите музыку");
  const id = randomBytes(6).toString("hex");
  const ticket: Ticket = { state: "queued", tracks: [], error: "", at: Date.now() };
  tickets.set(id, ticket);
  void inTurn(async () => {
    ticket.state = "running";
    try {
      ticket.tracks = await compose({ prompt, instrumental: body.instrumental !== false, lyrics: String(body.lyrics ?? "").slice(0, 3000) });
      ticket.state = "done";
    } catch (err) {
      ticket.state = "error";
      ticket.error = err instanceof Error ? err.message : String(err);
      console.error(new Date().toISOString(), "order failed:", err instanceof Error ? err.stack : err);  // the log of the server
    }
  });
  for (const [key, old] of tickets) if (Date.now() - old.at > 24 * 3600_000) tickets.delete(key);  // a day's tickets are kept
  return id;
}

export async function startMusicServer(): Promise<boolean> {
  const token = randomBytes(24).toString("hex");
  const allowed = new Set([`127.0.0.1:${MUSIC_PORT}`, `localhost:${MUSIC_PORT}`]);
  const server = createServer(async (req, res) => {
    try {
      if (!allowed.has(req.headers.host ?? "")) return json(res, 403, { error: "Bad host." });
      const url = new URL(req.url ?? "/", `http://${req.headers.host}`);
      if (req.method === "GET" && url.pathname === "/api/health") return json(res, 200, { name: "flow-music", busy, cdp: MUSIC_CDP_PORT });
      if (req.headers["x-flow-token"] !== token) return json(res, 401, { error: "Missing or wrong token." });
      if (req.method !== "POST") return json(res, 404, { error: "Not found." });
      const body = await readBody(req);
      switch (url.pathname) {
        case "/api/status":
          return json(res, 200, await inTurn(status));
        case "/api/latest":  // the latest songs of the account (a take whose order lost its tab is taken from here)
          return json(res, 200, { tracks: await inTurn(latest) });
        case "/api/make":
          return json(res, 200, { ticket: order(body) });
        case "/api/ticket": {
          const ticket = tickets.get(String(body.ticket ?? ""));
          return ticket ? json(res, 200, ticket) : json(res, 404, { error: "Нет такого заказа" });
        }
        case "/api/show":
          return json(res, 200, await inTurn(() => showWindow(body.show !== false, body.hide === true)));
        case "/api/shutdown":
          json(res, 200, { stopped: true });
          await closeTabs().catch(() => {});
          return void setTimeout(() => process.exit(0), 200);
        default:
          return json(res, 404, { error: "Not found." });
      }
    } catch (err) {
      json(res, 400, { error: err instanceof Error ? err.message : String(err) });
    }
  });
  const listening = await new Promise<boolean>((ok) => {
    server.once("error", () => ok(false));
    server.listen(MUSIC_PORT, "127.0.0.1", () => ok(true));
  });
  if (listening) {
    mkdirSync(HOME_DIR, { recursive: true });
    writeFileSync(MUSIC_TOKEN_FILE, token, { mode: 0o600 });
  }
  return listening;
}
