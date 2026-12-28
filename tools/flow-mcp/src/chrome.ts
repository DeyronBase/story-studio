import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { chromium, type Browser, type BrowserContext, type Page } from "playwright-core";

export const FLOW_URL = "https://flow.google.com/";
// Flow's buttons are found by their English names ("Start generation", "Download"...), so Flow has to show in English
// whatever language the Google account uses. `hl=en` on the address does that: `hl=es` turned every label Spanish on
// an English account (2026-10-13), the choice holds through Flow's in-app navigation, and the browser's own language
// changes nothing. It only lasts until the next full page load, so every load adds it and ensureEnglish re-checks.
export const inEnglish = (url: string): string => {
  const u = new URL(url);
  u.searchParams.set("hl", "en");
  return u.toString();
};
const FLOW_HOSTS = /^https:\/\/(flow\.google\.com|labs\.google\/fx)/;
export const HOME_DIR = process.env.FLOW_MCP_HOME ?? join(homedir(), ".flow-mcp");
// ASTRA (roadmap 519): the person's profiles of Flow, each signed in by the person once; FLOW_MCP_PROFILE picks one
export const PROFILE = (process.env.FLOW_MCP_PROFILE ?? "").replace(/[^\w-]+/g, "");
export const PROFILE_DIR = join(HOME_DIR, PROFILE ? `chrome-profile-${PROFILE}` : "chrome-profile");
// ASTRA (roadmap 519): the window kept off the screen (never minimised: a minimised Chrome slows its page down), a proxy if set
const HIDDEN = process.env.FLOW_MCP_HIDDEN === "1";
const PROXY = (process.env.FLOW_MCP_PROXY ?? "").trim();
const PROXY_USER = process.env.FLOW_MCP_PROXY_USER ?? "";
const PROXY_PASS = process.env.FLOW_MCP_PROXY_PASS ?? "";
// ASTRA (roadmap 519): the account's own project of Flow, opened by itself (none yet: created on the first look, see flow.ts)
export const PROJECT = (process.env.FLOW_MCP_PROJECT ?? "").trim();
export const profileDir = (profile: string) => join(HOME_DIR, profile ? `chrome-profile-${profile.replace(/[^\w-]+/g, "")}` : "chrome-profile");
export const findChrome = () => CHROME_PATHS.find((p) => existsSync(p));
const OFF_SCREEN = -32000;
export const CDP_PORT = Number(process.env.FLOW_MCP_CDP_PORT ?? 9333);
const CDP_URL = `http://127.0.0.1:${CDP_PORT}`;

const CHROME_PATHS = [
  process.env.FLOW_MCP_CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  // Windows also installs Chrome here: 32-bit builds, and per-user installs made without admin rights.
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  process.env.LOCALAPPDATA ? `${process.env.LOCALAPPDATA}\\Google\\Chrome\\Application\\chrome.exe` : undefined,
].filter((p): p is string => Boolean(p));

let browser: Browser | null = null;

async function cdpUp(): Promise<boolean> {
  try {
    const res = await fetch(`${CDP_URL}/json/version`, { signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

// ASTRA (roadmap 561, the user, 21.10: "Google itself restores the last session when it opens the browser"): before a Chrome of Flow
// starts, its own profile opens a new tab on start and its last exit counts as clean -- no tabs of the last session (after a power cut
// or a close by the program) come back. Only these preferences are touched; the sign-in and the cookies are not.
export function noRestore(dir: string): void {
  const file = join(dir, "Default", "Preferences");
  try {
    const prefs = JSON.parse(readFileSync(file, "utf8"));
    prefs.session = { ...(prefs.session ?? {}), restore_on_startup: 5 };
    prefs.profile = { ...(prefs.profile ?? {}), exit_type: "Normal", exited_cleanly: true };
    writeFileSync(file, JSON.stringify(prefs));
  } catch {
    // a profile never opened has no preferences yet: nothing to restore
  }
}

// Real Chrome with a dedicated profile: Google sign-in works normally and the
// session persists, while the user's everyday profile is never touched.
export function chromeExecutable(): string {
  const chromePath = CHROME_PATHS.find((p) => existsSync(p));
  if (!chromePath) throw new Error("Google Chrome not found. Set FLOW_MCP_CHROME to the Chrome executable path.");
  return chromePath;
}

async function launchChrome(): Promise<void> {
  const chromePath = chromeExecutable();
  mkdirSync(PROFILE_DIR, { recursive: true });
  noRestore(PROFILE_DIR);
  const child = spawn(
    chromePath,
    [
      `--user-data-dir=${PROFILE_DIR}`,
      "--hide-crash-restore-bubble",
      `--remote-debugging-port=${CDP_PORT}`,
      "--no-first-run",
      "--no-default-browser-check",
      // a page out of sight keeps its pace (roadmap 519): no throttling of a window behind others or off the screen
      "--disable-backgrounding-occluded-windows",
      "--disable-renderer-backgrounding",
      "--disable-background-timer-throttling",
      ...(HIDDEN ? [`--window-position=${OFF_SCREEN},${OFF_SCREEN}`] : []),
      ...(PROXY ? [`--proxy-server=${PROXY}`] : []),
      inEnglish(PROJECT || FLOW_URL),
    ],
    { detached: true, stdio: "ignore" },
  );
  child.unref();
  for (let i = 0; i < 40; i++) {
    if (await cdpUp()) return;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`Chrome started but CDP port ${CDP_PORT} never came up.`);
}

let launchedAt = 0;  // ASTRA (roadmap 561): when this server started Chrome itself -- its own start tab is still loading

export async function getBrowser(): Promise<Browser> {
  if (browser?.isConnected()) return browser;
  if (!(await cdpUp())) {
    await launchChrome();
    launchedAt = Date.now();
  }
  try {
    browser = await chromium.connectOverCDP(CDP_URL);
  } catch (e) {
    // On a Mac, Chrome keeps running after its last window is closed, and a new CDP connection then fails with
    // "Browser context management is not supported" (seen 2026-12-07 when the Flow window had no tabs left).
    // Opening one tab through DevTools' own endpoint brings a window back; then connect again.
    if (!/context management is not supported/i.test(String(e))) throw e;
    await fetch(`${CDP_URL}/json/new?${inEnglish(FLOW_URL)}`, { method: "PUT" }).catch(() => undefined);
    await new Promise((r) => setTimeout(r, 2500));
    browser = await chromium.connectOverCDP(CDP_URL);
  }
  tidied = false;
  return browser;
}

// ASTRA (roadmap 519): the Flow window shown (to sign in, to look) or put off the screen again, with the browser left running
export async function showWindow(show: boolean, small = false): Promise<{ shown: boolean }> {
  const page = await getFlowPage();
  const cdp = await page.context().newCDPSession(page);
  const { windowId } = (await cdp.send("Browser.getWindowForTarget")) as { windowId: number };
  await cdp.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "normal" } });
  await cdp.send("Browser.setWindowBounds", {
    windowId,
    bounds: show ? (small ? { left: 160, top: 80, width: 520, height: 780 } : { left: 80, top: 60, width: 1400, height: 900 }) : { left: OFF_SCREEN, top: OFF_SCREEN },
  });
  if (show) await page.bringToFront().catch(() => {});
  await cdp.detach().catch(() => {});
  return { shown: show };
}

// ASTRA (roadmap 519): the tab of Flow gone ("Target page closed") or Chrome gone -- found or opened again on the next call
export function forgetBrowser(): void {
  browser = null;
}

export async function closeBrowser(): Promise<void> {
  if (!(await cdpUp())) return;
  const b = await getBrowser();
  const cdp = await b.newBrowserCDPSession();
  await cdp.send("Browser.close").catch(() => {});
  browser = null;
}

// ASTRA (roadmap 561, the user: "why are so many tabs open in the second and third browser"): a fresh server got several pictures at
// once; each asked for the Flow tab before the first one had loaded, found none and opened its own -- and a tab passing through a
// Google sign-in page is no Flow address either. One tab a server: the one opened by this server is kept (whatever its address
// while it loads), and the callers that come while it opens wait for that very tab.
let ownPage: Page | null = null;
let opening: Promise<Page> | null = null;

// ASTRA (roadmap 561, the user, 21.10: "a heap of open tabs in our Chromes, why does it open them"): one tab of Flow a window. The tab
// Chrome opens by its start address is taken while it loads (not a second one opened beside it); a Google sign-in tab is the Flow tab
// on its way; the empty tabs and the second tabs of Flow (a restored session, an earlier server, a sign-in window opened again) are
// closed once a connection. A sign-in page is never closed: the person may be signing in there.
const SIGN_IN = /^https:\/\/accounts\.google\.com\//;
const BLANK = /^(about:blank|chrome:\/\/newtab|chrome:\/\/new-tab-page|chrome-search:)/;
let tidied = false;

async function flowTab(context: BrowserContext): Promise<Page | undefined> {
  const find = () =>
    context.pages().find((p) => FLOW_HOSTS.test(p.url())) ?? (ownPage && !ownPage.isClosed() ? ownPage : undefined) ??
    context.pages().find((p) => SIGN_IN.test(p.url()));
  for (let i = 0; !find() && Date.now() - launchedAt < 15_000 && i < 30; i++) await new Promise((r) => setTimeout(r, 500));
  return find();
}

async function tidyTabs(context: BrowserContext, keep: Page): Promise<void> {
  if (tidied) return;
  tidied = true;
  for (const p of context.pages()) {
    if (p !== keep && !p.isClosed() && (FLOW_HOSTS.test(p.url()) || BLANK.test(p.url()))) await p.close().catch(() => {});
  }
}

export async function getFlowPage(): Promise<Page> {
  const b = await getBrowser();
  const context = b.contexts()[0];
  if (!context) throw new Error("Chrome has no browser context; restart the Flow Chrome window.");
  // FLOW_MCP_TAB (part of an address) makes a test copy drive its own tab and never the shared Flow window.
  const only = process.env.FLOW_MCP_TAB;
  const existing = only ? context.pages().find((p) => FLOW_HOSTS.test(p.url()) && p.url().includes(only)) : await flowTab(context);
  if (only && !existing) throw new Error(`No Flow tab whose address contains "${only}" (FLOW_MCP_TAB).`);
  if (existing) {
    ownPage = existing;
    await tidyTabs(context, existing);
    await answerProxyLogin(existing);
    await ensureEnglish(existing);
    return existing;
  }
  if (!opening) {
    opening = (async () => {
      const page = await context.newPage();
      ownPage = page;
      await tidyTabs(context, page);
      await answerProxyLogin(page);
      await page.goto(inEnglish(PROJECT || FLOW_URL), { waitUntil: "domcontentloaded" });
      await ensureEnglish(page);
      return page;
    })().finally(() => {
      opening = null;
    });
  }
  return opening;
}

// ASTRA (roadmap 519): a proxy with a login -- Chrome asks for it; the page's own CDP session answers with the account's login
const answered = new WeakSet<Page>();
export async function answerProxyLogin(page: Page, user = PROXY_USER, pass = PROXY_PASS): Promise<void> {
  if (!user || answered.has(page)) return;
  answered.add(page);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Fetch.enable", { handleAuthRequests: true, patterns: [{ urlPattern: "*" }] });
  cdp.on("Fetch.requestPaused", (e: { requestId: string }) => void cdp.send("Fetch.continueRequest", { requestId: e.requestId }).catch(() => {}));
  cdp.on("Fetch.authRequired", (e: { requestId: string; authChallenge: { source?: string } }) =>
    void cdp
      .send("Fetch.continueWithAuth", {
        requestId: e.requestId,
        authChallengeResponse: e.authChallenge?.source === "Proxy" ? { response: "ProvideCredentials", username: user, password: pass } : { response: "Default" },
      })
      .catch(() => {}),
  );
}

// Reloads Flow in English when it is showing in another language (a page the user opened by hand, or Flow redirecting
// to an address without hl). Sign-in pages are left alone.
export async function ensureEnglish(page: Page): Promise<void> {
  if (!/^https:\/\/flow\.google\.com\//.test(page.url())) return;
  const lang = () => page.evaluate(() => document.documentElement.lang).catch(() => "");
  const now = await lang();
  if (!now || /^en\b/i.test(now)) return;
  await page.goto(inEnglish(page.url()), { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => document.documentElement.lang, null, { timeout: 15_000 }).catch(() => {});
  const after = await lang();
  if (after && !/^en\b/i.test(after)) {
    throw new Error(
      `Flow is showing in "${after}" and would not switch to English. flow-mcp finds Flow's buttons by their English names. ` +
        `Add ?hl=en to the end of Flow's address in the Flow Chrome window, or set your Google account's language to English (myaccount.google.com/language).`,
    );
  }
}
