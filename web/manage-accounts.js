import { openLedger } from './ledger.js';
import { createInterface } from 'node:readline/promises';
import { Writable } from 'node:stream';
import { mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const accounts = [
  ['omar', 'Omar Ahmed', '1900.00'], ['hazem', 'Hazem Ashraf', '425.50'],
  ['andrew', 'Andrew Moris', '680.25'], ['mobarak', 'Mobarak Yehia', '315.75'],
  ['nour', 'Nour Hassan', '960.00'], ['mariam', 'Mariam Ali', '240.40'],
];

async function adminPassword() {
  if (!process.stdin.isTTY || !process.stdout.isTTY) throw new Error('Run this command in an interactive terminal.');
  const muted = new Writable({ write(_chunk, _encoding, next) { next(); } });
  muted.columns = process.stdout.columns;
  const terminal = createInterface({ input: process.stdin, output: muted, terminal: true });
  terminal.once('SIGINT', () => terminal.close());
  async function ask(label) {
    process.stdout.write(label);
    const answer = await terminal.question('');
    process.stdout.write('\n');
    return answer;
  }
  try {
    const first = await ask('Password for admin (12 characters or more, hidden): ');
    if (first !== await ask('Confirm password (hidden): ')) throw new Error('The passwords did not match.');
    return first;
  } finally { terminal.close(); }
}

async function main() {
  const path = process.env.CLEARLINE_DB || fileURLToPath(new URL('../data/datasets/clearline.db', import.meta.url));
  mkdirSync(dirname(path), { recursive: true });
  const ledger = openLedger(path);
  try {
    if (process.argv[2] === 'admin') {
      await ledger.configureAdmin(await adminPassword());
      console.log('Administrator account ready. Sign in as admin.');
    } else if (process.argv[2] === 'provision') {
      for (const [username, name, openingBalance] of accounts) await ledger.provisionCustomer({ username, name, openingBalance });
      console.log('Customer accounts are ready for password setup in Administration.');
    } else throw new Error('Use the admin or provision command.');
  } finally { ledger.close(); }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
