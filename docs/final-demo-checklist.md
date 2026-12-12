# Final demo checklist

## Before entering the room

- Run `npm ci`, `npm run build`, `npm run admin:setup`, `npm run accounts:provision`, and `npm start`. Confirm `http://127.0.0.1:8501/health` and open the wallet.
- Set passwords for `omar` and `hazem` from **Administration → Accounts**. Use a separate browser profile for each login you want to show at once.
- Prepare a desktop viewport for analyst details and a 390 px viewport for the customer wallet.
- Open **AI models** and **Risk exercise** from the administrator account.

## Present the flow

1. Sign in as `omar` and send $25.32 to `hazem`. Sign in as `hazem` separately and show the incoming payment and updated balance.
2. In **Administration → Payments**, open the same transfer. Show the model version, XGBoost and Isolation Forest outputs, policy reasons, and signed TreeSHAP.
3. Run **Administration → Risk exercise**. Show the $5 hold, the $1,200 block, the declined retry, and the approved $3 coffee. Point to the locked sign-in and $1,897 scenario balance. This run leaves customer accounts untouched.
4. Expand **Explain this decision** under the $1,200 transfer to show the recorded `0.9993` combined risk, the two model scores and the strongest SHAP factors.
5. Open **AI models** and explain that accuracy, recall, and the confusion matrix came from the historical synthetic holdout.

## Recommended presentation screenshots

| Shot | Frame and what to highlight |
| --- | --- |
| Wallet overview | Show available balance, Send money, and recent payments. Use a second frame with the recipient's incoming payment. |
| Explainable block | Expand the $1,200 payment and its SHAP factors. Show the score as a value on a 0–1 scale. |
| Risk exercise | Capture the locked sign-in and expanded $1,200 decision. |
| Administration | Show the model version, historical accuracy and fraud recall, and the confusion matrix. |
| Engineering evidence | Capture `npm test`, the health response, and the identified serving model. |

Use a wide desktop crop for the analyst view and a separate narrow crop for the wallet. Keep the capture focused on one wallet run so the transactions, scores, and investigation refer to the same case.

## Historical screenshots from the prior UI

- [Customer wallet, desktop](images/advanced/customer-wallet.png)
- [Fraud alert, 390 px mobile](images/advanced/mobile-security-alert.png)
- [Analyst investigation and customer response](images/advanced/analyst-investigation.png)
- [Synthetic what-if comparison](images/advanced/what-if-lab.png)
- [Completed guided Omar timeline](images/advanced/guided-omar.png)

These examples use disposable synthetic wallets. Credential fields are masked. The guided presentation creates its own wallet reference.
