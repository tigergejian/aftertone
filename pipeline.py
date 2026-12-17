from pathlib import Path
from PIL import Image
from image_io import load_image, save_image
from style import extract_style


def _check_image(image):
    # Each algorithm receives a nonempty RGB image from the previous step
    if not isinstance(image, Image.Image) or image.mode != "RGB":
        raise ValueError("Use a Pillow image in RGB mode.")
    if image.width == 0 or image.height == 0:
        raise ValueError("The image must contain pixels.")


def apply_steps(image, steps):
    # Check the input before passing it to any of the algorithms
    _check_image(image)

    # Start with a separate image so the original stays unchanged
    result = image.copy()

    # Each step contains one function and a dictionary of its parameter values
    for function, parameters in steps:
        if not callable(function) or not isinstance(parameters, dict):
            raise ValueError(
                "Each step must contain a function and a parameter dictionary."
            )

        # Pass the previous result to the next function
        # For example, **{"angle": 5} supplies the argument angle=5
        result = function(result, **parameters)
        _check_image(result)

    # An empty list of steps returns the unchanged copy
    return result


def process_file(input_path, output_path, steps):
    # Expand ~ and relative paths so both locations can be compared
    source = Path(input_path).expanduser().resolve()
    destination = Path(output_path).expanduser().resolve()

    # Keep the original photo by requiring a separate output file
    if source == destination:
        raise ValueError("Choose an output path different from the original photo.")

    # Two different paths can still refer to the same file
    if source.exists() and destination.exists() and source.samefile(destination):
        raise ValueError("The output path points to the original photo.")

    # Read once, apply the selected steps, then save the finished image
    image = load_image(source)
    result = apply_steps(image, steps)
    saved_path = save_image(result, destination)
    return saved_path


def extract_preset(reference_paths, name="My look"):
    # Load each reference only when extract_style needs it
    # This generator avoids keeping all the full-size photos in memory
    images = (load_image(path) for path in reference_paths)

    # Use the same color and tone calculations as the style module
    preset = extract_style(images, name=name)
    return preset
