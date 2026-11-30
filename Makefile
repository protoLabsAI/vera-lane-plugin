# Runs exactly the check commands of .github/workflows/ci.yml, in the same order.
.PHONY: gate dev

dev:
	pip install -r requirements-dev.txt

gate:
	ruff check . && ruff format --check .
	pytest -q
