#!/usr/bin/env python3
"""
BROWSER-ZOOM style scrolling video:
- Full page width always visible (1080px) — kuch hide nahi
- Zoom = gentle scale + pause on heading
- Like Ctrl+Plus zoom: content stays in frame, text gets bigger
- No cropping of content!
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

async def get_page(url, title):
    ss_path = MEDIA_DIR / 'source.png'
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'])
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        
        log(f"🌐 Loading...")
        try: await page.goto(url, wait_until='networkidle', timeout=30000)
        except: await page.goto(url, wait_until='load', timeout=30000)
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        # Get h1, h2, h3 positions in main content area
        headings = await page.evaluate('''() => {
            const readme = document.querySelector('#readme, .markdown-body, [role="main"], article, main');
            const contentTop = readme ? readme.getBoundingClientRect().top + window.scrollY : 300;
            
            const items = [];
            document.querySelectorAll('h1, h2, h3').forEach(el => {
                const r = el.getBoundingClientRect();
                const text = el.textContent.trim();
                if (text.length < 2 || r.width < 40 || r.height < 12) return;
                const y = r.top + window.scrollY;
                const x = r.left;
                if (x > 550) return;  // skip sidebar
                if (y < contentTop - 50) return;
                items.push({
                    tag: el.tagName.toLowerCase(),
                    text: text.substring(0, 70),
                    x: x, y: y,
                    width: r.width, height: r.height,
                });
            });
            items.sort((a, b) => a.y - b.y);
            // Deduplicate
            const unique = [];
            let lastY = -400;
            for (const el of items) {
                if (Math.abs(el.y - lastY) < 400) continue;
                unique.push(el);
                lastY = el.y;
            }
            return unique;
        }''')
        
        log(f"🔍 Found {len(headings)} headings:")
        for h in headings:
            log(f"   <{h['tag']}> y={h['y']}: \"{h['text'][:45]}\"")
        
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        return ss_path, scroll_px, headings

def build_scene_plan(headings, scroll_px):
    """Build shorter scene plan - max 6 headings for fast rendering."""
    plan = []
    
    # Limit to 6 evenly-spaced headings
    if len(headings) > 6:
        step = len(headings) / 6
        use_headings = [headings[int(i * step)] for i in range(6)]
    else:
        use_headings = headings[:]
    
    # START
    plan.append({'action': 'scroll', 'target_y': 0, 'duration': 1.0, 'label': 'start'})
    
    for i, h in enumerate(use_headings):
        # Scroll so heading is in upper portion of viewport
        scroll_y = max(0, h['y'] - 300)
        
        # Scroll to heading
        plan.append({'action': 'scroll', 'target_y': scroll_y, 'duration': 1.0, 'label': f'scroll_{i}'})
        
        # GENTLE ZOOM: scale 1.1x from viewport center
        # At 1.1x zoom, we show 982x1745 of the original, centered
        # Heading at x=65: visible (starts at x=49 after centering)
        # Almost NOTHING is cut — just 49px from each side
        plan.append({'action': 'zoom', 'y_pos': scroll_y, 'zoom': 1.1, 
                     'duration': 1.0, 'label': f'zoomin_{i}'})
        
        # HOLD zoomed so user can read
        plan.append({'action': 'hold', 'y_pos': scroll_y, 'zoom': 1.1,
                     'duration': 1.5, 'label': f'read_{i}'})
        
        # Gentle zoom out
        plan.append({'action': 'zoomout', 'y_pos': scroll_y, 'zoom': 1.0,
                     'duration': 0.5, 'label': f'zoomout_{i}'})
        
        # Scroll past
        past_y = min(h['y'] + h['height'] + 200, scroll_px)
        plan.append({'action': 'scroll', 'target_y': past_y, 'duration': 0.5, 'label': f'past_{i}'})
    
    # END
    plan.append({'action': 'scroll', 'target_y': scroll_px, 'duration': 1.0, 'label': 'end'})
    plan.append({'action': 'hold', 'y_pos': scroll_px, 'zoom': 1.0, 'duration': 1.0, 'label': 'endhold'})
    
    return plan

def render_frames(screenshot_path, plan, output_path):
    """Render frames using the scene plan."""
    log(f"\n🎬 Generating video...")
    
    frames_dir = MEDIA_DIR / 'bzoom_frames'
    frames_dir.mkdir(parents=True, exist_ok=True)
    for f in frames_dir.glob("frame_*.jpg"):
        f.unlink()
    
    img = Image.open(screenshot_path)
    img_w, img_h = img.size
    log(f"   Source: {img_w}x{img_h}")
    
    total_frames = sum(int(item['duration'] * FPS) for item in plan)
    log(f"   Total frames: {total_frames} ({total_frames/FPS:.0f}s)")
    
    frame_idx = 0
    current_y = 0
    current_zoom = 1.0
    current_crop = (0, 0, img_w, 1920)  # full width
    
    with open(frames_dir / 'concat.txt', 'w') as concat:
        for item in plan:
            action = item['action']
            n_frames = int(item['duration'] * FPS)
            
            if action == 'scroll':
                target_y = item['target_y']
                for f in range(n_frames):
                    progress = (f + 1) / n_frames
                    eased = progress  # linear
                    y = int(current_y + (target_y - current_y) * eased)
                    y = max(0, min(y, img_h - 1920))
                    
                    crop = (0, y, img_w, y + 1920)
                    frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    frame.save(frames_dir / f'frame_{frame_idx:06d}.jpg', 'JPEG', quality=88)
                    concat.write(f"file '{(frames_dir / f'frame_{frame_idx:06d}.jpg').resolve()}'\n")
                    concat.write(f"duration {1/FPS:.4f}\n")
                    frame_idx += 1
                
                current_y = target_y
                
            elif action in ('zoom', 'zoomout'):
                target_zoom = item['zoom']
                y_pos = item['y_pos']
                
                for f in range(n_frames):
                    progress = (f + 1) / n_frames
                    eased = progress * progress * (3 - 2 * progress)  # smoothstep
                    zoom = current_zoom + (target_zoom - current_zoom) * eased
                    
                    # At zoom > 1.0: take center crop slightly
                    # But keep as much visible as possible
                    y = max(0, min(y_pos - 200, img_h - 1920))
                    
                    if zoom <= 1.001:
                        crop = (0, y, img_w, y + 1920)
                        frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    else:
                        # Gentle zoom from center
                        # Show 1080/zoom px width, 1920/zoom px height
                        crop_w = int(img_w / zoom)
                        crop_h = int(1920 / zoom)
                        crop_x = max(0, (img_w - crop_w) // 2)
                        crop_y = max(0, min(y + (1920 - crop_h) // 2, img_h - crop_h))
                        
                        # BUT: if heading is near left edge (x=65), shift crop left
                        # to ensure content is visible
                        # Check if any heading is near the left in this section
                        if crop_x > 65:  # heading would be cut
                            crop_x = max(0, 65 - 30)  # shift to show heading
                        
                        crop = (crop_x, crop_y, crop_x + crop_w, crop_y + crop_h)
                        frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    
                    frame.save(frames_dir / f'frame_{frame_idx:06d}.jpg', 'JPEG', quality=88)
                    concat.write(f"file '{(frames_dir / f'frame_{frame_idx:06d}.jpg').resolve()}'\n")
                    concat.write(f"duration {1/FPS:.4f}\n")
                    frame_idx += 1
                
                current_zoom = target_zoom
                
            elif action == 'hold':
                # Hold current view
                y_pos = item['y_pos']
                zoom = item.get('zoom', 1.0)
                
                for f in range(n_frames):
                    y = max(0, min(y_pos - 200, img_h - 1920))
                    
                    if zoom <= 1.001:
                        crop = (0, y, img_w, y + 1920)
                        frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    else:
                        crop_w = int(img_w / zoom)
                        crop_h = int(1920 / zoom)
                        crop_x = max(0, (img_w - crop_w) // 2)
                        crop_y = max(0, min(y + (1920 - crop_h) // 2, img_h - crop_h))
                        if crop_x > 65:
                            crop_x = max(0, 65 - 30)
                        crop = (crop_x, crop_y, crop_x + crop_w, crop_y + crop_h)
                        frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    
                    frame.save(frames_dir / f'frame_{frame_idx:06d}.jpg', 'JPEG', quality=88)
                    concat.write(f"file '{(frames_dir / f'frame_{frame_idx:06d}.jpg').resolve()}'\n")
                    concat.write(f"duration {1/FPS:.4f}\n")
                    frame_idx += 1
        
        # Last frame ref
        concat.write(f"file '{(frames_dir / f'frame_{frame_idx-1:06d}.jpg').resolve()}'\n")
    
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
        log(f"✅ Video: {output_path.stat().st_size/1024/1024:.1f}MB")
        # Cleanup
        for f in frames_dir.glob("frame_*.jpg"):
            f.unlink()
        return output_path
    return None

if __name__ == '__main__':
    log("📡 Finding content-rich article...\n")
    
    # Use a reliable long page
    url = "https://github.com/raiyanyahya/recall"
    title = "Recall - local project memory for Claude Code"
    
    log(f"📰 {title}")
    log(f"🔗 {url}")
    
    # Get page + headings
    ss, scroll_px, headings = asyncio.run(get_page(url, title))
    
    if not ss or not headings:
        log("❌ Failed")
        sys.exit(1)
    
    # Build scene plan
    plan = build_scene_plan(headings, scroll_px)
    log(f"\n📋 Scenes: {len(plan)}")
    for p in plan:
        log(f"   {p['label']:15s} {p['action']:10s} dur={p['duration']:.1f}s")
    
    # Render
    output = MEDIA_DIR / 'browser_zoom_video.mp4'
    result = render_frames(ss, plan, output)
    
    if result:
        # Get specs
        r = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format',str(result)], capture_output=True, text=True, timeout=5)
        d = json.loads(r.stdout)
        dur = float(d['format']['duration'])
        size = int(d['format']['size'])/1024/1024
        log(f"\n{'='*45}")
        log(f"✅ BROWSER-ZOOM VIDEO READY!")
        log(f"{'='*45}")
        log(f"📐 1080x1920 | {dur:.0f}s | {size:.1f}MB | {FPS}fps")
        log(f"🎯 {len(headings)} zoom stops | 1.1x gentle zoom")
        log(f"✅ Full width visible — kuch hide nahi!")
        print(f"\n  📁 {result}")
        print(f"  MEDIA:{result}")
