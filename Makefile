export PYTHONPATH := src:.

# These are command names, not files. Without this line, `make data` does nothing
# because a folder called data/ already exists.
.PHONY: data precompute api dashboard test

data:
	python -m f1whatif.acquire && python -m f1whatif.clean && python -m f1whatif.analyses.montecarlo

# Save the default Monte Carlo results (1991 on) into the mc_cache table, so the API answers instantly.
precompute:
	python -m f1whatif.analyses.montecarlo

api:
	uvicorn api.main:app --reload --port 8000

dashboard:
	streamlit run dashboard/app.py

test:
	pytest -q