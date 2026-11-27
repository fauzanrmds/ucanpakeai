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
  statusLine.textContent = truncated ? '100 baris pertama ditampilkan.' : rows.length + ' baris hasil.';
}
function runQuery() {
  stop();
  clearOutput();
  if (!input.value.trim()) {
    statusLine.textContent = 'Isi query SQL dulu.';
    return;
  }
  runButton.disabled = true;
  statusLine.textContent = 'Menjalankan query…';
  try {
    const worker = new Worker(new URL('sql/worker.js?v=2', document.baseURI));
    activeWorker = worker;
    worker.onmessage = ({data}) => {
      if (activeWorker !== worker) return;
      stop();
      if (data.error) statusLine.textContent = 'Cek query lo: ' + data.error;
      else showTable(data);
    };
    worker.onerror = () => {stop(); statusLine.textContent = 'SQLite gagal dimuat. Coba jalankan lagi.';};
    timer = setTimeout(() => {stop(); statusLine.textContent = 'Query terlalu lama. Sederhanakan lalu coba lagi.';}, 15000);
    worker.postMessage({query: input.value, transactions});
  } catch {
    stop();
    statusLine.textContent = 'Editor gagal dimuat. Coba muat ulang halaman.';
  }
}
runButton.addEventListener('click', runQuery);
document.querySelector('#sql-reset').addEventListener('click', () => {
  stop();
  clearOutput();
  input.value = input.defaultValue;
  statusLine.textContent = 'Query awal dipulihkan.';
  input.focus();
});
input.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {e.preventDefault(); runQuery();}
});

runButton.disabled = false;
