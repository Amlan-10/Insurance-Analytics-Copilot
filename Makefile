# ============================================================
#  Insurance Analytics Copilot — Developer Makefile
# ============================================================

.PHONY: help install dev-db build-rag start-api start-ui start test lint clean docker-up docker-down

## ── Help ────────────────────────────────────────────────────

help:
	@echo ""
	@echo "  🛡️  Insurance Analytics Copilot"
	@echo ""
	@echo "  Setup:"
	@echo "    make install        Install Python dependencies"
	@echo "    make dev-db         Start PostgreSQL via Docker"
	@echo "    make build-rag      Build FAISS indexes for Schema + Glossary RAG"
	@echo ""
	@echo "  Run:"
	@echo "    make start-api      Start FastAPI backend (port 8000)"
	@echo "    make start-ui       Start Streamlit frontend (port 8501)"
	@echo "    make start          Start both (requires tmux)"
	@echo ""
	@echo "  Docker:"
	@echo "    make docker-up      Start full stack via Docker Compose"
	@echo "    make docker-down    Stop Docker stack"
	@echo ""
	@echo "  Dev:"
	@echo "    make test           Run unit tests"
	@echo "    make test-all       Run all tests (including integration)"
	@echo "    make lint           Run ruff linter"
	@echo "    make clean          Remove generated files"
	@echo ""

## ── Setup ───────────────────────────────────────────────────

install:
	pip install -r requirements.txt
	@echo "✅ Dependencies installed"

dev-db:
	docker-compose up -d postgres
	@echo "⏳ Waiting for PostgreSQL..."
	@sleep 3
	@docker-compose exec postgres pg_isready -U insurance_admin -d insurance_db
	@echo "✅ PostgreSQL ready on port 5432"

build-rag: ## Requires DB running + OPENAI_API_KEY set
	@echo "📚 Building Schema RAG index..."
	PYTHONPATH=. python -m backend.rag.schema_rag --build
	@echo "📖 Building Glossary RAG index..."
	PYTHONPATH=. python -m backend.rag.glossary_rag --build
	@echo "✅ RAG indexes built"

## ── Run ─────────────────────────────────────────────────────

start-api:
	PYTHONPATH=. uvicorn backend.api.main:app --reload --port 8000

start-ui:
	streamlit run frontend/app.py --server.port 8501

start:
	@which tmux > /dev/null || (echo "tmux required. Install: brew install tmux" && exit 1)
	tmux new-session -d -s copilot -n api \
		"PYTHONPATH=. uvicorn backend.api.main:app --reload --port 8000"
	tmux new-window -t copilot -n ui \
		"streamlit run frontend/app.py"
	tmux attach -t copilot
	@echo "✅ Started. Open: http://localhost:8501"

## ── Docker ──────────────────────────────────────────────────

docker-up:
	docker-compose up -d --build
	@echo "✅ Stack running:"
	@echo "   API:      http://localhost:8000/docs"
	@echo "   Frontend: http://localhost:8501"

docker-down:
	docker-compose down

docker-logs:
	docker-compose logs -f

## ── Dev ─────────────────────────────────────────────────────

test:
	PYTHONPATH=. pytest tests/ -v -m "not integration"

test-all:
	PYTHONPATH=. pytest tests/ -v

test-validator:
	PYTHONPATH=. pytest tests/test_sql_validator.py -v

lint:
	ruff check backend/ frontend/ tests/
	@echo "✅ Lint passed"

format:
	ruff format backend/ frontend/ tests/

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete
	rm -rf .pytest_cache
	rm -rf data/faiss/
	@echo "✅ Cleaned"

## ── Utilities ───────────────────────────────────────────────

check-env:
	@python -c "from backend.utils.config import get_settings; s=get_settings(); print('✅ Config OK'); print(f'   LLM: {s.llm_provider}/{s.llm_model}'); print(f'   DB:  {s.db_host}:{s.db_port}/{s.db_name}')"

seed-db:
	psql "$(DB_URL)" -f data/schema/insurance_schema.sql

api-docs:
	open http://localhost:8000/docs
