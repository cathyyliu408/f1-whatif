export PYTHONPATH := src:.

data:
	python -m f1whatif.acquire && python -m f1whatif.clean

api:
	uvicorn api.main:app --reload --port 8000

dashboard:
	streamlit run dashboard/app.py

test:
	pytest -q