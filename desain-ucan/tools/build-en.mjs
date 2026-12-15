// Bikin versi Inggris (/en/...) dari halaman Indonesia + kamus i18n/en.json.
//
//   node desain-ucan/tools/build-en.mjs            tulis desain-ucan/en/ buat dilihat di laptop
//   node desain-ucan/tools/build-en.mjs --missing  daftar teks yang belum ada terjemahannya
//
// Yang diedit cuma halaman Indonesia. Habis ganti teks, tambahin terjemahannya di i18n/en.json; teks yang belum
// ada di kamus tampil dalam bahasa Indonesia dan dilaporin di sini. build-vercel.mjs manggil toEnglish() tiap deploy.
// Di kamus, <1>..</1> = tag ke-1 di dalam kalimat (link, tebal, dst). translate="no" = jangan diterjemahin.
// Komentar <!--en ... --> di halaman Indonesia cuma tampil di versi Inggris.
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const site = fileURLToPath(new URL("../", import.meta.url));
const origin = "https://ucanpakeai.com";
const INLINE = new Set(["a", "abbr", "b", "br", "code", "del", "em", "i", "mark", "small", "span", "strong"]);
const TOKEN = /<!--[\s\S]*?-->|<(script|style|textarea|svg)\b[\s\S]*?<\/\1>|<[^>]+>|[^<]+/g;
const hasWords = text => /\p{L}/u.test(text.replace(/&#?\w+;/g, ""));
const price = text => text.replace(/Rp\d{1,3}(?:\.\d{3})+/g, n => n.replaceAll(".", ","));

export async function loadDictionary() {
  return JSON.parse(await readFile(path.join(site, "i18n/en.json"), "utf8"));
}

/** pages: daftar halaman publik, misalnya ["index.html", "produk/ebook-01.html"]. */
export function toEnglish(page, html, { dictionary, pages, missing = new Set() }) {
  const lookup = source => {
    const key = source.replace(/\s+/g, " ").trim();
    if (Object.hasOwn(dictionary, key)) return dictionary[key];
    if (Object.hasOwn(dictionary, source)) return dictionary[source];
    if (/^[−+]?Rp[\d.]+$/.test(key)) return price(key);
    const original = key.match(/^Harga asli (Rp[\d.]+)$/);
    if (original) return "Original price " + price(original[1]);
    missing.add(key);
    return null;
  };
  const attribute = value => (hasWords(value) ? lookup(value) ?? value : value);

  html = html
    .replace('<html lang="id">', '<html lang="en">')
    .replace(/(<link rel="canonical" href="|<meta property="og:url" content=")https:\/\/ucanpakeai\.com\//g, `$1${origin}/en/`)
    .replace('content="id_ID"', 'content="en_US"')
    .replace(/(<script type="application\/ld\+json">)([\s\S]*?)(<\/script>)/g, (_, open, json, close) => open + json
      .replace('"inLanguage":"id"', '"inLanguage":"en"')
      .replace(/"(headline|name)":"([^"]+)"/g, (all, key, value) => `"${key}":"${dictionary[value] ?? value}"`)
      .replaceAll(`"url":"${origin}/`, `"url":"${origin}/en/`) + close)
    .replace(/location\.replace\('(?=[\w-]+\.html)/g, "location.replace('/en/")
    .replace(/>(\d{1,3}(?:\.\d{3})+)</g, (_, n) => `>${n.replaceAll(".", ",")}<`);

  // Teks di atribut: alt, aria-label, deskripsi buat Google dan kartu share.
  html = html.replace(/<(?!!--|script|style)[a-z][^>]*>/g, tag => {
    if (/^<meta\b/.test(tag)) {
      if (!/(?:name="description"|property="og:(?:title|description|image:alt)")/.test(tag)) return tag;
      return tag.replace(/content="([^"]*)"/, (_, value) => `content="${attribute(value)}"`);
    }
    return tag.replace(/ (alt|aria-label|title|label|data-bar-label)="([^"]*)"/g, (_, name, value) => ` ${name}="${attribute(value)}"`);
  });

  // Teks halaman: satu unit = isi satu blok (judul, paragraf, sel), tag di dalam kalimat dijadiin nomor.
  let out = "";
  let run = [];
  let frozen = null; // elemen translate="no" yang lagi dilewatin
  const flush = () => { out += translateRun(run); run = []; };
  for (const [token] of html.matchAll(TOKEN)) {
    const name = token.match(/^<\/?([a-z][a-z0-9]*)/)?.[1];
    if (frozen) {
      out += token;
      if (name === frozen.name) frozen.depth += token.startsWith("</") ? -1 : 1;
      if (!frozen.depth) frozen = null;
    } else if (name && / translate="no"/.test(token)) {
      flush();
      out += token;
      frozen = { name, depth: 1 };
    } else if (token.startsWith("<!--en")) {
      flush();
      out += token.slice(6, -3).trim().replace(/^<(\w+)/, "<$1 data-en-only"); // theme.js ngelewatin ini pas nyocokin posisi
    } else if (token[0] === "<" && !INLINE.has(name)) {
      flush();
      out += token;
    } else {
      run.push(token);
    }
  }
  flush();

  function translateRun(tokens) {
    // Susun jadi pohon. Tag yang pasangannya ada di luar potongan ini (misalnya kartu <a>) jadi pembatas.
    const root = { children: [] };
    const stack = [root];
    for (const token of tokens) {
      const top = stack.at(-1);
      if (token[0] !== "<") top.children.push({ text: token });
      else if (token.startsWith("<br")) top.children.push({ open: token, children: [] });
      else if (token.startsWith("</")) {
        if (stack.length > 1) stack.pop().close = token;
        else top.children.push({ fence: token });
      } else {
        const node = { open: token, children: [], close: null };
        top.children.push(node);
        stack.push(node);
      }
    }
    const raise = nodes => nodes.flatMap(n => (n.open && n.close === null ? [{ fence: n.open }, ...raise(n.children)] : [n]));
    const nodes = raise(root.children);
    let result = "";
    let group = [];
    const close = () => { result += translateNodes(group); group = []; };
    for (const node of nodes) {
      if (node.fence) { close(); result += node.fence; } else group.push(node);
    }
    close();
    return result;
  }

  function translateNodes(nodes) {
    const raw = n => n.text ?? n.open + n.children.map(raw).join("") + (n.close ?? "");
    if (!nodes.some(n => n.text && hasWords(n.text))) {
      return nodes.map(n => (n.open && !n.open.startsWith("<code") ? n.open + translateNodes(n.children) + (n.close ?? "") : raw(n))).join("");
    }
    const tags = [];
    const key = n => {
      if (n.text !== undefined) return n.text;
      const i = tags.push(n);
      return n.close ? `<${i}>${n.children.map(key).join("")}</${i}>` : `<${i}/>`;
    };
    const source = nodes.map(key).join("");
    const [, before, body, after] = source.match(/^(\s*)([\s\S]*?)(\s*)$/);
    const translated = lookup(body);
    if (translated === null) return nodes.map(raw).join("");
    return before + translated.replace(/<(\/?)(\d+)(\/?)>/g, (_, end, i) => (end ? tags[i - 1].close : tags[i - 1].open)) + after;
  }

  // Link dijadiin jalur akar; halaman lain diarahin ke versi Inggrisnya. Gambar, video, dan CSS tetap satu file.
  const known = new Set(pages.map(name => "/" + (name === "index.html" ? "" : name)));
  const here = page === "index.html" ? "/" : "/" + page;
  out = out.replace(/<div class="lang"[\s\S]*?<\/div>/, "@@LANG@@").replace(/ (src|poster|href)="([^"]+)"/g, (all, name, ref) => {
    if (ref.startsWith("#") || /^[a-z]+:/.test(ref)) return all;
    const url = new URL(ref, "https://local.invalid/" + page);
    const target = known.has(url.pathname) ? "/en" + url.pathname : url.pathname;
    return ` ${name}="${target}${url.search}${url.hash}"`;
  });
  return out.replace("@@LANG@@", `<div class="lang" role="group" aria-label="Language"><a href="${here}" lang="id" hreflang="id">ID</a>`
    + `<a href="/en${here}" lang="en" hreflang="en" aria-current="true">EN</a></div>`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const listed = (await readdir(site)).filter(name => name.endsWith(".html"));
  const products = (await readdir(path.join(site, "produk"))).filter(name => name.endsWith(".html")).map(name => "produk/" + name);
  const pages = [...listed, ...products];
  const dictionary = await loadDictionary();
  const missing = new Set();
  const onlyReport = process.argv.includes("--missing");
  for (const page of pages) {
    const english = toEnglish(page, await readFile(path.join(site, page), "utf8"), { dictionary, pages, missing });
    if (onlyReport) continue;
    const target = path.join(site, "en", page);
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, english);
  }
  if (onlyReport) console.log(JSON.stringify([...missing], null, 1));
  else console.log(`${pages.length} halaman Inggris ditulis ke desain-ucan/en/.` + (missing.size ? ` ${missing.size} teks belum diterjemahin (cek dengan --missing).` : ""));
}
