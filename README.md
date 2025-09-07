# AI Journalist

A Streamlit app that generates structured news article drafts with engaging headlines and summaries.  

---

## Features
- **Two modes:**  
  - **OpenAI** → Uses GPT models to create JSON-formatted articles.  
  - **Offline (rule-based)** → Generates sample articles without any external API.  

- **Guardrails:** Cooldown, daily limit, shared hourly cap, and daily budget (all loaded from remote `budget.py`).  
- **Remote config:** Reads `budget.py` from a GitHub raw URL (overridable via `BUDGET_URL` environment variable).  
- **UI:** Simple two-column card layout for article drafts (headline, category, summary).  

---

## Quickstart

### 1. Clone & install
```bash
python -m venv .venv && source .venv/bin/activate   # (Windows) .venv\Scripts\activate
pip install -r requirements.txt
