// Картинки мастера установки из логотипа программы: node packaging/installer/art.mjs
// wizard-*.png — боковая панель (приветствие и финиш), small-*.png — логотип в углу остальных страниц.
// Несколько размеров: Inno Setup сам берёт подходящий под масштаб экрана (100–250%).
import { chromium } from '../../tools/flow-mcp/node_modules/playwright-core/index.mjs';
import fs from 'node:fs';
import path from 'node:path';

const here = path.dirname(new URL(import.meta.url).pathname).replace(/^\/([A-Za-z]:)/, '$1');
const logo = fs.readFileSync(path.join(here, '../../design/app-icon.svg'), 'utf8');
const out = path.join(here, 'art');
fs.mkdirSync(out, { recursive: true });

const side = (w, h) => `<!doctype html><html><body style="margin:0">
<div style="width:${w}px;height:${h}px;position:relative;overflow:hidden;font-family:'Segoe UI Variable Display','Segoe UI',sans-serif;
  background:radial-gradient(${w * 1.6}px ${h * 0.7}px at 20% 0%, rgba(124,92,255,.55), transparent 62%),
             radial-gradient(${w * 1.4}px ${h * 0.6}px at 100% 100%, rgba(255,92,168,.32), transparent 60%), #0b0b14;">
  <div style="position:absolute;left:0;right:0;top:${h * 0.27}px;text-align:center">
    <div style="width:${w * 0.46}px;height:${w * 0.46}px;margin:0 auto;filter:drop-shadow(0 ${w * 0.05}px ${w * 0.12}px rgba(160,92,255,.55))">${logo.replace('<svg ', '<svg width="100%" height="100%" ')}</div>
    <div style="margin-top:${w * 0.1}px;color:#fff;font-weight:700;font-size:${w * 0.14}px;letter-spacing:-0.01em">Story Studio</div>
    <div style="margin-top:${w * 0.03}px;color:#b9b0e6;font-size:${w * 0.072}px">YouTube · AI · Video</div>
  </div>
</div></body></html>`;
const small = (s) => `<!doctype html><html><body style="margin:0;background:transparent">
<div style="width:${s}px;height:${s}px">${logo.replace('<svg ', '<svg width="100%" height="100%" ')}</div></body></html>`;

const browser = await chromium.launch({ channel: 'chrome', headless: true });
const page = await browser.newPage();
for (const k of [1, 1.25, 1.5, 2, 2.5]) {
  const w = Math.round(164 * k), h = Math.round(314 * k), s = Math.round(55 * k);
  await page.setViewportSize({ width: w, height: h });
  await page.setContent(side(w, h));
  await page.screenshot({ path: path.join(out, `wizard-${Math.round(k * 100)}.png`), clip: { x: 0, y: 0, width: w, height: h } });
  await page.setViewportSize({ width: s, height: s });
  await page.setContent(small(s));
  await page.screenshot({ path: path.join(out, `small-${Math.round(k * 100)}.png`), omitBackground: true, clip: { x: 0, y: 0, width: s, height: s } });
}
await browser.close();
console.log('готово:', fs.readdirSync(out).join(', '));
