// Read-only W1 experiments. These versions are deliberately absent from live POLICIES.
export const W1_CANDIDATES = ['off', 'disabled', 'selective'];
export function w1Candidate(model, live, features, context, mode = 'off') {
  if (!W1_CANDIDATES.includes(mode)) throw new Error('Unknown W1 shadow candidate');
  if (mode === 'off') return null;
  const rules = [...(live.policy?.rules ?? [])].filter(rule => rule !== 'W1_new_wallet_limit');
  const hasW1 = live.policy?.rules.includes('W1_new_wallet_limit');
  const selective = hasW1 && features.is_new_device && (context.recipientAge == null || context.recipientAge <= 7)
    && context.balance > 0 && context.cents / context.balance >= .5;
  if (mode === 'selective' && selective) rules.push('W1S_new_device_young_recipient_exposure');
  return { version: `wallet-policy-3-w1-${mode}-candidate`, decision: model.decision === 'BLOCK' ? 'BLOCK'
    : model.decision === 'FLAG' || rules.length ? 'FLAG' : 'ALLOW', rules, enforced: false };
}
