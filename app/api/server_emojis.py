import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_id
from app.api.guards import reject_suspended_server
from app.db.session import get_db
from app.schemas.server_emoji import ServerEmojiListResponse, ServerEmojiResponse
from app.services.server_emoji import ServerEmojiService

router = APIRouter(prefix="/api/v1", tags=["server-emojis"], dependencies=[Depends(reject_suspended_server)])


@router.get("/servers/{server_id}/emojis", response_model=ServerEmojiListResponse, status_code=200)
async def list_emojis_endpoint(
    server_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """Emojis del servidor y cuántos lugares tiene según su nivel de boost. 403 si no es miembro."""
    return await ServerEmojiService().list_emojis(db, server_id, user_id)


@router.post("/servers/{server_id}/emojis", response_model=ServerEmojiResponse, status_code=status.HTTP_201_CREATED)
async def create_emoji_endpoint(
    server_id: uuid.UUID,
    name: str = Form(...),
    image: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """Sube un emoji (PNG, WebP o GIF). 403 sin MANAGE_SERVER; 409 si el nombre ya existe o no quedan lugares
    (el `type` del error los distingue); 422 si el nombre no es válido; 400 si la imagen no sirve."""
    return await ServerEmojiService().create_emoji(db, server_id, user_id, name, image)


@router.delete("/servers/{server_id}/emojis/{emoji_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_emoji_endpoint(
    server_id: uuid.UUID,
    emoji_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    await ServerEmojiService().delete_emoji(db, server_id, user_id, emoji_id)
