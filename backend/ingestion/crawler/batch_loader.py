from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from pathlib import Path
from urllib.robotparser import RobotFileParser

from langchain_core.documents import Document

from ingestion.config import DEFAULT_PDF_BATCH_SIZE, MAX_PDF_PAGES, USER_AGENT
from ingestion.crawler import fetcher, pdf_extractor


def _cache_path_for_url(cache_dir: Path, url: str) -> Path:
    return cache_dir / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.pdf"


def load_public_documents(
    urls: list[str],
    fetch_concurrency: int,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
    *,
    allow_pdf: bool = False,
    collect_pdf_links: bool = False,
    cached_pdf_files: dict[str, Path] | None = None,
    max_pdf_pages: int = MAX_PDF_PAGES,
) -> tuple[list[Document], dict[str, str]]:
    """Concurrently fetch/extract a batch of URLs (using cached PDF files when available)."""
    if not urls:
        return [], {}

    def _worker(url: str) -> tuple[Document | None, str | None]:
        if allow_pdf and cached_pdf_files and (cached_path := cached_pdf_files.get(url)):
            if cached_path.exists():
                return pdf_extractor.extract_pdf_from_bytes(
                    cached_path.read_bytes(), url, url, max_pages=max_pdf_pages
                )
        return fetcher.fetch_public_webpage(
            url,
            user_agent=user_agent,
            robots_parser=robots_parser,
            allow_pdf=allow_pdf,
            collect_pdf_links=collect_pdf_links,
            max_pdf_pages=max_pdf_pages,
        )

    results: list[tuple[Document | None, str | None]] = [(None, "unknown")] * len(urls)
    total = len(urls)
    completed = 0

    with ThreadPoolExecutor(max_workers=fetch_concurrency) as executor:
        future_to_idx = {executor.submit(_worker, url): idx for idx, url in enumerate(urls)}
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            url = urls[idx]
            doc, reason = future.result()
            results[idx] = (doc, reason)
            completed += 1
            if allow_pdf:
                if doc is not None:
                    pages = doc.metadata.get("page_count", "?")
                    print(
                        f"  [PDF {completed}/{total}] {pages} pages, {len(doc.page_content)} chars | {url}",
                        flush=True,
                    )
                else:
                    print(f"  [PDF {completed}/{total}] skipped ({reason}) | {url}", flush=True)

    documents: list[Document] = []
    skipped: dict[str, str] = {}
    for url, (doc, reason) in zip(urls, results):
        if doc is not None:
            documents.append(doc)
        else:
            skipped[url] = reason or "unknown"

    return documents, skipped


def probe_public_pdfs(
    urls: list[str],
    fetch_concurrency: int,
    cache_dir: Path,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
    *,
    max_pdf_pages: int = MAX_PDF_PAGES,
    batch_size: int = DEFAULT_PDF_BATCH_SIZE,
    on_batch_probed: Callable[[dict[str, tuple[int | None, Path | None, str | None]]], None]
    | None = None,
) -> dict[str, tuple[int | None, Path | None, str | None]]:
    """Concurrently probe PDF page counts in batches and cache eligible PDFs to disk."""
    if not urls:
        return {}

    all_results: dict[str, tuple[int | None, Path | None, str | None]] = {}
    total = len(urls)
    batch_count = (total + batch_size - 1) // batch_size

    def _probe_one(url: str) -> tuple[int | None, Path | None, str | None]:
        cache_path = _cache_path_for_url(cache_dir, url)
        page_count, reason = fetcher.probe_public_pdf(
            url,
            user_agent=user_agent,
            robots_parser=robots_parser,
            cache_path=cache_path,
            max_pages=max_pdf_pages,
        )
        kept_path = cache_path if reason is None and cache_path.exists() else None
        return page_count, kept_path, reason

    done = 0
    for batch_num, start in enumerate(range(0, total, batch_size), start=1):
        batch = urls[start : start + batch_size]
        print(
            f"Probing PDF batch {batch_num}/{batch_count}: PDFs {start + 1}-{start + len(batch)}/{total}",
            flush=True,
        )
        batch_results: dict[str, tuple[int | None, Path | None, str | None]] = {}
        with ThreadPoolExecutor(max_workers=fetch_concurrency) as executor:
            future_to_url = {executor.submit(_probe_one, url): url for url in batch}
            for future in as_completed(future_to_url):
                url = future_to_url[future]
                res = future.result()
                batch_results[url] = res
                all_results[url] = res
                done += 1
                pages, _path, reason = res
                status_text = f"{pages} pages" if reason is None else f"{reason}"
                print(f"  [Probe {done}/{total}] {status_text} | {url}", flush=True)

        if on_batch_probed is not None:
            on_batch_probed(batch_results)

    return all_results
