"""Health check routes."""

from fastapi import APIRouter

from app.api.schemas.health import HealthResponse

router = APIRouter()


@router.get('/health', response_model=HealthResponse, tags=['health'])
async def health() -> HealthResponse:
    """Health check endpoint."""
    return HealthResponse(status='ok')
