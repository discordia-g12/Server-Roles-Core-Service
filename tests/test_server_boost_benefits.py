"""
Beneficios de los niveles de boost que aplica Server-Roles (ADR-001 de Payments §2.10):

- Nivel 1: ícono animado (GIF o WebP animado se guarda como WebP animado).
- Nivel 2: banner del servidor.
- Nivel 3: invitación propia (vanity URL).

El nivel lo decide Payments; acá se fija directo en la base (tests/boost_utils.py). S3 no se toca (fake_storage).
"""

import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from tests.boost_utils import set_boost_level
from tests.test_server_bans import add_member, headers_for

client = TestClient(app)

BOOST_LEVEL_REQUIRED = "https://discordia.app/problems/boost-level-required"


def _create_server(owner_id: str, level: int = 0) -> dict:
    response = client.post("/api/v1/servers", data={"name": "Boost Server"}, headers=headers_for(owner_id))
    assert response.status_code == 201, response.json()
    set_boost_level(response.json()["id"], level)
    return response.json()


def _png(size=(1600, 900)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color="blue").save(buffer, format="PNG")
    return buffer.getvalue()


def _animation(image_format: str, frames: int = 3) -> bytes:
    images = [Image.new("RGB", (64, 64), color=color) for color in ("red", "green", "blue", "white")[:frames]]
    buffer = io.BytesIO()
    images[0].save(buffer, format=image_format, save_all=True, append_images=images[1:], duration=100, loop=0)
    return buffer.getvalue()


def _put_banner(server_id: str, user_id: str):
    files = {"banner": ("banner.png", _png(), "image/png")}
    return client.put(f"/api/v1/servers/{server_id}/banner", files=files, headers=headers_for(user_id))


def _put_icon(server_id: str, user_id: str, content: bytes, name: str, content_type: str):
    files = {"icon": (name, content, content_type)}
    return client.put(f"/api/v1/servers/{server_id}/icon", files=files, headers=headers_for(user_id))


def _set_vanity(server_id: str, user_id: str, code: str):
    return client.put(f"/api/v1/servers/{server_id}/vanity-invite", json={"code": code}, headers=headers_for(user_id))


def _listed(server_id: str, user_id: str) -> dict:
    servers = client.get("/api/v1/servers", headers=headers_for(user_id)).json()
    return next(s for s in servers if s["id"] == server_id)


def test_el_servidor_devuelve_su_nivel_de_boost():
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=2)
    assert _listed(server["id"], owner)["boost_level"] == 2
    assert _listed(server["id"], owner)["vanity_invite_code"] is None


# ── Nivel 2: banner ──


def test_sin_nivel_2_no_se_puede_poner_banner(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=1)

    response = _put_banner(server["id"], owner)

    assert response.status_code == 403
    assert response.json()["type"] == BOOST_LEVEL_REQUIRED
    assert "level 2" in response.json()["detail"]
    assert fake_storage["uploaded"] == []


def test_con_nivel_2_se_puede_poner_banner(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=2)

    response = _put_banner(server["id"], owner)

    assert response.status_code == 200, response.json()
    assert response.json()["banner_url"] == fake_storage["uploaded"][-1]["url"]


def test_sin_permiso_es_403_de_permiso_aunque_tenga_nivel():
    owner, member = str(uuid.uuid4()), str(uuid.uuid4())
    server = _create_server(owner, level=1)
    add_member(server["id"], member)

    response = _put_banner(server["id"], member)

    assert response.status_code == 403
    assert response.json().get("type") != BOOST_LEVEL_REQUIRED


def test_si_baja_de_nivel_conserva_el_banner_y_lo_puede_quitar(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=2)
    url = _put_banner(server["id"], owner).json()["banner_url"]
    set_boost_level(server["id"], 0)

    assert _listed(server["id"], owner)["banner_url"] == url
    assert _put_banner(server["id"], owner).status_code == 403
    removed = client.delete(f"/api/v1/servers/{server['id']}/banner", headers=headers_for(owner))
    assert removed.status_code == 200
    assert removed.json()["banner_url"] is None


# ── Nivel 1: ícono animado ──


def _frames(contents: bytes) -> int:
    with Image.open(io.BytesIO(contents)) as image:
        assert image.format == "WEBP"
        assert image.size == (256, 256)
        return getattr(image, "n_frames", 1)


def test_con_nivel_1_un_gif_animado_queda_como_webp_animado(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=1)

    response = _put_icon(server["id"], owner, _animation("GIF"), "icon.gif", "image/gif")

    assert response.status_code == 200, response.json()
    assert _frames(fake_storage["uploaded"][-1]["contents"]) == 3


def test_con_nivel_1_un_webp_animado_conserva_los_cuadros(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=1)

    response = _put_icon(server["id"], owner, _animation("WEBP", frames=4), "icon.webp", "image/webp")

    assert response.status_code == 200, response.json()
    assert _frames(fake_storage["uploaded"][-1]["contents"]) == 4


def test_sin_nivel_un_gif_no_se_acepta(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=0)

    response = _put_icon(server["id"], owner, _animation("GIF"), "icon.gif", "image/gif")

    assert response.status_code == 400
    assert fake_storage["uploaded"] == []


def test_sin_nivel_de_un_webp_animado_queda_el_primer_cuadro(fake_storage):
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=0)

    response = _put_icon(server["id"], owner, _animation("WEBP"), "icon.webp", "image/webp")

    assert response.status_code == 200, response.json()
    assert _frames(fake_storage["uploaded"][-1]["contents"]) == 1


# ── Nivel 3: invitación propia ──


def test_sin_nivel_3_no_hay_invitacion_propia():
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=2)

    response = _set_vanity(server["id"], owner, "mi-server")

    assert response.status_code == 403
    assert response.json()["type"] == BOOST_LEVEL_REQUIRED


def test_con_nivel_3_se_elige_el_codigo_y_sirve_para_unirse():
    owner, newcomer = str(uuid.uuid4()), str(uuid.uuid4())
    server = _create_server(owner, level=3)
    code = f"srv-{uuid.uuid4().hex[:8]}"

    response = _set_vanity(server["id"], owner, code.upper())

    assert response.status_code == 200, response.json()
    assert response.json()["vanity_invite_code"] == code  # se guarda en minúsculas
    preview = client.get(f"/api/v1/invites/{code}")
    assert preview.status_code == 200
    joined = client.post(f"/api/v1/invites/{code}/join", headers=headers_for(newcomer))
    assert joined.status_code == 200, joined.json()
    assert _listed(server["id"], newcomer)["id"] == server["id"]


def test_cambiar_el_codigo_libera_el_anterior():
    owner, other_owner = str(uuid.uuid4()), str(uuid.uuid4())
    server = _create_server(owner, level=3)
    other = _create_server(other_owner, level=3)
    first, second = f"a-{uuid.uuid4().hex[:8]}", f"b-{uuid.uuid4().hex[:8]}"

    _set_vanity(server["id"], owner, first)
    assert _set_vanity(server["id"], owner, second).json()["vanity_invite_code"] == second

    # El primero quedó libre: otro servidor lo puede tomar
    assert _set_vanity(other["id"], other_owner, first).status_code == 200


def test_un_codigo_tomado_por_otro_servidor_es_409():
    owner, other_owner = str(uuid.uuid4()), str(uuid.uuid4())
    server = _create_server(owner, level=3)
    other = _create_server(other_owner, level=3)
    code = f"t-{uuid.uuid4().hex[:8]}"
    _set_vanity(server["id"], owner, code)

    response = _set_vanity(other["id"], other_owner, code)

    assert response.status_code == 409


def test_un_codigo_invalido_es_422():
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=3)

    for code in ("ab", "-empieza", "con espacio", "termina-", "a" * 17, "ñandú"):
        assert _set_vanity(server["id"], owner, code).status_code == 422, code


def test_quitar_la_invitacion_propia():
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=3)
    code = f"q-{uuid.uuid4().hex[:8]}"
    _set_vanity(server["id"], owner, code)

    response = client.delete(f"/api/v1/servers/{server['id']}/vanity-invite", headers=headers_for(owner))

    assert response.status_code == 200
    assert response.json()["vanity_invite_code"] is None
    assert client.get(f"/api/v1/invites/{code}").status_code == 404


def test_la_invitacion_propia_no_se_revoca_por_la_ruta_comun():
    owner = str(uuid.uuid4())
    server = _create_server(owner, level=3)
    code = f"r-{uuid.uuid4().hex[:8]}"
    _set_vanity(server["id"], owner, code)

    response = client.delete(f"/api/v1/servers/{server['id']}/invites/{code}", headers=headers_for(owner))

    assert response.status_code == 409
    assert _listed(server["id"], owner)["vanity_invite_code"] == code
