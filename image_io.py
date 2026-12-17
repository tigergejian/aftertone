from io import BytesIO
from pathlib import Path
from PIL import Image, ImageCms, ImageOps


# Use the same sRGB color profile when reading and saving photos
# The profile describes how the stored RGB values should be displayed
SRGB_PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
SRGB_BYTES = SRGB_PROFILE.tobytes()


def load_image(path):
    # Expand ~ and turn a relative path into a complete file location
    path = Path(path).expanduser().resolve()

    # Open the first frame without changing the original file
    with Image.open(path) as original:
        # Apply the camera's orientation tag to the pixels themselves
        image = ImageOps.exif_transpose(original)
        profile_bytes = original.info.get("icc_profile")

        # Keep transparency separate while converting the colors
        alpha = None
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            alpha = rgba.getchannel("A")

        # Expand palette colors, but keep CMYK, Lab and gray channels for their ICC
        if image.mode in ("P", "PA"):
            rgba = image.convert("RGBA")
            colors = rgba.convert("RGB")
        elif image.mode == "LA":
            colors = image.getchannel("L")
        elif image.mode in ("CMYK", "LAB", "L"):
            colors = image.copy()
        else:
            colors = image.convert("RGB")

        # Convert from the file's color profile to the project's sRGB profile
        if profile_bytes:
            try:
                profile_data = BytesIO(profile_bytes)
                source_profile = ImageCms.ImageCmsProfile(profile_data)
                colors = ImageCms.profileToProfile(
                    colors,
                    source_profile,
                    SRGB_PROFILE,
                    outputMode="RGB",
                )
            except (ImageCms.PyCMSError, OSError, TypeError, ValueError) as error:
                raise ValueError(
                    "The ICC profile is invalid or incompatible with the image."
                ) from error
        else:
            # With no embedded profile, treat the converted RGB values as sRGB
            colors = colors.convert("RGB")

        # Place transparent areas over white after the colors have been converted
        if alpha is not None:
            foreground = colors.convert("RGBA")
            foreground.putalpha(alpha)
            background = Image.new("RGBA", colors.size, "white")
            combined = Image.alpha_composite(background, foreground)
            colors = combined.convert("RGB")

        # Keep only the sRGB profile, removing old camera and transparency tags
        colors.info.clear()
        colors.info["icc_profile"] = SRGB_BYTES

        # Return the RGB image at full resolution for the next algorithm
        return colors


def save_image(image, path):
    # Check the same nonempty RGB format used by the processing modules
    if not isinstance(image, Image.Image):
        raise TypeError("The input must be a Pillow image.")
    if image.mode != "RGB":
        raise ValueError("The input image must use RGB mode.")
    if image.width == 0 or image.height == 0:
        raise ValueError("The image must contain pixels.")

    # Use the filename extension to choose an output format
    path = Path(path).expanduser().resolve()
    formats = {
        ".png": "PNG",
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".webp": "WEBP",
    }
    extension = path.suffix.lower()
    if extension not in formats:
        raise ValueError("Use .png, .jpg, .jpeg or .webp for the output file.")
    file_format = formats[extension]

    # Remove old metadata from a copy, keeping the caller's image unchanged
    output = image.copy()
    output.info.clear()

    # Write the sRGB profile without changing the RGB values again
    options = {"icc_profile": SRGB_BYTES}

    # JPEG still loses some detail; PNG and lossless WebP preserve the pixels
    if file_format == "JPEG":
        options.update(quality=95, subsampling=0)
    elif file_format == "WEBP":
        options["lossless"] = True

    # Create the output folder if needed; an existing output file is replaced
    path.parent.mkdir(parents=True, exist_ok=True)
    output.save(path, format=file_format, **options)

    # Return the complete path so the calling program can locate the saved file
    return path
