.PHONY: install run test clean

VENV := .venv/bin

# Creates the venv and installs dependencies. The package itself is imported
# via ./pricewatch (which sets PYTHONPATH) rather than an editable install.
install:
	uv venv --python 3.13
	uv pip install -e ".[dev]"

# Log in, pull every enabled product, archive, diff against the last pull.
run:
	./pricewatch run

test:
	PYTHONPATH=src $(VENV)/pytest -q

clean:
	rm -rf out .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
