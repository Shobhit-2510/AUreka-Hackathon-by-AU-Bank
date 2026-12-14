# AUra — Intelligent Banking Discovery Assistant

AI-powered conversational search assistant built for **AUreka: Hackathon by AU Small Finance Bank** (Team: **AlphaQuestTeam** — Madhusudhan Reddy Ayyaluri & Shobhit Kumar)[cite: 2, 3].

## Overview
* **Problem:** Customers struggle to discover accurate information across 3,000+ AU Bank website pages[cite: 2, 3].
* **Solution:** Hybrid RAG conversational search assistant (`en` / `hi` / `hinglish`, plus voice input) grounded in official `au.bank.in` sitemap content with source citations, layered safety gates, and an embeddable Shadow DOM Web Component[cite: 1, 2, 3].



## Frontend Setup and Execution

The AUra frontend is built using React and Vite. Follow these steps to run the application locally.

### Prerequisites

- Node.js and npm installed.
- Git installed.

### 1. Navigate to the frontend directory

From the repository root, run:

```powershell
cd frontend
```

### 2. Install dependencies

On a clean clone, run:

```powershell
Copy-Item .env.example .env
npm install
```

Note: The `.env` file and `node_modules` directory may already be present in an existing local setup. Do not commit `.env` if it contains local configuration or secrets.

### 3. Start the development server

```powershell
npm run dev
```

**Application URLs:**

- Main application: http://localhost:5173
- Shadow DOM widget demo: http://localhost:5173/widget-demo.html

### Other Frontend Commands

Run these commands from inside the `frontend` directory.

| Command | Description |
|---|---|
| `npm test` | Run tests |
| `npm run test:watch` | Run tests in watch mode |
| `npm run build` | Build standalone application (`dist/`) |
| `npm run build:lib` | Build Web Component and React library (`dist/lib/`, `dist/react/`) |
| `npm run build:all` | Build all targets |
| `npm run preview` | Preview production build |

### Notes

- Run frontend commands from the `frontend` directory.
- The backend API should be running separately for live backend integration.
- Configure the API base URL using the frontend environment configuration when connecting to the backend.


## Architecture
* **Ingestion:** Crawl `au.bank.in` sitemap, extract and chunk content, and refresh at least every 24 hours.
* **Retrieval & Generation:** Hybrid search (BM25 + Dense Vector with RRF) and reranking to generate source-cited answers with safety guardrails.
* **Interface:** Embeddable Shadow DOM Web Component (`<script>` / npm) with chat and voice input[cite: 2, 3].

## Project Structure
```text

AUreka-Hackathon-by-AU-Bank/
│
├── backend/
│   └── Backend application and API services
│
├── eval/
│   └── Evaluation datasets and testing resources
│
├── frontend/
│   ├── public/
│   │   └── Static assets and widget demo
│   │
│   ├── src/
│   │   ├── components/
│   │   ├── services/
│   │   ├── hooks/
│   │   ├── assets/
│   │   └── ...
│   │
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
│
├── .gitignore
└── README.md

```
