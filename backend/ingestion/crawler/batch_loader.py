from concurrent.futures import ThreadPoolExecutor
from functools import partial
from urllib.robotparser import RobotFileParser
from langchain_core.documents import Document
from ingestion.config import USER_AGENT
from ingestion.crawler import fetcher


def load_public_documents(urls: list[str], 
                          fetch_concurrency: int, 
                          user_agent: str = USER_AGENT, 
                          robots_parser: RobotFileParser | None = None, 
                          *, allow_pdf: bool = False, 
                          collect_pdf_links: bool = False,) -> tuple[list[Document], dict[str, str]]:
    
    """Concurrently fetch a batch of URLs and keep only publicly accessible documents."""
    
    documents: list[Document] = []
    skipped: dict[str, str] = {}
    
    worker = partial(
        fetcher.fetch_public_webpage,
        user_agent=user_agent,
        robots_parser=robots_parser,
        allow_pdf=allow_pdf,
        collect_pdf_links=collect_pdf_links,
    )

    with ThreadPoolExecutor(max_workers=fetch_concurrency) as executor:
        for url, (doc, reason) in zip(urls, executor.map(worker, urls)):
            if doc is not None:
                documents.append(doc)
            else:
                skipped[url] = reason or "unknown"

    return documents, skipped
