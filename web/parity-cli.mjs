// Parity harness: reads cases from stdin and prints the Node scorer's results as JSON.
// Used by tests/test_web_parity.py to compare the Node wallet with the Python reference.
import { extractFeatures, scorePayment } from './risk.js';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { vectors = [], sequences = [], challenger = [] } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const scored = vectors.map(features => {
  const { risk, decision, components } = scorePayment(features);
  return { risk, decision, ...components };
});
const extracted = sequences.map(steps => {
  const history = [];
  return steps.map(step => {
    const features = extractFeatures(step, history);
    history.push({ ...step, learn: step.learn ? 1 : 0 });
    return features;
  });
});
let challenged = [];
if (challenger.length) {
  const { loadChallenger } = await import('./challenger.js');
  const model = loadChallenger();
  challenged = challenger.map(vector => model.probability(vector));
}
process.stdout.write(JSON.stringify({ scored, extracted, challenged }));
