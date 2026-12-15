import { copyFile, mkdir, readFile, readdir, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadDictionary, toEnglish } from "../tools/build-en.mjs";

const root = fileURLToPath(new URL("../../", import.meta.url));
const site = path.join(root, "desain-ucan");
const output = path.join(root, "vercel-public");
const home = await readFile(path.join(site, "index.html"), "utf8");
const files = new Map();
for (const name of ["editor.css", "editor.js", "worker.js", "lab-db.js", "worker-db.js", "data/kopi_senja_v3.db.gz",
  "vendor/sql-wasm.js", "vendor/sql-wasm.wasm", "vendor/LICENSE"]) {
  files.set("sql/" + name, path.join(site, "sql", name));
}
for (const name of ["index.html", "coba-sql.html", "panduan-data-analyst.html", "cara-bikin-video-pakai-ai.html", "cloning-suara.html", "robots.txt", "base.css", "studio.css", "site.css", "theme.js", "home-demo.js", "carousel.js", "checkout-bar.js", "prompt-copy.js", "header-scroll.js",
  "video-ai-3d.js", "video-ai-3d-scene.js", "vendor/three-desk.min.js", "vendor/three-LICENSE"]) {
  files.set(name, path.join(site, name));
}
const products = [...new Set(Array.from(home.matchAll(/href="(produk\/[a-z0-9-]+\.html)"/g), m => m[1]))];
for (const page of products) files.set(page, path.join(site, page));

// Only publish images, captions and videos actually used by the public HTML.
const publicPages = [...files.keys()].filter(name => name.endsWith(".html"));
const canonicalUrls = [];
const dictionary = await loadDictionary();
const untranslated = new Set();
for (const page of publicPages) files.set("en/" + page, files.get(page));
const sqlPage = await readFile(files.get("coba-sql.html"), "utf8");
const exercise = sqlPage.match(/<!-- awal latihan Kopi Senja -->([\s\S]+?)<!-- akhir latihan Kopi Senja -->/);
if (!exercise) throw new Error("Missing Kopi Senja exercise in coba-sql.html");
const renderedPages = new Map();
for (const page of publicPages) {
  let html = await readFile(files.get(page), "utf8");
  if (page === "panduan-data-analyst.html") {
    html = html.replace(/<a data-sql-exercise\b[^>]*>[^<]*<\/a>/, () => exercise[1].trim())
      .replace("</body>", '<script src="sql/editor.js?v=3"></script>\n</body>');
    if (!html.includes('id="sql-input"')) throw new Error("SQL exercise was not inserted in " + page);
  }
  renderedPages.set(page, html);
  // Versi Inggris di /en/ dibikin dari halaman Indonesia + i18n/en.json, jadi nggak ada HTML kedua yang perlu dirawat.
  const english = toEnglish(page, html, {dictionary, pages: publicPages, missing: untranslated});
  renderedPages.set("en/" + page, english);
  if (!english.includes('<link rel="canonical" href="https://ucanpakeai.com/en/' + (page === "index.html" ? "" : page) + '"')) {
    throw new Error("Incorrect English canonical URL in " + page);
  }
  const canonical = html.match(/<link rel="canonical" href="([^"]+)"/)?.[1];
  const expected = "https://ucanpakeai.com/" + (page === "index.html" ? "" : page);
  if (canonical !== expected) throw new Error("Incorrect canonical URL in " + page);
  canonicalUrls.push(canonical);
  for (const [, ref] of (html + english).matchAll(/(?:src|poster|href)="([^"]+)"/g)) {
    const url = new URL(ref, "https://preview.invalid/" + page);
    if (url.origin !== "https://preview.invalid") continue;
    const name = url.pathname.slice(1).replace(/^en\/$/, "en/index.html");
    if (/^assets\/(?:[\w-]+\/)*[\w-]+\.(?:png|jpg|vtt)$/.test(name)) {
      files.set(name, path.join(site, name));
    } else if (/^assets\/sampel\/[\w-]+\.pdf$/.test(name)) {
      files.set(name, path.join(site, name)); // sampel gratis e-book, bukan e-book berbayar
    } else if (/^animasi\/[\w-]+\/[\w-]+\.mp4$/.test(name)) {
      files.set(name, path.join(root, name));
    } else if (name && !files.has(name)) {
      throw new Error("Unexpected public link in " + page + ": " + ref);
    }
  }
}

await mkdir(output, { recursive: true });
for (const entry of await readdir(output, {recursive: true, withFileTypes: true})) {
  const name = path.relative(output, path.join(entry.parentPath, entry.name)).split(path.sep).join("/");
  if (entry.isSymbolicLink() || (!entry.isDirectory() && !files.has(name) && name !== "sitemap.xml")) {
    throw new Error("Output contains stale or unexpected content: " + name + ". Build in a clean checkout.");
  }
}
for (const [name, source] of files) {
  if (!(await stat(source)).isFile()) throw new Error("Missing public file: " + name);
  const dest = path.join(output, name);
  await mkdir(path.dirname(dest), {recursive: true});
  if (process.env.VERCEL_ENV === "production" && renderedPages.has(name)) {
    let html = renderedPages.get(name);
    // Kunjungan dan klik checkout versi Inggris dihitung ke halaman Indonesia yang sama.
    const base = name.replace(/^en\//, "");
    const page = "/" + base;
    if (!html.includes("</body>")) throw new Error("Missing analytics insertion point in " + page);
    const tracking = '<script>fetch("/metrics/view?page=' + encodeURIComponent(page)
      + '",{method:"POST",keepalive:true}).catch(()=>{});</script>';
    if (products.includes(base)) {
      const slug = path.basename(name, ".html");
      html = html.replace(/(<a class="checkout" href=")https:\/\/lynk\.id\/[\w/-]+\/checkout"/g, '$1/checkout/' + slug + '"');
    }
    await writeFile(dest, html.replace("</body>", tracking + "</body>"));
  } else if (renderedPages.has(name)) {
    await writeFile(dest, renderedPages.get(name));
  } else {
    await copyFile(source, dest);
  }
}
const sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
  ...canonicalUrls.flatMap(id => {
    const en = id.replace("https://ucanpakeai.com/", "https://ucanpakeai.com/en/");
    const pair = '<xhtml:link rel="alternate" hreflang="id" href="' + id + '"/><xhtml:link rel="alternate" hreflang="en" href="' + en + '"/>';
    return [id, en].map(url => '  <url><loc>' + url + '</loc>' + pair + '</url>');
  }), '</urlset>', ''].join("\n");
await writeFile(path.join(output, "sitemap.xml"), sitemap);
console.log("Vercel storefront ready: " + publicPages.length + " pages in Indonesian and English.");
if (untranslated.size) {
  console.warn("Belum ada terjemahan Inggris, sementara tampil dalam bahasa Indonesia (tambahin di desain-ucan/i18n/en.json):");
  for (const text of untranslated) console.warn("  - " + text);
}
