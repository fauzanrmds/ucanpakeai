importScripts('vendor/sql-wasm.js');
self.onmessage = async ({data: {query, transactions}}) => {
  let db;
  try {
    const SQL = await initSqlJs({locateFile: name => new URL('vendor/' + name, self.location.href).href});
    db = new SQL.Database();
    db.run('CREATE TABLE transaksi (id INTEGER, tanggal TEXT, cabang TEXT, produk TEXT, kategori TEXT, qty INTEGER, harga INTEGER)');
    for (const row of transactions) db.run('INSERT INTO transaksi VALUES (?,?,?,?,?,?,?)', row);
    db.run('PRAGMA query_only=ON');
    let result;
    for (const stmt of db.iterateStatements(query)) {
      if (result) throw new Error('Jalankan satu query setiap kali.');
      const columns = stmt.getColumnNames();
      if (!columns.length) throw new Error('Pakai SELECT untuk membaca data latihan.');
      const rows = [];
      while (rows.length < 100 && stmt.step()) rows.push(stmt.get());
      result = {columns, rows, truncated: rows.length === 100 && stmt.step()};
    }
    if (!result) throw new Error('Isi query SQL dulu.');
    self.postMessage(result);
  } catch (error) {
    self.postMessage({error: error.message});
  } finally {
    if (db) db.close();
  }
};
