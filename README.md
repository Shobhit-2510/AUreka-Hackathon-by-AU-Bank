# AUra — Intelligent Banking Discovery Assistant

AI-powered conversational search assistant built for **AUreka: Hackathon by AU Small Finance Bank** (Team: **AlphaQuestTeam** — Madhusudhan Reddy Ayyaluri & Shobhit Kumar)[cite: 2, 3].

## Overview
* **Problem:** Customers struggle to discover accurate information across 3,000+ AU Bank website pages[cite: 2, 3].
* **Solution:** Hybrid RAG conversational search assistant (`en` / `hi` / `hinglish`, plus voice input) grounded in official `au.bank.in` sitemap content with source citations, layered safety gates, and an embeddable Shadow DOM Web Component[cite: 1, 2, 3].

## Architecture
* **Ingestion:** Crawl `au.bank.in` sitemap, extract and chunk content, and refresh at least every 24 hours.
* **Retrieval & Generation:** Hybrid search (BM25 + Dense Vector with RRF) and reranking to generate source-cited answers with safety guardrails.
* **Interface:** Embeddable Shadow DOM Web Component (`<script>` / npm) with chat and voice input[cite: 2, 3].

## Project Structure
```text
├── backend/
├── frontend/
├── eval/
└── README.md
```
