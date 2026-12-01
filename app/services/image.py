"""Validación y normalización de imágenes subidas (ícono y banner de servidor)."""

import io

from PIL import Image, ImageOps, ImageSequence

from app.exceptions import BadRequestError

MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_PIXELS = 4096 * 4096  # un PNG chico puede descomprimir a miles de megapíxeles
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
# Ícono animado (beneficio del nivel 1 de boost): además se acepta GIF y se conservan los cuadros
ANIMATED_FORMATS = ALLOWED_FORMATS | {"GIF"}
MAX_ANIMATION_FRAMES = 120
# Píxeles de todos los cuadros juntos: procesar una animación ocupa memoria del servicio
MAX_ANIMATION_PIXELS = 64 * 1024 * 1024
ICON_SIZE = (256, 256)
# 16:9, el doble de lo que ocupa arriba de la lista de canales: se ve nítido en pantallas de alta densidad
BANNER_SIZE = (960, 540)

EMOJI_SIZE = (128, 128)
EMOJI_FORMATS = {"PNG", "WEBP", "GIF"}


def normalize_image(contents: bytes, output_size: tuple[int, int] = ICON_SIZE, allow_animated: bool = False) -> bytes:
    """Valida que sea una imagen JPEG/PNG/WebP de hasta 5 MB y la devuelve como WebP de `output_size`
    (recortada al centro si la proporción no coincide). Por defecto, el ícono: cuadrado de 256 px.

    `allow_animated` (ícono de un servidor con nivel 1 de boost): acepta también GIF, y una imagen animada sale
    como WebP animado con todos sus cuadros. Sin eso, de una animada queda el primer cuadro y GIF no se acepta.

    Se valida el contenido real del archivo, no el Content-Type que manda el cliente. Recodificar
    además descarta los metadatos (EXIF con ubicación) y cualquier cosa escondida en el archivo.
    """
    if not contents:
        raise BadRequestError("The file is empty.")
    if len(contents) > MAX_FILE_SIZE:
        raise BadRequestError("File too large. Limit 5MB.")

    unsupported = "Unsupported format. Use JPEG, PNG, WebP or GIF." if allow_animated else (
        "Unsupported format. Use JPEG, PNG or WebP."
    )
    try:
        with Image.open(io.BytesIO(contents)) as probe:
            image_format = probe.format
            width, height = probe.size
            frames = getattr(probe, "n_frames", 1)
            probe.verify()
    except Exception:
        raise BadRequestError(unsupported) from None

    if image_format not in (ANIMATED_FORMATS if allow_animated else ALLOWED_FORMATS):
        raise BadRequestError(unsupported)
    if width * height > MAX_PIXELS:
        raise BadRequestError("Image too large. Limit 4096x4096 pixels.")

    if allow_animated and frames > 1:
        if frames > MAX_ANIMATION_FRAMES or width * height * frames > MAX_ANIMATION_PIXELS:
            raise BadRequestError(f"Animation too large. Limit {MAX_ANIMATION_FRAMES} frames.")
        return _normalize_animation(contents, output_size)

    try:
        # verify() deja la imagen inutilizable: hay que reabrirla para procesarla
        with Image.open(io.BytesIO(contents)) as image:
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
            image = ImageOps.fit(image, output_size, Image.Resampling.LANCZOS)

            output = io.BytesIO()
            image.save(output, format="WEBP", quality=85)
    except Exception:
        raise BadRequestError("The image could not be processed.") from None

    return output.getvalue()


def _normalize_animation(contents: bytes, output_size: tuple[int, int]) -> bytes:
    """Cada cuadro recortado al centro a `output_size`, con su duración, en un WebP animado que se repite."""
    try:
        with Image.open(io.BytesIO(contents)) as image:
            frames, durations = [], []
            for frame in ImageSequence.Iterator(image):
                durations.append(frame.info.get("duration", 100) or 100)
                frames.append(ImageOps.fit(frame.convert("RGBA"), output_size, Image.Resampling.LANCZOS))
            output = io.BytesIO()
            frames[0].save(
                output, format="WEBP", save_all=True, append_images=frames[1:], duration=durations, loop=0, quality=80
            )
    except Exception:
        raise BadRequestError("The image could not be processed.") from None
    return output.getvalue()

def normalize_emoji(contents: bytes) -> tuple[bytes, bool]:
    """Valida un emoji personalizado (PNG, WebP o GIF de hasta 5 MB) y lo devuelve como WebP de 128x128 más si es
    animado. A diferencia del ícono no se recorta, la imagen entra entera, centrada sobre fondo transparente.
    Se valida el contenido real del archivo y se recodifica (descarta metadatos y cualquier cosa escondida)."""
    if not contents:
        raise BadRequestError("The file is empty.")
    if len(contents) > MAX_FILE_SIZE:
        raise BadRequestError("File too large. Limit 5MB.")

    unsupported = "Unsupported format. Use PNG, WebP or GIF."
    try:
        with Image.open(io.BytesIO(contents)) as probe:
            image_format = probe.format
            width, height = probe.size
            frames = getattr(probe, "n_frames", 1)
            probe.verify()
    except Exception:
        raise BadRequestError(unsupported) from None

    if image_format not in EMOJI_FORMATS:
        raise BadRequestError(unsupported)
    if width * height > MAX_PIXELS:
        raise BadRequestError("Image too large. Limit 4096x4096 pixels.")
    if frames > MAX_ANIMATION_FRAMES or width * height * frames > MAX_ANIMATION_PIXELS:
        raise BadRequestError(f"Animation too large. Limit {MAX_ANIMATION_FRAMES} frames.")

    def _fit(frame: Image.Image) -> Image.Image:
        frame = ImageOps.contain(frame.convert("RGBA"), EMOJI_SIZE, Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", EMOJI_SIZE, (0, 0, 0, 0))
        canvas.paste(frame, ((EMOJI_SIZE[0] - frame.width) // 2, (EMOJI_SIZE[1] - frame.height) // 2))
        return canvas

    try:
        with Image.open(io.BytesIO(contents)) as image:
            output = io.BytesIO()
            if frames > 1:
                images, durations = [], []
                for frame in ImageSequence.Iterator(image):
                    durations.append(frame.info.get("duration", 100) or 100)
                    images.append(_fit(frame))
                images[0].save(
                    output, format="WEBP", save_all=True, append_images=images[1:], duration=durations, loop=0,
                    quality=80,
                )
                return output.getvalue(), True
            _fit(ImageOps.exif_transpose(image)).save(output, format="WEBP", quality=85)
            return output.getvalue(), False
    except Exception:
        raise BadRequestError("The image could not be processed.") from None
