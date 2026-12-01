import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_id
from app.api.guards import reject_suspended_server
from app.db.session import get_db
from app.schemas.banned_word import BannedWordCreate, BannedWordResponse
from app.services.banned_word import BannedWordService

router = APIRouter(prefix="/api/v1", tags=["banned-words"], dependencies=[Depends(reject_suspended_server)])


@router.get("/servers/{server_id}/banned-words", response_model=list[BannedWordResponse], status_code=200)
async def list_banned_words_endpoint(
    server_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """Lista de palabras prohibidas. 403 sin MANAGE_MESSAGES, MANAGE_SERVER ni ADMINISTRATOR."""
    return await BannedWordService().list_words(db, server_id, user_id)


@router.post(
    "/servers/{server_id}/banned-words", response_model=BannedWordResponse, status_code=status.HTTP_201_CREATED
)
async def add_banned_word_endpoint(
    server_id: uuid.UUID,
    data: BannedWordCreate,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """Agrega una palabra. 409 si ya está (sin importar mayúsculas ni tildes); 422 si no es válida."""
    return await BannedWordService().add_word(db, server_id, user_id, data.word)


@router.delete("/servers/{server_id}/banned-words/{word_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_banned_word_endpoint(
    server_id: uuid.UUID,
    word_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    await BannedWordService().remove_word(db, server_id, user_id, word_id)
