import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { extname, join, relative } from "node:path";
import { test } from "node:test";

const root = join(import.meta.dirname, "..");
const files = readdirSync(join(root, "src"), { recursive: true, withFileTypes: true })
  .filter((entry) => entry.isFile())
  .map((entry) => join(entry.parentPath, entry.name));
const sources = files
  .filter((file) => [".astro", ".css", ".ts"].includes(extname(file)))
  .map((file) => ({ name: relative(root, file).replaceAll("\\", "/"), text: readFileSync(file, "utf8") }));
const SITEMAP_FORMAT = "http://www.sitemaps.org/schemas/sitemap/0.9";
const DEFINITION = "https://pmc.ncbi.nlm.nih.gov/articles/PMC9166567/";
const LINKS = ["https://github.com/m-njp/sampaguita", "https://www.linkedin.com/in/nino-marcos/", DEFINITION, SITEMAP_FORMAT];
const COLOR_FILES = ["src/styles/tokens.css", "src/styles/palettes.css"];

const offenders = (pattern, skip = []) =>
  sources.filter(({ name, text }) => !skip.includes(name) && pattern.test(text)).map(({ name }) => name);

test("no source file is longer than 200 lines", () => {
  assert.deepEqual(sources.filter(({ text }) => text.split("\n").length > 201).map(({ name }) => name), []);
});

test("no code inserts raw HTML or runs text as code", () => {
  assert.deepEqual(offenders(/set:html|innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|srcdoc|createContextualFragment/), []);
});

test("no element carries its own style attribute, which the security policy refuses", () => {
  assert.deepEqual(offenders(/\sstyle=/), []);
});

test("colors stand only in the token files", () => {
  assert.deepEqual(offenders(/#[0-9a-f]{3,8}\b(?=[;,)\s])|rgb\((?!0 0 0)/i, COLOR_FILES), []);
});

test("the page opens in light mode and never follows the theme of the device", () => {
  assert.deepEqual(offenders(/prefers-color-scheme|color-scheme:\s*light dark/), []);
});

test("every town links to its own report at the Commission on Audit", () => {
  const { towns } = JSON.parse(readFileSync(join(root, "src", "data", "coverage.json"), "utf8"));
  const wrong = towns.filter(({ report }) => !/^https:\/\/www\.coa\.gov\.ph\/download\/[\w/-]+\.pdf$/.test(report));
  assert.deepEqual(wrong, []);
  assert.equal(new Set(towns.map(({ report }) => report)).size, towns.length);
});

test("outside links go only to the listed places", () => {
  const found = sources.flatMap(({ text }) => [...text.matchAll(/https?:\/\/[^\s"'`$)]+/g)].map(([link]) => link));
  assert.deepEqual(found.filter((link) => !LINKS.some((allowed) => link.startsWith(allowed))), []);
});

test("icons come from one list", () => {
  assert.deepEqual(offenders(/@phosphor-icons|lucide|react-icons/, ["src/components/parts/icons.ts"]), []);
});
