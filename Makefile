#Shortcuts: `make data`, `make api`, ... run the commands under each name.
#PYTHONPATH tells Python where our code is: src/ (the f1whatif package) and . (the api/ folder).
export PYTHONPATH := src:.

#These are command names, not files. Without this line, `make data` does nothing
#because a folder called data/ already exists.
.PHONY: data precompute api dashboard test benchmark

#Build everything from scratch: download (cached), clean into SQLite, then save the default answers.
#&& = run the next step only if the previous one succeeded.
data:
	python -m f1whatif.acquire && python -m f1whatif.clean && python -m f1whatif.analyses.montecarlo && python -m f1whatif.saved

#Save the default answers (Monte Carlo 1991 on; validation, flips, robustness) into the mc_cache table,
#so the API answers instantly even on the slow free hosting.
precompute:
	python -m f1whatif.analyses.montecarlo && python -m f1whatif.saved

#Start the API at http://localhost:8000 (--reload restarts it when the code changes).
api:
	uvicorn api.main:app --reload --port 8000

#Start the dashboard (opens in the browser; needs the API running).
dashboard:
	streamlit run dashboard/app.py

#Run every automated test quietly (-q).
test:
	pytest -q

#Time the pipeline at N, 2N and 10N (a few minutes; never changes data/f1.sqlite).
#Writes docs/scalability_benchmark.md.
benchmark:
	python scripts/benchmark_scaling.py
