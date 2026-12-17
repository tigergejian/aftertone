from argparse import ArgumentParser
from base64 import b64decode
from binascii import Error as Base64Error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Lock
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4
import json
import math
import mimetypes
import signal
import webbrowser

from PIL import Image, UnidentifiedImageError
from color_adjustments import adjust_colors
from detail import blur_image, denoise_median, sharpen_image
from geometry import crop_image, flip_horizontal, flip_vertical, resize_width, rotate_image, rotation_size
from image_io import load_image, save_image, SRGB_BYTES
from native_save import native_save_available, save_with_dialog
from style import apply_style, extract_style
from style_support import validate_style


PROJECT = Path(__file__).resolve().parent
PREVIEW_EDGE = 1400
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
MAX_BODY_BYTES = 56 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000


class RequestError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _png_bytes(image):
    # Encode a preview in memory without leaving output files in the project
    buffer = BytesIO()
    image.save(buffer, format="PNG", icc_profile=SRGB_BYTES)
    return buffer.getvalue()


def _preview(image):
    # Keep the original aspect ratio and use fewer pixels for live adjustments
    result = image.copy()
    result.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE), Image.Resampling.LANCZOS)
    return result


def _number(values, key, default, minimum, maximum):
    # Browser inputs still need checking before they reach the course algorithms
    value = values.get(key, default)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise RequestError(key + " must be a finite number.")
    if not minimum <= value <= maximum:
        raise RequestError(f"{key} must be between {minimum} and {maximum}.")
    return value


def validate_edits(values):
    # Fill in unchanged settings when a caller leaves a control out
    if not isinstance(values, dict):
        raise RequestError("Edits must contain named settings.")
    edits = {}
    ranges = {
        "rotation": (0, -180, 180),
        "scale": (100, 25, 200),
        "brightness": (0, -100, 100),
        "contrast": (0, -100, 100),
        "saturation": (0, -100, 100),
        "blur": (0, 0, 10),
        "sharpen": (0, 0, 100),
        "denoise": (0, 0, 100),
        "color_strength": (0, 0, 100),
        "contrast_strength": (0, 0, 100),
    }
    for key, limits in ranges.items():
        edits[key] = _number(values, key, *limits)
    if edits["blur"] != int(edits["blur"]):
        raise RequestError("Blur must be a whole number of passes.")
    edits["blur"] = int(edits["blur"])

    for key in ("flip_horizontal", "flip_vertical"):
        edits[key] = values.get(key, False)
        if type(edits[key]) is not bool:
            raise RequestError(key + " must be true or false.")

    # Crop edges are fractions of the original image, independent of preview size
    crop = values.get("crop")
    if crop is not None:
        if not isinstance(crop, list) or len(crop) != 4:
            raise RequestError("Crop needs left, top, right and bottom edges.")
        for value in crop:
            if type(value) not in (int, float) or not math.isfinite(value):
                raise RequestError("Crop edges must be finite numbers.")
        left, top, right, bottom = crop
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise RequestError("The crop rectangle must stay inside the photo.")
    edits["crop"] = crop
    return edits


def _crop_bounds(size, crop):
    # Round fractional edges to pixels while keeping at least one pixel per side
    width, height = size
    left = min(width - 1, round(crop[0] * width))
    top = min(height - 1, round(crop[1] * height))
    right = max(left + 1, min(width, round(crop[2] * width)))
    bottom = max(top + 1, min(height, round(crop[3] * height)))
    return left, top, right, bottom


def output_size(size, edits):
    # Use the same crop dimensions as the rotation algorithm
    width, height = size
    if edits["crop"] is not None:
        left, top, right, bottom = _crop_bounds(size, edits["crop"])
        width, height = right - left, bottom - top
    if edits["rotation"]:
        width, height = rotation_size((width, height), edits["rotation"])
    if edits["scale"] != 100:
        new_width = max(1, round(width * edits["scale"] / 100))
        height = max(1, round(height * (new_width / width)))
        width = new_width
    return width, height


def render_image(image, edits, preset=None):
    # Geometry always starts from the original image's coordinate system
    result = image.copy()
    if edits["crop"] is not None:
        edges = _crop_bounds(result.size, edits["crop"])
        result = crop_image(result, *edges)
    if edits["flip_horizontal"]:
        result = flip_horizontal(result)
    if edits["flip_vertical"]:
        result = flip_vertical(result)
    if edits["rotation"]:
        result = rotate_image(result, edits["rotation"])
    if edits["scale"] != 100:
        new_width = max(1, round(result.width * edits["scale"] / 100))
        result = resize_width(result, new_width)

    # Call the original course functions; zero settings leave the pixels alone
    if any(edits[key] for key in ("brightness", "contrast", "saturation")):
        result = adjust_colors(
            result,
            brightness=edits["brightness"],
            contrast=edits["contrast"],
            saturation=edits["saturation"],
        )
    if edits["blur"]:
        result = blur_image(result, passes=edits["blur"])
    if edits["sharpen"]:
        result = sharpen_image(result, strength=edits["sharpen"])
    if edits["denoise"]:
        result = denoise_median(result, strength=edits["denoise"])
    if preset is not None:
        result = apply_style(
            result,
            preset,
            color_strength=edits["color_strength"],
            contrast_strength=edits["contrast_strength"],
        )
    return result


class EditorServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        # Temporary session files disappear when this local server closes
        self.session = TemporaryDirectory(prefix="image-editor-")
        self.folder = Path(self.session.name)
        self.images = {}
        self.records_lock = Lock()
        self.image_work = BoundedSemaphore(1)
        try:
            super().__init__(address, EditorHandler)
        except Exception:
            self.session.cleanup()
            raise

    def server_close(self):
        super().server_close()
        self.session.cleanup()

    def record(self, image_id):
        with self.records_lock:
            record = self.images.get(image_id) if isinstance(image_id, str) else None
        if record is None:
            raise RequestError("This photo is no longer available. Import it again.", 404)
        return record


class EditorHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Keep terminal output focused on startup and real errors
        if len(args) > 1 and str(args[1]) not in ("200", "204"):
            super().log_message(format, *args)

    def _send(self, data, content_type, status=200, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (headers or {}).items():
            self.send_header(key, str(value))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(data, "application/json; charset=utf-8", status)

    def _read_json(self):
        # Only the local editor may send browser requests to this local service
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.hostname not in ("127.0.0.1", "localhost"):
                raise RequestError("Use the local editor page for this request.", 403)
            if parsed.port != self.server.server_port:
                raise RequestError("The editor and server must use the same port.", 403)
        if self.headers.get_content_type() != "application/json":
            raise RequestError("Send the request as JSON.", 415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise RequestError("The request length is invalid.") from error
        if not 0 < length <= MAX_BODY_BYTES:
            raise RequestError("Choose an image file smaller than 40 MB.", 413)
        try:
            value = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError) as error:
            raise RequestError("The request does not contain valid JSON.") from error
        if not isinstance(value, dict):
            raise RequestError("The request must contain named fields.")
        return value

    def do_GET(self):
        try:
            path = unquote(urlsplit(self.path).path)
            if path.startswith("/api/images/") and path.endswith("/preview"):
                image_id = path[len("/api/images/"):-len("/preview")]
                record = self.server.record(image_id)
                self._send(record["preview"].read_bytes(), "image/png")
                return
            if path == "/api/health":
                self._json({"ready": True, "native_save_available": native_save_available()})
                return

            # Only files inside ui/ are public; the Python sources stay private
            root = (PROJECT / "ui").resolve()
            relative = "index.html" if path == "/" else path.lstrip("/")
            target = (root / relative).resolve()
            if root not in target.parents or not target.is_file():
                raise RequestError("This page was not found.", 404)
            if any(part.startswith(".") for part in target.relative_to(root).parts):
                raise RequestError("This page was not found.", 404)
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(target.read_bytes(), content_type)
        except RequestError as error:
            self._json({"error": str(error)}, error.status)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        try:
            data = self._read_json()
            path = urlsplit(self.path).path
            with self.server.image_work:
                if path == "/api/images":
                    self._upload(data)
                elif path == "/api/style":
                    self._style(data)
                elif path in ("/api/render", "/api/export"):
                    self._render(data, export=path == "/api/export")
                elif path == "/api/save-native":
                    self._render(data, export=True, native_save=True)
                else:
                    raise RequestError("This operation was not found.", 404)
        except RequestError as error:
            self._json({"error": str(error)}, error.status)
        except (ValueError, TypeError, OSError, UnidentifiedImageError) as error:
            self._json({"error": str(error)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self._json({"error": "The photo could not be processed. Try a smaller image."}, 500)

    def _upload(self, data):
        encoded = data.get("data")
        name = data.get("name", "photo")
        if not isinstance(encoded, str) or not isinstance(name, str):
            raise RequestError("Choose a valid image file.")
        if encoded.startswith("data:"):
            if ";base64," not in encoded:
                raise RequestError("The uploaded image must use base64 encoding.")
            encoded = encoded.split(",", 1)[1]
        try:
            contents = b64decode(encoded, validate=True)
        except (Base64Error, ValueError) as error:
            raise RequestError("The uploaded image could not be decoded.") from error
        if not contents or len(contents) > MAX_UPLOAD_BYTES:
            raise RequestError("Choose an image file smaller than 40 MB.", 413)

        # Normalize orientation and color once, then retain a lossless session copy
        image_id = uuid4().hex
        upload_path = self.server.folder / (image_id + ".upload")
        upload_path.write_bytes(contents)
        try:
            with Image.open(upload_path) as source:
                if source.width * source.height > MAX_IMAGE_PIXELS:
                    raise RequestError("Choose a photo with at most 40 million pixels.")
            image = load_image(upload_path)
        finally:
            upload_path.unlink(missing_ok=True)
        original_path = self.server.folder / (image_id + ".png")
        preview_path = self.server.folder / (image_id + "-preview.png")
        save_image(image, original_path)
        preview_path.write_bytes(_png_bytes(_preview(image)))
        name = name.replace("\\", "/").rsplit("/", 1)[-1][:200] or "photo"
        record = {
            "path": original_path,
            "preview": preview_path,
            "name": name,
            "size": image.size,
        }
        with self.server.records_lock:
            self.server.images[image_id] = record
        self._json({
            "id": image_id,
            "name": name,
            "width": image.width,
            "height": image.height,
            "url": f"/api/images/{image_id}/preview",
        })

    def _style(self, data):
        reference_ids = data.get("reference_ids")
        if not isinstance(reference_ids, list) or not 1 <= len(reference_ids) <= 3:
            raise RequestError("Choose one to three reference photos.")
        records = [self.server.record(image_id) for image_id in reference_ids]

        # Read one original at a time, using the unchanged style algorithm
        references = (load_image(record["path"]) for record in records)
        preset = extract_style(references, name="Reference look")
        self._json({"preset": preset})

    def _render(self, data, export=False, native_save=False):
        record = self.server.record(data.get("image_id"))
        edits = validate_edits(data.get("edits", {}))
        preset = data.get("preset")
        if preset is not None:
            validate_style(preset)
        elif edits["color_strength"] or edits["contrast_strength"]:
            raise RequestError("Add reference photos or load a look before matching style.")

        full_size = output_size(record["size"], edits)
        if full_size[0] * full_size[1] > 80_000_000:
            raise RequestError("This output is too large. Reduce its scale or crop the photo.")
        source_path = record["path"] if export else record["preview"]
        image = load_image(source_path)
        result = render_image(image, edits, preset)
        headers = {"X-Image-Width": full_size[0], "X-Image-Height": full_size[1]}
        if not export:
            self._send(_png_bytes(_preview(result)), "image/png", headers=headers)
            return

        # Export from the full-resolution original, never from the screen preview
        file_format = data.get("format", "png")
        if file_format not in ("png", "jpg", "webp"):
            raise RequestError("Choose PNG, JPG or WebP for export.")
        output_path = self.server.folder / (uuid4().hex + "." + file_format)
        filename = Path(record["name"]).stem + "-edited." + file_format
        try:
            save_image(result, output_path)
            if native_save:
                # The macOS panel chooses the final name and folder after this click
                saved = save_with_dialog(output_path, filename, file_format)
                self._json(saved)
                return
            contents = output_path.read_bytes()
        finally:
            output_path.unlink(missing_ok=True)
        headers["Content-Disposition"] = (
            f"attachment; filename=edited.{file_format}; filename*=UTF-8''{quote(filename)}"
        )
        content_type = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
        self._send(contents, content_type[file_format], headers=headers)


def main():
    parser = ArgumentParser(description="Run the local Aftertone photo editor.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()
    server = EditorServer(("127.0.0.1", args.port))

    # Treat a stop signal like Ctrl+C so temporary photos are cleaned up
    def stop_server(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_server)
    url = f"http://127.0.0.1:{server.server_port}"
    print(f"Aftertone: {url}", flush=True)
    print("Keep this terminal open. Press Ctrl+C to stop.", flush=True)
    if args.open_browser:
        # Open the editor for the launcher, but keep serving if no browser is available
        try:
            opened = webbrowser.open(url)
            if not opened:
                print("Open the address above in your browser.", flush=True)
        except Exception:
            print("Open the address above in your browser.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
