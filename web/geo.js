// Offline sign-in location: country and nearest city from coordinates the customer's browser shared.
// Data: Natural Earth (public domain), compacted into web/geo/*.json. No network service is called,
// and the exact coordinates are not stored by the ledger, only the result of this lookup.
import { readFileSync } from 'node:fs';

let countries = null;
let cities = null;
const load = () => {
  countries ??= JSON.parse(readFileSync(new URL('./geo/countries.json', import.meta.url), 'utf8')).countries;
  cities ??= JSON.parse(readFileSync(new URL('./geo/cities.json', import.meta.url), 'utf8')).cities;
};

// Ray casting on one ring of [lon, lat] points.
function inRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > lat) !== (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// A polygon is an outer ring followed by holes (lakes, enclaves).
const inPolygon = (lon, lat, [outer, ...holes]) => inRing(lon, lat, outer) && !holes.some(hole => inRing(lon, lat, hole));

const RADIUS_KM = 6371.0088;
const toRad = degrees => degrees * Math.PI / 180;
export function distanceKm(lat1, lon1, lat2, lon2) {
  const a = Math.sin(toRad(lat2 - lat1) / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(toRad(lon2 - lon1) / 2) ** 2;
  return 2 * RADIUS_KM * Math.asin(Math.sqrt(a));
}

export function locate(latitude, longitude) {
  load();
  const country = countries.find(c => longitude >= c.b[0] && longitude <= c.b[2] && latitude >= c.b[1] && latitude <= c.b[3]
    && c.p.some(polygon => inPolygon(longitude, latitude, polygon)));
  let nearest = null;
  for (const [name, iso, lat, lon] of cities) {
    const km = distanceKm(latitude, longitude, lat, lon);
    if (!nearest || km < nearest.km) nearest = { name, iso, km };
  }
  // Coastlines are simplified at this scale, so a point on the shore can fall just outside every border:
  // use the nearest city's country when it is close.
  const iso = country?.c ?? (nearest && nearest.km <= 50 ? nearest.iso : null);
  const name = country?.n ?? (iso ? countries.find(c => c.c === iso)?.n ?? iso : null);
  // The nearest place in the SAME country (a point in Rome is in Rome, not in the nearer Vatican City).
  let local = null;
  if (iso) {
    for (const [cityName, cityIso, lat, lon] of cities) {
      if (cityIso !== iso) continue;
      const km = distanceKm(latitude, longitude, lat, lon);
      if (!local || km < local.km) local = { name: cityName, km };
    }
  }
  const city = local && local.km <= 50 ? local.name : null;
  return { country: iso, countryName: name, city, cityDistanceKm: city ? Math.round(local.km * 10) / 10 : null };
}

const REFUSALS = new Set(['denied', 'unavailable', 'timeout', 'unsupported']);

// Normalize what the browser sent at sign-in. Invalid input is never trusted as a location.
export function describeSignInLocation(raw) {
  if (!raw || typeof raw !== 'object') return { status: 'not_shared' };
  if (REFUSALS.has(raw.status)) return { status: raw.status };
  const { latitude, longitude, accuracy } = raw;
  const valid = [latitude, longitude, accuracy].every(Number.isFinite)
    && Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180 && accuracy >= 0 && accuracy <= 1_000_000;
  if (!valid) return { status: 'invalid' };
  const place = locate(latitude, longitude);
  return { status: 'shared', ...place, accuracyM: Math.round(accuracy) };
}
