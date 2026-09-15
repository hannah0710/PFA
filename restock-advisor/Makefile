.PHONY: install run test clean

VENV := .venv/bin

# Creates the venv and installs dependencies. The package itself is imported
# via ./restock (which sets PYTHONPATH) rather than an editable install — see
# the comment in that script for why editable installs don't work here.
install:
	uv venv --python 3.13
	uv pip install -e ".[dev]"
	$(VENV)/python -m playwright install-deps 2>/dev/null || true

# Log in, pull the report, write the run folder.
run:
	./restock run

test:
	PYTHONPATH=src $(VENV)/pytest -q

clean:
	rm -rf out .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
