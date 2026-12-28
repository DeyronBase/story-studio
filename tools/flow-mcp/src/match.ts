// ASTRA (roadmap 561, section 15, the user: "check the tile by its title"): with several pictures drawing at once in one Flow tab, two
// of them came back swapped -- the order of the tiles in the grid is not always the order of the prompts. Flow titles every finished
// tile with a few words of its own made from the prompt ("Pale cloudy snowy sky"), so each open picture takes the tile whose title
// shares the most words with its prompt; on a tie the order of the grid stands, as before.

const STOP = new Set(["the", "and", "for", "with", "from", "into", "onto", "over", "that", "this", "its", "their", "his", "her", "of",
  "a", "an", "in", "on", "at", "to", "by", "no", "not", "nothing", "each", "every", "one", "all", "very", "picture", "wide", "image",
  "background", "drawing", "style", "cartoon", "illustration", "scene"]);

// the words of a text, each by its first four letters ("snowy" and "snow" are one word)
export function wordsOf(text: string): Set<string> {
  const words = new Set<string>();
  for (const word of (text || "").toLowerCase().match(/[a-z]+/g) ?? []) {
    if (word.length < 3 || STOP.has(word)) continue;
    words.add(word.slice(0, 4));
  }
  return words;
}

function shared(prompt: Set<string>, title: Set<string>): number {
  let n = 0;
  for (const word of title) if (prompt.has(word)) n++;
  return n;
}

// For each prompt (in the order of `titles`' positions as the grid gives them -- prompt i would take tile i), the index of the tile it
// takes: the assignment with the most shared words; the grid's order when nothing is better. Up to 7 open pictures are tried in every
// order; more keep the grid's order.
export function assignTiles(prompts: string[], titles: string[]): number[] {
  const n = prompts.length;
  const identity = prompts.map((_, i) => i);
  if (n < 2 || titles.length !== n || n > 7) return identity;
  const p = prompts.map(wordsOf);
  const t = titles.map(wordsOf);
  const score = (order: number[]) => order.reduce((sum, tile, i) => sum + shared(p[i], t[tile]), 0);
  let best = identity;
  let bestScore = score(identity);
  const used = new Array<boolean>(n).fill(false);
  const order: number[] = [];
  const walk = () => {
    if (order.length === n) {
      const s = score(order);
      if (s > bestScore) {
        bestScore = s;
        best = [...order];
      }
      return;
    }
    for (let k = 0; k < n; k++) {
      if (used[k]) continue;
      used[k] = true;
      order.push(k);
      walk();
      order.pop();
      used[k] = false;
    }
  };
  walk();
  return best;
}

// ASTRA (plan 71, Long_133: «a subway car's window» got the finished Arsenal platform of an order Flow showed no tile for in 45 s):
// a tile that comes after its order was given up is an orphan -- the index of the given-up prompt whose words a finished tile's title
// shares more of than any open picture's prompt (at least 2 words), -1 when the tile is an open picture's or nobody's
export function orphanOf(title: string, orphans: string[], open: string[]): number {
  const t = wordsOf(title);
  if (!t.size) return -1;
  const best = Math.max(0, ...open.map((prompt) => shared(wordsOf(prompt), t)));
  let found = -1;
  let score = 1;
  orphans.forEach((prompt, i) => {
    const s = shared(wordsOf(prompt), t);
    if (s > score && s > best) {
      found = i;
      score = s;
    }
  });
  return found;
}

// ASTRA (plan 131, the user: «брать по промпту»): the page's own call for a picture, as the trace of 03.11 showed it. Its request holds the
// prompt, its answer the picture's id, the prompt again and the address of the file, or the code of a refusal. Read by plain positions: a
// change of Flow's format leaves the prompt empty, the order fails as not sent and nothing is guessed.
export const ORDER_CALL = "ogiZ0b";
// Story Studio (28.12.2026): Flow answers an order at once with the picture's id only (Z9cAtf) and the page then asks about it (iFxMud)
// until its address comes. A picture in such an answer: [id, project, .., [[seconds, nanos], .., [state], .., address?], [[.., prompt at 7,
// .., address at 13]]]; the state: 6 in the queue, 2 being drawn, 3 done, 4 failed.
export const NEW_ORDER_CALL = "Z9cAtf";
export const DATA_CALL = "/batchexecute";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface FlowPicture { id: string; prompt: string; created: number; address?: string; state?: number; error?: string }

// Every picture of an answer of Flow, told by its shape and not by the name of the call: Flow renames its calls
export function picturesIn(body: string): FlowPicture[] {
  const found = new Map<string, FlowPicture>();
  const look = (x: unknown, depth: number): void => {
    if (!Array.isArray(x) || depth > 6) return;
    const media = Array.isArray(x[6]) && Array.isArray(x[6][0]) ? (x[6][0] as unknown[]) : null;
    if (typeof x[0] === "string" && UUID.test(x[0]) && Array.isArray(x[5]) && media && typeof media[7] === "string") {
      const info = x[5] as unknown[];
      const state = Array.isArray(info[8]) ? Number(info[8][0]) : undefined;
      const address = [media[13], info[10]].find((a) => typeof a === "string" && a.startsWith("https://")) as string | undefined;
      found.set(x[0], {
        id: x[0], prompt: plainWords(media[7]), created: Array.isArray(info[0]) ? Number(info[0][0]) || 0 : 0, address, state,
        error: state === 4 ? JSON.stringify([info.slice(8), x.slice(7)]).match(/[A-Z]{3,}_[A-Z_]{4,}/)?.[0] ?? "the generation failed" : undefined,
      });
      return;
    }
    for (const y of x) look(y, depth + 1);
  };
  for (const line of String(body ?? "").split("\n")) {
    if (!line.startsWith("[[")) continue;
    try {
      for (const row of JSON.parse(line) as unknown[][]) if (row[0] === "wrb.fr" && typeof row[2] === "string") look(JSON.parse(row[2]), 0);
    } catch { /* a part that is no answer */ }
  }
  return [...found.values()];
}

// Why an order's answer holds no picture: Flow's own code of the refusal
export function refusalIn(body: string): string {
  return String(body ?? "").match(/PUBLIC_ERROR_[A-Z_]+/)?.[0]
    ?? String(body ?? "").match(/(?:RESOURCE|INVALID|PERMISSION|FAILED|UNAVAILABLE)_[A-Z_]+/)?.[0] ?? "no picture in the answer";
}

function plainWords(text: string): string {
  return String(text ?? "").replace(/\s+/g, " ").trim();
}

export function sameOrder(a: string, b: string): boolean {
  return plainWords(a) !== "" && plainWords(a) === plainWords(b);
}

export function promptOfOrder(post: string | null | undefined): string {
  try {
    const call = JSON.parse(new URLSearchParams(post ?? "").get("f.req") ?? "")[0][0];
    if (call[0] === NEW_ORDER_CALL) return plainWords(JSON.parse(call[1])[0][0][8][0][0][0]);
    return call[0] === ORDER_CALL ? plainWords(JSON.parse(call[1])[1][0][8][0][0][0]) : "";
  } catch {
    return "";
  }
}

export function answerOfOrder(body: string): { id?: string; address?: string; prompt?: string; error?: string } {
  for (const line of String(body ?? "").split("\n")) {
    if (!line.startsWith("[[")) continue;
    let rows: unknown[][];
    try {
      rows = JSON.parse(line);
    } catch {
      continue;
    }
    for (const row of rows) {
      if (row[0] !== "wrb.fr" || row[1] !== ORDER_CALL) continue;
      if (typeof row[2] === "string") {
        try {
          const picture = JSON.parse(row[2])[0][0];
          const media = picture[6][0];
          if (picture[0]) return { id: String(picture[0]), address: media[13] ? String(media[13]) : undefined, prompt: media[7] ? String(media[7]) : undefined };
        } catch {
          return { error: "an answer of an unknown shape" };
        }
      }
      return { error: JSON.stringify(row[5] ?? "").match(/[A-Z][A-Z_]{5,}/)?.[0] ?? "no picture in the answer" };
    }
  }
  return { error: "no answer" };
}

// The words the program tells a refusal, a rest and a quota by (picture_maker.REFUSED_WORDS, adapters.flow.UNUSUAL)
export function whyOfAnswer(code: string, status: number): string {
  const words = code.replace(/^PUBLIC_ERROR_/, "").replace(/_/g, " ").toLowerCase();
  if (/unsafe/.test(words)) return `This generation might violate our policies (${code}).`;
  return `Flow answered: ${words}${status !== 200 ? ` (HTTP ${status})` : ""}`;
}
