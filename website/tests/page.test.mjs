import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const dist = join(import.meta.dirname, "..", "dist");
const data = (name) => JSON.parse(readFileSync(join(import.meta.dirname, "..", "src", "data", `${name}.json`), "utf8"));
const pages = readdirSync(dist, { recursive: true })
  .filter((name) => name.endsWith(".html"))
  .map((name) => ({ name, html: readFileSync(join(dist, name), "utf8") }));
const words = (html) =>
  html
    .split("<")
    .map((part) => part.slice(part.indexOf(">") + 1))
    .join(" ");
const SMALL = new Set(["a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "per", "the", "to", "with"]);

test("every page carries the security policy and no inline code", () => {
  for (const { name, html } of pages) {
    assert.match(html, /http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'/, name);
    assert.doesNotMatch(html, /unsafe-inline|unsafe-eval/, name);
    assert.doesNotMatch(html, /<script(?![^>]*\bsrc=)[^>]*>|<style[\s>]|\sstyle="|\son[a-z]+="/, name);
  }
});

test("every page has its own title, description and one main heading", () => {
  const titles = pages.map(({ html }) => /<title>(.+?)<\/title>/.exec(html)?.[1]);
  const descriptions = pages.map(({ html }) => /name="description" content="(.+?)"/.exec(html)?.[1]);
  assert.ok([...titles, ...descriptions].every(Boolean));
  assert.equal(new Set(titles).size, pages.length);
  assert.equal(new Set(descriptions).size, pages.length);
  for (const { name, html } of pages) assert.equal(html.match(/<h1[\s>]/g)?.length, 1, name);
});

test("every link inside the website leads somewhere", () => {
  for (const { name, html } of pages)
    for (const [, target] of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
      if (target.startsWith("#")) assert.ok(html.includes(`id="${target.slice(1)}"`), `${name}: ${target}`);
      else if (target.startsWith("/")) {
        assert.ok(target.startsWith("/sampaguita/"), `${name}: ${target}`);
        const [address, part] = target.slice("/sampaguita/".length).split("#");
        const path = join(dist, address);
        const file = !address || address.endsWith("/") ? join(path, "index.html") : path;
        assert.ok(existsSync(file), `${name}: ${target}`);
        if (part) assert.ok(readFileSync(file, "utf8").includes(`id="${part}"`), `${name}: ${target}`);
      }
    }
});

test("headings, buttons and table headers are in Title Case", () => {
  for (const { name, html } of pages)
    for (const [whole, , inside] of html.matchAll(/<(h[1-4]|th|button|summary)(?:\s[^>]*)?>([\s\S]*?)<\/\1>/g)) {
      if (whole.includes("data-line=")) continue;
      const label = words(inside).replace(/&#39;/g, "'").trim();
      const wrong = label.split(/[\s/-]+/).filter((word, position) => /^[a-z]/.test(word) && !(position && SMALL.has(word)));
      assert.deepEqual(wrong, [], `${name}: ${label}`);
    }
});

test("the pages show the saved results", () => {
  const textOf = (page) => words(pages.find(({ name }) => name.replaceAll("\\", "/") === page).html);
  const { swappedInLine, swappedInTotal, movedColumns, companyWording, exchanged, reworded, inThousands, secondsPerStatement, regionOne, regionTwo } = data("performance");
  assert.equal(regionTwo.same.part + regionTwo.different.part + regionTwo.blank.part, regionTwo.same.whole);
  const share = ({ part, whole }) => ((100 * part) / whole).toFixed(1);
  const missed = ({ part, whole }) => share({ part: whole - part, whole });
  const why = textOf("why-sampaguita/index.html");
  for (const value of [...[swappedInLine, swappedInTotal, movedColumns, regionOne.right, regionTwo.same, regionTwo.different].map(share), ...[companyWording, exchanged, reworded, inThousands].map(missed)])
    assert.ok(why.includes(value), value);
  const home = textOf("index.html");
  for (const value of [`${secondsPerStatement} s per statement`, ...data("coverage").towns.flatMap(({ name, zip }) => [name, zip])])
    assert.ok(home.includes(value), value);
});

const centavos = (value) => Math.round(100 * value);
const cases = readdirSync(join(import.meta.dirname, "..", "src", "data", "cases")).map((file) => data(`cases/${file.replace(".json", "")}`));

test("every shown discrepancy is the difference of its two amounts", () => {
  assert.equal(cases.length, 5);
  for (const { town, finding } of cases)
    for (const { amounts, sum, printed, gap, holds } of finding.columns) {
      assert.equal(amounts.reduce((total, amount) => total + centavos(amount), 0), centavos(sum), town);
      assert.equal(Math.abs(centavos(printed) - centavos(sum)), centavos(gap), town);
      assert.equal(holds, centavos(gap) === 0, town);
    }
});

test("every case shows its sum and the same year in two reports", () => {
  const text = words(pages.find(({ name }) => name === "index.html").html).replace(/\s+/g, "");
  for (const { town, finding, compared } of cases) {
    const { own, later, gap } = compared.lines.find(({ caption }) => caption === compared.marked);
    assert.equal(Math.abs(centavos(later) - centavos(own)), centavos(gap), town);
    for (const value of [own, later, gap, finding.columns[0].printed, finding.columns[0].gap]) {
      const printed = Number(value).toLocaleString("en-US", { minimumFractionDigits: 2 });
      assert.ok(text.includes(printed), `${town}: ${printed}`);
    }
  }
});

test("every town has a page with the figures of each year, and only real differences are marked", () => {
  const years = data("townYears");
  for (const { name, page } of data("coverage").towns) {
    const { html } = pages.find((entry) => entry.name.replaceAll("\\", "/") === `check-a-town/${page}/index.html`);
    const [head] = html.split("<body");
    assert.doesNotMatch(head, /discrepanc|wrong|error|to check/i, `${name}: the search title stays neutral`);
    for (const { year, assets, liabilities, equity, gap, changes, report } of years[name]) {
      assert.ok(html.includes(`href="${report}"`), `${name} ${year}`);
      for (const value of [assets, liabilities, equity].filter(Boolean))
        assert.ok(html.includes(Number(value).toLocaleString("en-US", { minimumFractionDigits: 2 })), `${name} ${year}: ${value}`);
      const left = assets && liabilities && equity ? centavos(liabilities) + centavos(equity) - centavos(assets) : null;
      assert.equal(gap === null ? null : centavos(gap), left !== null && Math.abs(left) <= 5 ? 0 : left, `${name} ${year}`);
      for (const { own, later, difference } of changes) {
        assert.equal(centavos(later) - centavos(own), centavos(difference), `${name} ${year}`);
        for (const value of [own, later]) assert.ok(html.includes(Number(value).toLocaleString("en-US", { minimumFractionDigits: 2 })), `${name} ${year}: ${value}`);
      }
    }
    const transfers = years[name].flatMap(({ changes }) => changes).filter(({ transfersOnly }) => transfersOnly);
    assert.equal(html.split("Only Transfers Are Counted Differently").length - 1, transfers.length, name);
  }
});

test("a shared link shows a picture, and the sitemap lists every page", () => {
  const sitemap = readFileSync(join(dist, "sitemap.xml"), "utf8");
  for (const { name, html } of pages) {
    const [, picture] = /property="og:image" content="https:\/\/m-njp\.github\.io\/sampaguita\/(.+?)"/.exec(html);
    assert.ok(existsSync(join(dist, picture)), `${name}: ${picture}`);
    const listed = sitemap.includes(`/sampaguita/${name.replaceAll("\\", "/").replace("index.html", "")}</loc>`);
    assert.equal(listed, name !== "404.html", name);
  }
});
