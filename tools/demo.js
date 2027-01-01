// Records docs/demo.gif and docs/screenshot.png from a real replay.
// Usage: node tools/demo.js REPLAY.html OUTDIR   (needs playwright and ffmpeg)
const { chromium } = require("playwright");
const { execFileSync } = require("child_process");
const fs = require("fs"), path = require("path"), os = require("os");

(async () => {
  const [file, out] = process.argv.slice(2).map(p => path.resolve(p));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "demo-"));
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 700 }, colorScheme: "dark", deviceScaleFactor: 2 });
  await page.goto("file://" + file);
  await page.screenshot({ path: path.join(out, "screenshot.png") });
  const list = [];
  const shot = async seconds => {
    const name = path.join(tmp, `${list.length}.png`);
    await page.screenshot({ path: name });
    list.push(`file '${name}'\nduration ${seconds}`);
  };
  // Play from the start, stop at the dangerous command, then ask who emptied the variable.
  const target = await page.evaluate(() => D.findings[0].step);
  await page.evaluate(() => go(0));
  await shot(0.8);
  for (let i = 1; i < target; i++) { await page.evaluate(n => go(n), i); await shot(0.13); }
  await page.evaluate(n => go(n), target);
  await shot(3);
  const row = page.locator("#vars button", { hasText: "previous_version" });
  await row.hover(); await shot(1);
  await row.click(); await shot(2.6);
  await page.locator("#problems button").nth(1).click(); await shot(2.6);
  fs.writeFileSync(path.join(tmp, "list"), list.join("\n") + `\nfile '${path.join(tmp, list.length - 1 + ".png")}'\n`);
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", path.join(tmp, "list"),
    "-vf", "fps=10,scale=1200:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=220:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
    path.join(out, "demo.gif")]);
  await browser.close();
  fs.rmSync(tmp, { recursive: true });
})();
