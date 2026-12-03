# Putting the site online

Two free services, one for each half:

| Part | Host | Reads | URL |
|---|---|---|---|
| API (FastAPI) | [Render](https://render.com), free web service | `render.yaml` | https://f1-whatif-api.onrender.com |
| Dashboard (Streamlit) | [Streamlit Community Cloud](https://share.streamlit.io) | `dashboard/app.py`, `dashboard/requirements.txt` | https://f1-whatif-bis634.streamlit.app |

The dashboard finds the API through `API_URL` in its Streamlit secrets. The database is already in the
repo (`data/f1.sqlite`, with the precomputed Monte Carlo results), so nothing is downloaded when the API
starts.

You need to do the sign-ups and the GitHub permission screens yourself; that part can't be automated.

---

## Before you start: public or private repo?

- **Streamlit Community Cloud copies the repo's visibility.** A private repo gives a private app: every
  viewer (including graders) has to be added by email and sign in. It also allows only **one** private app
  per account.
- **Render** works with a private repo; the API URL is public either way.
- Simplest for grading: make the repo public (GitHub → repo → Settings → General → Danger Zone →
  Change visibility). **Check with the instructor first** that a public repo is allowed. If not, keep it
  private and add the graders' emails as viewers in Streamlit Cloud (app → Share).

## Step 1: merge this branch

Merge `feat/hosting` into `main` (both hosts deploy from `main`).

## Step 2: the API on Render (about 10 minutes)

1. Go to https://render.com → **Get Started** → **Sign up with GitHub**.
2. When GitHub asks which repositories Render may see, choose **Only select repositories** →
   `f1-whatif`.
3. In Render: **New** → **Blueprint** → pick `cathyyliu408/f1-whatif` → it shows one service,
   **f1-whatif-api (free)**, read from `render.yaml` → **Apply** (or **Deploy Blueprint**).
   No payment details are needed for the free plan; if Render asks for them, stop and tell Claude.
4. Wait for the build (3–5 minutes; the log ends with `Uvicorn running on http://0.0.0.0:...`).
5. Copy the service URL from the top of the page (e.g. `https://f1-whatif-api.onrender.com`; Render may
   add a few letters). Check it works:
   - `<your URL>/health` → `{"status":"ok"}`
   - `<your URL>/docs` → the interactive API docs
   - `<your URL>/analysis/montecarlo?season=2008` → `"luck_index":0.1839`

## Step 3: the dashboard on Streamlit Community Cloud (about 10 minutes)

1. Go to https://share.streamlit.io → **Continue with GitHub** and allow access.
2. **Create app** → **Deploy a public app from GitHub** (or "from a private repo" if you kept it private).
3. Fill in (with a private repo, use **Switch to interactive picker**; the pasted-URL form stays greyed out):
   - Repository: `cathyyliu408/f1-whatif`
   - Branch: `main`
   - Main file path: `dashboard/app.py` (replace the default `streamlit_app.py`)
   - App URL: something short; we used `f1-whatif-bis634`
4. Open **Advanced settings**:
   - Python version: **3.14** if it is in the list, otherwise the newest one.
   - Secrets: paste exactly this, with your Render URL from Step 2 (no `/` at the end):
     ```
     API_URL = "https://f1-whatif-api.onrender.com"
     ```
5. **Deploy**. The first build takes a few minutes.
6. Check: the sidebar should say **API connected: https://...onrender.com**. If the API was asleep, the
   first page waits up to a minute.

## Step 4: tell Claude the two URLs

Claude will then check every page on the live site, put the URLs in the README, and add them to the
decision log.

---

## Good to know

- **Free services sleep.** Render stops the API after 15 minutes without visitors; the next visit wakes it
  in about a minute (the dashboard shows "Connecting to the API..."). Streamlit Cloud also puts unused
  apps to sleep; a visitor clicks a button to wake it. **Before the defense or a demo, open the site a few
  minutes early.**
- **Slow "every season" answers are saved in advance.** The free API has a tenth of a CPU, so validation,
  the flip grid and the all-season robustness chart took 6–15 s each. `make precompute` now saves them
  (every points system, every robustness slider position) in the database, so they come back at once.
  Other settings are computed the first time (a few seconds online) and then remembered.
  After changing the data, run `make precompute` before committing `data/f1.sqlite`
  (a test fails if you forget).
- **Updating the site:** push to `main` and both redeploy by themselves (e.g. after adding the 2026
  season: run `make data`, commit `data/f1.sqlite`, merge).
- **Nothing secret is involved.** The API is read-only, and `API_URL` is just an address. Don't put
  passwords or keys in the Streamlit secrets box.
- Render free instances get 750 hours a month per account, more than one always-on service uses.
