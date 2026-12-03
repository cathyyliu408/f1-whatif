export PYTHONPATH := src:.

# These are command names, not files. Without this line, `make data` does nothing
# because a folder called data/ already exists.
.PHONY: data api dashboard test

data:
	python -m f1whatif.acquire && python -m f1whatif.clean

api:
	uvicorn api.main:app --reload --port 8000

dashboard:
	streamlit run dashboard/app.py

test:
	pytest -q