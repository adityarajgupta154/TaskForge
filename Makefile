.PHONY: setup dev test sandbox demo

PYTHON ?= python
VENV_DIR ?= backend/.venv

setup:
	test -f .env || cp .env.example .env
	cd backend && $(PYTHON) -m venv .venv && .venv/bin/pip install --upgrade pip && .venv/bin/pip install -r requirements.txt
	cd backend && .venv/bin/python -m scripts.init_db
	cd frontend && npm install

dev:
	@echo "Start backend: cd backend && uvicorn app.main:app --reload --port 8000"
	@echo "Start frontend: cd frontend && npm run dev"

test:
	cd backend && pytest -v

sandbox:
	docker build -t taskforge-sandbox-py:3.11 -f sandbox/python.Dockerfile sandbox
	docker build -t taskforge-sandbox-node:20 -f sandbox/node.Dockerfile sandbox

demo: sandbox
	test -f .env || cp .env.example .env
	docker compose up --build -d
	@echo "TaskForge running: Frontend http://localhost:3000 | Backend http://localhost:8000/docs"
	@(command -v open >/dev/null 2>&1 && open http://localhost:3000) || (command -v xdg-open >/dev/null 2>&1 && xdg-open http://localhost:3000) || true
