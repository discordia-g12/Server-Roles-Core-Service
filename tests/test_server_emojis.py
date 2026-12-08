"""Emojis personalizados del servidor: listar, subir y eliminar (S3 va con el fixture fake_storage)."""

import asyncio
import io
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.core import emojis as emoji_rules
from app.core.permissions import Permission
from app.main import app
from app.models.outbox_event import OutboxEvent
from tests import db_utils
from tests.boost_utils import set_boost_level
from tests.test_server_bans import add_member, add_member_with_role, create_role, headers_for

client = TestClient(app)
SLOTS_FULL_TYPE = "https://discordia.app/problems/emoji-slots-full"


def _image(fmt: str = "PNG", size=(40, 20), frames: int = 1) -> bytes:
    buffer = io.BytesIO()
    if frames > 1:
        images = [Image.new("RGB", size, color=(i * 40, 0, 0)) for i in range(frames)]
        images[0].save(buffer, format=fmt, save_all=True, append_images=images[1:], duration=50, loop=0)
    else:
        Image.new("RGB", size, color=(255, 0, 0)).save(buffer, format=fmt)
    return buffer.getvalue()


def _server(owner: str) -> str:
    response = client.post("/api/v1/servers", data={"name": "Emoji Server"}, headers=headers_for(owner))
    assert response.status_code == 201, response.json()
    return response.json()["id"]


def _post(server_id: str, user: str, name: str = "pelota", content: bytes | None = None):
    files = {"image": ("e.png", content if content is not None else _image(), "image/png")}
    url = f"/api/v1/servers/{server_id}/emojis"
    return client.post(url, data={"name": name}, files=files, headers=headers_for(user))


def _delete(server_id: str, emoji_id: str, user: str):
    return client.delete(f"/api/v1/servers/{server_id}/emojis/{emoji_id}", headers=headers_for(user))


def _list(server_id: str, user: str):
    return client.get(f"/api/v1/servers/{server_id}/emojis", headers=headers_for(user))


def _events(server_id: str) -> list[OutboxEvent]:
    async def _query():
        async with db_utils.TestingSessionLocal() as db:
            rows = await db.scalars(select(OutboxEvent).where(OutboxEvent.routing_key == "server.emojis_updated"))
            return [e for e in rows.all() if e.payload.get("server_id") == server_id]

    return asyncio.run(_query())


@pytest.fixture(autouse=True)
def fixed_base(monkeypatch):
    """Los tests no dependen de la base de lugares, que todavía puede cambiar: parten de una base fija."""
    monkeypatch.setattr(emoji_rules, "EMOJI_BASE_SLOTS", 5)


@pytest.fixture
def small_base(monkeypatch):
    """Base de 2 lugares y +3 con boost, para llenar el cupo sin subir decenas de imágenes."""
    monkeypatch.setattr(emoji_rules, "EMOJI_BASE_SLOTS", 2)
    monkeypatch.setattr(emoji_rules, "EMOJI_BOOST_SLOTS", 3)


def test_slots_depend_on_boost_level():
    base, extra = emoji_rules.EMOJI_BASE_SLOTS, emoji_rules.EMOJI_BOOST_SLOTS
    assert emoji_rules.emoji_slots(0) == base
    assert emoji_rules.emoji_slots(1) == base + extra
    assert emoji_rules.emoji_slots(3) == base + extra


def test_base_zero_means_the_slots_only_come_from_boost(fake_storage, monkeypatch):
    monkeypatch.setattr(emoji_rules, "EMOJI_BASE_SLOTS", 0)
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    assert _list(server_id, owner).json()["limit"] == 0

    full = _post(server_id, owner, name="uno")
    assert full.status_code == 409
    assert full.json()["type"] == SLOTS_FULL_TYPE
    assert fake_storage["uploaded"] == []

    set_boost_level(server_id, 1)
    assert _list(server_id, owner).json()["limit"] == emoji_rules.EMOJI_BOOST_SLOTS
    assert _post(server_id, owner, name="uno").status_code == 201


def test_owner_uploads_emoji_and_it_is_listed(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)

    response = _post(server_id, owner, name=":Pelota:")

    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["name"] == "Pelota"
    assert body["animated"] is False
    assert body["image_url"] == fake_storage["uploaded"][-1]["url"]
    assert fake_storage["uploaded"][-1]["prefix"] == f"server-icons/emojis/{server_id}"
    with Image.open(io.BytesIO(fake_storage["uploaded"][-1]["contents"])) as stored:
        assert stored.format == "WEBP" and stored.size == (128, 128)
    assert len(_events(server_id)) == 1

    listing = _list(server_id, owner)
    assert listing.status_code == 200
    assert [e["name"] for e in listing.json()["emojis"]] == ["Pelota"]
    assert listing.json()["limit"] == emoji_rules.emoji_slots(0)


def test_animated_gif_is_kept_animated(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)

    response = _post(server_id, owner, name="baile", content=_image("GIF", frames=3))

    assert response.status_code == 201, response.json()
    assert response.json()["animated"] is True
    with Image.open(io.BytesIO(fake_storage["uploaded"][-1]["contents"])) as stored:
        assert getattr(stored, "n_frames", 1) == 3


def test_invalid_images_are_rejected_without_uploading(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)

    assert _post(server_id, owner, content=_image("JPEG")).status_code == 400
    assert _post(server_id, owner, content=b"not an image").status_code == 400
    assert _post(server_id, owner, content=b"").status_code == 400
    assert _post(server_id, owner, content=b"0" * (5 * 1024 * 1024 + 1)).status_code == 400
    assert fake_storage["uploaded"] == []
    assert _list(server_id, owner).json()["emojis"] == []


def test_invalid_names_get_422(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)

    for name in ["a", "x" * 33, "con espacio", "ñandú", "  "]:
        assert _post(server_id, owner, name=name).status_code == 422, name
    assert fake_storage["uploaded"] == []


def test_duplicate_name_is_409_ignoring_case_and_deleted_frees_the_name(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    first = _post(server_id, owner, name="Pelota")
    assert first.status_code == 201

    duplicate = _post(server_id, owner, name="pelota")
    assert duplicate.status_code == 409
    assert duplicate.json()["type"] != SLOTS_FULL_TYPE
    assert len(fake_storage["uploaded"]) == 1

    assert _delete(server_id, first.json()["id"], owner).status_code == 204
    assert _post(server_id, owner, name="pelota").status_code == 201


def test_delete_keeps_the_image_and_hides_the_emoji(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    emoji = _post(server_id, owner).json()

    assert _delete(server_id, emoji["id"], owner).status_code == 204

    assert fake_storage["deleted"] == []
    assert _list(server_id, owner).json()["emojis"] == []
    assert len(_events(server_id)) == 2
    assert _delete(server_id, emoji["id"], owner).status_code == 404


def test_delete_unknown_emoji_is_404():
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    assert _delete(server_id, str(uuid.uuid4()), owner).status_code == 404


def test_slots_full_is_a_distinct_409_and_boost_adds_slots(fake_storage, small_base):
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    assert _post(server_id, owner, name="uno").status_code == 201
    assert _post(server_id, owner, name="dos").status_code == 201

    full = _post(server_id, owner, name="tres")
    assert full.status_code == 409
    assert full.json()["type"] == SLOTS_FULL_TYPE
    assert len(fake_storage["uploaded"]) == 2

    set_boost_level(server_id, 1)
    assert _post(server_id, owner, name="tres").status_code == 201
    assert _list(server_id, owner).json()["limit"] == 5


def test_deleting_frees_a_slot(fake_storage, small_base):
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    first = _post(server_id, owner, name="uno").json()
    assert _post(server_id, owner, name="dos").status_code == 201
    assert _post(server_id, owner, name="tres").status_code == 409

    _delete(server_id, first["id"], owner)

    assert _post(server_id, owner, name="tres").status_code == 201


def test_permissions(fake_storage):
    owner = str(uuid.uuid4())
    server_id = _server(owner)
    emoji = _post(server_id, owner).json()

    plain = str(uuid.uuid4())
    add_member(server_id, plain)
    assert _post(server_id, plain, name="otro").status_code == 403
    assert _delete(server_id, emoji["id"], plain).status_code == 403
    assert _list(server_id, plain).status_code == 200  # cualquier miembro ve la lista

    assert _list(server_id, str(uuid.uuid4())).status_code == 403

    role_id = create_role(server_id, owner, "Emoji Manager", extra=Permission.MANAGE_SERVER)
    manager = add_member_with_role(server_id, owner, role_id)
    assert _post(server_id, manager, name="otro").status_code == 201
    assert _delete(server_id, emoji["id"], manager).status_code == 204
    assert len(fake_storage["uploaded"]) == 2  # lo que rechazó el 403 no subió nada


def test_unknown_server_is_404():
    assert _list(str(uuid.uuid4()), "u").status_code == 404
