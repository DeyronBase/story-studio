// ASTRA (plan 75 §5, our own file): Google Flow Music (flowmusic.app) for the program -- a tab of its own in the Chrome of the active
// account of Flow (the user, 26.10: «sign in through my own accounts»: that Chrome is signed in to Google already, Flow Music takes it
// with one button). The tab is opened in the background (the tab of Flow stays the front one), the window is never closed and never
// launched here (the program starts Flow first), flow-mcp never touches the tab (it closes only its own tabs of Flow and blank ones).
// The form «Compose» filled and «Generate» pressed; the takes read from the site's own answers to its page (the list of the person's
// songs) with their public links. No token of the site is read or kept.
import { chromium, type Browser, type Page } from "playwright-core";

export const MUSIC_URL = "https://www.flowmusic.app/";
export const MUSIC_CDP_PORT = Number(process.env.FLOW_MUSIC_CDP_PORT ?? 9333);  // the Chrome of the active account of Flow
const CDP_URL = `http://127.0.0.1:${MUSIC_CDP_PORT}`;
const OFF_SCREEN = -32000;
const MAKE_TIMEOUT = 6 * 60_000;  // a take is ~35 s by the site's own word; a slow day leaves room
const LOOK_EVERY = 10_000;
const SECOND_TAKE = 25_000;  // the site often makes two takes of one order: the second waited for this long after the first
const FLOW_TAB = /^https:\/\/(flow\.google\.com|labs\.google\/fx)/;
const MUSIC_TAB = /^https:\/\/(www\.)?flowmusic\.app/;

export type Track = { id: string; title: string; seconds: number; prompt: string; audio_url: string; wav_url: string; image_url: string; created_at: string };
type Clip = {
  id: string; title?: string; op_type?: string; created_at?: string; audio_url?: string | null; wav_url?: string | null; image_url?: string | null;
  duration?: { status?: string; value?: string | number | null }; operation?: { sound_prompt?: string };
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function cdpUp(): Promise<boolean> {
  try {
    return (await fetch(`${CDP_URL}/json/version`, { signal: AbortSignal.timeout(1500) })).ok;
  } catch {
    return false;
  }
}

let browser: Browser | null = null;
// ONE tab of Flow Music (the first probe, 26.10: a second tab reading the list of songs was closed by the site as the new take began
// to play -- the order lost its wait): the orders and the list of songs in the same tab; a take is made on the site's side, the tab
// may go on to the list while it is made
let ownPage: Page | null = null;

async function context() {
  if (!browser?.isConnected()) {
    if (!(await cdpUp())) throw new Error("Окно Flow не запущено: Flow Music работает во вкладке аккаунта Flow");
    browser = await chromium.connectOverCDP(CDP_URL);
    ownPage = null;
  }
  const found = browser.contexts()[0];
  if (!found) throw new Error("Chrome of Flow has no browser context.");
  return found;
}

// a tab of Flow Music opened in the background -- the tab of Flow stays in front (its page keeps its pace and its focus)
async function backgroundTab(url: string): Promise<Page> {
  const ctx = await context();
  const before = new Set(ctx.pages());
  const cdp = await browser!.newBrowserCDPSession();
  await cdp.send("Target.createTarget", { url, background: true });
  await cdp.detach().catch(() => {});
  for (let i = 0; i < 40; i++) {
    const made = ctx.pages().find((p) => !before.has(p));
    if (made) return made;
    await sleep(250);
  }
  throw new Error("Flow Music: вкладка не открылась");
}

// the user (26.10: «the music made must be paused at once, not play in the browser»): the tab never plays -- the site starts every new
// take by itself; its play() does nothing there and whatever plays is paused
const SILENT = () => {
  HTMLMediaElement.prototype.play = function () {
    this.pause();
    return Promise.resolve();
  };
  for (const media of Array.from(document.querySelectorAll("audio, video"))) (media as HTMLMediaElement).pause();
};
const silenced = new WeakSet<Page>();
async function silence(tab: Page): Promise<void> {
  if (!silenced.has(tab)) {
    silenced.add(tab);
    await tab.addInitScript(SILENT);
  }
  await tab.evaluate(SILENT).catch(() => {});
}

async function page(): Promise<Page> {
  const ctx = await context();
  if (!ownPage || ownPage.isClosed()) ownPage = ctx.pages().find((p) => MUSIC_TAB.test(p.url())) ?? (await backgroundTab(MUSIC_URL));
  await silence(ownPage);
  return ownPage;
}

// The first good answer of the site to `part` after the page is loaded anew, its body read at once (Chrome drops the body of an
// answer whose page went on: «No resource with given identifier found», the first probe 26.10); null when none came in `ms`
function answerOf(tab: Page, part: string, ms: number): { body: Promise<unknown | null>; stop: () => void } {
  let stop = () => {};
  const body = new Promise<unknown | null>((ok) => {
    const done = (value: unknown | null) => { clearTimeout(timer); tab.off("response", seen); ok(value); };
    const seen = (r: import("playwright-core").Response) => {
      if (!r.url().includes(part) || r.status() !== 200) return;
      r.json().then(done, () => {});  // a body already dropped: the next answer is waited for
    };
    const timer = setTimeout(() => done(null), ms);
    stop = () => done(null);
    tab.on("response", seen);
  });
  return { body, stop };
}

// The person's songs as the site's page reads them (its own request, its own sign-in)
async function songs(tab: Page): Promise<Clip[]> {
  const answer = answerOf(tab, "/__api/clips/auth-user", 40_000);
  await tab.goto(`${MUSIC_URL}library/my-songs`, { waitUntil: "domcontentloaded" }).catch((err) => { answer.stop(); throw err; });
  const body = (await answer.body) as { clips?: Clip[] } | null;
  if (!body) throw new Error("Flow Music: список песен не пришёл");
  return body.clips ?? [];
}

const toTrack = (clip: Clip): Track => ({
  id: clip.id, title: clip.title ?? "", seconds: Number(clip.duration?.value ?? 0) || 0, prompt: clip.operation?.sound_prompt ?? "",
  audio_url: clip.audio_url ?? "", wav_url: clip.wav_url ?? "", image_url: clip.image_url ?? "", created_at: clip.created_at ?? "",
});

// The latest songs of the account (a take whose order lost its tab is taken from here, never made again)
export async function latest(): Promise<Track[]> {
  return (await songs(await page())).filter((clip) => clip.duration?.status === "completed" && clip.audio_url).map(toTrack);
}

// Signed in or not, and the credits left: the site's own answer about the credits (a first answer before its sign-in is ready is 401)
export async function status(): Promise<{ signed_in: boolean; credits: number | null }> {
  const tab = await page();
  const answer = answerOf(tab, "/__api/billing/credits", 25_000);
  await tab.goto(`${MUSIC_URL}library/my-songs`, { waitUntil: "domcontentloaded" }).catch((err) => { answer.stop(); throw err; });
  const body = (await answer.body) as { data?: { credits_remaining?: number } } | null;
  if (!body) return { signed_in: false, credits: null };
  return { signed_in: true, credits: body.data?.credits_remaining ?? null };
}

// One order: «Compose» -- the sound described, «Instrumental» set, the lyrics when it sings; «Generate»; the new songs of the list
// (by their ids, not by their words) waited for till done
export async function compose(order: { prompt: string; instrumental: boolean; lyrics?: string }): Promise<Track[]> {
  const prompt = order.prompt.trim();
  if (!prompt) throw new Error("Опишите музыку");
  const tab = await page();
  const before = new Set((await songs(tab)).map((clip) => clip.id));
  await tab.goto(`${MUSIC_URL}session`, { waitUntil: "domcontentloaded" });
  const sound = tab.locator('textarea[aria-label="Sound description"]');
  await sleep(1500);
  // plan 173 (17.11: «Sessions now have memory» over the page stopped the order): a notice of the site closed by Escape -- never one of
  // its buttons (a notice may ask for a yes)
  for (let i = 0; i < 3 && (await tab.locator('[role="dialog"], [role="alertdialog"]').first().isVisible().catch(() => false)); i++) {
    await tab.keyboard.press("Escape");
    await sleep(700);
  }
  if (!(await sound.isVisible().catch(() => false))) await tab.locator('[aria-label="Toggle compose panel"]').click();
  await sound.waitFor({ state: "visible", timeout: 20_000 }).catch(() => {
    throw new Error("Flow Music: нет формы Compose (вход в окне Flow Music?)");
  });
  const instrumental = tab.locator('[aria-label="Toggle instrumental mode"]');
  if ((await instrumental.getAttribute("aria-checked")) !== String(order.instrumental)) await instrumental.click();
  if (!order.instrumental && order.lyrics?.trim()) await tab.locator('textarea[aria-label="Lyrics"]').fill(order.lyrics.trim());
  await sound.fill(prompt);
  const generate = tab.getByRole("button", { name: "Generate", exact: true });
  for (let i = 0; i < 20 && (await generate.isDisabled()); i++) await sleep(500);
  if (await generate.isDisabled()) throw new Error("Flow Music: кнопка Generate не включилась (кредиты?)");
  const started = Date.now();
  await generate.click();
  // the order taken by the site: its session gets its own address (/session/<id>); then the tab goes on to the list of songs
  await tab.waitForURL(/\/session\/[\w-]+/, { timeout: 30_000 }).catch(() => {});
  await sleep(5000);
  let firstDone = 0;
  while (Date.now() - started < MAKE_TIMEOUT) {
    await sleep(LOOK_EVERY);
    const mine = (await songs(tab)).filter((clip) => !before.has(clip.id) && clip.op_type === "audio__create_song");
    const failed = mine.filter((clip) => clip.duration?.status === "failed");
    const ready = mine.filter((clip) => clip.duration?.status === "completed" && clip.audio_url);
    if (mine.length && failed.length === mine.length) throw new Error("Flow Music: трек не получился");
    if (!ready.length) continue;
    firstDone ||= Date.now();
    if (ready.length + failed.length === mine.length && (ready.length >= 2 || Date.now() - firstDone >= SECOND_TAKE)) return ready.map(toTrack);
  }
  throw new Error("Flow Music не отдал трек за 6 минут");
}

// The window shown with the tab of Flow Music in front (to sign in), or the tab of Flow brought back to the front -- and the window put
// off the screen again when Flow keeps it there (`hide`)
export async function showWindow(show: boolean, hide = false): Promise<{ shown: boolean }> {
  const tab = await page();
  const ctx = await context();
  const flow = ctx.pages().find((p) => FLOW_TAB.test(p.url()));
  const cdp = await tab.context().newCDPSession(tab);
  const { windowId } = (await cdp.send("Browser.getWindowForTarget")) as { windowId: number };
  if (show) {
    await cdp.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "normal" } });
    await cdp.send("Browser.setWindowBounds", { windowId, bounds: { left: 80, top: 60, width: 1300, height: 880 } });
    await tab.bringToFront().catch(() => {});
  } else {
    if (flow) await flow.bringToFront().catch(() => {});
    if (hide) await cdp.send("Browser.setWindowBounds", { windowId, bounds: { left: OFF_SCREEN, top: OFF_SCREEN } });
  }
  await cdp.detach().catch(() => {});
  return { shown: show };
}

// Only the tabs of Flow Music are closed -- the window is the account's of Flow and stays
export async function closeTabs(): Promise<void> {
  if (ownPage && !ownPage.isClosed()) await ownPage.close().catch(() => {});
  ownPage = null;
  browser = null;
}
