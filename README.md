# 🛡️ Insurance Analytics Copilot

An AI-powered analytics assistant that lets insurance analysts, business users, and managers query enterprise data using natural language — safely, accurately, and instantly.

---

## 🚀 What It Does

| Before | After |
|--------|-------|
| Create ticket → Wait → Analyst writes SQL → Export Excel → Create chart | Ask in plain English → Get SQL + Results + Chart + AI Insights |
| 30 minutes to 3 days | 5 seconds |

---

## 📦 Project Structure

```
insurance-copilot/
├── backend/
│   ├── api/
│   │   ├── main.py              # FastAPI application entry point
│   │   └── routes/
│   │       ├── query.py         # /query endpoint (NL → SQL → Results → Insights)
│   │       ├── schema.py        # /schema endpoint (explore tables/columns)
│   │       └── health.py        # /health endpoint
│   ├── core/
│   │   ├── sql_generator.py     # NL → SQL using LLM + schema context
│   │   ├── sql_validator.py     # Safety validation before execution
│   │   ├── insight_generator.py # AI business insight generation
│   │   └── chart_recommender.py # Auto-suggest chart types
│   ├── db/
│   │   ├── connection.py        # PostgreSQL connection pool
│   │   ├── executor.py          # Safe query execution
│   │   └── schema_loader.py     # Load & cache schema metadata
│   ├── rag/
│   │   ├── schema_rag.py        # Embedding-based schema retrieval
│   │   ├── glossary_rag.py      # Business terms (Premium Leakage, Loss Ratio, etc.)
│   │   └── vector_store.py      # FAISS vector store wrapper
│   └── utils/
│       ├── config.py            # Settings & environment variables
│       └── logger.py            # Structured logging
├── frontend/
│   └── app.py                   # Streamlit UI
├── data/
│   ├── schema/
│   │   └── insurance_schema.sql # Full insurance database schema (DDL)
│   └── glossary.json            # Insurance business terms dictionary
├── tests/
│   ├── test_sql_generator.py
│   ├── test_sql_validator.py
│   └── test_api.py
├── docker-compose.yml           # PostgreSQL + App containers
├── Dockerfile                   # Backend container
├── requirements.txt             # Python dependencies
├── .env.example                 # Environment variables template
└── README.md
```

---

## 🏗️ Architecture

```
Streamlit UI
     │
     ▼
FastAPI Backend
     │
     ├── Schema RAG ──► FAISS Vector Store (200 tables → top-5 relevant)
     │
     ├── Glossary RAG ──► Business Terms (Premium Leakage, Loss Ratio…)
     │
     ├── SQL Generator ──► LLM (Claude/OpenAI/NVIDIA NIM)
     │
     ├── SQL Validator ──► Block DROP/DELETE/TRUNCATE/UPDATE
     │
     ├── Query Executor ──► PostgreSQL (read-only user)
     │
     └── Insight Generator ──► LLM Business Summary
```

---

## 🔧 Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | Streamlit |
| Backend API | FastAPI + Python |
| Database | PostgreSQL |
| AI / LLM | OpenAI GPT-4o / Anthropic Claude |
| RAG | FAISS + LangChain embeddings |
| Visualization | Plotly |
| Cloud | Azure App Service |
| Containers | Docker + Docker Compose |

---

## 🚦 Getting Started

### 1. Clone & Setup
```bash
git clone <repo>
cd insurance-copilot
cp .env.example .env
# Edit .env with your credentials
```

### 2. Start PostgreSQL
```bash
docker-compose up -d postgres
```

### 3. Seed the Database
```bash
psql -U insurance_user -d insurance_db -f data/schema/insurance_schema.sql
```

### 4. Install Dependencies
```bash
pip install -r requirements.txt
```

### 5. Build RAG Indexes
```bash
python -m backend.rag.schema_rag --build
python -m backend.rag.glossary_rag --build
```

### 6. Start Backend
```bash
uvicorn backend.api.main:app --reload --port 8000
```

### 7. Start Frontend
```bash
streamlit run frontend/app.py
```

---

## 🔒 Security Features

- **Read-only DB user** — no DDL/DML possible at DB level
- **SQL Validator** — blocks DROP, DELETE, TRUNCATE, UPDATE, INSERT, CREATE
- **Query timeout** — 30-second max execution time
- **Row limit** — max 10,000 rows returned
- **Schema-scoped** — LLM only sees relevant tables via RAG

---

## 📊 Sample Questions

```
Show premium collected by product in the last quarter.
Which policies renewed this month have lower premiums than their previous term?
What is the renewal ratio for health insurance in Karnataka?
Show me top 10 agents by gross written premium this year.
Which claims are pending for more than 30 days?
What is the loss ratio by product for the current financial year?
Show premium leakage for renewed policies.
```

---

## 🗺️ Roadmap

| Phase | Feature | Status |
|-------|---------|--------|
| MVP | NL → SQL → Results → Insights | ✅ |
| Phase 2 | Schema RAG (200 tables) | ✅ |
| Phase 2 | Business Glossary RAG | ✅ |
| Phase 3 | Conversational Memory | 🔄 |
| Phase 4 | Proactive Insight Generation | 🔄 |
| Phase 4 | Anomaly Detection | 🔄 |
