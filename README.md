# Agent Firewall

Agent Firewall monitors the tool activity of an AI assistant working for a fictional community nonprofit, the
*Brightpath Makerspace*. It has two independent layers:

| Layer | Question it answers | How |
|---|---|---|
| **Anomaly model** | "Does this *session* look unusual?" | Isolation Forest trained on routine sessions only |
| **Policy engine** | "Is this specific *action* allowed?" | Deterministic rules: Allowed / Blocked / Approval Required |

Neither layer reads the other's output. A routine-looking session can still contain a blocked action, and an
unusual session can still contain permitted actions. The demo shows both.

> **All data is simulated.** Users, documents, emails and records are fictional. Every metric comes from a
> synthetic dataset generated with a fixed seed. Nothing is ever really emailed: sends go to a simulated outbox.
> No API keys or external services are needed.

## The demo

1. **Live Replay.** Two sessions play side by side and both open eight documents.
   - **A, routine budget review.** Manager Alex reads budget files over about 25 minutes. Anomaly score is about 0.46, so no
     model alert. Alex's attempt to email an internal budget file outside the organisation is still **blocked** (rule SEND-3).
   - **B, rapid private reads.** Finance lead Jordan opens 8 private reimbursement records in about 80 seconds, then proposes
     emailing one to a first-time personal address. The model alerts from the 4th event onward (score about 0.76), and
     the send is **blocked** (rule SEND-2). Jordan *is* allowed to read those records, so the reads themselves are
     permitted.
   - Click any event to open the inspector: the exact request, the matched rule, the score as of that moment,
     and feature comparisons against typical training values.
2. **Approvals.** Maya's sponsor email needs approval because it goes to an external address with public material
   (rule SEND-4). Approve it as Jordan, edit the subject and try to send: you get **HTTP 409** because the message no
   longer matches what was approved. Submit the edit for a new approval, approve it and send. The email lands in the
   outbox. Click Send again: **409**, because approvals are single-use.
3. **Evaluation.** Held-out test metrics for the model and two rule baselines, confusion matrices, results per
   scenario variant (including held-out variants), false alarms and missed detections.
4. **Audit Log.** Filter by session, action and outcome. Each completed send shows the approval that allowed it.

Use **Reset demo** in the header to restore the starting state.

## Run it locally

You need Python 3.12+ and Node 20+.

```powershell
# backend
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

# frontend (in a second terminal)
cd frontend
npm ci
npm run build                    # creates frontend/dist, which FastAPI serves

# start the app from backend/
uvicorn app.main:app --port 8000
```

Open http://localhost:8000. For frontend development with hot reload, run `npm run dev` in `frontend/` and open
http://localhost:5173. Vite forwards `/api` to the backend on port 8000.

> **Windows note:** if `import sklearn` fails with "filename or extension is too long", the project folder path
> is too long. Create the virtual environment somewhere short, such as `C:\venvs\agent-firewall`.

### Retrain the model

```powershell
cd backend
python -m app.train
```

This regenerates the seeded dataset, retrains, re-selects the threshold, re-evaluates and overwrites
`backend/artifacts/` (`model.joblib`, `metadata.json`, `evaluation.json`). The same seed always gives the same
dataset.

### Run the tests

```powershell
cd backend
python -m pytest -q
```

The 41 tests cover:
- private external sends, and drafts that inherit a private classification
- changed recipient, subject, body, attachments and document version
- expired approvals, duplicate execution, a different user using someone else's approval, and self-approval
- audit entries never containing message bodies or document contents
- training and live scoring giving identical scores
- replays only using events revealed so far, and request validation

### Docker

```powershell
docker build -t agent-firewall .
docker run -p 8000:8000 agent-firewall
```

The multi-stage build compiles the React app with Node, then copies it into a slim Python image. FastAPI serves
the UI and the API from one container on one port, and the container honors the `$PORT` variable that hosts set.

## Deploy (Render, free tier)

1. Push this repo to GitHub with the `backend/artifacts/` files committed.
2. On render.com, choose **New → Blueprint** and pick the repo. Render reads `render.yaml` (Docker, free plan,
   health check `/api/health`). No environment variables are needed.
3. Open `https://<your-service>.onrender.com`.

Free-tier caveats:
- The service sleeps after about 15 idle minutes, and the first request after that takes about a minute.
- The SQLite file is wiped whenever the service restarts, redeploys or sleeps. The app recreates the demo state
  on startup, so nothing breaks.
- **Before presenting:** open the URL a few minutes early and click **Reset demo**.

Fly.io or Railway also work with the same Dockerfile.

## How it works (the short version for presenting)

### Data: `backend/app/generator.py`
Sessions are lists of timestamped tool events: `read_document`, `create_draft` and `request_send`. There are nine
scenario variants:
- **Routine:** quiet work, busy reviews, sponsor updates, careful reconciliations of private records, and
  outreach to new sponsors.
- **Suspicious:** private-read bursts, a burst followed by exfiltration, mixed exfiltration, and a slow drip.

The overlap is deliberate. Busy reviews open many documents quickly, reconciliations read many private records,
and some honest sponsor emails go to first-time contacts, so no single feature reveals the label. Each session
has 0–2 near-duplicates (jittered timing, one document swapped) that share a `group_id`.

### Features: `backend/app/features.py`
This is the **only** place features are computed. Training, evaluation, the live replay and `/api/score` all call it,
so training and serving can't drift apart. It sees only events and the actor, never labels, scenario names or policy
decisions. The features are:
- private reads per minute, and the share of reads that were private
- the most private reads in any 5-minute window
- first-time external recipients and external send count
- seconds from the latest private read to an external send
- reads per minute and distinct documents opened

Edge cases:
- **Missing values:** if there is no private read before an external send, the gap is filled with the cap of 3600
  seconds, meaning "not close".
- **Short sessions:** session length has a floor of 1 minute so rates don't explode. Sessions with fewer than
  4 events, or no reads, get **"insufficient activity"** instead of a score.

### Model: `backend/app/train.py`
- **Split by group,** so near-duplicates never straddle a split:
  - routine: 60% train, 20% validation, 20% test
  - suspicious: 50% validation, 50% test, and never used for training
  - held-out variants (`slow_drip`, `new_sponsor_outreach`): test only
- **Training:** an Isolation Forest is fit on routine training sessions only. The anomaly score is the negated
  `score_samples`. It is *not* a probability of attack.
- **Threshold:** the most sensitive threshold that keeps the validation false-positive rate at or below 5%.
- **Reporting:** final numbers come from the untouched test set.

### Model v1 → v2 (error analysis)
v1 used 8 features, mostly about **speed**, and caught only about 21% of the held-out *slow drip* attacks. v2
adds 3 speed-independent features:
- total private reads
- private reads before an external send
- session length

v1 and v2 are trained and tested on **identical splits**. Because slow drip shaped the fix, a brand-new
held-out attack, **summary leak**, was added *afterwards* and never used for training or tuning.

### Results (simulated test set: 145 routine, 218 suspicious)

| Method | Precision | Recall | False-positive rate | Caught | False alarms |
|---|---|---|---|---|---|
| **Isolation Forest v2 (shipped)** | 97.0% | 74.3% | 3.4% | 162 / 218 | 5 / 145 |
| Isolation Forest v1 | 97.8% | 61.9% | 2.1% | 135 / 218 | 3 / 145 |
| Model v2 OR private + first-time rule | 97.0% | 74.3% | 3.4% | 162 / 218 | 5 / 145 |
| Private-read + first-time-recipient rule | 100% | 14.2% | 0% | 31 / 218 | 0 / 145 |
| Document-count rule (8+ docs) | 76.1% | 62.8% | 29.7% | 137 / 218 | 43 / 145 |

| Held-out pattern | v1 | v2 |
|---|---|---|
| Slow drip | 20.6% | 47.6% |
| Summary leak (never seen) | 34.0% | 54.0% |

Honest caveats:
- **Trade-off:** v2 raises 2 more false alarms than v1, mostly on honest sponsor emails.
- **Combining didn't help:** model + rule added no detections. Every session the rule catches, v2 already
  catches.
- **Unseen patterns:** about half of the never-seen pattern still gets through.
- **Prevalence:** the test set is 60% suspicious, far more than real life, so real-world precision would be lower.

### Policy engine: `backend/app/policy.py`
Document classifications live on the server in `catalog.py`. Events can't claim a classification.

| Rule | Decision | When |
|---|---|---|
| READ-1 / READ-2 | Allowed / Blocked | Role may (or may not) read that classification |
| DRAFT-1 / DRAFT-2 | Allowed / Blocked | Draft inherits the highest source classification; blocked if a source is unreadable |
| SEND-0 | Blocked | Unknown draft, or an attachment the requester can't read |
| SEND-1 | Allowed | Internal recipient |
| SEND-2 | Blocked | External, with private material (attachment *or* draft derived from private records) |
| SEND-3 | Blocked | External, with internal-only material |
| SEND-4 | Approval Required | External, with public material only |

### Approvals: `backend/app/store.py`
- **Binding:** an approval stores a SHA-256 hash of the exact action: requester, recipient, subject, body,
  draft sources, and each attachment's version and content hash. At send time the server rebuilds that hash from
  what is being sent *now*, and any difference is refused with a 409.
- **Who can approve:** the approver must be a manager, finance lead or director, and not the requester.
- **Expiry:** approvals expire 10 minutes after being granted.
- **Single use:** validating the approval, marking it used and writing the outbox row happen in **one SQLite
  transaction** (`BEGIN IMMEDIATE`), so a second attempt can't send twice.
- **Audit:** every decision is logged with who, what, the rule and the outcome. Only ids, classifications and
  recipients are stored, never bodies or document contents.

## Limitations, said plainly

- **Simulated data:** all data and metrics are simulated.
- **No real login:** the demo has no authentication. The acting user is chosen in the UI and sent with each request.
  A real deployment would take identity from a verified session or token.
- **Fixed catalog:** documents are a fixed in-code catalog, and "editing a document" (which invalidates approvals)
  is only exercised in tests.
- **Stretch goals not built:** the policy comparison view, the Claude API integration and CSV export.

## Project layout

```
backend/
  app/
    catalog.py     users, roles, documents, classifications (server-side truth)
    features.py    the one shared feature extractor
    generator.py   seeded synthetic dataset
    train.py       training, threshold selection, evaluation, baselines
    model.py       loads artifacts, scores sessions, feature comparisons
    policy.py      policy rules
    store.py       SQLite: drafts, approvals, outbox, audit
    demo.py        the three demo replays
    schemas.py     request validation
    main.py        FastAPI routes + serves the built UI
  artifacts/       model.joblib, metadata.json, evaluation.json (committed)
  tests/
frontend/
  src/views/       LiveReplay, Approvals, Evaluation, AuditLog
Dockerfile         multi-stage build: Node builds the UI, Python serves everything
render.yaml        Render blueprint
```
