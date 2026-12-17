from PIL import Image
import numpy as np


def _prepare_pixels(image, amount):
    # All three tools use the same slider range and RGB input format
    if not -100 <= amount <= 100:
        raise ValueError("The adjustment must be between -100 and 100.")
    if image.mode != "RGB":
        raise ValueError("The input image must use RGB mode.")

    # Use a new float array so calculations can go below 0 or above 255
    # This also keeps the input image unchanged
    pixels = np.array(image, dtype=np.float32)
    return pixels


def _to_image(pixels):
    # Keep the final color values inside the range an RGB image can store
    clipped = np.clip(pixels, 0, 255)

    # Round before converting to whole numbers, rather than dropping decimals
    rounded = np.rint(clipped)
    encoded = rounded.astype(np.uint8)

    # Return a new image; the calling program decides when to save it
    result = Image.fromarray(encoded)
    return result


def adjust_brightness(image, amount):
    # Prepare a separate array for the calculation
    pixels = _prepare_pixels(image, amount)

    # Map the slider to an RGB offset: +20 adds 51 to every channel
    offset = 255 * amount / 100
    adjusted = pixels + offset

    # Limit the result to valid RGB values and build the output image
    result = _to_image(adjusted)
    return result


def adjust_contrast(image, amount):
    # Prepare a separate array for the calculation
    pixels = _prepare_pixels(image, amount)

    # Map 0 to a factor of 1, +40 to 1.4, and -100 to 0
    factor = 1 + amount / 100

    # Measure each value from the middle of the 0-to-255 range
    distance = pixels - 127.5

    # Increase or decrease that distance, then move back to RGB values
    adjusted = 127.5 + distance * factor

    # Values beyond the image's range are limited before saving as integers
    result = _to_image(adjusted)
    return result


def adjust_saturation(image, amount):
    # Prepare a separate array for the calculation
    pixels = _prepare_pixels(image, amount)

    # Read each color channel without changing the pixel positions
    red = pixels[:, :, 0]
    green = pixels[:, :, 1]
    blue = pixels[:, :, 2]

    # Make a gray reference for every pixel, giving green the largest weight
    gray = 0.299 * red + 0.587 * green + 0.114 * blue

    # Give each pixel one reference value that can be used for all three channels
    gray = gray[:, :, np.newaxis]

    # At -100 use only gray; at 0 keep the color; above 0 strengthen the color
    factor = 1 + amount / 100
    adjusted = gray + (pixels - gray) * factor

    # Keep any strengthened color values within the valid RGB range
    result = _to_image(adjusted)
    return result


def adjust_colors(image, brightness=0, contrast=0, saturation=0):
    # Apply the tools in a fixed order so the UI gets a repeatable result
    result = adjust_brightness(image, brightness)
    result = adjust_contrast(result, contrast)
    result = adjust_saturation(result, saturation)
    return result
