import { loadResearchCandidate } from './phase12-candidate.js';
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { directory, vectors } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const model = loadResearchCandidate(directory);
process.stdout.write(JSON.stringify(vectors.map(vector => model.score(vector))));
