.PHONY: setup lint test

setup:
	python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt

lint:
	cd backend && .venv/bin/flake8 .

test:
	cd backend && .venv/bin/python -m pytest --cov=app
