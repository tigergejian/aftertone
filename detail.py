from PIL import Image
import numpy as np


def _read_pixels(image):
    # Work with three color channels, just like the other project modules
    if image.mode != "RGB":
        raise ValueError("The input image must use RGB mode.")
    # Use a new float array so fractions and negative differences are preserved
    pixels = np.array(image, dtype=np.float32)
    return pixels


def _to_image(pixels):
    # Limit the final values before converting them back to whole numbers
    clipped = np.clip(pixels, 0, 255)
    rounded = np.rint(clipped)
    encoded = rounded.astype(np.uint8)
    # Build a separate image; the calling program handles saving
    result = Image.fromarray(encoded)
    return result


def _gaussian_pixels(pixels):
    # Give the center and its closest neighbors more weight
    kernel = np.array([
        [1, 2, 1],
        [2, 4, 2],
        [1, 2, 1],
    ], dtype=np.float32)
    kernel = kernel / 16

    # Keep the output the same size as the input
    height = pixels.shape[0]
    width = pixels.shape[1]

    # Repeat the border pixels so even the corners have a full neighborhood
    padded = np.pad(pixels, ((1, 1), (1, 1), (0, 0)), mode="edge")
    result = np.zeros_like(pixels)

    # Add one weighted neighbor position at a time, for every output pixel
    for row in range(3):
        for col in range(3):
            neighbor = padded[row:row + height, col:col + width]
            weighted = kernel[row, col] * neighbor
            result = result + weighted
    return result


def blur_image(image, passes=1):
    # A pass means one complete application of the 3-by-3 blur
    if not isinstance(passes, int) or not 0 <= passes <= 10:
        raise ValueError("The number of blur passes must be an integer from 0 to 10.")

    working = _read_pixels(image)
    # Reuse the previous result to spread the blur over a wider neighborhood
    # Keep float values between passes instead of rounding after every pass
    for step in range(passes):
        working = _gaussian_pixels(working)
    result = _to_image(working)
    return result


def sharpen_image(image, strength=50):
    # A zero setting returns the original pixels; 100 adds twice the detail
    if not 0 <= strength <= 100:
        raise ValueError("The sharpening strength must be between 0 and 100.")
    pixels = _read_pixels(image)

    # The blurred image describes the nearby average around each pixel
    blurred = _gaussian_pixels(pixels)

    # Keep the signed difference: bright details are positive, dark ones negative
    detail = pixels - blurred
    factor = strength / 50

    # Add more of the difference to strengthen local changes
    sharpened = pixels + factor * detail
    result = _to_image(sharpened)
    return result


def _median_pixels(pixels):
    # Repeat the border pixels, using the same boundary rule as the blur
    height = pixels.shape[0]
    width = pixels.shape[1]
    padded = np.pad(pixels, ((1, 1), (1, 1), (0, 0)), mode="edge")
    result = np.zeros_like(pixels)

    # Process one color channel at a time to keep the temporary arrays smaller
    for channel in range(3):
        neighbors = []

        # Collect the nine neighbor positions for this channel
        for row in range(3):
            for col in range(3):
                neighbor = padded[row:row + height, col:col + width, channel]
                neighbors.append(neighbor)

        # Stack nine layers; each location now has nine values to compare
        layers = np.stack(neighbors, axis=0)

        # Take the middle value across the nine layers at each output location
        result[:, :, channel] = np.median(layers, axis=0)

    return result


def denoise_median(image, strength=100):
    # The strength controls how much of the median-filtered result we use
    if not 0 <= strength <= 100:
        raise ValueError("The denoising strength must be between 0 and 100.")

    pixels = _read_pixels(image)
    filtered = _median_pixels(pixels)

    # At 0 keep the original; at 100 use only the filtered pixels
    alpha = strength / 100
    mixed = (1 - alpha) * pixels + alpha * filtered

    result = _to_image(mixed)
    return result
