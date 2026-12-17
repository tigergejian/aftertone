from PIL import Image
import numpy as np
import json
from style_support import validate_style, validate_strength


def _read_pixels(image):
    # Keep the same RGB input contract as the other project modules
    if not isinstance(image, Image.Image) or image.mode != "RGB":
        raise ValueError("Use a Pillow image in RGB mode.")
    if image.width == 0 or image.height == 0:
        raise ValueError("The image must contain pixels.")
    pixels = np.array(image, dtype=np.float64)
    return pixels


def _to_image(pixels):
    # Round only once, after all color and tone calculations are finished
    clipped = np.clip(pixels, 0, 255)
    rounded = np.rint(clipped)
    encoded = rounded.astype(np.uint8)
    result = Image.fromarray(encoded)
    return result


def _split_channels(pixels):
    # These color differences belong to this project, not standard YCbCr encoding
    red = pixels[:, :, 0]
    green = pixels[:, :, 1]
    blue = pixels[:, :, 2]
    light = 0.299 * red + 0.587 * green + 0.114 * blue
    chroma = np.stack((blue - light, red - light), axis=2)
    return light, chroma


def _join_channels(light, chroma):
    # Rebuild the three RGB values from the same light and color differences
    blue = light + chroma[:, :, 0]
    red = light + chroma[:, :, 1]
    green = (light - 0.299 * red - 0.114 * blue) / 0.587
    pixels = np.stack((red, green, blue), axis=2)
    return pixels


def _profile(light, chroma):
    # Reduce each picture to five tone values and two pairs of color statistics
    profile = {
        "tone": np.percentile(light, [0, 25, 50, 75, 100], method="linear"),
        "chroma_mean": np.mean(chroma, axis=(0, 1)),
        "chroma_std": np.std(chroma, axis=(0, 1)),
    }
    return profile


def extract_style(images, name="My look"):
    profiles = []
    for image in images:
        pixels = _read_pixels(image)
        light, chroma = _split_channels(pixels)
        profiles.append(_profile(light, chroma))
    if not profiles:
        raise ValueError("Choose at least one reference image.")

    # Each photograph gets one vote, regardless of its pixel dimensions
    style = {
        "version": 1,
        "space": "Y-CbCr-delta-v1",
        "name": name,
        "reference_count": len(profiles),
        "percentiles": [0, 25, 50, 75, 100],
    }
    for key in ("tone", "chroma_mean", "chroma_std"):
        rows = np.stack([profile[key] for profile in profiles], axis=0)
        middle = np.median(rows, axis=0)
        style[key] = middle.tolist()
    validate_style(style)
    return style


def _map_tone(light, source_tone, target_tone):
    # A nearly flat picture has no useful tone range to stretch
    if source_tone[-1] - source_tone[0] < 1:
        return light.copy()

    # Repeated source values need one shared destination, not several answers
    positions = np.unique(source_tone)
    destinations = []
    for position in positions:
        same_position = source_tone == position
        destination = np.mean(target_tone[same_position])
        destinations.append(destination)
    mapped = np.interp(light, positions, destinations)
    return mapped


def apply_style(image, style, color_strength=100, contrast_strength=100,
                match_exposure=False):
    validate_style(style)
    validate_strength(color_strength)
    validate_strength(contrast_strength)
    if not isinstance(match_exposure, bool):
        raise ValueError("match_exposure must be True or False.")
    pixels = _read_pixels(image)
    if color_strength == 0 and contrast_strength == 0:
        return image.copy()

    light, chroma = _split_channels(pixels)
    source = _profile(light, chroma)
    source_tone = source["tone"]
    target_tone = np.array(style["tone"], dtype=np.float64)

    # Usually borrow the curve shape while keeping the input's middle tone
    if not match_exposure:
        target_tone = target_tone - target_tone[2] + source_tone[2]
    target_light = _map_tone(light, source_tone, target_tone)
    tone_amount = contrast_strength / 100
    mixed_light = light + tone_amount * (target_light - light)

    # Bound the scaling so an almost uniform color channel cannot explode
    target_mean = np.array(style["chroma_mean"], dtype=np.float64)
    target_std = np.array(style["chroma_std"], dtype=np.float64)
    denominator = np.maximum(source["chroma_std"], 1.0)
    scale = np.clip(target_std / denominator, 0.5, 2.0)
    target_chroma = (chroma - source["chroma_mean"]) * scale + target_mean
    color_amount = color_strength / 100
    mixed_chroma = chroma + color_amount * (target_chroma - chroma)

    combined = _join_channels(mixed_light, mixed_chroma)
    result = _to_image(combined)
    return result


def save_style(style, path):
    # Store ordinary numbers so the preset can be used without the reference photos
    validate_style(style)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(style, file, ensure_ascii=False, indent=2, allow_nan=False)


def load_style(path):
    # Check the file's version and values before using them as a color transform
    with open(path, "r", encoding="utf-8") as file:
        style = json.load(file)
    validate_style(style)
    return style
