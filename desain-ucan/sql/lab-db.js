// Konsol "Query bebas" Kopi Senja v3 di coba-sql.html. Database baru diunduh pas query pertama dijalanin.
(() => {
  const scriptUrl = document.currentScript.src;
  const english = document.documentElement.lang === 'en';
  const t = (id, en) => english ? en : id;
  const workerMessages = {
    'Jalankan satu query setiap kali.': 'Run one query at a time.',
    'Data ini cuma bisa dibaca. Pakai SELECT.': 'This data is read-only. Use SELECT.',
    'Isi query SQL dulu.': 'Write a SQL query first.',
  };
  const root = document.querySelector('#query-v3');
  if (!root) return;
  const input = root.querySelector('#v3-input');
  const runButton = root.querySelector('#v3-run');
  const statusLine = root.querySelector('#v3-status');
  const output = root.querySelector('#v3-result');
  const fmt = n => n.toLocaleString(english ? 'en-US' : 'id-ID');
  let worker = null;
  let loaded = false;
  let timer;
  let seq = 0;

  function reset() {
    clearTimeout(timer);
    worker?.terminate();
    worker = null;
    loaded = false;
    runButton.disabled = false;
  }
  function showTable({columns, rows, total, ms}) {
    const table = document.createElement('table');
    const header = table.createTHead().insertRow();
    for (const name of columns) {
      const th = document.createElement('th');
      th.scope = 'col';
      th.textContent = name;
      header.append(th);
    }
    const body = table.createTBody();
    for (const values of rows) {
      const row = body.insertRow();
      for (const value of values) {
        const cell = row.insertCell();
        cell.textContent = value ?? 'NULL';
        if (typeof value === 'number') cell.className = 'num';
      }
    }
    output.replaceChildren(table);
    const shown = rows.length < total ? fmt(rows.length) + t(' dari ', ' of ') + fmt(total) + t(' baris ditampilin', ' rows shown') : fmt(total) + t(' baris hasil', ' rows');
    statusLine.textContent = shown + ' · ' + fmt(ms) + ' ms';
  }
  function runQuery() {
    clearTimeout(timer);
    output.replaceChildren();
    if (!input.value.trim()) {
      statusLine.textContent = t('Isi query SQL dulu.', 'Write a SQL query first.');
      return;
    }
    runButton.disabled = true;
    statusLine.textContent = loaded ? t('Menjalankan query…', 'Running query…') : t('Membuka data Kopi Senja v3 (±1 MB, sekali aja)…', 'Loading the Kopi Senja v3 data (about 1 MB, once only)…');
    try {
      if (!worker) {
        worker = new Worker(new URL('worker-db.js?v=1', scriptUrl));
        worker.onerror = () => { reset(); statusLine.textContent = t('SQLite gagal dimuat. Coba jalankan lagi.', 'SQLite failed to load. Try running it again.'); };
      }
      const id = ++seq;
      worker.onmessage = ({data}) => {
        if (data.id !== id) return;
        clearTimeout(timer);
        runButton.disabled = false;
        if (data.error) {
          statusLine.textContent = t('Cek query lo: ', 'Check your query: ') + (english && workerMessages[data.error] || data.error);
          if (/gagal dimuat/.test(data.error)) reset();
          return;
        }
        loaded = true;
        showTable(data);
      };
      timer = setTimeout(() => { reset(); statusLine.textContent = t('Query terlalu lama (lebih dari 20 detik). Sederhanakan lalu coba lagi.', 'The query took more than 20 seconds. Simplify it and try again.'); }, 20000);
      worker.postMessage({id, query: input.value});
    } catch {
      reset();
      statusLine.textContent = t('Editor gagal dimuat. Coba muat ulang halaman.', 'The editor failed to load. Try reloading the page.');
    }
  }

  runButton.addEventListener('click', runQuery);
  root.querySelector('#v3-reset').addEventListener('click', () => {
    clearTimeout(timer);
    output.replaceChildren();
    input.value = input.defaultValue;
    statusLine.textContent = t('Query awal dipulihkan.', 'Starting query restored.');
    input.focus();
  });
  input.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); runQuery(); }
  });
  for (const button of root.querySelectorAll('[data-table]')) {
    button.addEventListener('click', () => {
      input.value = 'SELECT *\nFROM ' + button.dataset.table + '\nLIMIT 20;';
      runQuery();
    });
  }
  runButton.disabled = false;
})();
