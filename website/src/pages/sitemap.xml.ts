import type { APIRoute } from "astro";
import { home } from "../words/site";
import { towns } from "../words/towns";

const pages = Object.keys(import.meta.glob("./**/index.astro"))
  .filter((file) => !file.includes("["))
  .map((file) => `${home}${file.slice("./".length, -"index.astro".length)}`);

export const GET: APIRoute = ({ site }) => {
  const addresses = [...pages, ...towns.map(({ href }) => href)].map((page) => `  <url><loc>${new URL(page, site)}</loc></url>`);
  const text = [`<?xml version="1.0" encoding="UTF-8"?>`, `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">`, ...addresses, "</urlset>", ""];
  return new Response(text.join("\n"), { headers: { "Content-Type": "application/xml" } });
};
