.PHONY: dev seed backend frontend build clean

# Start both backend and frontend for development
dev: backend frontend

# Run backend API server
backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

# Run frontend dev server
frontend:
	cd frontend && npm run dev

# Seed the database from xlsx
seed:
	cd backend && .venv/bin/python -m app.seed

# Re-seed (delete DB first)
reseed:
	rm -f backend/data/tracker.db
	cd backend && .venv/bin/python -m app.seed

# Build frontend for production
build:
	cd frontend && npm run build

# Install all dependencies
install:
	cd backend && uv venv && uv pip install fastapi "uvicorn[standard]" sqlmodel aiosqlite openpyxl python-multipart greenlet httpx python-dotenv apscheduler
	cd frontend && npm install

# Clean generated files
clean:
	rm -f backend/data/tracker.db
	rm -rf backend/static/images/*
	rm -rf frontend/.svelte-kit frontend/build
