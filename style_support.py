"""Validate style presets and adjustment strengths."""
import numpy as np


def validate_strength(value):
    numeric = isinstance(value, (int, float, np.integer, np.floating))
    if not numeric or isinstance(value, (bool, np.bool_)):
        raise ValueError("Strength must be a number from 0 to 100.")
    if not np.isfinite(value) or not 0 <= value <= 100:
        raise ValueError("Strength must be a finite number from 0 to 100.")


def validate_style(style):
    # Check the preset version and color representation before reading its statistics
    if not isinstance(style, dict):
        raise ValueError("A style preset must contain named fields.")
    if type(style.get("version")) is not int or style["version"] != 1:
        raise ValueError("This preset version is not supported.")
    if style.get("space") != "Y-CbCr-delta-v1":
        raise ValueError("This preset uses a different color representation.")
    if not isinstance(style.get("name"), str) or not style["name"].strip():
        raise ValueError("Give the preset a nonempty name.")
    count = style.get("reference_count")
    if type(count) is not int or count < 1:
        raise ValueError("The reference count must be a positive integer.")
    if style.get("percentiles") != [0, 25, 50, 75, 100]:
        raise ValueError("The preset must use percentiles 0, 25, 50, 75 and 100.")

    # JSON stores lists; the temporary arrays only make the checks easier to read
    arrays = {}
    for key, length in (("tone", 5), ("chroma_mean", 2), ("chroma_std", 2)):
        values = style.get(key)
        if not isinstance(values, list) or len(values) != length:
            raise ValueError("A preset statistic has the wrong shape: " + key)
        if any(type(value) not in (int, float) for value in values):
            raise ValueError("Preset statistics must contain ordinary numbers.")
        array = np.array(values, dtype=np.float64)
        if not np.all(np.isfinite(array)):
            raise ValueError("Preset statistics must be finite.")
        arrays[key] = array

    tone = arrays["tone"]
    if np.any(tone < -1e-8) or np.any(tone > 255 + 1e-8):
        raise ValueError("Tone values must lie between 0 and 255.")
    if np.any(np.diff(tone) < 0):
        raise ValueError("Tone values must be in increasing order.")
    if np.any(np.abs(arrays["chroma_mean"]) > 255):
        raise ValueError("Color differences are outside the supported range.")
    spread = arrays["chroma_std"]
    if np.any(spread < 0) or np.any(spread > 255):
        raise ValueError("Color spreads must lie between 0 and 255.")
