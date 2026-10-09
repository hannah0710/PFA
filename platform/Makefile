.PHONY: install test build web dev

PY := backend/.venv/bin
NODE := $(HOME)/.local/node/bin

# Python 3.13 venv for the backend, npm packages for the frontend.
install:
	cd backend && uv venv --python 3.13 && uv pip install -e ".[dev]"
	cd frontend && PATH=$(NODE):$$PATH npm install --no-audit --no-fund

test:
	cd backend && PYTHONPATH=src .venv/bin/pytest -q
	cd frontend && PATH=$(NODE):$$PATH npm run check

build:
	./pfa build

web:
	./pfa web

dev:
	./pfa dev
