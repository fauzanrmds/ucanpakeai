// Worker konsol "Query bebas" Kopi Senja v3: buka database sekali, terus dipake ulang buat tiap query (read-only).
importScripts('vendor/sql-wasm.js');
const LIMIT = 200;
let dbPromise = null;

async function load() {
  const SQL = await initSqlJs({locateFile: name => new URL('vendor/' + name, self.location.href).href});
  const res = await fetch(new URL('data/kopi_senja_v3.db.gz?v=1', self.location.href));
  if (!res.ok) throw new Error('Data Kopi Senja gagal dimuat (' + res.status + ').');
  let bytes = new Uint8Array(await res.arrayBuffer());
  if (bytes[0] === 0x1f && bytes[1] === 0x8b) { // masih gzip (server ga ngebuka kompresinya)
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  }
  const db = new SQL.Database(bytes);
  db.run('PRAGMA query_only=ON');
  return db;
}

self.onmessage = async ({data: {id, query}}) => {
  try {
    dbPromise ??= load().catch(error => { dbPromise = null; throw error; });
    const db = await dbPromise;
    const started = performance.now();
    let result;
    for (const stmt of db.iterateStatements(query)) {
      if (result) { stmt.free(); throw new Error('Jalankan satu query setiap kali.'); }
      const columns = stmt.getColumnNames();
      if (!columns.length) { stmt.free(); throw new Error('Data ini cuma bisa dibaca. Pakai SELECT.'); }
      const rows = [];
      let total = 0;
      while (stmt.step()) {
        total++;
        if (rows.length < LIMIT) rows.push(stmt.get());
      }
      result = {columns, rows, total};
    }
    if (!result) throw new Error('Isi query SQL dulu.');
    result.ms = Math.round(performance.now() - started);
    self.postMessage({id, ...result});
  } catch (error) {
    self.postMessage({id, error: error.message});
  }
};
