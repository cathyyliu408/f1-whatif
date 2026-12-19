# How the site is hosted

The live site has two parts, each on a free service:

| Part | Host | Set up from | URL |
|---|---|---|---|
| API (FastAPI) | [Render](https://render.com), free web service | `render.yaml` | https://f1-whatif-api.onrender.com |
| Dashboard (Streamlit) | [Streamlit Community Cloud](https://share.streamlit.io) | `dashboard/app.py`, `dashboard/requirements.txt`, `.streamlit/config.toml` | https://f1-whatif-bis634.streamlit.app |

- The dashboard finds the API through `API_URL` in its Streamlit secrets (on your own computer it uses
  `http://localhost:8000` instead).
- The database ships inside the repo (`data/f1.sqlite`), including the saved answers from
  `make precompute` (default Monte Carlo results, validation, flips, all-season robustness), so the API
  downloads and computes nothing when it starts.
- Both services deploy from the `main` branch and redeploy automatically after every push or merge.
- While the GitHub repo is private, the dashboard is private too: viewers must be added by email
  (app → **Share**) and sign in. A public repo makes the dashboard public. The API URL is public either way.

---

## Setting it up again

You need a Render account and a Streamlit Community Cloud account, both created with **Sign up with
GitHub**, and you must give each access to the `f1-whatif` repository on GitHub's permission screen.

### API on Render (about 10 minutes)
1. Render → **New** → **Blueprint** → pick `cathyyliu408/f1-whatif`. Leave **Blueprint Path** as
   `render.yaml`. It shows one service, **f1-whatif-api**, on the **Free** plan.
   (The free plan needs no payment details; if you are asked for them, check the plan is set to Free.)
2. **Deploy Blueprint**. The build takes about 2–5 minutes; it is ready when the status says **Live**.
3. Check: `<URL>/health` → `{"status":"ok"}`; `<URL>/analysis/montecarlo?season=2008` →
   `"luck_index":0.1839`; `<URL>/docs` shows the interactive API docs.

### Dashboard on Streamlit Community Cloud (about 10 minutes)
1. **Create app**. With a private repo, use **Switch to interactive picker** (the "paste a GitHub URL"
   form stays grayed out because Streamlit can't read a private repo from a link).
2. Repository `cathyyliu408/f1-whatif`, branch `main`, main file path `dashboard/app.py`
   (replace the default `streamlit_app.py`), app URL `f1-whatif-bis634`.
3. **Advanced settings** → Python version: the newest offered → Secrets:
   ```
   API_URL = "https://f1-whatif-api.onrender.com"
   ```
   (no `/` at the end) → **Save** → **Deploy**.
4. Check: the sidebar says **API connected: https://f1-whatif-api.onrender.com**.

---

## Good to know

- **Free services sleep.** Render stops the API after 15 minutes without visitors; the next request wakes
  it in about a minute (the dashboard shows "Connecting to the API..."). Streamlit Cloud also puts apps to
  sleep after a while without visitors. **Before a demo, open the site a few minutes early.**
- **Speed.** The free API has a tenth of a CPU. Everything the dashboard shows with its default settings
  is saved in advance and answers in about 0.15 s. A setting that is not saved (e.g. a different seed or
  number of random tables on the Robustness page) is computed the first time, which took about
  25 to 40 s online when we measured it, and is then remembered until the API restarts.
- **Changing the data** (e.g. adding the 2026 season): set `LAST_SEASON` in `src/f1whatif/acquire.py`,
  run `make data` (download, clean, and `make precompute`), commit `data/f1.sqlite`, and merge into `main`.
  A test fails if the saved answers are missing.
- **Nothing secret is involved.** The API only reads data, and `API_URL` is just an address. Never put
  passwords or keys in the Streamlit secrets box.
- Render gives 750 free instance-hours per month per account: enough for one service running all month.
