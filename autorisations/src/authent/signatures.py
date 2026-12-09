"""Validation et nettoyage des images personnelles de signature."""
from io import BytesIO
import warnings

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError


MAX_BYTES = 2 * 1024 * 1024


def signature_png(upload):
    if upload is None:
        raise ValidationError('Choisissez votre signature au format PNG transparent.')
    if upload.size > MAX_BYTES:
        raise ValidationError('Le fichier doit peser moins de 2 Mo.')
    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValidationError('Le fichier doit peser moins de 2 Mo.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                if image.format != 'PNG' or getattr(image, 'n_frames', 1) != 1:
                    raise ValidationError('Seule une image PNG fixe est acceptée.')
                width, height = image.size
                if width > 2000 or height > 1000:
                    raise ValidationError('Dimensions maximales : 2 000 × 1 000 pixels.')
                image.load()
                rgba = image.convert('RGBA')
                low, high = rgba.getchannel('A').getextrema()
                if low == 255:
                    raise ValidationError('Le PNG doit avoir un fond transparent.')
                if high == 0:
                    raise ValidationError('Cette image est entièrement transparente.')
                # Une nouvelle image retire les metadonnees du fichier fourni.
                clean = Image.new('RGBA', rgba.size)
                clean.paste(rgba)
                output = BytesIO()
                clean.save(output, format='PNG')
                result = output.getvalue()
                if len(result) > MAX_BYTES:
                    raise ValidationError('L’image nettoyée dépasse 2 Mo. Réduisez ses dimensions.')
                return result
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombWarning,
            Image.DecompressionBombError) as exc:
        raise ValidationError('Le fichier PNG est illisible ou invalide.') from exc
