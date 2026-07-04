# Upwork Job Scraper

An Upwork job discovery and review tool built with `FastAPI`, `SQLAlchemy`, and a lightweight web dashboard. It searches jobs through the official Upwork GraphQL API, stores them locally, highlights useful hiring signals, and supports manual job classification for faster opportunity review.

This project is aimed at streamlining the full workflow from job discovery to decision-making, with smarter filtering and proposal drafting planned as the next major improvements.

## What It Does
- Searches Upwork jobs by configurable keywords
- Stores job results in a local SQLite database with deduplication by Upwork job ID
- Tracks which keywords matched each job
- Highlights review signals like hourly rate, fixed budget, hires, interviews, unanswered invites, client hiring history, and location preferences
- Lets you manually classify jobs as `bid` or `not_bid`
- Preserves labeled jobs during future refreshes by only updating duplicate jobs that are still unclassified
- Provides a browser-based dashboard for searching, sorting, filtering, and reviewing saved jobs

## Key Features
- Official read-only Upwork GraphQL API integration
- OAuth-based Upwork authentication
- Safe scrape limits with delays and cooldown protection
- Keyword management from the UI
- Search, pagination, and sortable job table
- Job detail modal with highlighted signals
- Local-first setup with SQLite and no external database required

## Tech Stack
- `FastAPI`
- `SQLAlchemy`
- `SQLite`
- `Uvicorn`
- Vanilla `HTML`, `CSS`, and `JavaScript`

## Quick Start
### 1. Clone and install
```bash
git clone <your-repo-url>
cd UpworkJobScrapper
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

On Windows, activate the environment with:

```bash
.venv\Scripts\activate
```

### 2. Configure environment
Set your Upwork app credentials in `.env`:

```env
UPWORK_CLIENT_ID=your_client_id_here
UPWORK_CLIENT_SECRET=your_client_secret_here
UPWORK_REDIRECT_URI=http://localhost:8000/api/auth/callback
```

Create an Upwork app at [Upwork Developer Keys](https://www.upwork.com/developer/keys/) and enable:
- `Read marketplace Job Postings - Public`

### 3. Run the app
```bash
python run.py
```

Then open:

[http://localhost:8000](http://localhost:8000)

## Typical Workflow
1. Connect your Upwork account through OAuth
2. Add one or more search keywords
3. Run a scrape
4. Review jobs in the dashboard
5. Sort and filter by signals that matter to you
6. Mark jobs as `bid` or `not_bid`
7. Re-run search later to refresh only still-unclassified duplicate jobs

## Safety Notes
This project uses the official Upwork API in read-only mode.

It does:
- Read public marketplace job data
- Use explicit OAuth approval
- Apply delays between requests
- Enforce scrape cooldowns

It does not:
- Submit proposals
- Send messages
- Edit your Upwork profile
- Browser-scrape Upwork pages

## Environment Variables
See `.env.example` for the full list. The most important ones are:

```env
UPWORK_CLIENT_ID=
UPWORK_CLIENT_SECRET=
UPWORK_REDIRECT_URI=http://localhost:8000/api/auth/callback

UPWORK_ACCESS_TOKEN=
UPWORK_REFRESH_TOKEN=

DATABASE_URL=sqlite:///./upwork_jobs.db

HOST=0.0.0.0
PORT=8000

SAFE_MODE=true
JOBS_PER_PAGE=20
MAX_PAGES_PER_KEYWORD=2
REQUEST_DELAY_SECONDS=3
KEYWORD_DELAY_SECONDS=5
MIN_HOURS_BETWEEN_SCRAPES=6
```

## API Overview
Main endpoints:

| Endpoint | Method | Purpose |
|---|---|---|
| `/` | `GET` | Web dashboard |
| `/docs` | `GET` | Swagger UI |
| `/api/health` | `GET` | Health check |
| `/api/auth/login` | `GET` | Start Upwork OAuth |
| `/api/auth/status` | `GET` | Check auth status |
| `/api/keywords` | `GET` | List keywords |
| `/api/keywords` | `POST` | Add keyword |
| `/api/keywords/{id}` | `DELETE` | Remove keyword |
| `/api/jobs` | `GET` | List jobs |
| `/api/jobs/{job_id}/classify` | `PATCH` | Label a job |
| `/api/jobs/scrape/status` | `GET` | Show cooldown and limits |
| `/api/jobs/scrape` | `POST` | Run a scrape |

Example:

```bash
curl http://localhost:8000/api/health
curl http://localhost:8000/api/auth/status
curl -X POST http://localhost:8000/api/jobs/scrape
curl "http://localhost:8000/api/jobs?sort_by=published_at&sort_order=desc"
```

## Project Structure
```text
UpworkJobScrapper/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── routers/
│   ├── services/
│   └── upwork/
├── static/
├── run.py
├── requirements.txt
├── .env.example
├── README.md
└── .gitignore
```

## Roadmap
- Smarter job filtering
- Proposal drafting support
- Better classification workflows
- Export options
- Scheduled scraping

## Troubleshooting
- If you do not see UI changes after updates, hard refresh the page with `Ctrl+Shift+R`
- If OAuth fails, verify that `UPWORK_REDIRECT_URI` exactly matches your Upwork app settings
- If scraping is blocked, check the cooldown and rate limit settings
- If no jobs appear, test with broader keywords and confirm Upwork API permissions

## License
Private or personal use unless you choose otherwise. Review the [Upwork API Terms](https://www.upwork.com/legal) before production or commercial usage.
