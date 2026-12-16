from fastapi import FastAPI

from app.routes.admin import router

app = FastAPI(title="AUra Ingestion Admin API")
app.include_router(router)


@app.get("/health")
def health() -> dict[str, str]:
    """Basic liveness endpoint."""
    return {"status": "ok"}
