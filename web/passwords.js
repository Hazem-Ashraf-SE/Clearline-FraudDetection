import { randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';

const derive = promisify(scrypt);
const settings = { N: 2 ** 15, r: 8, p: 3, maxmem: 64 * 1024 ** 2 };
const absentSalt = randomBytes(16);
const absentDigest = Buffer.alloc(32);

export const validPassword = value => typeof value === 'string' && value.length >= 12 && Buffer.byteLength(value) <= 256;

export async function passwordHash(password) {
  const salt = randomBytes(16);
  return { salt, digest: await derive(password, salt, 32, settings) };
}

export async function verifyPassword(password, credentials) {
  const digest = await derive(password, credentials?.salt ?? absentSalt, 32, settings);
  return timingSafeEqual(digest, credentials?.digest ?? absentDigest) && Boolean(credentials);
}
