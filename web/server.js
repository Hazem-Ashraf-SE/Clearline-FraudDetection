import { createServer } from 'node:http';
import { randomBytes } from 'node:crypto';
import { createReadStream, existsSync, mkdirSync, statSync } from 'node:fs';
import { dirname, extname, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { accountScope, openLedger, RequestError, sessionSeconds } from './ledger.js';
import { loadChallenger } from './challenger.js';
import { describeSignInLocation } from './geo.js';
import { modelInfo } from './risk.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const dist = resolve(root, 'dist');
const cookieName = 'clearline_session';
const deviceCookie = 'clearline_device';
const cookie = (name, value, age) => `${name}=${value}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${age}`;

async function jsonBody(req) {
  if (req.headers['content-type']?.split(';')[0] !== 'application/json') throw new RequestError(415, 'Send a JSON request.');
  const chunks = [];
  let count = 0;
  for await (const chunk of req) {
    count += chunk.length;
    if (count > 8192) throw new RequestError(413, 'The request is too large.');
    chunks.push(chunk);
  }
  try {
    const data = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    if (!data || Array.isArray(data) || typeof data !== 'object') throw new Error('Object required');
    return data;
  } catch { throw new RequestError(400, 'The request could not be read.'); }
}

function sendJson(res, status, payload) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(payload));
}

function cookies(raw = '') {
  return Object.fromEntries(raw.split(';').map(part => part.trim().split('=', 2)).filter(entry => entry.length === 2));
}

function configuredChallenger() {
  if (process.env.CLEARLINE_CHALLENGER !== 'shadow') return null;
  try { return loadChallenger(); }
  catch { return { version: 'unavailable', score() { throw new Error('Challenger unavailable'); } }; }
}

export function createWalletServer({ database = resolve(root, 'data/datasets/clearline.db'), policy = process.env.CLEARLINE_POLICY || undefined,
  challenger = configuredChallenger(), w1Candidate = process.env.CLEARLINE_W1_CANDIDATE || 'off' } = {}) {
  if (database !== ':memory:') mkdirSync(dirname(database), { recursive: true });
  const ledger = openLedger(database, { policy, challenger, w1Candidate });
  const authAttempts = new Map();
  let hashing = 0;
  const identity = access => access ? { username: access.username, name: access.name, role: access.role } : null;
  function throttle(ip) {
    const now = Date.now();
    for (const [key, row] of authAttempts) if (row.until <= now) authAttempts.delete(key);
    const row = authAttempts.get(ip) ?? { until: now + 60_000, attempts: 0 };
    if (row.attempts >= 16 || hashing >= 2) throw new RequestError(429, 'Too many sign-in requests. Try again shortly.');
    row.attempts++;
    authAttempts.set(ip, row);
  }
  const server = createServer(async (req, res) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'same-origin');
    res.setHeader('X-Frame-Options', 'DENY');
    res.setHeader('Content-Security-Policy', "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'");
    try {
      const pathname = new URL(req.url, 'http://localhost').pathname;
      if (pathname === '/health' || pathname === '/api/health') return sendJson(res, 200, { status: 'ok', model: modelInfo.version,
        policy: ledger.policyVersion, productionIdentity: ledger.productionIdentity,
        challenger: ledger.challengerVersion ?? 'off', challengerIdentity: ledger.challengerIdentity });
      if (pathname.startsWith('/api/')) {
        if (req.method !== 'GET' && (req.headers['sec-fetch-site'] === 'cross-site' ||
          req.headers.origin && req.headers.origin !== `http://${req.headers.host}`)) {
          throw new RequestError(403, 'Open Clearline directly to make changes.');
        }
        const jar = cookies(req.headers.cookie);
        const token = jar[cookieName];
        const { method } = req;
        if (method === 'POST' && ['/api/auth/register', '/api/auth/login'].includes(pathname)) {
          const body = await jsonBody(req);
          const ip = req.socket.remoteAddress || 'unknown';
          throttle(ip);
          const device = /^[\da-f]{32}$/.test(jar[deviceCookie] ?? '') ? jar[deviceCookie] : randomBytes(16).toString('hex');
          const registration = pathname.endsWith('/register');
          hashing++;
          try {
            const result = await ledger[registration ? 'register' : 'login'](body, device, ip, describeSignInLocation(body.location));
            ledger.logout(token);
            res.setHeader('Set-Cookie', [cookie(cookieName, result.token, sessionSeconds), cookie(deviceCookie, device, 180 * 86400)]);
            return sendJson(res, registration ? 201 : 200, { account: result.account });
          } finally { hashing--; }
        }
        if (method === 'POST' && pathname === '/api/auth/logout') {
          await jsonBody(req);
          ledger.logout(token);
          res.setHeader('Set-Cookie', cookie(cookieName, '', 0));
          return sendJson(res, 200, { account: null });
        }

        const account = ledger.access(token);
        if (method === 'GET' && pathname === '/api/account') return sendJson(res, 200, { account: identity(account) });
        if (!account) throw new RequestError(401, 'Sign in to continue.');
        const customer = () => { if (account.role !== 'customer') throw new RequestError(403, 'Open a customer account to use the wallet.'); };
        const staff = () => { if (account.role !== 'admin') throw new RequestError(403, 'Administrator access is required.'); };

        if (method === 'GET' && pathname === '/api/wallet') { customer(); return sendJson(res, 200, ledger.walletView(account.username)); }
        if (method === 'POST' && pathname === '/api/recipients') {
          customer(); return sendJson(res, 200, ledger.recipientView(account.username, (await jsonBody(req)).username));
        }
        if (method === 'POST' && pathname === '/api/transfers') { customer(); return sendJson(res, 200, ledger.transfer(account, await jsonBody(req))); }
        if (method === 'GET' && pathname === '/api/analyst') { staff(); return sendJson(res, 200, ledger.analyst(accountScope)); }
        if (method === 'GET' && pathname === '/api/analyst/overview') { staff(); return sendJson(res, 200, ledger.overview(accountScope)); }
        if (method === 'GET' && pathname === '/api/analyst/audit') { staff(); return sendJson(res, 200, ledger.auditLog()); }
        if (method === 'GET' && pathname === '/api/analyst/shadow') { staff(); return sendJson(res, 200, ledger.shadowMonitor(accountScope)); }
        if (method === 'GET' && pathname === '/api/analyst/accounts') { staff(); return sendJson(res, 200, ledger.listAccounts()); }
        if (method === 'POST' && pathname === '/api/analyst/credits') { staff(); return sendJson(res, 201, ledger.credit(await jsonBody(req), account.username)); }
        const customerRoute = /^\/api\/analyst\/accounts\/([a-z][a-z0-9_.-]{2,31})(?:\/(password|lock))?$/.exec(pathname);
        if (method === 'GET' && customerRoute && !customerRoute[2]) { staff(); return sendJson(res, 200, ledger.customerProfile(accountScope, customerRoute[1])); }
        if (method === 'POST' && customerRoute?.[2] === 'lock') {
          staff(); await jsonBody(req); return sendJson(res, 200, ledger.lockWallet(accountScope, customerRoute[1], account.username));
        }
        if (method === 'PUT' && customerRoute?.[2] === 'password') {
          staff(); const body = await jsonBody(req);
          if (hashing >= 2) throw new RequestError(429, 'Please wait before setting another password.');
          hashing++;
          try { return sendJson(res, 200, await ledger.setCustomerPassword(customerRoute[1], body.password, account.username)); }
          finally { hashing--; }
        }
        if (method === 'POST' && pathname === '/api/compare') { staff(); return sendJson(res, 200, ledger.compare(await jsonBody(req))); }
        if (method === 'POST' && pathname === '/api/scenario') { staff(); await jsonBody(req); return sendJson(res, 200, ledger.scenario()); }
        if (method === 'POST' && pathname === '/api/sessions/lock') { staff(); return sendJson(res, 200, ledger.lockSession(accountScope, await jsonBody(req), account.username)); }
        const matched = /^\/api\/payments\/([a-f\d-]{36})\/(explanation|review|case|release|reject)$/.exec(pathname);
        if (matched && method === 'POST' && ['release', 'reject'].includes(matched[2])) {
          staff(); return sendJson(res, 200, ledger.resolveHold(accountScope, matched[1], await jsonBody(req), account.username, matched[2]));
        }
        if (matched) {
          const [, key, route] = matched;
          if (method === 'GET' && route === 'explanation') { staff(); return sendJson(res, 200, ledger.explanation(accountScope, key)); }
          if (method === 'POST' && route === 'review') { customer(); return sendJson(res, 200, ledger.review(accountScope, account.username, key, await jsonBody(req))); }
          if (method === 'PUT' && route === 'case') { staff(); return sendJson(res, 200, ledger.updateCase(accountScope, key, await jsonBody(req), account.username)); }
        }
        throw new RequestError(404, 'This page could not be found.');
      }
      if (req.method !== 'GET' && req.method !== 'HEAD') throw new RequestError(405, 'This page only accepts GET requests.');
      const file = pathname === '/' ? resolve(dist, 'index.html') : resolve(dist, `.${decodeURIComponent(pathname)}`);
      if (!file.startsWith(`${dist}${sep}`) || !existsSync(file) || !statSync(file).isFile()) {
        throw new RequestError(404, pathname === '/' ? 'Build the app with npm run build before starting it.' : 'This file could not be found.');
      }
      const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml' };
      res.writeHead(200, { 'Content-Type': `${types[extname(file)] ?? 'application/octet-stream'}; charset=utf-8`, 'Cache-Control': pathname === '/' ? 'no-cache' : 'public, max-age=86400' });
      if (req.method === 'HEAD') res.end();
      else createReadStream(file).pipe(res);
    } catch (error) {
      if (error instanceof RequestError) sendJson(res, error.status, { error: error.message });
      else {
        console.error('Wallet request failed:', error.code ?? error.name);
        sendJson(res, 500, { error: 'Something went wrong. Please try again.' });
      }
    }
  });
  server.once('close', () => ledger.close());
  return server;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.CLEARLINE_PORT || 8501);
  const server = createWalletServer({ database: process.env.CLEARLINE_DB });
  server.listen(port, '127.0.0.1', () => console.log(`Clearline Wallet is open at http://127.0.0.1:${port}`));
  for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => server.close());
}
