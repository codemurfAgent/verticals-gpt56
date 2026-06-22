#!/usr/bin/env python3
"""
Smart scrolling video with ZOOM:
- Detects headings, code blocks, and key features from the page
- Smoothly scrolls through content
- ZOOMS IN on headings and important text so it's HUGE and readable
- Pauses to let viewer read
- ZOOMS OUT and continues scrolling
- Repeats for every section

Creates a cinematic "article reader" experience.
"""
import subprocess, sys, json, os, math
from pathlib import Path
from PIL import Image, ImageFilter
import asyncio
from playwright.async_api import async_playwright
import requests

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'
FPS = 30

def log(msg):
    print(f"  {msg}", flush=True)

async def get_page_content(url: str) -> tuple:
    """
    Get full-page screenshot AND extract heading positions.
    Returns (screenshot_path, page_height, scroll_px, headings)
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
        
        # Get page dimensions
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        # Extract heading positions (h1, h2, h3, strong, code blocks)
        headings = await page.evaluate('''() => {
            const elements = [];
            
            // Get all heading elements
            document.querySelectorAll('h1, h2, h3, h4, strong, b, code, pre').forEach(el => {
                const rect = el.getBoundingClientRect();
                const tag = el.tagName.toLowerCase();
                const text = el.textContent.trim().substring(0, 60);
                if (text.length < 3) return;
                
                // Skip tiny elements
                if (rect.width < 50 || rect.height < 10) return;
                
                elements.push({
                    tag: tag,
                    text: text,
                    y: Math.round(rect.top + window.scrollY),
                    height: Math.round(rect.height),
                    width: Math.round(rect.width),
                    is_pre: tag === 'pre',
                    is_code: tag === 'code',
                });
            });
            
            // Also find large text (potential section titles not in heading tags)
            document.querySelectorAll('p, li, td, th, div').forEach(el => {
                const rect = el.getBoundingClientRect();
                const text = el.textContent.trim().substring(0, 60);
                if (text.length < 5) return;
                
                const fontSize = parseFloat(window.getComputedStyle(el).fontSize) || 0;
                const fontWeight = window.getComputedStyle(el).fontWeight;
                
                // Large or bold text = potential section title
                if (fontSize >= 20 || parseInt(fontWeight) >= 600) {
                    elements.push({
                        tag: 'text-large',
                        text: text,
                        y: Math.round(rect.top + window.scrollY),
                        height: Math.round(rect.height),
                        width: Math.round(rect.width),
                        fontSize: fontSize,
                        fontWeight: fontWeight,
                    });
                }
            });
            
            // Sort by position on page
            elements.sort((a, b) => a.y - b.y);
            
            // Deduplicate nearby elements (same line)
            const deduped = [];
            let lastY = -100;
            for (const el of elements) {
                if (Math.abs(el.y - lastY) < 40) continue;
                deduped.push(el);
                lastY = el.y;
            }
            
            return deduped;
        }''')
        
        log(f"🔍 Found {len(headings)} content sections")
        if headings:
            for h in headings[:5]:
                log(f"   <{h['tag']}> at y={h['y']}: \"{h['text'][:50]}...\"")
            if len(headings) > 5:
                log(f"   ... and {len(headings)-5} more")
        
        # Take full-page screenshot
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        
        if ss_path.exists():
            return ss_path, page_h, scroll_px, headings
        return None, 0, 0, []

def build_keyframes(headings: list, scroll_px: int, page_height: int) -> list:
    """
    Build keyframes for zoom+scroll animation.
    Each keyframe: {y, zoom, hold_frames, label}
    
    Pattern:
    - Start at top (zoom=1.0)
    - Scroll to each heading (zoom=1.0)
    - ZOOM IN on heading (zoom=2.5-3.0)
    - Hold for reading
    - ZOOM OUT (zoom=1.0)
    - Continue to next heading
    - End at bottom
    """
    keyframes = []
    
    # Filter headings - only significant ones (not too close together)
    significant = []
    min_gap = 150  # px gap between zoom targets
    for h in headings:
        # Skip if too close to previous
        if significant and (h['y'] - significant[-1]['y']) < min_gap:
            continue
        # Only zoom on substantial elements
        if h['height'] >= 15 and h['width'] >= 80:
            significant.append(h)
    
    # Limit to avoid too-long videos (max 8 zoom targets)
    if len(significant) > 8:
        # Keep evenly spaced ones
        step = len(significant) / 8
        significant = [significant[int(i * step)] for i in range(8)]
    
    log(f"🎯 Zoom targets: {len(significant)}")
    for h in significant:
        log(f"   y={h['y']}: <{h['tag']}> \"{h['text'][:45]}\"")
    
    # START
    keyframes.append({'y': 0, 'zoom': 1.0, 'hold_frames': 60, 'label': 'start'})  # 2s hold
    
    for i, h in enumerate(significant):
        target_y = h['y']
        
        # Scroll to heading area
        keyframes.append({'y': target_y - 50, 'zoom': 1.0, 'hold_frames': 15, 'label': f'approach_{i}'})
        
        # ZOOM IN on heading (2.5x zoom, center on heading)
        # Zoom level: bigger for headings, moderate for regular text
        zoom_level = 3.0 if h['tag'] in ('h1', 'h2') else 2.5
        keyframes.append({'y': target_y - 60, 'zoom': zoom_level, 'hold_frames': 45, 'label': f'zoom_{i}'})  # 1.5s hold zoomed
        
        # Hold zoomed for reading
        keyframes.append({'y': target_y - 60, 'zoom': zoom_level, 'hold_frames': 60, 'label': f'read_{i}'})  # 2s reading
        
        # ZOOM OUT
        keyframes.append({'y': target_y - 60, 'zoom': 1.0, 'hold_frames': 10, 'label': f'zoomout_{i}'})
        
        # Scroll down a bit past heading
        keyframes.append({'y': target_y + h['height'] + 100, 'zoom': 1.0, 'hold_frames': 10, 'label': f'past_{i}'})
    
    # END - scroll to bottom if there's more content
    if significant:
        last_y = significant[-1]['y']
        remaining = scroll_px - last_y
        if remaining > 200:
            keyframes.append({'y': scroll_px, 'zoom': 1.0, 'hold_frames': 30, 'label': 'end'})
    else:
        keyframes.append({'y': scroll_px, 'zoom': 1.0, 'hold_frames': 30, 'label': 'end'})
    
    return keyframes

def interpolate_keyframes(keyframes: list) -> list:
    """
    Interpolate between keyframes to create smooth animation.
    Returns list of frame states: [{y, zoom}, ...]
    """
    if not keyframes:
        return []
    
    frames = []
    
    # First keyframe
    frames.append({
        'y': keyframes[0]['y'],
        'zoom': keyframes[0]['zoom'],
    })
    
    # Add hold frames for first keyframe
    for _ in range(1, keyframes[0].get('hold_frames', 15)):
        frames.append({
            'y': keyframes[0]['y'],
            'zoom': keyframes[0]['zoom'],
        })
    
    # Interpolate between consecutive keyframes
    for i in range(len(keyframes) - 1):
        kf_a = keyframes[i]
        kf_b = keyframes[i + 1]
        
        # Transition frames between keyframes (smooth)
        trans_frames = 20  # frames for zoom/scroll transition (~0.67s)
        
        for t in range(1, trans_frames + 1):
            progress = t / trans_frames
            
            # Ease in-out for smooth feel
            eased = progress * progress * (3 - 2 * progress)  # smoothstep
            
            # Interpolate y and zoom
            y = int(kf_a['y'] + (kf_b['y'] - kf_a['y']) * eased)
            zoom = kf_a['zoom'] + (kf_b['zoom'] - kf_a['zoom']) * eased
            
            frames.append({'y': y, 'zoom': zoom})
        
        # Hold at destination keyframe
        for _ in range(kf_b.get('hold_frames', 15)):
            frames.append({
                'y': kf_b['y'],
                'zoom': kf_b['zoom'],
            })
    
    return frames

def render_frame(full_img: Image.Image, y_pos: int, zoom: float, 
                 frame_w=1080, frame_h=1920) -> Image.Image:
    """
    Render a single frame by cropping from the full-page image.
    Normal (zoom=1.0): crop 1080x1920 window
    Zoomed (zoom>1.0): crop smaller area and scale up
    """
    img_w, img_h = full_img.size
    vp_w, vp_h = frame_w, frame_h
    
    if zoom <= 1.0:
        # Normal view: crop viewport-sized window
        y = max(0, min(y_pos, img_h - vp_h))
        return full_img.crop((0, y, vp_w, y + vp_h))
    else:
        # Zoomed view: crop smaller area and scale up
        zoomed_w = int(vp_w / zoom)
        zoomed_h = int(vp_h / zoom)
        
        # Center the zoom on y_pos but keep within bounds
        y = max(0, min(y_pos - zoomed_h // 2, img_h - zoomed_h))
        x = max(0, (vp_w - zoomed_w) // 2)  # Center horizontally
        
        cropped = full_img.crop((x, y, x + zoomed_w, y + zoomed_h))
        return cropped.resize((vp_w, vp_h), Image.LANCZOS)

def create_smart_video(screenshot_path: Path, output_path: Path,
                       keyframes: list, total_frames: int):
    """
    Render all frames with zoom+scroll and stitch into video.
    """
    log(f"\n🎬 Rendering {total_frames} frames with zoom animation...")
    
    frames_dir = MEDIA_DIR / 'zoom_frames'
    frames_dir.mkdir(parents=True, exist_ok=True)
    for f in frames_dir.glob("frame_*.jpg"):
        f.unlink()
    
    # Open full-page image
    img = Image.open(screenshot_path)
    img_w, img_h = img.size
    log(f"   Source: {img_w}x{img_h}")
    
    # Generate all frames
    batch_size = 50
    with open(frames_dir / 'concat.txt', 'w') as concat:
        for batch_start in range(0, total_frames, batch_size):
            batch_end = min(batch_start + batch_size, total_frames)
            
            for i in range(batch_start, batch_end):
                kf = keyframes[i]
                y_pos = kf['y']
                zoom = kf['zoom']
                
                # Render frame
                frame = render_frame(img, y_pos, zoom)
                
                # Save as JPEG
                frame_path = frames_dir / f'frame_{i:06d}.jpg'
                frame.save(frame_path, 'JPEG', quality=88)
                
                # Write concat
                concat.write(f"file '{frame_path.resolve()}'\n")
                concat.write(f"duration {1/FPS:.4f}\n")
            
            log(f"   Frames {batch_start}-{batch_end-1} / {total_frames}")
        
        # Last frame needs extra ref
        concat.write(f"file '{(frames_dir / f'frame_{total_frames-1:06d}.jpg').resolve()}'\n")
    
    # Stitch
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
        
        # Cleanup frames
        for f in frames_dir.glob("frame_*.jpg"):
            f.unlink()
        
        return output_path
    return None

def add_overlay(video_path: Path, output_path: Path, title: str):
    """Add title overlay at bottom."""
    safe_title = title.replace(":", "\\:").replace("%", "\\\\%").replace("'", "'\\\\''")[:80]
    
    filter = (
        f"[0:v]drawtext=text='{safe_title}':"
        "fontcolor=white:fontsize=24:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "x=(w-text_w)/2:y=h-50:"
        "box=1:boxcolor=black@0.5:boxborderw=8"
    )
    
    cmd = [FFMPEG, '-y', '-i', str(video_path), '-vf', filter,
           '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
           '-pix_fmt', 'yuv420p', str(output_path)]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        import shutil
        shutil.copy(video_path, output_path)
        return output_path
    return output_path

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

if __name__ == '__main__':
    log("📡 Finding content-rich article...\n")
    
    r = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
    
    # Find content-rich pages
    content_domains = ['github.com', 'medium.com', 'substack.com', 'blog.',
                       'techcrunch', 'arstechnica', 'theverge']
    
    found = None
    for sid in r.json()[:30]:
        try:
            item = requests.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                timeout=10
            ).json()
            url = item.get('url', '')
            if url and item.get('title') and item.get('score', 0) > 20:
                if any(d in url.lower() for d in content_domains):
                    found = item
                    break
        except:
            continue
    
    if not found:
        # Use a known content-rich GitHub repo
        found = {
            'title': 'karpathy/LLM101n - Building LLMs from scratch',
            'url': 'https://github.com/karpathy/LLM101n',
        }
    
    log(f"📰 {found['title']}")
    log(f"🔗 {found['url']}")
    
    # 1. Get page content + headings
    screenshot, page_h, scroll_px, headings = asyncio.run(get_page_content(found['url']))
    
    if not screenshot or not headings:
        log("❌ Failed to get content")
        sys.exit(1)
    
    # 2. Build keyframes (zoom targets)
    keyframes = build_keyframes(headings, scroll_px, page_h)
    log(f"\n📋 Keyframes: {len(keyframes)}")
    
    # 3. Interpolate to get per-frame states
    frame_states = interpolate_keyframes(keyframes)
    log(f"🎞 Total frames: {len(frame_states)} ({len(frame_states)/FPS:.0f}s)")
    
    if len(frame_states) < 30:
        log("❌ Too few frames")
        sys.exit(1)
    
    # 4. Render video
    base = MEDIA_DIR / 'zoom_video_base.mp4'
    result = create_smart_video(screenshot, base, frame_states, len(frame_states))
    
    if not result:
        log("❌ Failed")
        sys.exit(1)
    
    # 5. Add overlay
    final = MEDIA_DIR / 'zoom_video_final.mp4'
    branded = add_overlay(base, final, found['title'])
    
    # 6. Report
    if branded:
        try: base.unlink()
        except: pass
        
        info = analyze_video(branded)
        if info:
            log(f"\n{'='*45}")
            log(f"✅ SMART ZOOM VIDEO READY!")
            log(f"{'='*45}")
            log(f"📐 Resolution: {info.get('resolution', '?')}")
            log(f"⏱ Duration: {info.get('duration', 0):.1f}s")
            log(f"💾 Size: {info.get('size_mb', 0):.1f}MB")
            log(f"🎞 FPS: {info.get('fps', 30)}")
            
            # Count zooms
            zooms = sum(1 for kf in keyframes if kf.get('zoom', 1.0) > 1.5)
            log(f"🔍 Zoom highlights: {zooms}")
        
        print(f"\n  MEDIA:{branded}")
