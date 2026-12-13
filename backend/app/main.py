"""FastAPI application entry point."""

from fastapi import FastAPI

from app.api.routes.health import router as health_router

app = FastAPI(
    title='Market Game API',
    version='0.1.0',
    description='Бэкенд игры «Ларёк → Сеть»',
)

app.include_router(health_router, prefix='', tags=['health'])


@app.get('/health', tags=['health'])
async def health() -> dict[str, str]:
    """Health check endpoint."""
    return {'status': 'ok'}
