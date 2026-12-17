from PIL import Image
import numpy as np
import math


def crop_image(image, left, top, right, bottom):
    width, height = image.size
    # Check if the crop rectangle is within the bounds of the image
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError("The crop rectangle must lie inside the image.")

    # Convert the image to a NumPy array and crop it
    pixels = np.array(image)
    cropped_pixels = pixels[top:bottom, left:right]
    result = Image.fromarray(cropped_pixels)
    return result


def flip_horizontal(image):
    pixels = np.array(image)
    flipped_pixels = pixels[:, ::-1]
    result = Image.fromarray(flipped_pixels)
    return result


def flip_vertical(image):
    pixels = np.array(image)
    flipped_pixels = pixels[::-1, :]
    result = Image.fromarray(flipped_pixels)
    return result


def rotate_right(image):
    # Read the pixels so we can rearrange their rows and columns
    pixels = np.array(image)

    # Turn one quarter clockwise; k=1 would turn anticlockwise
    rotated_pixels = np.rot90(pixels, k=-1)

    # Build a new image from the rotated pixels
    result = Image.fromarray(rotated_pixels)

    # Return the image so the calling program can save or edit it
    return result


def resize_width(image, new_width):
    # Ensure the new width is at least 1 pixel
    if new_width < 1:
        raise ValueError("The new width must be at least 1 pixel.")

    # Calculate the new height to maintain the aspect ratio
    width, height = image.size
    new_height = round(height * (new_width / width))

    # Ensure the new height is at least 1 pixel
    if new_height < 1:
        new_height = 1

    # Resize the image using bilinear interpolation
    result = image.resize(
        (new_width, new_height),
        resample=Image.Resampling.BILINEAR,
    )
    return result


def rotation_size(size, angle):
    # The output keeps the input's width-to-height ratio, apart from pixel rounding
    width, height = size
    if width < 1 or height < 1:
        raise ValueError("The image must contain pixels.")
    if not math.isfinite(angle):
        raise ValueError("The rotation angle must be finite.")

    # Absolute values give the same crop size for clockwise and anticlockwise turns
    radians = math.radians(angle % 360)
    cosine = abs(round(math.cos(radians), 15))
    sine = abs(round(math.sin(radians), 15))

    # A tilted rectangle reaches across both the width and height of the source
    width_limit = width / (width * cosine + height * sine)
    height_limit = height / (width * sine + height * cosine)
    scale = min(width_limit, height_limit)

    # Use the largest whole-pixel dimensions that fit inside those limits
    crop_width = max(1, math.floor(width * scale + 1e-9))
    crop_height = max(1, math.floor(height * scale + 1e-9))

    # Keep ratios such as 3:2 exact when this costs no more than one extra pixel
    divisor = math.gcd(width, height)
    ratio_width = width // divisor
    ratio_height = height // divisor
    count = min(crop_width // ratio_width, crop_height // ratio_height)
    exact_width = count * ratio_width
    exact_height = count * ratio_height
    if count > 0 and crop_width - exact_width <= 1 and crop_height - exact_height <= 1:
        crop_width = exact_width
        crop_height = exact_height

    return crop_width, crop_height


def rotate_image(image, angle):
    # Find the largest centered crop before sampling the rotated photo
    width, height = image.size
    crop_width, crop_height = rotation_size(image.size, angle)
    radians = math.radians(angle % 360)
    cosine = round(math.cos(radians), 15)
    sine = round(math.sin(radians), 15)

    # Map each output pixel back into the source; positive angles turn anticlockwise
    # Both centers stay aligned, so the crop removes equal space on opposite sides
    offset_x = width / 2 - cosine * crop_width / 2 + sine * crop_height / 2
    offset_y = height / 2 - sine * crop_width / 2 - cosine * crop_height / 2
    transform = (
        cosine, -sine, offset_x,
        sine, cosine, offset_y,
    )

    # Sample only the area inside the original photo, without creating a border
    result = image.transform(
        (crop_width, crop_height),
        Image.Transform.AFFINE,
        transform,
        resample=Image.Resampling.BILINEAR,
    )
    return result
