import os
from dotenv import load_dotenv
from pathlib import Path

os.environ.setdefault("USER_AGENT", "AUrekaHackathon/1.0")

from langchain_community.document_loaders import WebBaseLoader
from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from read_sitemap import load_sitemap_urls

load_dotenv(Path(__file__).parents[1] / ".env")
urls = load_sitemap_urls()[:1]
print(f"Found {len(urls)} URLs")

# Extract webpage content
loader = WebBaseLoader(urls)
documents = loader.load()

# Split content into searchable chunks
splitter = RecursiveCharacterTextSplitter(
    chunk_size=800,
    chunk_overlap=150
)
chunks = splitter.split_documents(documents)

# Create local multilingual embeddings and store them in OpenSearch
embeddings = HuggingFaceEmbeddings(
    model_name="FrontiersMind/EmbeddingNandi-450M",
    model_kwargs={"trust_remote_code": True},
)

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

print(f"Stored {len(chunks)} chunks")
