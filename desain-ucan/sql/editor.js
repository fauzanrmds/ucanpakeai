const scriptUrl = document.currentScript.src;
const english = document.documentElement.lang === 'en';
const t = (id, en) => english ? en : id;
// Pesan dari worker.js ditulis dalam bahasa Indonesia; ini versi Inggrisnya buat halaman /en/.
const workerMessages = {
  'Jalankan satu query setiap kali.': 'Run one query at a time.',
  'Pakai SELECT untuk membaca data latihan.': 'Use SELECT to read the practice data.',
  'Isi query SQL dulu.': 'Write a SQL query first.',
};
const input = document.querySelector('#sql-input');
const runButton = document.querySelector('#sql-run');
const statusLine = document.querySelector('#sql-status');
const output = document.querySelector('#sql-result');
const nextLink = document.querySelector('#sql-book');
// The visible sample is also the dataset used by SQLite.
const transactions = Array.from(document.querySelectorAll('#transactions tbody tr'), row =>
  Array.from(row.cells, (cell, i) => [0, 5, 6].includes(i) ? Number(cell.textContent) : cell.textContent)
);
let activeWorker;
let timer;
function stop() {
  clearTimeout(timer);
  activeWorker?.terminate();
  activeWorker = null;
  runButton.disabled = false;
}
function clearOutput() {
  output.replaceChildren();
  nextLink.hidden = true;
}
function showTable({columns, rows, truncated}) {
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
    for (const value of values) row.insertCell().textContent = value ?? 'NULL';
  }
  output.replaceChildren(table);
  nextLink.hidden = false;
  statusLine.textContent = truncated ? t('100 baris pertama ditampilkan.', 'Showing the first 100 rows.') : rows.length + t(' baris hasil.', ' rows.');
}
function runQuery() {
  stop();
  clearOutput();
  if (!input.value.trim()) {
    statusLine.textContent = t('Isi query SQL dulu.', 'Write a SQL query first.');
    return;
  }
  runButton.disabled = true;
  statusLine.textContent = t('Menjalankan query…', 'Running query…');
  try {
    const worker = new Worker(new URL('worker.js?v=2', scriptUrl));
    activeWorker = worker;
    worker.onmessage = ({data}) => {
      if (activeWorker !== worker) return;
      stop();
      if (data.error) statusLine.textContent = t('Cek query lo: ', 'Check your query: ') + (english && workerMessages[data.error] || data.error);
      else showTable(data);
    };
    worker.onerror = () => {stop(); statusLine.textContent = t('SQLite gagal dimuat. Coba jalankan lagi.', 'SQLite failed to load. Try running it again.');};
    timer = setTimeout(() => {stop(); statusLine.textContent = t('Query terlalu lama. Sederhanakan lalu coba lagi.', 'The query took too long. Simplify it and try again.');}, 15000);
    worker.postMessage({query: input.value, transactions});
  } catch {
    stop();
    statusLine.textContent = t('Editor gagal dimuat. Coba muat ulang halaman.', 'The editor failed to load. Try reloading the page.');
  }
}
runButton.addEventListener('click', runQuery);
document.querySelector('#sql-reset').addEventListener('click', () => {
  stop();
  clearOutput();
  input.value = input.defaultValue;
  statusLine.textContent = t('Query awal dipulihkan.', 'Starting query restored.');
  input.focus();
});
input.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {e.preventDefault(); runQuery();}
});

runButton.disabled = false;
