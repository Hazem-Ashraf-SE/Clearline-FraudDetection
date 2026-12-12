# Clearline presentation guide

## Setup

Start Clearline using the [README](../README.md#run-the-project). Check `/health` before presenting. Sign in as `admin`, set passwords for the two customers you will use, and open their wallets in separate browser profiles.

Send $25.32 from Omar to Hazem and confirm that both balances show the same transfer. In **Administration → Payments**, open its stored model scores and SHAP explanation. Then use **Risk exercise → Run scenario** to see how the same gateway handles different signals without changing customer balances.

Use **Compare decisions** to change the amount and compare two payment contexts. The scores and decisions are calculated when the page sends the request.

## Six-minute walkthrough

| Time | What to show |
| --- | --- |
| 0:00–0:45 | Introduce the team and trace the synchronous simulated gateway flow on the [architecture diagram](architecture.md). |
| 0:45–1:45 | Explain that a new overseas login is followed by a $5 test purchase at 2:16 AM. Point to **Pending review** and the absence of a debit. |
| 1:45–2:45 | Open the $1,200 decision. Show the 99.88% model probability, 99.93% blended risk, and 45.5% cost-tuned threshold. Read the transaction amount, local hour, two-minute sequence, beneficiary, and unfamiliar login signals. Show the signed SHAP values beneath the rules. |
| 2:45–3:45 | Show the blocked retry and locked sign-in. A separate verified session pays $3 for coffee, leaving $1,897. The balance at the blocked transfer was $1,900. |
| 3:45–5:00 | Open **AI models**. Show the active version, 99.80% policy accuracy, 95.21% fraud recall, and the 47 missed fraud cases. |
| 5:00–6:00 | Explain that the labeled historical set is synthetic. Use the earlier real wallet transfer to show that inference also runs on submitted payments. |

The wallet commits the payment and in-app alert together. The separately documented reference API also has a retrying notification outbox.
