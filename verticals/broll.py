"""Gemini Imagen b-roll generation + Ken Burns animation.

Now with browser-based real image search as the primary source.
Falls back to Gemini Imagen, then to solid-color frames.
"""

import base64
from pathlib import Path

import requests
from PIL import Image

from .config import VIDEO_WIDTH, VIDEO_HEIGHT, get_gemini_key, run_cmd
from .log import log
from .retry import with_retry


@with_retry(max_retries=3, base_delay=2.0)
def _generate_image_gemini(prompt: str, output_path: Path, api_key: str):
    """Generate image via Gemini Imagen 4.0 API (free tier compatible)."""
    # Try Imagen 4.0 Fast first (free tier available)
    url = (
        "https://generativelanguage.googleapis.com/v1beta"
        "/models/imagen-4.0-fast-generate-001:predict"
    )
    body = {
        "instances": [{"prompt": prompt}],
        "parameters": {
            "sampleCount": 1,
            "aspectRatio": "9:16",
        },
    }
    r = requests.post(
        url, json=body, timeout=90,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    if r.status_code != 200:
        # Fallback to Gemini 3.1 Flash Image (text-to-image via generateContent)
        fallback_url = (
            "https://generativelanguage.googleapis.com/v1beta"
            "/models/gemini-3.1-flash-image:generateContent"
        )
        fallback_body = {
            "contents": [{"parts": [{"text": f"Generate a 9:16 portrait image: {prompt}"}]}],
            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
        }
        r = requests.post(
            fallback_url, json=fallback_body, timeout=90,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        if r.status_code != 200:
            try:
                detail = r.json().get("error", {}).get("message", r.text[:200])
            except Exception:
                detail = r.text[:200]
            raise RuntimeError(f"Gemini API {r.status_code}: {detail}")

        data = r.json()
        for part in data.get("candidates", [{}])[0].get("content", {}).get("parts", []):
            if "inlineData" in part:
                img_b64 = part["inlineData"]["data"]
                output_path.write_bytes(base64.b64decode(img_b64))
                return
        raise RuntimeError("No image in Gemini response")

    data = r.json()
    # Imagen 4.0 returns predictions
    predictions = data.get("predictions", [])
    if predictions and "bytesBase64Encoded" in predictions[0]:
        img_b64 = predictions[0]["bytesBase64Encoded"]
        output_path.write_bytes(base64.b64decode(img_b64))
        return
    raise RuntimeError("No image in Imagen 4.0 response")


def _fallback_frame(i: int, out_dir: Path) -> Path:
    """Solid colour fallback frame if Gemini fails."""
    colors = [(20, 20, 60), (40, 10, 40), (10, 30, 50)]
    img = Image.new("RGB", (VIDEO_WIDTH, VIDEO_HEIGHT), colors[i % len(colors)])
    path = out_dir / f"broll_{i}.png"
    img.save(path)
    return path


def _resize_to_portrait(img: Image.Image) -> Image.Image:
    """Resize and crop an image to 9:16 portrait (1080x1920)."""
    img = img.convert("RGB")
    target_w, target_h = VIDEO_WIDTH, VIDEO_HEIGHT
    orig_w, orig_h = img.size
    scale = max(target_w / orig_w, target_h / orig_h)
    new_w, new_h = int(orig_w * scale), int(orig_h * scale)
    img = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    img = img.crop((left, top, left + target_w, top + target_h))
    return img


def generate_broll(prompts: list, out_dir: Path) -> list[Path]:
    """Generate 3 b-roll frames.

    Strategy:
      1. Try browser-based real image search (Bing Images via agent-browser)
      2. If browser fails and GEMINI_API_KEY is set, try Gemini Imagen
      3. If both fail, use solid-color fallback frames
    """
    frames = []
    browser_used = False

    # --- Stage 1: Browser-based real image search ---
    try:
        from .browser_images import search_images

        log("Searching for real images via browser...")
        browser_images = search_images(
            prompts[:3],
            out_dir=out_dir,
        )
        if browser_images:
            log(f"Got {len(browser_images)} real images from browser search")
            # Resize each to portrait
            for img_path in browser_images:
                try:
                    img = Image.open(img_path).convert("RGB")
                    img = _resize_to_portrait(img)
                    img.save(img_path)
                except Exception as e:
                    log(f"Failed to resize browser image {img_path}: {e}")
                    # Use as-is if resize fails
                    pass
            frames.extend(browser_images)
            browser_used = True
        else:
            log("Browser search returned no images")
    except ImportError:
        log("browser_images module not available")
    except Exception as e:
        log(f"Browser image search failed: {e}")

    # If browser gave us enough frames, we're done
    if len(frames) >= len(prompts[:3]):
        return frames[:3]

    # --- Stage 2: Gemini Imagen (if API key available) ---
    api_key = get_gemini_key()
    if api_key:
        remaining = len(prompts[:3]) - len(frames)
        for i, prompt in enumerate(prompts[:3]):
            if len(frames) > i:
                continue  # already have this frame
            out_path = out_dir / f"broll_{i}.png"
            log(f"Generating b-roll frame {i+1}/3 via Gemini Imagen...")

            try:
                _generate_image_gemini(prompt, out_path, api_key)
                # Resize/crop to 9:16 portrait
                img = Image.open(out_path).convert("RGB")
                img = _resize_to_portrait(img)
                img.save(out_path)
                frames.append(out_path)
            except Exception as e:
                log(f"Frame {i+1} Gemini failed: {e} — using fallback")
                frames.append(_fallback_frame(i, out_dir))
    else:
        # No API key — fill gaps with fallback
        if not browser_used:
            log(
                "GEMINI_API_KEY not set — using solid-color fallback frames. "
                "Get an AI Studio key at https://aistudio.google.com/apikey "
                "(must be an AI Studio key; Vertex AI / service-account credentials "
                "are rejected with a 403 'unregistered callers' error)."
            )
        for i in range(len(frames), min(3, max(len(prompts), 1))):
            frames.append(_fallback_frame(i, out_dir))

    return frames[:3]


def animate_frame(img_path: Path, out_path: Path, duration: float, effect: str = "zoom_in"):
    """Ken Burns animation on a single frame."""
    fps = 30
    frames = int(duration * fps)
    w, h = VIDEO_WIDTH, VIDEO_HEIGHT

    if effect == "zoom_in":
        vf = (
            f"scale={int(w * 1.12)}:{int(h * 1.12)},"
            f"zoompan=z='1.12-0.12*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={w}x{h}:fps={fps}"
        )
    elif effect == "pan_right":
        vf = (
            f"scale={int(w * 1.15)}:{int(h * 1.15)},"
            f"zoompan=z=1.15:x='0.15*iw*on/{frames}':y='ih*0.075'"
            f":d={frames}:s={w}x{h}:fps={fps}"
        )
    else:  # zoom_out
        vf = (
            f"scale={int(w * 1.12)}:{int(h * 1.12)},"
            f"zoompan=z='1.0+0.12*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={w}x{h}:fps={fps}"
        )

    run_cmd([
        "ffmpeg", "-loop", "1", "-i", str(img_path),
        "-vf", vf, "-t", str(duration), "-r", str(fps),
        "-pix_fmt", "yuv420p", str(out_path), "-y", "-loglevel", "quiet",
    ])
