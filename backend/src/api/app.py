from fastapi import APIRouter, FastAPI

router = APIRouter(prefix="/api")


@router.get("/ping")
async def ping() -> dict[str, str]:
    return {"status": "ok"}


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
