from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from ingestion.indexing import chunker


def test_table_aware_chunking_preserves_and_repeats_headers():
    doc = Document(
        page_content=(
            "AU Value Savings\n"
            "Intro prose paragraph.\n"
            "| Branch | Balance |\n"
            "| --- | --- |\n"
            "| Urban | 10000 |\n"
            "| Core | 5000 |\n"
            "| Rural | 2000 |\n"
        ),
        metadata={"source": "https://www.au.bank.in/savings", "title": "AU Value Savings"},
    )
    splitter = RecursiveCharacterTextSplitter(chunk_size=60, chunk_overlap=0)
    chunks = chunker.split_documents_table_aware([doc], splitter=splitter, max_table_chars=65)
    table_chunks = [c.page_content for c in chunks if "| Branch | Balance |" in c.page_content]

    assert len(table_chunks) >= 2
    assert all("| --- | --- |" in c for c in table_chunks)
    assert all(c.startswith("AU Value Savings\n") for c in table_chunks)
