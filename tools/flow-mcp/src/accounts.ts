// ASTRA (roadmap 519, the window «Аккаунты Flow»): the person's other Google accounts of Flow, each a Chrome profile of its own --
// a small window to sign in to, and a short look at one that is not the active account (signed in, its project, e-mail, credits).
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";
import { FLOW_URL, PROFILE, answerProxyLogin, findChrome, inEnglish, noRestore, profileDir, showWindow } from "./chrome.js";
import { openProject, readState } from "./flow.js";

const LOOK_PORT = Number(process.env.FLOW_MCP_LOOK_PORT ?? 9334);

function chromeArgs(profile: string, proxy: string, extra: string[]): string[] {
  noRestore(profileDir(profile));  // roadmap 561: no tabs of the last session
  return [`--user-data-dir=${profileDir(profile)}`, "--hide-crash-restore-bubble", "--no-first-run", "--no-default-browser-check", ...(proxy ? [`--proxy-server=${proxy}`] : []), ...extra];
}

// A small window of the account for the person to sign in to Google; the active account shows its own window instead.
export async function openLogin(profile: string, proxy: string, project: string): Promise<{ opened: string }> {
  if (profile === PROFILE) {
    await showWindow(true, true);  // the small window, as for any account
    return { opened: "active" };
  }
  const chrome = findChrome();
  if (!chrome) throw new Error("Google Chrome not found.");
  mkdirSync(profileDir(profile), { recursive: true });
  const child = spawn(chrome, chromeArgs(profile, proxy, ["--window-size=520,780", "--window-position=160,80", inEnglish(project || FLOW_URL)]), {
    detached: true,
    stdio: "ignore",
  });
  child.unref();
  return { opened: profile };
}

// A short look at an account that is not the active one: its own Chrome off the screen on another port, then closed.
export async function lookAt(profile: string, proxy: string, user: string, password: string, project: string): Promise<unknown> {
  if (profile === PROFILE) throw new Error("The active account is looked at in its own window (status).");
  const chrome = findChrome();
  if (!chrome) throw new Error("Google Chrome not found.");
  mkdirSync(profileDir(profile), { recursive: true });
  const child = spawn(
    chrome,
    chromeArgs(profile, proxy, [`--remote-debugging-port=${LOOK_PORT}`, "--window-position=-32000,-32000", "--window-size=1280,900",
      "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "about:blank"]),
    { detached: true, stdio: "ignore" },
  );
  child.unref();
  let browser;
  for (let i = 0; i < 40 && !browser; i++) {
    await new Promise((r) => setTimeout(r, 500));
    browser = await chromium.connectOverCDP(`http://127.0.0.1:${LOOK_PORT}`).catch(() => undefined);
  }
  if (!browser) throw new Error("The account's Chrome did not start (is its window still open? close it and try again).");
  try {
    const page = browser.contexts()[0]?.pages()[0] ?? (await browser.contexts()[0].newPage());
    await answerProxyLogin(page, user, password);
    await page.goto(inEnglish(project || FLOW_URL), { waitUntil: "domcontentloaded", timeout: 45_000 });
    await page.waitForTimeout(4000);
    await openProject(page, project);
    const flow = await readState(page, true);
    return { flow };
  } finally {
    const cdp = await browser.newBrowserCDPSession().catch(() => undefined);
    await cdp?.send("Browser.close").catch(() => {});
  }
}
