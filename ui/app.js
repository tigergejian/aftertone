const $ = (id) => document.getElementById(id);
const defaults = {
  crop: null,
  rotation: 0,
  flip_horizontal: false,
  flip_vertical: false,
  scale: 100,
  brightness: 0,
  contrast: 0,
  saturation: 0,
  blur: 0,
  sharpen: 0,
  denoise: 0,
  color_strength: 0,
  contrast_strength: 0,
};
const photos = [];
let selectedId = null;
let cropMode = false;
let comparing = false;
let comparedReferenceId = null;
let sidebarCollapsed = false;
let nativeSaveAvailable = false;
let pendingRender = false;
let rendering = false;
let revision = 0;
let renderTimer;
let toastTimer;

const current = () => photos.find((photo) => photo.id === selectedId);
const copy = (value) => structuredClone(value);
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

function renderStatus(message) {
  // Keep preview progress accessible without adding a text row below the photo
  $("canvasStage").setAttribute("aria-label", message || "Image preview");
}

function notify(message) {
  clearTimeout(toastTimer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  toastTimer = setTimeout(() => {
    $("toast").hidden = true;
  }, 6000);
}

async function request(path, payload, asImage = false) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(
      error.error || "The image could not be processed. Please try again.",
    );
  }
  return asImage ? response : response.json();
}

function snapshot(photo) {
  return copy({
    edits: photo.edits,
    preset: photo.preset,
    refs: photo.refs,
    cropAspect: photo.cropAspect,
  });
}

function remember(photo = current()) {
  if (!photo) return;
  const next = snapshot(photo);
  if (JSON.stringify(next) === JSON.stringify(photo.history[photo.position]))
    return;
  photo.history = photo.history.slice(0, photo.position + 1);
  photo.history.push(next);
  if (photo.history.length > 80) photo.history.shift();
  photo.position = photo.history.length - 1;
  syncControls();
}

function moveHistory(direction) {
  const photo = current();
  if (!photo || photo.styleLoading) return;
  const position = photo.position + direction;
  if (position < 0 || position >= photo.history.length) return;
  photo.position = position;
  Object.assign(photo, copy(photo.history[position]));
  photo.styleRevision += 1;
  photo.styleLoading = false;
  cropMode = false;
  syncControls();
  drawReferences();
  updateView();
  queueRender();
}

function syncControls() {
  const photo = current();
  for (const input of document.querySelectorAll("[data-param], [data-value]")) {
    const key = input.dataset.param || input.dataset.value;
    if (!input.dataset.value || input !== document.activeElement) {
      input.value = photo ? photo.edits[key] : defaults[key];
    }
    const needsStyle = key === "color_strength" || key === "contrast_strength";
    input.disabled =
      !photo || (needsStyle && (!photo.preset || photo.styleLoading));
  }
  for (const id of [
    "cropToggle",
    "cropReset",
    "cropAspect",
    "rotateLeft",
    "rotateRight",
    "flipHorizontal",
    "flipVertical",
    "resetButton",
    "compareButton",
    "addReferences",
    "loadPreset",
    "exportFormat",
  ]) {
    $(id).disabled = !photo;
  }
  $("undoButton").disabled =
    !photo || photo.styleLoading || photo.position === 0;
  $("redoButton").disabled =
    !photo || photo.styleLoading || photo.position === photo.history.length - 1;
  $("saveButton").disabled = !photo || photo.exporting || photo.styleLoading;
  $("saveButton").textContent = photo?.exporting
    ? "Preparing image…"
    : "Save image";
  $("loadPreset").disabled = !photo || photo.styleLoading;
  $("savePreset").disabled = !photo?.preset || photo.styleLoading;
  $("addReferences").disabled =
    !photo || photo.refs.length >= 3 || photo.styleLoading;
  $("flipHorizontal").setAttribute(
    "aria-pressed",
    String(photo?.edits.flip_horizontal || false),
  );
  $("flipVertical").setAttribute(
    "aria-pressed",
    String(photo?.edits.flip_vertical || false),
  );
  $("compareButton").setAttribute("aria-pressed", String(comparing));
  $("cropToggle").setAttribute("aria-pressed", String(cropMode));
  $("cropToggle").textContent = cropMode ? "Finish crop" : "Crop on image";
  $("cropAspect").value = photo?.cropAspect || "free";
  $("referenceCount").textContent = `${photo?.refs.length || 0} / 3`;
  $("styleStatus").textContent = photo?.styleLoading
    ? "Learning from your references…"
    : photo?.preset
      ? "Look ready. Adjust color and tone below."
      : "Add up to three reference photos to create a look.";
  $("photoName").textContent = photo?.name || "Your workspace";
  $("photoDimensions").textContent = photo
    ? `${photo.outputWidth || photo.width} × ${photo.outputHeight || photo.height} px`
    : "";
  $("photoDimensions").hidden = !photo;
  $("openPhoto").hidden = !photo;
  const rect = photo?.edits.crop;
  $("cropInfo").textContent =
    rect && photo
      ? `${Math.round((rect[2] - rect[0]) * photo.width)} × ${Math.round((rect[3] - rect[1]) * photo.height)} px`
      : "Full image";
}

function drawReferences() {
  const strip = $("referenceStrip");
  const photo = current();
  strip.replaceChildren();
  for (let index = 0; index < 3; index += 1) {
    const reference = photo?.refs[index];
    if (!reference) {
      const slot = document.createElement("button");
      slot.className = "reference-slot is-empty";
      slot.type = "button";
      slot.textContent = "+ Add reference";
      slot.disabled = !photo || photo.styleLoading;
      slot.addEventListener("click", () => $("referenceInput").click());
      strip.append(slot);
      continue;
    }
    const card = document.createElement("div");
    card.className = "reference-item";
    const img = document.createElement("img");
    img.src = reference.url;
    img.alt = reference.name;
    const preview = document.createElement("button");
    preview.type = "button";
    preview.className = "reference-preview";
    preview.setAttribute("aria-label", `Compare with ${reference.name}`);
    preview.setAttribute(
      "aria-pressed",
      String(comparedReferenceId === reference.id),
    );
    preview.append(img);
    preview.addEventListener("click", () => {
      comparedReferenceId =
        comparedReferenceId === reference.id ? null : reference.id;
      comparing = false;
      cropMode = false;
      syncControls();
      drawReferences();
      updateView();
    });
    const label = document.createElement("span");
    label.className = "reference-label";
    label.textContent = reference.name;
    label.title = reference.name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "reference-remove";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remove reference ${index + 1}`);
    remove.disabled = photo.styleLoading;
    remove.addEventListener("click", () => {
      if (comparedReferenceId === reference.id) comparedReferenceId = null;
      photo.refs.splice(index, 1);
      drawReferences();
      updateView();
      learnStyle(photo);
    });
    card.append(preview, label, remove);
    strip.append(card);
  }
}

function selectPhoto(id) {
  selectedId = id;
  cropMode = false;
  comparing = false;
  comparedReferenceId = null;
  drawReferences();
  syncControls();
  updateView();
  queueRender();
}

function fitImage() {
  const img = $("previewImage");
  if (!img.naturalWidth || !current()) return;
  const stage = $("canvasStage");
  const width = Math.max(80, stage.clientWidth - 88);
  const height = Math.max(80, stage.clientHeight - 72);
  const scale = Math.min(width / img.naturalWidth, height / img.naturalHeight);
  $("imageFrame").style.width = `${Math.round(img.naturalWidth * scale)}px`;
  $("imageFrame").style.height = `${Math.round(img.naturalHeight * scale)}px`;
}

function updateView() {
  const photo = current();
  const reference = photo?.refs.find((item) => item.id === comparedReferenceId);
  if (!reference) comparedReferenceId = null;
  const sideBySide = Boolean(photo && !cropMode && (comparing || reference));
  $("emptyState").hidden = Boolean(photo);
  $("imageFrame").hidden = !photo || sideBySide;
  $("comparisonView").hidden = !sideBySide;
  $("cropOverlay").hidden = !photo || !cropMode;
  $("rotationHandle").hidden = !photo || cropMode || sideBySide;
  if (!photo) return;
  const edited = photo.previewUrl || photo.url;
  if (sideBySide) {
    // Keep the edited photo on the left when switching comparison sources
    $("compareLeftLabel").textContent = "Edited";
    $("compareRightLabel").textContent = comparing ? "Original" : "Reference";
    const left = edited;
    const right = comparing ? photo.url : reference.url;
    if ($("compareLeftImage").getAttribute("src") !== left)
      $("compareLeftImage").src = left;
    if ($("compareRightImage").getAttribute("src") !== right)
      $("compareRightImage").src = right;
    $("compareLeftImage").alt = `Edited ${photo.name}`;
    $("compareRightImage").alt = comparing
      ? `Original ${photo.name}`
      : `Reference ${reference.name}`;
  }
  const source = cropMode ? photo.url : edited;
  if ($("previewImage").getAttribute("src") !== source)
    $("previewImage").src = source;
  $("previewImage").alt = `${cropMode ? "Original" : "Edited"} ${photo.name}`;
  $("canvasStage").classList.toggle("is-cropping", cropMode);
  if (cropMode) paintCrop();
  fitImage();
}

function queueRender() {
  if (!current()) return;
  revision += 1;
  pendingRender = true;
  clearTimeout(renderTimer);
  renderStatus("Updating preview");
  renderTimer = setTimeout(renderLatest, 150);
}

async function renderLatest() {
  if (rendering || !pendingRender || !current()) return;
  rendering = true;
  pendingRender = false;
  const photo = current();
  const ticket = revision;
  try {
    const response = await request(
      "/api/render",
      {
        image_id: photo.id,
        edits: copy(photo.edits),
        preset: photo.preset,
      },
      true,
    );
    const blob = await response.blob();
    if (ticket !== revision || photo.id !== selectedId) return;
    const previous = photo.previewUrl;
    photo.previewUrl = URL.createObjectURL(blob);
    photo.outputWidth =
      Number(response.headers.get("X-Image-Width")) || photo.width;
    photo.outputHeight =
      Number(response.headers.get("X-Image-Height")) || photo.height;
    updateView();
    syncControls();
    if (previous) URL.revokeObjectURL(previous);
    renderStatus("Image preview");
  } catch (error) {
    if (ticket === revision) {
      renderStatus("Preview unavailable");
      notify(error.message);
    }
  } finally {
    rendering = false;
    if (pendingRender) renderLatest();
  }
}

function fileData(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
    reader.readAsDataURL(file);
  });
}

async function upload(file) {
  if (file.size > 40 * 1024 * 1024)
    throw new Error("Choose an image smaller than 40 MB.");
  return request("/api/images", {
    name: file.name,
    data: await fileData(file),
  });
}

async function addPhotos(files) {
  // The workspace now shows one photograph, without a separate thumbnail strip
  let firstId = null;
  for (const file of Array.from(files).slice(0, 1)) {
    try {
      renderStatus(`Opening ${file.name}`);
      const image = await upload(file);
      const photo = {
        ...image,
        edits: copy(defaults),
        preset: null,
        refs: [],
        history: [],
        position: 0,
        styleRevision: 0,
        styleLoading: false,
        cropAspect: "free",
      };
      photo.history.push(snapshot(photo));
      for (const previous of photos) {
        if (previous.previewUrl) URL.revokeObjectURL(previous.previewUrl);
      }
      photos.length = 0;
      photos.push(photo);
      firstId ||= photo.id;
    } catch (error) {
      notify(error.message);
    }
  }
  if (firstId) selectPhoto(firstId);
  else renderStatus(current() ? "Image preview" : "No photo selected");
}

async function addReferences(files) {
  const photo = current();
  if (!photo || photo.styleLoading) return;
  const room = 3 - photo.refs.length;
  if (files.length > room)
    notify("You can use up to three references. Extra files were not added.");
  photo.styleLoading = true;
  syncControls();
  for (const file of Array.from(files).slice(0, room)) {
    try {
      photo.refs.push(await upload(file));
    } catch (error) {
      notify(error.message);
    }
  }
  photo.styleLoading = false;
  drawReferences();
  await learnStyle(photo);
}

async function learnStyle(photo) {
  const ticket = ++photo.styleRevision;
  if (!photo.refs.length) {
    photo.preset = null;
    photo.edits.color_strength = 0;
    photo.edits.contrast_strength = 0;
    photo.styleLoading = false;
    remember(photo);
    syncControls();
    drawReferences();
    queueRender();
    return;
  }
  photo.styleLoading = true;
  syncControls();
  drawReferences();
  try {
    const data = await request("/api/style", {
      reference_ids: photo.refs.map((ref) => ref.id),
    });
    if (photo.styleRevision !== ticket) return;
    photo.preset = data.preset;
    remember(photo);
  } catch (error) {
    if (photo.styleRevision === ticket) {
      photo.preset = null;
      photo.edits.color_strength = 0;
      photo.edits.contrast_strength = 0;
      remember(photo);
      notify(error.message);
    }
  } finally {
    if (photo.styleRevision === ticket) photo.styleLoading = false;
    syncControls();
    drawReferences();
    queueRender();
  }
}

function setValue(key, value, commit = true) {
  const photo = current();
  if (!photo) return;
  photo.edits[key] = value;
  if (commit) remember(photo);
  syncControls();
  updateView();
  queueRender();
}

function paintCrop() {
  const rect = current()?.edits.crop || [0, 0, 1, 1];
  Object.assign($("cropBox").style, {
    left: `${rect[0] * 100}%`,
    top: `${rect[1] * 100}%`,
    width: `${(rect[2] - rect[0]) * 100}%`,
    height: `${(rect[3] - rect[1]) * 100}%`,
  });
}

function cropRatio() {
  const value = current().cropAspect;
  if (value === "free") return null;
  const [width, height] = value.split(":").map(Number);
  return width / height / (current().width / current().height);
}

function constrainAspect(rect, handle = "se") {
  const ratio = cropRatio();
  if (!ratio) return rect;
  let [left, top, right, bottom] = rect;
  let width = right - left;
  let height = bottom - top;
  if (handle === "n" || handle === "s") width = height * ratio;
  else height = width / ratio;
  const factor = Math.min(1, 1 / width, 1 / height);
  width *= factor;
  height *= factor;
  if (handle.includes("w")) left = right - width;
  else right = left + width;
  if (handle.includes("n")) top = bottom - height;
  else bottom = top + height;
  left = clamp(left, 0, 1 - width);
  top = clamp(top, 0, 1 - height);
  return [left, top, left + width, top + height];
}

let cropDrag = null;
$("cropOverlay").addEventListener("pointerdown", (event) => {
  if (!cropMode || !current()) return;
  event.preventDefault();
  const bounds = $("imageFrame").getBoundingClientRect();
  const x = clamp((event.clientX - bounds.left) / bounds.width, 0, 1);
  const y = clamp((event.clientY - bounds.top) / bounds.height, 0, 1);
  const handle =
    event.target.dataset.handle ||
    (event.target.closest("#cropBox") ? "move" : "new");
  cropDrag = {
    x,
    y,
    bounds,
    handle,
    rect: copy(current().edits.crop || [0, 0, 1, 1]),
  };
  event.currentTarget.setPointerCapture(event.pointerId);
});

$("cropOverlay").addEventListener("pointermove", (event) => {
  if (!cropDrag) return;
  const { x, y, bounds, handle, rect } = cropDrag;
  const dx = (event.clientX - bounds.left) / bounds.width - x;
  const dy = (event.clientY - bounds.top) / bounds.height - y;
  let [left, top, right, bottom] = rect;
  const minX = Math.max(1 / current().width, 0.01);
  const minY = Math.max(1 / current().height, 0.01);
  if (handle === "move") {
    const moveX = clamp(dx, -left, 1 - right);
    const moveY = clamp(dy, -top, 1 - bottom);
    left += moveX;
    right += moveX;
    top += moveY;
    bottom += moveY;
  } else if (handle === "new") {
    left = clamp(Math.min(x, x + dx), 0, 1 - minX);
    top = clamp(Math.min(y, y + dy), 0, 1 - minY);
    right = clamp(Math.max(x, x + dx), left + minX, 1);
    bottom = clamp(Math.max(y, y + dy), top + minY, 1);
  } else {
    if (handle.includes("w")) left = clamp(left + dx, 0, right - minX);
    if (handle.includes("e")) right = clamp(right + dx, left + minX, 1);
    if (handle.includes("n")) top = clamp(top + dy, 0, bottom - minY);
    if (handle.includes("s")) bottom = clamp(bottom + dy, top + minY, 1);
  }
  const next = [left, top, right, bottom];
  current().edits.crop =
    handle === "move" ? next : constrainAspect(next, handle);
  paintCrop();
  syncControls();
});

function finishCropDrag() {
  if (!cropDrag) return;
  cropDrag = null;
  remember();
  queueRender();
}
$("cropOverlay").addEventListener("pointerup", finishCropDrag);
$("cropOverlay").addEventListener("pointercancel", finishCropDrag);

let rotationDrag = null;
$("rotationHandle").addEventListener("pointerdown", (event) => {
  if (!current()) return;
  event.preventDefault();
  const rect = $("imageFrame").getBoundingClientRect();
  const center = {
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
  rotationDrag = {
    center,
    value: current().edits.rotation,
    angle: Math.atan2(event.clientY - center.y, event.clientX - center.x),
  };
  event.currentTarget.setPointerCapture(event.pointerId);
});
$("rotationHandle").addEventListener("pointermove", (event) => {
  if (!rotationDrag) return;
  const { center, value, angle } = rotationDrag;
  let delta =
    Math.atan2(event.clientY - center.y, event.clientX - center.x) - angle;
  delta = Math.atan2(Math.sin(delta), Math.cos(delta));
  setValue(
    "rotation",
    Math.round(clamp(value - (delta * 180) / Math.PI, -180, 180) * 10) / 10,
    false,
  );
});
function finishRotation() {
  if (!rotationDrag) return;
  rotationDrag = null;
  remember();
}
$("rotationHandle").addEventListener("pointerup", finishRotation);
$("rotationHandle").addEventListener("pointercancel", finishRotation);
$("rotationHandle").addEventListener("keydown", (event) => {
  if (!current() || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  setValue(
    "rotation",
    clamp(
      current().edits.rotation + (event.key === "ArrowLeft" ? 1 : -1),
      -180,
      180,
    ),
  );
});

function download(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

$("saveButton").addEventListener("click", async () => {
  const photo = current();
  if (!photo || photo.exporting) return;
  const format = $("exportFormat").value;
  const name = photo.name.replace(/\.[^.]+$/, "") + "-edited." + format;
  const payload = {
    image_id: photo.id,
    edits: copy(photo.edits),
    preset: photo.preset,
    format,
  };
  photo.exporting = true;
  syncControls();
  try {
    if (nativeSaveAvailable) {
      // macOS supplies the filename, location and overwrite confirmation
      const result = await request("/api/save-native", payload);
      if (result.saved) notify("Image saved.");
    } else if (typeof window.showSaveFilePicker === "function") {
      // Open the browser's system picker while this click still has user activation
      const mime = { png: "image/png", jpg: "image/jpeg", webp: "image/webp" }[
        format
      ];
      const handle = await window.showSaveFilePicker({
        suggestedName: name,
        types: [
          {
            description: format.toUpperCase() + " image",
            accept: { [mime]: ["." + format] },
          },
        ],
        excludeAcceptAllOption: true,
      });
      const response = await request("/api/export", payload, true);
      const writable = await handle.createWritable();
      try {
        await writable.write(await response.blob());
        await writable.close();
      } catch (error) {
        await writable.abort().catch(() => {});
        throw error;
      }
      notify("Image saved.");
    } else {
      throw new Error(
        "A system save dialog is unavailable. Please restart the local editor or use Chrome.",
      );
    }
  } catch (error) {
    if (error.name !== "AbortError") notify(error.message);
  } finally {
    photo.exporting = false;
    syncControls();
  }
});

$("savePreset").addEventListener("click", () => {
  const preset = current()?.preset;
  if (!preset) return;
  download(
    new Blob([JSON.stringify(preset, null, 2)], { type: "application/json" }),
    "my-look.json",
  );
});
$("loadPreset").addEventListener("click", () => $("presetInput").click());
$("presetInput").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  const photo = current();
  event.target.value = "";
  if (!file || !photo) return;
  try {
    const preset = JSON.parse(await file.text());
    // The backend validates the preset before it becomes part of this photo's edits
    await request(
      "/api/render",
      { image_id: photo.id, edits: photo.edits, preset },
      true,
    );
    photo.preset = preset;
    photo.refs = [];
    photo.styleRevision += 1;
    remember(photo);
    drawReferences();
    syncControls();
    queueRender();
  } catch (error) {
    notify(`Could not load this look. ${error.message}`);
  }
});

for (const id of ["emptyUpload", "openPhoto"]) {
  $(id).addEventListener("click", () => $("photoInput").click());
}
$("addReferences").addEventListener("click", () => $("referenceInput").click());
$("photoInput").addEventListener("change", (event) => {
  addPhotos(Array.from(event.target.files));
  event.target.value = "";
});
$("referenceInput").addEventListener("change", (event) => {
  addReferences(Array.from(event.target.files));
  event.target.value = "";
});

for (const input of document.querySelectorAll("[data-param]")) {
  input.addEventListener("input", () =>
    setValue(input.dataset.param, Number(input.value), false),
  );
  input.addEventListener("change", () => remember());
}
for (const input of document.querySelectorAll("[data-value]")) {
  input.addEventListener("change", () => {
    const slider = document.querySelector(
      `[data-param="${input.dataset.value}"]`,
    );
    let value = Number(input.value);
    if (!Number.isFinite(value)) {
      syncControls();
      return;
    }
    value = clamp(value, Number(slider.min), Number(slider.max));
    const step = Number(slider.step);
    value = Number((Math.round(value / step) * step).toFixed(1));
    input.value = value;
    setValue(input.dataset.value, value);
  });
}
$("undoButton").addEventListener("click", () => moveHistory(-1));
$("redoButton").addEventListener("click", () => moveHistory(1));
$("compareButton").addEventListener("click", () => {
  comparing = !comparing;
  comparedReferenceId = null;
  cropMode = false;
  syncControls();
  drawReferences();
  updateView();
});
$("resetButton").addEventListener("click", () => {
  if (!current()) return;
  current().edits = copy(defaults);
  current().cropAspect = "free";
  cropMode = false;
  comparing = false;
  comparedReferenceId = null;
  remember();
  syncControls();
  updateView();
  queueRender();
});
$("cropToggle").addEventListener("click", () => {
  cropMode = !cropMode;
  comparing = false;
  comparedReferenceId = null;
  syncControls();
  drawReferences();
  updateView();
  if (cropMode) renderStatus("Drag the crop edges or move the frame");
  else queueRender();
});
$("cropReset").addEventListener("click", () => {
  current().cropAspect = "free";
  setValue("crop", null);
});
$("cropAspect").addEventListener("change", () => {
  cropMode = true;
  comparing = false;
  comparedReferenceId = null;
  current().cropAspect = $("cropAspect").value;
  setValue("crop", constrainAspect(current().edits.crop || [0, 0, 1, 1]));
});
for (const [id, key] of [
  ["flipHorizontal", "flip_horizontal"],
  ["flipVertical", "flip_vertical"],
]) {
  $(id).addEventListener("click", () => setValue(key, !current().edits[key]));
}
for (const [id, amount] of [
  ["rotateLeft", 90],
  ["rotateRight", -90],
]) {
  $(id).addEventListener("click", () => {
    let angle = current().edits.rotation + amount;
    if (angle > 180) angle -= 360;
    if (angle < -180) angle += 360;
    setValue("rotation", angle);
  });
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    cropMode = false;
    comparing = false;
    comparedReferenceId = null;
    syncControls();
    drawReferences();
    updateView();
  }
  const typing = event.target.matches(
    "input:not([type=range]), textarea, [contenteditable=true]",
  );
  if (
    (event.metaKey || event.ctrlKey) &&
    event.key.toLowerCase() === "z" &&
    !typing
  ) {
    event.preventDefault();
    moveHistory(event.shiftKey ? 1 : -1);
  }
});
$("transformSection").addEventListener("toggle", () => {
  if (!$("transformSection").open && cropMode) {
    cropMode = false;
    syncControls();
    updateView();
  }
});
for (const [element, handler] of [
  [$("canvasStage"), addPhotos],
  [$("referenceStrip"), addReferences],
]) {
  element.addEventListener("dragover", (event) => {
    event.preventDefault();
    element.classList.add("drag-over");
  });
  element.addEventListener("dragleave", () =>
    element.classList.remove("drag-over"),
  );
  element.addEventListener("drop", (event) => {
    event.preventDefault();
    element.classList.remove("drag-over");
    handler(Array.from(event.dataTransfer.files));
  });
}
$("previewImage").addEventListener("load", fitImage);
new ResizeObserver(fitImage).observe($("canvasStage"));

$("closeComparison").addEventListener("click", () => {
  comparing = false;
  comparedReferenceId = null;
  syncControls();
  drawReferences();
  updateView();
});

$("sidebarToggle").addEventListener("click", () => {
  sidebarCollapsed = !sidebarCollapsed;
  document
    .querySelector(".editor-shell")
    .classList.toggle("sidebar-collapsed", sidebarCollapsed);
  $("sidebar").inert = sidebarCollapsed;
  $("sidebarToggle").setAttribute("aria-expanded", String(!sidebarCollapsed));
  $("sidebarToggle").setAttribute(
    "aria-label",
    sidebarCollapsed ? "Show editing panel" : "Hide editing panel",
  );
  $("sidebarToggle").title = sidebarCollapsed
    ? "Show editing panel"
    : "Hide editing panel";
  fitImage();
});

function drawWordmark() {
  // Draw the system font on a small grid, then enlarge its pixels without smoothing
  const canvas = $("wordmarkCanvas");
  const source = document.createElement("canvas");
  const context = source.getContext("2d");
  const font =
    '600 16px -apple-system, BlinkMacSystemFont, "Helvetica Neue", sans-serif';
  context.font = font;
  source.width = Math.ceil(context.measureText("Aftertone").width) + 4;
  source.height = 22;
  context.font = font;
  context.fillStyle = "#fff";
  context.fillText("Aftertone", 2, 17);
  const pixels = context.getImageData(0, 0, source.width, source.height);
  for (let index = 0; index < pixels.data.length; index += 4) {
    pixels.data[index] = 255;
    pixels.data[index + 1] = 255;
    pixels.data[index + 2] = 255;
    pixels.data[index + 3] = pixels.data[index + 3] >= 105 ? 255 : 0;
  }
  context.putImageData(pixels, 0, 0);
  canvas.width = source.width * 2;
  canvas.height = source.height * 2;
  const display = canvas.getContext("2d");
  display.imageSmoothingEnabled = false;
  display.drawImage(source, 0, 0, canvas.width, canvas.height);
  canvas.style.width = `${canvas.width}px`;
  canvas.style.height = `${canvas.height}px`;
  canvas.hidden = false;
  document.querySelector(".wordmark-text").hidden = true;
}

fetch("/api/health")
  .then((response) => response.json())
  .then((status) => {
    nativeSaveAvailable = Boolean(status.native_save_available);
  })
  .catch(() => {});
// Wait for the page fonts before drawing the pixel title
document.fonts.ready.then(drawWordmark);
syncControls();
drawReferences();
