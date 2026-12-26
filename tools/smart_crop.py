#!/usr/bin/env python3
"""Smart 9:16 crop + text safe zones (pure stdlib, no media access).

Smart crop: given a source size and where the subject is (normalised
centre or bounding box, e.g. from clip analysis / a face or motion
tracker), compute the cover-crop window that keeps the subject in frame
instead of blindly centre-cropping it out. Output uses the plan fields
tools/export_ffmpeg.py already understands -- scaled ``width``/``height``
plus ``left``/``top`` offsets inside the 1080x1920 canvas -- so a plan
carrying these fields renders the smart crop with no exporter change.
This module does geometry only; it does not detect subjects. Without a
subject hint it returns the centre crop and says so (``subject_used``
False), never claiming tracking it did not do.

Safe zones: Reels/TikTok UI covers the top (title/search), bottom
(caption, audio, CTA) and right edge (action rail). ``safe_zone()``
returns the conservative rectangle text must stay inside, and
``place_overlay()`` clamps a text box into it or refuses if the box
cannot fit -- text is never silently placed under platform UI.
"""
CANVAS_W, CANVAS_H = 1080, 1920

# Conservative platform-UI margins as fractions of the canvas.
SAFE_MARGINS = {"left": 0.06, "right": 0.14, "top": 0.10, "bottom": 0.22}


def _even(value):
    """Round to an even int >= 2 (H.264/yuv420p needs even dimensions)."""
    return max(2, int(round(value / 2.0)) * 2)


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def smart_crop(source_w, source_h, subject=None, canvas=(CANVAS_W, CANVAS_H)):
    """Cover-crop `source_w`x`source_h` into `canvas`, centred on subject.

    subject: None, {"x": 0..1, "y": 0..1} centre, or a bbox
    {"x": .., "y": .., "w": .., "h": ..} in normalised source coords.
    Returns plan-ready {width, height, left, top} (scaled size + offset,
    left/top <= 0) plus crop_x/crop_y in scaled pixels and honesty flags.
    Raises ValueError on impossible geometry or out-of-range subject.
    """
    source_w, source_h = float(source_w), float(source_h)
    canvas_w, canvas_h = int(canvas[0]), int(canvas[1])
    if source_w <= 0 or source_h <= 0 or canvas_w <= 0 or canvas_h <= 0:
        raise ValueError("source and canvas dimensions must be positive")
    scale = max(canvas_w / source_w, canvas_h / source_h)
    width, height = _even(source_w * scale), _even(source_h * scale)
    # Even-rounding must not shrink below the canvas (crop would fail).
    width, height = max(width, canvas_w), max(height, canvas_h)

    subject_used = subject is not None
    if subject_used:
        if not isinstance(subject, dict) or "x" not in subject or "y" not in subject:
            raise ValueError("subject must be {x, y} or {x, y, w, h} normalised")
        cx = float(subject["x"]) + float(subject.get("w", 0)) / 2.0
        cy = float(subject["y"]) + float(subject.get("h", 0)) / 2.0
        if not (0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0):
            raise ValueError("subject centre must be within the source frame")
    else:
        cx = cy = 0.5
    crop_x = int(round(_clamp(cx * width - canvas_w / 2.0, 0, width - canvas_w)))
    crop_y = int(round(_clamp(cy * height - canvas_h / 2.0, 0, height - canvas_h)))
    return {
        "width": width, "height": height,
        "left": -crop_x, "top": -crop_y,
        "crop_x": crop_x, "crop_y": crop_y,
        "canvas": [canvas_w, canvas_h],
        "subject_used": subject_used,
        # Subject centre in canvas pixels: proof it stayed in frame.
        "subject_canvas_xy": [round(cx * width - crop_x, 1),
                              round(cy * height - crop_y, 1)],
    }


def safe_zone(canvas=(CANVAS_W, CANVAS_H)):
    """{x, y, width, height} rectangle text must stay inside."""
    canvas_w, canvas_h = int(canvas[0]), int(canvas[1])
    if canvas_w <= 0 or canvas_h <= 0:
        raise ValueError("canvas dimensions must be positive")
    x = int(round(canvas_w * SAFE_MARGINS["left"]))
    y = int(round(canvas_h * SAFE_MARGINS["top"]))
    right = int(round(canvas_w * (1.0 - SAFE_MARGINS["right"])))
    bottom = int(round(canvas_h * (1.0 - SAFE_MARGINS["bottom"])))
    return {"x": x, "y": y, "width": right - x, "height": bottom - y,
            "right": right, "bottom": bottom, "canvas": [canvas_w, canvas_h]}


def overlay_inside_safe_zone(x, y, width, height, canvas=(CANVAS_W, CANVAS_H)):
    """True iff the box lies fully inside the safe zone."""
    zone = safe_zone(canvas)
    return (x >= zone["x"] and y >= zone["y"]
            and x + width <= zone["right"] and y + height <= zone["bottom"])


def place_overlay(width, height, position="bottom",
                  canvas=(CANVAS_W, CANVAS_H)):
    """Place a width x height text box inside the safe zone.

    position: "top" | "center" | "bottom" (horizontally centred in the
    zone). Returns {x, y, width, height, safe_zone}. Raises ValueError
    if the box cannot fit the zone -- shrink the text, don't bury it
    under the caption/action UI.
    """
    width, height = int(width), int(height)
    if width <= 0 or height <= 0:
        raise ValueError("overlay dimensions must be positive")
    if position not in ("top", "center", "bottom"):
        raise ValueError("position must be top, center or bottom")
    zone = safe_zone(canvas)
    if width > zone["width"] or height > zone["height"]:
        raise ValueError(
            "overlay %dx%d does not fit safe zone %dx%d; shrink the text"
            % (width, height, zone["width"], zone["height"]))
    x = zone["x"] + (zone["width"] - width) // 2
    if position == "top":
        y = zone["y"]
    elif position == "bottom":
        y = zone["bottom"] - height
    else:
        y = zone["y"] + (zone["height"] - height) // 2
    return {"x": x, "y": y, "width": width, "height": height,
            "position": position, "safe_zone": zone}
