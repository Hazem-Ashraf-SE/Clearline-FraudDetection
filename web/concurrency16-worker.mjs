// Worker for web/concurrency16.test.js: one independent connection to the shared wallet database.
import { parentPort, workerData } from 'node:worker_threads';
import { openLedger } from './ledger.js';

const { database, token, transfers } = workerData;
const ledger = openLedger(database);
const results = [];
try {
  const access = ledger.access(token);
  for (const t of transfers) {
    try {
      const r = ledger.transfer(access, { recipient: t.recipient, amount: t.amount, key: t.key, note: '' });
      results.push({ key: t.key, amount: t.amount, id: r.id, status: r.status });
    } catch (error) {
      results.push({ key: t.key, amount: t.amount, error: error.status ?? String(error.message) });
    }
  }
} finally {
  ledger.close();
}
parentPort.postMessage(results);
