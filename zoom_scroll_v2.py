#!/usr/bin/env python3
"""
FIXED: Smart scrolling video with PROPER ZOOM.
Correct heading detection + proper zoom positioning.

Issues fixed:
- Heading x-position considered (GitHub content is left-aligned)
- Zoom centered on actual element, not just generic y
- GitHub UI elements filtered out
- Adaptive zoom based on element size
- Proper padding around zoom target
"""
import subprocess, sys, json, os, math
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright
import requests

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'
FPS = 30

def log(msg):
    print(f"  {msg}", flush=True)

async def get_page_with_elements(url: str):
    """
    Get full-page screenshot + detailed element positions.
    Returns (screenshot_path, page_height, scroll_px, elements)
    Each element has: {tag, text, x, y, width, height}
    """
    ss_path = MEDIA_DIR / 'source_page.png'
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        
        log(f"🌐 Loading...")
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        # Get MAIN CONTENT elements - focus on actual readable content
        elements = await page.evaluate('''() => {
            const items = [];
            
            // Get actual content area (skip header/nav)
            const mainContent = document.querySelector('main, article, .markdown-body, #readme, .readme, [role="main"], .container-lg');
            const contentTop = mainContent ? mainContent.getBoundingClientRect().top + window.scrollY : 300;
            
            // Only select HEADINGS (h1, h2, h3) - skip strong, code, etc
            document.querySelectorAll('h1, h2, h3').forEach(el => {
                const rect = el.getBoundingClientRect();
                const tag = el.tagName.toLowerCase();
                const text = el.textContent.trim().substring(0, 80);
                if (text.length < 2) return;
                if (rect.width < 40 || rect.height < 12) return;
                
                const y = Math.round(rect.top + window.scrollY);
                const x = Math.round(rect.left);
                
                // Skip GitHub sidebar content (x > 550 = right sidebar at 1080px)
                if (x > 550) return;
                
                // Skip content above the README
                if (y < contentTop - 50) return;
                
                items.push({
                    tag: tag,
                    text: text,
                    x: x,
                    y: y,
                    width: Math.round(rect.width),
                    height: Math.round(rect.height),
                });
            });
            
            // Sort by y position
            items.sort((a, b) => a.y - b.y);
            
            // Deduplicate: skip elements that overlap vertically
            const unique = [];
            let lastY = -400;  // bigger gap for headings
            for (const el of items) {
                if (Math.abs(el.y - lastY) < 300) continue;  // skip if less than 300px apart
                unique.push(el);
                lastY = el.y;
            }
            
            return unique;
        }''')
        
        log(f"🔍 Found {len(elements)} content sections")
        for e in elements[:8]:
            log(f"   <{e['tag']}> ({e['x']},{e['y']}) {e['width']}x{e['height']}: \"{e['text'][:50]}\"")
        if len(elements) > 8:
            log(f"   ... and {len(elements)-8} more")
        
        # Take full-page screenshot
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        
        if ss_path.exists():
            return ss_path, page_h, scroll_px, elements
        return None, 0, 0, []

def build_zoom_keyframes(elements: list, scroll_px: int) -> list:
    """
    Build keyframes with proper zoom positioning.
    
    For each element:
    1. Scroll to element position
    2. ZOOM: crop a region around the element with padding
    3. Hold for reading
    4. Zoom out and continue
    
    The zoom region is calculated to include:
    - The element itself (centered)
    - Padding around it for context
    - Scaled to fill 1080x1920
    """
    keyframes = []
    
    # Select zoom targets - spaced out enough
    targets = []
    min_gap = 400  # minimum px between zoom targets
    for el in elements:
        if targets and (el['y'] - targets[-1]['y']) < min_gap:
            continue
        # Skip tiny elements
        if el['height'] < 15 or el['width'] < 60:
            continue
        targets.append(el)
    
    # Limit to 6 targets max for reasonable video length
    if len(targets) > 6:
        step = len(targets) / 6
        targets = [targets[int(i * step)] for i in range(6)]
    
    log(f"🎯 Zoom targets: {len(targets)}")
    for t in targets:
        log(f"   y={t['y']} x={t['x']} <{t['tag']}> \"{t['text'][:45]}\"")
    
    if not targets:
        log("⚠️ No zoom targets found!")
        return []
    
    # START - hold at top
    keyframes.append({
        'type': 'hold', 'y': 0, 'zoom_box': None, 'frames': 30, 'label': 'start'
    })
    
    for i, el in enumerate(targets):
        # Calculate zoom box for this element
        # The box should contain the element + padding
        elem_w = el['width']
        elem_h = el['height']
        elem_x = el['x']
        elem_y = el['y']
        
        # Calculate zoom level so the ENTIRE heading fits in the crop
        # Rule: crop_w must be >= elem_w + generous padding
        # This ensures full heading text is never cut off
        
        min_crop_w = elem_w + 200  # heading + 100px padding each side
        max_zoom = 2.5             # maximum zoom level
        min_zoom = 1.3             # minimum zoom (shows more context)
        
        # Desired zoom = page_width / min_crop_w
        desired_zoom = 1080 / min_crop_w
        
        # Clamp to [min_zoom, max_zoom]
        zoom_level = min(max(desired_zoom, min_zoom), max_zoom)
        # Round to nearest 0.25 for cleaner crop dimensions
        zoom_level = round(zoom_level * 4) / 4
        
        crop_w = int(1080 / zoom_level)
        crop_h = int(1920 / zoom_level)
        
        # Horizontal positioning: ensure heading is FULLY visible
        # Element spans from elem_x to elem_x + elem_w
        # Crop spans from crop_x to crop_x + crop_w
        
        # Center crop on element's center, but ensure element fits
        crop_center_x = elem_x + elem_w // 2
        crop_x = max(0, min(crop_center_x - crop_w // 2, 1080 - crop_w))
        
        # BUT: make sure element left edge is not cut off
        if crop_x > elem_x:
            crop_x = max(0, elem_x - 30)  # show element with 30px left padding
        # AND: make sure element right edge is not cut off
        if crop_x + crop_w < elem_x + elem_w:
            crop_x = max(0, elem_x + elem_w - crop_w + 30)  # 30px right padding
        
        # Vertical positioning: heading in upper portion so content below is visible
        crop_y = max(0, min(elem_y - int(crop_h * 0.2), scroll_px + 1920 - crop_h))
        
        log(f"   Zoom {zoom_level:.1f}x: box({crop_x},{crop_y},{crop_w}x{crop_h}) for '{el['text'][:30]}'")
        
        # Approach: scroll to element area
        scroll_target = max(0, elem_y - 300)  # scroll so element is in upper part
        
        # Skip approach if already close
        if i == 0:
            keyframes.append({
                'type': 'scroll', 'y': scroll_target, 'zoom_box': None, 'frames': 12, 'label': f'approach_{i}'
            })
        else:
            keyframes.append({
                'type': 'scroll', 'y': scroll_target, 'zoom_box': None, 'frames': 15, 'label': f'approach_{i}'
            })
        
        # ZOOM IN
        keyframes.append({
            'type': 'zoom_in', 'y': scroll_target, 'zoom_box': (crop_x, crop_y, crop_w, crop_h),
            'frames': 12, 'label': f'zoomin_{i}'
        })
        
        # HOLD zoomed for reading
        keyframes.append({
            'type': 'hold', 'y': scroll_target, 'zoom_box': (crop_x, crop_y, crop_w, crop_h),
            'frames': 40, 'label': f'read_{i}'  # 1.3 seconds
        })
        
        # ZOOM OUT
        keyframes.append({
            'type': 'zoom_out', 'y': scroll_target, 'zoom_box': None,
            'frames': 10, 'label': f'zoomout_{i}'
        })
        
        # Scroll past this section
        scroll_past = min(elem_y + elem_h + 300, scroll_px)
        keyframes.append({
            'type': 'scroll', 'y': scroll_past, 'zoom_box': None, 'frames': 12, 'label': f'past_{i}'
        })
    
    # END
    keyframes.append({
        'type': 'hold', 'y': scroll_px, 'zoom_box': None, 'frames': 20, 'label': 'end'
    })
    
    return keyframes

def interpolate_frames(keyframes: list, img_w: int, img_h: int, max_y: int) -> list:
    """
    Interpolate keyframes into per-frame states.
    Each state: {y, crop_box} where crop_box=(x, y, w, h)
    crop_box=None means full viewport crop (normal scroll)
    """
    if not keyframes:
        return []
    
    frames = []
    vp_w, vp_h = 1080, 1920
    
    def make_normal(y_scroll):
        """Normal scroll: crop viewport-sized window at y_scroll"""
        y = max(0, min(y_scroll, max_y))
        return {'crop': (0, y, vp_w, y + vp_h)}
    
    def make_zoom(y_scroll, box):
        """Zoom: use specific crop box"""
        if box is None:
            return make_normal(y_scroll)
        cx, cy, cw, ch = box
        cy = max(0, min(cy, max_y))
        return {'crop': (cx, cy, cx + cw, cy + ch)}
    
    # Process each keyframe
    for i, kf in enumerate(keyframes):
        kf_type = kf['type']
        
        if kf_type == 'hold':
            state = make_zoom(kf['y'], kf.get('zoom_box'))
            for _ in range(kf['frames']):
                frames.append(state.copy())
        
        elif kf_type in ('scroll', 'zoom_out'):
            # Transition from whatever state we're in to normal scroll
            target_state = make_normal(kf['y'])
            current_state = frames[-1] if frames else target_state
            
            for t in range(1, kf['frames'] + 1):
                progress = t / kf['frames']
                eased = progress  # linear for scroll
                
                # Interpolate crop boxes
                c_curr = current_state['crop']
                c_targ = target_state['crop']
                
                new_y = int(c_curr[1] + (c_targ[1] - c_curr[1]) * eased)
                new_x = int(c_curr[0] + (c_targ[0] - c_curr[0]) * eased)
                new_w = int(c_curr[2] - c_curr[0] + (c_targ[2] - c_curr[0] - (c_curr[2] - c_curr[0])) * eased)
                new_h = int(c_curr[3] - c_curr[1] + (c_targ[3] - c_curr[1] - (c_curr[3] - c_curr[1])) * eased)
                
                # Actually simpler: just interpolate x,y,w,h independently
                nx = int(c_curr[0] + (c_targ[0] - c_curr[0]) * eased)
                ny = int(c_curr[1] + (c_targ[1] - c_curr[1]) * eased)
                nw = int((c_curr[2] - c_curr[0]) + ((c_targ[2] - c_targ[0]) - (c_curr[2] - c_curr[0])) * eased)
                nh = int((c_curr[3] - c_curr[1]) + ((c_targ[3] - c_targ[1]) - (c_curr[3] - c_curr[1])) * eased)
                
                frames.append({'crop': (nx, ny, nx + nw, ny + nh)})
        
        elif kf_type == 'zoom_in':
            target_box = kf.get('zoom_box')
            if target_box is None:
                target_state = make_normal(kf['y'])
            else:
                cx, cy, cw, ch = target_box
                target_state = {'crop': (cx, cy, cx + cw, cy + ch)}
            
            current_state = frames[-1] if frames else target_state
            c_curr = current_state['crop']
            c_targ = target_state['crop']
            
            for t in range(1, kf['frames'] + 1):
                progress = t / kf['frames']
                eased = progress * progress * (3 - 2 * progress)  # smoothstep
                
                nx = int(c_curr[0] + (c_targ[0] - c_curr[0]) * eased)
                ny = int(c_curr[1] + (c_targ[1] - c_curr[1]) * eased)
                nw = int((c_curr[2] - c_curr[0]) + ((c_targ[2] - c_targ[0]) - (c_curr[2] - c_curr[0])) * eased)
                nh = int((c_curr[3] - c_curr[1]) + ((c_targ[3] - c_targ[1]) - (c_curr[3] - c_curr[1])) * eased)
                
                frames.append({'crop': (nx, ny, nx + nw, ny + nh)})
    
    return frames

def render_frame_v2(full_img: Image.Image, crop_box: tuple, output_size=(1080, 1920)) -> Image.Image:
    """
    Render a frame by cropping from the full-page image.
    crop_box: (x1, y1, x2, y2) or (left, top, right, bottom)
    If crop area is smaller than output, scale up (zoom).
    If crop area is same as output, no zoom.
    """
    left, top, right, bottom = crop_box
    ow, oh = output_size
    
    # Clamp to image bounds
    left = max(0, left)
    top = max(0, top)
    right = min(full_img.width, right)
    bottom = min(full_img.height, bottom)
    
    # Crop
    cropped = full_img.crop((left, top, right, bottom))
    cw = right - left
    ch = bottom - top
    
    # Scale to output size
    if cw != ow or ch != oh:
        cropped = cropped.resize((ow, oh), Image.LANCZOS)
    
    return cropped

def render_video(screenshot_path: Path, output_path: Path, frame_states: list):
    """Render all frames and stitch into video."""
    total = len(frame_states)
    log(f"\n🎬 Rendering {total} frames ({total/FPS:.0f}s)...")
    
    frames_dir = MEDIA_DIR / 'zoom_v2_frames'
    frames_dir.mkdir(parents=True, exist_ok=True)
    for f in frames_dir.glob("frame_*.jpg"):
        f.unlink()
    
    img = Image.open(screenshot_path)
    log(f"   Source: {img.size[0]}x{img.size[1]}")
    
    batch_size = 50
    with open(frames_dir / 'concat.txt', 'w') as concat:
        for batch_start in range(0, total, batch_size):
            batch_end = min(batch_start + batch_size, total)
            
            for i in range(batch_start, batch_end):
                crop_box = frame_states[i]['crop']
                frame = render_frame_v2(img, crop_box)
                
                fp = frames_dir / f'frame_{i:06d}.jpg'
                frame.save(fp, 'JPEG', quality=88)
                
                concat.write(f"file '{fp.resolve()}'\n")
                concat.write(f"duration {1/FPS:.4f}\n")
            
            log(f"   Frames {batch_start}-{batch_end-1}/{total}")
        
        concat.write(f"file '{(frames_dir / f'frame_{total-1:06d}.jpg').resolve()}'\n")
    
    log(f"   Stitching with FFmpeg...")
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat', '-safe', '0',
        '-i', str(frames_dir / 'concat.txt'),
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '18',
        '-pix_fmt', 'yuv420p',
        '-r', str(FPS),
        str(output_path),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log(f"❌ FFmpeg: {r.stderr[-200:]}")
        return None
    
    if output_path.exists():
        size_mb = output_path.stat().st_size / 1024 / 1024
        log(f"✅ Video: {size_mb:.1f}MB")
        for f in frames_dir.glob("frame_*.jpg"):
            f.unlink()
        return output_path
    return None

def analyze_video(path: Path) -> dict:
    r = subprocess.run(['ffprobe', '-v', 'quiet', '-print_format', 'json',
        '-show_format', '-show_streams', str(path)], capture_output=True, text=True, timeout=5)
    try:
        d = json.loads(r.stdout)
        info = {}
        for s in d.get('streams', []):
            if s['codec_type'] == 'video':
                info['resolution'] = f"{s['width']}x{s['height']}"
                num, den = s.get('r_frame_rate', '30/1').split('/')
                info['fps'] = float(num) / float(den)
        fmt = d.get('format', {})
        info['duration'] = float(fmt.get('duration', 0))
        info['size_mb'] = int(fmt.get('size', 0)) / 1024 / 1024
        return info
    except:
        return {}

def extract_frames_for_debug(video_path: Path, num_frames=6):
    """Extract frames from video for debugging zoom positions."""
    out_dir = MEDIA_DIR / 'debug_frames'
    out_dir.mkdir(exist_ok=True)
    
    for i in range(num_frames):
        ts = i * 10  # every 10 seconds
        out = out_dir / f'debug_{ts}s.jpg'
        subprocess.run([
            FFMPEG, '-y', '-i', str(video_path),
            '-vf', f'select=gte(t\\,{ts})', '-frames:v', '1',
            str(out),
        ], capture_output=True, timeout=10)
        if out.exists():
            log(f"   Debug frame at {ts}s: {out} ({out.stat().st_size//1024}KB)")

if __name__ == '__main__':
    log("📡 Finding content-rich article...\n")
    
    # Use a known content-rich page for testing
    test_urls = [
        "https://github.com/karpathy/LLM101n",
        "https://github.com/raiyanyahya/recall",
        "https://github.com/trending",
    ]
    
    # Pick the recall repo (we know it's long)
    url = test_urls[1]
    title = "Recall - local project memory for Claude Code"
    
    log(f"📰 {title}")
    log(f"🔗 {url}")
    
    # 1. Get page with element positions
    screenshot, page_h, scroll_px, elements = asyncio.run(get_page_with_elements(url))
    
    if not screenshot or not elements:
        log("❌ No elements found")
        sys.exit(1)
    
    # 2. Build zoom keyframes
    keyframes = build_zoom_keyframes(elements, scroll_px)
    
    if not keyframes:
        log("❌ No zoom keyframes generated")
        sys.exit(1)
    
    # 3. Interpolate to per-frame states
    img = Image.open(screenshot)
    max_y = max(0, img.height - 1920)
    frame_states = interpolate_frames(keyframes, img.width, img.height, max_y)
    img.close()
    
    log(f"🎞 Total: {len(frame_states)} frames ({len(frame_states)/FPS:.0f}s)")
    
    if len(frame_states) < 60:
        log("❌ Too few frames")
        sys.exit(1)
    
    # 4. Render video
    base = MEDIA_DIR / 'zoom_v2_base.mp4'
    result = render_video(screenshot, base, frame_states)
    
    if not result:
        log("❌ Render failed")
        sys.exit(1)
    
    # 5. Analyze
    info = analyze_video(result)
    if info:
        log(f"\n{'='*45}")
        log(f"✅ ZOOM VIDEO V2 READY!")
        log(f"{'='*45}")
        log(f"📐 Resolution: {info.get('resolution', '?')}")
        log(f"⏱ Duration: {info.get('duration', 0):.1f}s")
        log(f"💾 Size: {info.get('size_mb', 0):.1f}MB")
        log(f"🎞 FPS: {info.get('fps', 30)}")
    
    # 6. Extract debug frames to verify zoom
    log(f"\n🔍 Extracting debug frames for verification...")
    extract_frames_for_debug(result, num_frames=min(8, int(info.get('duration', 60) / 8)))
    
    print(f"\n  MEDIA:{result}")
