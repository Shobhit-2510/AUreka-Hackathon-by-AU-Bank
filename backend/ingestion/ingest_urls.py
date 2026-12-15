import asyncio
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

os.environ.setdefault("USER_AGENT", "AUrekaHackathon/1.0")

from langchain_community.document_loaders import WebBaseLoader
from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from read_sitemap import load_sitemap_urls

load_dotenv(Path(__file__).parents[1] / ".env")
urls = load_sitemap_urls()[400:]
print(f"Found {len(urls)} URLs")

url_batch_size = int(os.getenv("INGEST_URL_BATCH_SIZE", "50"))
fetch_concurrency = int(os.getenv("INGEST_FETCH_CONCURRENCY", "5"))
if url_batch_size < 1:
    raise ValueError("INGEST_URL_BATCH_SIZE must be greater than 0")
if fetch_concurrency < 1:
    raise ValueError("INGEST_FETCH_CONCURRENCY must be greater than 0")


async def load_documents(loader: WebBaseLoader) -> list[Document]:
    return [document async for document in loader.alazy_load()]


splitter = RecursiveCharacterTextSplitter(
    chunk_size=800,
    chunk_overlap=150
)

embeddings = HuggingFaceEmbeddings(
    model_name="FrontiersMind/EmbeddingNandi-450M",
    model_kwargs={"trust_remote_code": True},
    show_progress=True,
)

vectorized_links_file = Path(__file__).parent / "vectorized_links.json"
vectorized_links = (
    json.loads(vectorized_links_file.read_text(encoding="utf-8"))
    if vectorized_links_file.exists() and vectorized_links_file.read_text(encoding="utf-8").strip()
    else {}
)

vectorstore = None
stored_chunks = 0
batch_count = (len(urls) + url_batch_size - 1) // url_batch_size
for batch_number, start in enumerate(range(0, len(urls), url_batch_size), start=1):
    url_batch = urls[start : start + url_batch_size]
    batch_end = start + len(url_batch)
    print(
        f"Fetching batch {batch_number}/{batch_count}: URLs "
        f"{start + 1}-{batch_end}/{len(urls)}",
        flush=True,
    )
    loader = WebBaseLoader(
        url_batch,
        requests_per_second=fetch_concurrency,
        requests_kwargs={"timeout": 30},
        show_progress=True,
    )
    documents = asyncio.run(load_documents(loader))
    print(f"Fetched {len(documents)} documents; splitting into chunks", flush=True)
    chunks = splitter.split_documents(documents)
    if chunks:
        print(f"Embedding and indexing {len(chunks)} chunks", flush=True)
        if vectorstore is None:
            vectorstore = OpenSearchVectorSearch.from_documents(
                documents=chunks,
                embedding=embeddings,
                opensearch_url=os.environ["OPENSEARCH_URL"],
                index_name="website-documents",
                engine="lucene",
                http_auth=(
                    os.environ["OPENSEARCH_USERNAME"],
                    os.environ["OPENSEARCH_PASSWORD"],
                ),
                use_ssl=True,
                verify_certs=True,
            )
        else:
            vectorstore.add_documents(chunks)
        stored_chunks += len(chunks)

        timestamp = datetime.now().astimezone().isoformat()
        chunks_per_url = Counter(
            chunk.metadata.get("source")
            for chunk in chunks
            if chunk.metadata.get("source")
        )
        chars_per_url = Counter()
        meta_per_url = {}
        for doc in documents:
            url = doc.metadata.get("source")
            if not url:
                continue
            chars_per_url[url] += len(doc.page_content or "")
            meta_per_url.setdefault(url, {
                k: " ".join(v.split())
                for k in ("title", "description", "language")
                if isinstance((v := doc.metadata.get(k)), str) and v.strip()
            })

        for url, chunk_count in chunks_per_url.items():
            vectorized_links[url] = {
                "vectorized_at": timestamp,
                "chunks": chunk_count,
                "characters": chars_per_url[url],
                **meta_per_url.get(url, {}),
            }
        vectorized_links_file.write_text(
            json.dumps(vectorized_links, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    print(f"Processed {batch_end}/{len(urls)} URLs", flush=True)

print(f"Stored {stored_chunks} chunks")
