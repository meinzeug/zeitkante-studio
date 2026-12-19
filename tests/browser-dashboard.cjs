"use strict";

// Run with node, Playwright and a protected three-line credential file.
// STUDIO_BROWSER_URL and STUDIO_BROWSER_AUTH_FILE must refer to the same origin.
// The test requires a TikTok video and photo with local previews, a source-backed
// topic, a draft path and a gap in the 24-hour follower comparison.
const fs = require("node:fs");
const {randomUUID} = require("node:crypto");
const check = require("node:assert/strict").ok;
let step = "Konfiguration";

function credentials() {
  const {STUDIO_BROWSER_URL: target, STUDIO_BROWSER_AUTH_FILE: file} = process.env;
  check(/^https:\/\/studio\.dorfspy\.de\/?$|^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(target));
  const {origin} = new URL(target);
  const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
  try {
    const info = fs.fstatSync(fd);
    check(info.isFile() && info.uid === process.getuid() && !(info.mode & 0o077) && info.size <= 4096);
    const lines = fs.readFileSync(fd, "utf8").trim().split(/\r?\n/);
    check(lines.length === 3 && lines[0].trim().match(/https?:\/\/\S+$/)?.[0].replace(/\/$/, "") === origin);
    const username = lines[1].match(/^Benutzer(?:name)?:\s*(.+)$/)?.[1].trim();
    const password = lines[2].match(/^Passwort:\s*(.+)$/)?.[1].trim();
    check(username && password);
    return {origin, username, password};
  } finally {
    fs.closeSync(fd);
  }
}

async function acceptance(browser, auth, width) {
  const {origin} = auth;
  const section = name => { step = width + " px · " + name; };
  section("Browser-Anmeldung");
  const ctx = await browser.newContext({
    httpCredentials:auth, serviceWorkers:"block", locale:"de-DE", timezoneId:"Europe/Berlin",
    viewport:{width, height:width === 375 ? 812 : 960}, isMobile:width === 375, hasTouch:width === 375
  });
  ctx.setDefaultTimeout(18000);
  const page = await ctx.newPage();
  const view = page.locator("#view");
  const link = name => view.getByRole("link", {name}).first();
  const nav = name => page.locator('nav a[href="#' + name + '"]');
  const hash = () => new URL(page.url()).hash;
  const params = () => new URLSearchParams(hash().split("?")[1]);
  const stat = title => view.locator("a.stat").filter({has:page.locator(".statname",{hasText:title})});
  const original = view.locator("a.cta",{hasText:"Originalbeitrag"});
  let expectedExternal, hitExternal, brokenPath, hitBroken, hold, unexpected = false;
  page.on("pageerror", () => { unexpected = true; });

  // Intercept the first popup request at context level too. Nothing outside
  // this origin leaves the browser, and writes never reach the application.
  await ctx.route("**/*", async route => {
    const req = route.request(), url = new URL(req.url());
    if (req.method() !== "GET") {
      unexpected = true;
      return route.abort();
    }
    if (url.origin !== origin) {
      if (req.isNavigationRequest() && url.href === expectedExternal) {
        hitExternal = true;
        return route.fulfill({contentType:"text/html", body:"<!doctype html><title>Linkprüfung</title>"});
      }
      unexpected = true;
      return route.abort();
    }
    if (url.pathname === brokenPath) {
      hitBroken = true;
      return route.fulfill({status:200, contentType:"image/jpeg", body:"invalid"});
    }
    if (hold && url.pathname === "/api/v1/videos") {
      const current = hold;
      hold = null;
      await current;
      return route.fulfill({status:503, contentType:"application/json", body:"{}"});
    }
    return route.continue();
  });

  async function ready(name, marker) {
    await page.waitForURL(u => u.origin === origin && u.hash.split("?")[0] === "#" + name);
    await marker.first().waitFor();
    await view.locator("h1").waitFor();
    check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  }
  async function overview() {
    await nav("uebersicht").click();
    await ready("uebersicht", stat(/^Videos$/));
  }
  async function archive(kind) {
    await stat(kind === "VIDEO" ? /^Videos$/ : /^Fotos$/).click();
    await ready("archiv", view.locator("#field-q"));
    check(params().get("kind") === kind && params().get("platform") === "tiktok");
  }
  async function imageLoaded(img) {
    await img.scrollIntoViewIfNeeded();
    check(await img.evaluate(async element => {
      await element.decode();
      return element.complete && element.naturalWidth > 0 && element.naturalHeight > 0 &&
        element.loading === "lazy" && element.width > 0 && element.height > 0 &&
        element.hasAttribute("width") && element.hasAttribute("height");
    }));
  }
  async function tile(photo) {
    const item = view.locator("a.tile:has(div.preview img)").first();
    await imageLoaded(item.locator("img"));
    check(await item.locator(".duration").count() === (photo ? 0 : 1));
    check(await item.locator(".type").isVisible() && await item.locator("h3").isVisible());
    check(/TikTok.*\d{2}\.\d{2}\.\d{4}/s.test(await item.locator(".byline").textContent()));
    return item;
  }
  async function followOriginal(type) {
    const href = new URL(await original.getAttribute("href"));
    check(href.protocol === "https:" && ["www.tiktok.com","tiktok.com"].includes(href.host));
    check(!href.username && !href.password && /^\/@[\w.]+\/(video|photo)\/[\w-]+\/?$/.test(href.pathname));
    check(href.pathname.split("/")[2] === type && await original.getAttribute("target") === "_blank");
    const key = href.pathname.split("/")[3];
    check((await view.locator(".featuretext").textContent()).includes("Plattform-ID: " + key));
    check((await original.getAttribute("rel")).split(/\s+/).includes("noreferrer"));
    expectedExternal = href.href;
    hitExternal = false;
    const [popup] = await Promise.all([ctx.waitForEvent("page"), original.click()]);
    await popup.waitForLoadState("domcontentloaded");
    check(hitExternal && popup.url() === expectedExternal && await popup.evaluate(() => window.opener === null));
    expectedExternal = null;
    await popup.close();
  }

  try {
    const response = await page.goto(origin + "/#uebersicht");
    check(response.status() === 200 && response.headers()["cache-control"]?.includes("no-store"));
    await ready("uebersicht", stat(/^Videos$/));
    section("Tastatur und Fokus");
    await nav("uebersicht").focus();
    await page.keyboard.press("Tab");
    check(await nav("archiv").evaluate(a => document.activeElement === a && a.matches(":focus-visible") &&
      getComputedStyle(a).outlineStyle !== "none"));

    section("Videokennzahl und Vorschau");
    await archive("VIDEO");
    const filtered = hash();
    const video = await tile(false);
    const id = await video.getAttribute("id");
    const previewPath = await video.locator("img").getAttribute("src");
    check(/^post-\d+$/.test(id) && previewPath === "/api/v1/videos/" + id.slice(5) + "/preview");
    const bounds = await video.locator(".preview").boundingBox();
    await video.click();
    section("Videodetails und Originalziel");
    await ready("beitrag", original);
    check(params().get("id") === id.slice(5));
    await imageLoaded(view.locator(".preview.large img"));
    await followOriginal("video");

    // If the archive has a note for the selected video, inspect its real
    // status and keyboard path without recording any private details.
    const evidence = view.locator(".upload-evidence");
    if (await evidence.count()) {
      section("Uploadhinweis und getrennte Exportprüfung");
      check(!await evidence.locator("a,button").count());
      check(/Exportzuordnung offen|Export zugeordnet/.test(await evidence.innerText()));
      await evidence.locator("summary").focus();
      await page.keyboard.press("Enter");
      check(await evidence.locator("details[open]").count() === 1);
      check(await evidence.evaluate(el => el.scrollWidth <= el.clientWidth + 1 &&
        Array.from(el.querySelectorAll("dd")).every(d => d.scrollWidth <= d.clientWidth + 1)));
    }

    section("Zurück mit Filtern und Tabellenansicht");
    await page.goBack();
    await ready("archiv", view.locator("#" + id));
    check(hash() === filtered);
    check(await page.evaluate(expected => document.activeElement.id === expected,id));
    await link(/^Tabelle$/).click();
    const entry = view.locator("a.entry").first();
    await ready("archiv", entry);
    check(params().get("kind") === "VIDEO" && params().get("platform") === "tiktok");
    const tableHash = hash();
    await entry.press("Enter");
    await ready("beitrag", original);
    await page.goBack();
    await ready("archiv", entry);
    check(hash() === tableHash);

    section("Fotokennzahl, Vorschau und Originalziel");
    await overview();
    await archive("PHOTO");
    const photo = await tile(true);
    check(await view.locator(".duration").count() === 0);
    await photo.click();
    await ready("beitrag", original);
    await imageLoaded(view.locator(".preview.large img"));
    check(await view.locator(".duration").count() === 0);
    await followOriginal("photo");

    section("Themenkarte und Primärquelle");
    await overview();
    await view.locator(".task.topic").click();
    await ready("thema", link(/Primärquelle/i));
    const source = new URL(await link(/Primärquelle/i).getAttribute("href"));
    check(/^https?:$/.test(source.protocol) && !source.username && !source.password);
    section("Briefing und Schnittentwurf");
    await link(/Briefing öffnen/i).click();
    await ready("produktion", link(/Schnittentwurf öffnen/i));
    await link(/Schnittentwurf öffnen/i).click();
    await ready("entwurf", view.getByRole("heading",{level:1,name:"Schnittentwurf",exact:true}));
    check(await link(/Primärquelle/i).getAttribute("href") === source.href);
    const copy = view.getByRole("button",{name:"Entwurf herunterladen"});
    if (await copy.count()) {
      const [file] = await Promise.all([page.waitForEvent("download"),copy.click()]);
      const data = JSON.parse(fs.readFileSync(await file.path(),"utf8"));
      check(data.source_url === source.href && data.briefing_id === params().get("brief"));
      await file.delete();
    }
    await page.goBack();
    await ready("produktion", link(/Schnittentwurf öffnen/i));
    const saved = link(/^Gespeichertes Briefing$/);
    if (await saved.count()) {
      await saved.click();
      await ready("produktion",view.locator(".kicker",{hasText:/Gespeichertes Briefing/}));
      const production = params().get("saved");
      await link(/Schnittentwurf öffnen/i).click();
      await ready("entwurf",view.getByRole("heading",{level:1,name:"Schnittentwurf",exact:true}));
      check(params().get("id") === production && /Exportprüfung/.test(await view.innerText()));
    }

    section("Fehlender Wert und betroffene Quelle");
    await overview();
    await view.locator(".task.chart").click();
    await ready("quellen", view.filter({hasText:/TikTok Studio/i}));
    check(params().get("source") === "tiktok_studio" && params().get("metric") === "followers_gained");
    check(/Follower/i.test(await view.innerText()) && /prüfen/i.test(await view.innerText()));

    section("Defekte Vorschau und Layoutstabilität");
    await overview();
    brokenPath = previewPath;
    await archive("VIDEO");
    // A soft navigation can reuse an already decoded image from the same
    // document. Reload the filtered URL to exercise a new, failed request.
    await page.reload();
    await ready("archiv", view.locator("#field-q"));
    const broken = view.locator("#" + id);
    await broken.scrollIntoViewIfNeeded();
    await broken.locator(".preview.placeholder .fallback").waitFor();
    check(hitBroken && await broken.locator(".duration").isVisible() && await broken.locator(".type").isVisible());
    const after = await broken.locator(".preview").boundingBox();
    check(Math.abs(bounds.width - after.width) < 2 && Math.abs(bounds.height - after.height) < 2);
    brokenPath = null;

    section("Leere Suche");
    const key = "zk-test-" + randomUUID();
    await view.locator("#field-q").fill(key);
    await view.getByRole("button",{name:/Anwenden/i}).click();
    await page.waitForFunction(value => {
      const root = document.getElementById("view");
      return new URLSearchParams(location.hash.split("?")[1]).get("q") === value &&
        !root.querySelector("a.tile, a.entry") && /keine?|nichts|0 (Treffer|Beiträge)/i.test(root.innerText);
    }, key);

    section("Ladeanzeige, Abruffehler und Wiederholung");
    await overview();
    let release;
    hold = new Promise(resolve => { release = resolve; });
    try {
      await nav("archiv").click();
      await page.waitForFunction(() => /lad|läd/i.test(document.getElementById("status").textContent));
    } finally { release(); }
    const retry = view.getByRole("button",{name:/erneut|wiederholen|noch einmal/i});
    await retry.waitFor();
    check(!hold && /503/.test(await page.locator("main").innerText()));
    await retry.click();
    await ready("archiv", view.locator("a.tile"));
    check(!unexpected);
    console.log(width + " px · Klickwege, Vorschauen, Fokus und Fehlerzustände bestanden");
  } finally {
    await ctx.close();
  }
}

async function main() {
  // Avoid Playwright debug logs containing HTTP authentication or private URLs.
  delete process.env.DEBUG;
  delete process.env.PWDEBUG;
  const {chromium} = require(process.env.PW || "playwright");
  const auth = credentials();
  const browser = await chromium.launch();
  try {
    step = "Anonymer Zugriff";
    const anon = await browser.newContext({serviceWorkers:"block"});
    for (const path of ["/", "/docs", "/openapi.json", "/api/v1/health", "/api/v1/videos", "/api/v1/productions"]) {
      const res = await anon.request.get(auth.origin + path, {maxRedirects:0});
      check(res.status() === 401);
    }
    await anon.close();
    for (const width of [1440,375]) await acceptance(browser, auth, width);
  } finally {
    await browser.close();
  }
}

// Playwright exceptions may contain DOM text, internal IDs and request URLs.
main().catch(() => {
  console.error("Browser-Abnahme fehlgeschlagen · " + step);
  process.exitCode = 1;
});
