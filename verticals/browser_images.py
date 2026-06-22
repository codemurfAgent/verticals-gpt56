"""Browser-based real image search for b-roll.

Uses agent-browser (headless browser CLI) to search Bing Images,
extract image URLs, verify they load correctly, and download them.
Falls back gracefully if the browser or search fails.
"""

import re
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path

import requests

from .config import run_cmd
from .log import log, get_logger

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
BROWSER_FRAMES_DIR = Path.home() / ".verticals" / "media" / "browser_frames"

# Minimum dimension (one side must be >= this)
MIN_DIMENSION = 720

# Timeouts
SEARCH_TIMEOUT = 30  # max seconds per image search
DOWNLOAD_TIMEOUT = 15
VERIFY_TIMEOUT = 10

# User agent for image verification requests
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _agent_browser_available() -> bool:
    """Check whether agent-browser CLI is installed and reachable."""
    return shutil.which("agent-browser") is not None


def _run_agent_browser(args: list[str], timeout: int = 30) -> str:
    """Run an agent-browser command and return stdout.

    Raises RuntimeError on non-zero exit.
    """
    cmd = ["agent-browser"] + args
    logger = get_logger()
    logger.debug("Running: %s", " ".join(cmd))
    r = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if r.returncode != 0:
        err = r.stderr.strip() or r.stdout.strip()[:200]
        raise RuntimeError(f"agent-browser failed: {err}")
    return r.stdout.strip()


def _extract_media_url(href: str) -> str | None:
    """Extract the real image URL from a Bing detail link's mediaurl param."""
    parsed = urllib.parse.urlparse(href)
    params = urllib.parse.parse_qs(parsed.query)
    mediaurls = params.get("mediaurl")
    if mediaurls:
        return urllib.parse.unquote(mediaurls[0])
    return None


def _is_valid_image_url(url: str) -> bool:
    """Quick check — reject data URLs, empty, or malformed."""
    if not url or not isinstance(url, str):
        return False
    if url.startswith("data:"):
        return False
    if not url.startswith("http://") and not url.startswith("https://"):
        return False
    # Reject known non-image domains
    bad_domains = [
        "google.com/sorry", "bing.com/sorry", "captcha",
        "google.com/404", "pixel.quantserve",
    ]
    url_lower = url.lower()
    for bad in bad_domains:
        if bad in url_lower:
            return False
    return True


def _verify_image_url(url: str) -> tuple[bool, int, int]:
    """Verify an image URL serves a real image.

    Returns (is_valid, width, height).
    Checks:
      - HTTP 200
      - Content-Type starts with image/
      - At least MIN_DIMENSION on one side
    """
    try:
        r = requests.get(
            url,
            stream=True,
            timeout=VERIFY_TIMEOUT,
            headers={"User-Agent": UA},
        )
        if r.status_code != 200:
            return False, 0, 0

        ct = r.headers.get("Content-Type", "")
        if not ct.startswith("image/"):
            return False, 0, 0

        # Check size from content-length header as a first pass
        content_length = r.headers.get("Content-Length")
        if content_length and int(content_length) < 1024:
            # Too small to be a real image
            return False, 0, 0

        # Try to get dimensions from the image data (download first chunk)
        try:
            from PIL import Image
            import io
            chunk = b""
            for chunk_iter in r.iter_content(chunk_size=65536):
                chunk += chunk_iter
                if len(chunk) >= 65536:
                    break
            if not chunk:
                return False, 0, 0
            img = Image.open(io.BytesIO(chunk))
            w, h = img.size
            if w >= MIN_DIMENSION or h >= MIN_DIMENSION:
                return True, w, h
            return False, w, h
        except Exception:
            # Can't parse dimensions — allow it if content-type looks right
            # and size seems reasonable
            return True, 0, 0

    except requests.RequestException:
        return False, 0, 0


def _download_image(url: str, output_path: Path) -> bool:
    """Download an image from url to output_path.

    Returns True on success.
    """
    try:
        r = requests.get(
            url,
            stream=True,
            timeout=DOWNLOAD_TIMEOUT,
            headers={"User-Agent": UA},
        )
        if r.status_code != 200:
            return False
        ct = r.headers.get("Content-Type", "")
        if not ct.startswith("image/"):
            return False

        # Write to file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

        # Verify the downloaded file
        if not output_path.exists() or output_path.stat().st_size < 1024:
            output_path.unlink(missing_ok=True)
            return False

        # Verify it's a valid image
        try:
            from PIL import Image
            img = Image.open(output_path)
            img.verify()
            # Re-open after verify (verify leaves file in bad state)
            img = Image.open(output_path)
            w, h = img.size
            if w < MIN_DIMENSION and h < MIN_DIMENSION:
                log(f"Image too small {w}x{h} — skipping")
                output_path.unlink(missing_ok=True)
                return False
        except Exception:
            output_path.unlink(missing_ok=True)
            return False

        return True

    except requests.RequestException:
        if output_path.exists():
            output_path.unlink(missing_ok=True)
        return False


# ---------------------------------------------------------------------------
# Bing Image Search
# ---------------------------------------------------------------------------

def _search_bing_images(prompt: str, max_images: int = 5) -> list[str]:
    """Search Bing Images for a prompt and return verified image URLs.

    Uses agent-browser to open Bing Image Search, extract image links,
    and verify they serve real images.

    Returns up to max_images valid image URLs.
    """
    logger = get_logger()
    logger.debug("Searching Bing Images for: %s", prompt)

    # URL-encode the query
    encoded_query = urllib.parse.quote(prompt)
    search_url = f"https://www.bing.com/images/search?q={encoded_query}&form=HDRSC2"

    # Open the search page
    try:
        _run_agent_browser(
            ["open", search_url],
            timeout=SEARCH_TIMEOUT,
        )
    except RuntimeError as e:
        logger.warning("Failed to open Bing: %s", e)
        return []

    # Wait for page to settle
    try:
        _run_agent_browser(["wait", "3000"], timeout=10)
    except RuntimeError:
        pass

    # Scroll down a bit to trigger lazy loading
    try:
        _run_agent_browser(["scroll", "down", "2000"], timeout=10)
        _run_agent_browser(["wait", "2000"], timeout=10)
    except RuntimeError:
        pass

    # Extract image URLs using JavaScript
    # Bing stores the actual image URL in the 'mediaurl' parameter of detail links
    js_code = """
    (function() {
        var links = document.querySelectorAll('a.iusc');
        var hrefs = [];
        var seen = new Set();
        for (var i = 0; i < links.length; i++) {
            var href = links[i].getAttribute('href');
            if (href && !seen.has(href)) {
                seen.add(href);
                hrefs.push(href);
            }
        }
        // Also try direct img tags with real URLs (non-data)
        var imgs = document.querySelectorAll('img.mimg');
        for (var j = 0; j < imgs.length; j++) {
            var src = imgs[j].getAttribute('src');
            if (src && src.indexOf('http') === 0 && !seen.has(src)) {
                seen.add(src);
                hrefs.push('img:' + src);
            }
        }
        return JSON.stringify(hrefs);
    })()
    """

    try:
        result = _run_agent_browser(
            ["eval", js_code],
            timeout=15,
        )
    except RuntimeError as e:
        logger.warning("Failed to extract image URLs: %s", e)
        return []

    # Parse the JSON result
    try:
        links = eval(result)  # result is a string representation of JSON array
        if isinstance(links, str):
            import json
            links = json.loads(links)
    except Exception:
        logger.warning("Failed to parse image URL list")
        return []

    if not links:
        logger.debug("No image links found")
        return []

    # Extract actual image URLs
    raw_urls = []
    for link in links:
        if link.startswith("img:"):
            # Direct image src
            url = link[4:]
            if _is_valid_image_url(url):
                raw_urls.append(url)
        else:
            # Bing detail link — extract mediaurl
            media_url = _extract_media_url(link)
            if media_url and _is_valid_image_url(media_url):
                raw_urls.append(media_url)

    logger.debug("Found %d raw image URLs", len(raw_urls))

    # Deduplicate while preserving order
    seen = set()
    unique_urls = []
    for url in raw_urls:
        if url not in seen:
            seen.add(url)
            unique_urls.append(url)

    # Verify each URL serves a real image (limited to max_images + some buffer)
    valid_urls = []
    for url in unique_urls[:max_images * 3]:
        is_valid, w, h = _verify_image_url(url)
        if is_valid:
            valid_urls.append(url)
            logger.debug("Verified: %s (%dx%d)", url[:80], w, h)
            if len(valid_urls) >= max_images:
                break
        else:
            logger.debug("Skipped invalid image: %s", url[:80])

    return valid_urls[:max_images]


# ---------------------------------------------------------------------------
# Main public API
# ---------------------------------------------------------------------------

def search_images(prompts: list[str], out_dir: Path | None = None) -> list[Path]:
    """Search for images matching each prompt and download them.

    Args:
        prompts: List of text descriptions to search for.
        out_dir: Directory to save images to. Defaults to BROWSER_FRAMES_DIR.

    Returns:
        List of paths to downloaded images. May be shorter than prompts
        if some searches fail. Returns empty list if agent-browser is
        not available.
    """
    if not _agent_browser_available():
        log("agent-browser not found — browser image search unavailable")
        return []

    if not out_dir:
        out_dir = BROWSER_FRAMES_DIR
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    downloaded = []

    for i, prompt in enumerate(prompts):
        log(f"Searching images for frame {i+1}/{len(prompts)}: {prompt[:60]}...")

        # Time budget per prompt
        deadline = time.monotonic() + SEARCH_TIMEOUT

        try:
            # Search Bing Images
            urls = _search_bing_images(prompt, max_images=3)
        except Exception as e:
            log(f"Image search failed for '{prompt[:40]}': {e}")
            # Close browser session and continue
            try:
                _run_agent_browser(["close", "--all"], timeout=5)
            except RuntimeError:
                pass
            continue

        if not urls:
            log(f"No valid images found for: {prompt[:40]}")
            continue

        # Try to download each URL until one succeeds
        success = False
        for j, url in enumerate(urls):
            if time.monotonic() > deadline:
                log(f"Time budget exceeded for frame {i+1}")
                break

            ext = _guess_extension(url)
            out_path = out_dir / f"browser_{i}_{j}{ext}"
            log(f"Downloading image {j+1}/{len(urls)}...")

            if _download_image(url, out_path):
                downloaded.append(out_path)
                success = True
                break
            else:
                log(f"Download failed for image {j+1}")

        if not success:
            log(f"All image downloads failed for: {prompt[:40]}")

    # Close the browser session
    try:
        _run_agent_browser(["close", "--all"], timeout=5)
    except RuntimeError:
        pass

    return downloaded


def _guess_extension(url: str) -> str:
    """Guess file extension from URL or Content-Type."""
    # Try from URL path
    path = urllib.parse.urlparse(url).path
    ext = Path(path).suffix.lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg"):
        return ext if ext != ".jpeg" else ".jpg"

    # Default
    return ".jpg"


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------

def cleanup():
    """Remove all downloaded browser frames."""
    if BROWSER_FRAMES_DIR.exists():
        import shutil
        shutil.rmtree(BROWSER_FRAMES_DIR)
        BROWSER_FRAMES_DIR.mkdir(parents=True, exist_ok=True)
        log("Cleaned up browser frames")
