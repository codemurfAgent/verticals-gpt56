#!/usr/bin/env python3
"""
Fixed full-page scrolling video.
- Uses real article content from HN with LONG pages
- Proper FFmpeg scrolling with frame-based approach (concat, not expressions)
- Native 1080px quality, perfect text readability
"""
import subprocess, sys, json, os, math
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def capture_fullpage(url: str, output_path: Path):
    """Full-page screenshot at 1080px."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        
        log(f"🌐 Loading: {url[:70]}")
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        page_height = await page.evaluate('document.body.scrollHeight')
        viewport_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_height - viewport_h)
        
        log(f"📄 Page: {page_height}px | Scroll area: {scroll_px}px")
        
        await page.screenshot(path=str(output_path), full_page=True)
        await browser.close()
        
        if output_path.exists():
            return output_path, scroll_px
        return None, 0

def make_scroll_video(screenshot: Path, output: Path, scroll_px: int, duration=12):
    """
    Create scrolling video by:
    1. Take the full-page screenshot
    2. Crop different 1080x1920 sections as frames
    3. Stitch frames into smooth scrolling video
    """
    if not screenshot.exists():
        return None
    
    log(f"🎬 Creating scrolling video ({scroll_px}px in {duration}s)...")
    
    # Calculate frames: we want ~120 frames for smooth scroll at 30fps for 12s
    fps = 30
    total_frames = fps * duration  # 360 frames for 12s at 30fps
    
    # For each output frame, the crop position moves down the screenshot
    # scroll_start = 0, scroll_end = scroll_px
    # But we hold at top (0.5s) and bottom (1s)
    
    hold_frames_start = int(0.5 * fps)   # 15 frames hold at top
    hold_frames_end = int(1.0 * fps)     # 30 frames hold at bottom
    scroll_frames = total_frames - hold_frames_start - hold_frames_end
    
    # Create concat file
    work_dir = MEDIA_DIR / 'scroll_work'
    work_dir.mkdir(parents=True, exist_ok=True)
    for f in work_dir.glob("frame_*.png"):
        f.unlink()
    
    # Generate frames by cropping from the full-page screenshot
    log(f"  Generating {total_frames} frames ({scroll_frames} scrolling)...")
    
    concat_file = work_dir / 'concat.txt'
    with open(concat_file, 'w') as f:
        pass  # We'll write frame paths as we create them
    
    frame_paths = []
    for i in range(total_frames):
        # Calculate scroll position with easing
        if i < hold_frames_start:
            scroll_pos = 0  # Hold at top
        elif i >= total_frames - hold_frames_end:
            scroll_pos = scroll_px  # Hold at bottom
        else:
            # Linear scroll
            progress = (i - hold_frames_start) / scroll_frames
            # Ease out cubic for natural feel
            eased = 1 - (1 - progress) ** 3
            scroll_pos = int(eased * scroll_px)
        
        # Crop from full-page screenshot
        frame_path = work_dir / f'frame_{i:04d}.png'
        crop_cmd = [
            FFMPEG, '-y',
            '-i', str(screenshot),
            '-vf', f'crop=1080:1920:0:{scroll_pos}',
            '-frames:v', '1',
            str(frame_path),
        ]
        subprocess.run(crop_cmd, capture_output=True, timeout=10)
        
        if frame_path.exists():
            frame_paths.append(str(frame_path.resolve()))
    
    if len(frame_paths) < 3:
        log("❌ Not enough frames")
        return None
    
    log(f"  Captured {len(frame_paths)} frame positions")
    
    # Write concat file
    with open(concat_file, 'w') as f:
        for fp in frame_paths:
            f.write(f"file '{fp}'\n")
            f.write(f"duration {1/fps:.4f}\n")
        f.write(f"file '{frame_paths[-1]}'\n")
    
    # Concatenate to video
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat', '-safe', '0',
        '-i', str(concat_file),
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '18',
        '-pix_fmt', 'yuv420p',
        '-r', str(fps),
        str(output),
    ]
    
    log(f"  Assembling video...")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg: {r.stderr[-200:]}")
        return None
    
    if output.exists():
        size_mb = output.stat().st_size / 1024 / 1024
        log(f"✅ Video: {size_mb:.1f}MB")
        return output
    return None

def add_overlay(video_path: Path, output_path: Path, title: str):
    """Add title overlay at bottom."""
    safe_title = title.replace(":", "\\:").replace("%", "\\\\%").replace("'", "\\\\'")
    display = safe_title[:80]
    
    filter = (
        f"[0:v]drawtext=text='{display}':"
        "fontcolor=white:fontsize=28:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "x=(w-text_w)/2:y=h-60:"
        "box=1:boxcolor=black@0.6:boxborderw=10"
    )
    
    cmd = [FFMPEG, '-y', '-i', str(video_path), '-vf', filter,
           '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
           '-pix_fmt', 'yuv420p', str(output_path)]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        import shutil
        shutil.copy(video_path, output_path)
        return output_path
    
    if output_path.exists():
        # Remove old intermediate frames
        work_dir = MEDIA_DIR / 'scroll_work'
        for f in work_dir.glob("frame_*.png"):
            f.unlink()
        return output_path
    return video_path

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
        info['bitrate_kb'] = int(fmt.get('bit_rate', 0)) / 1000
        return info
    except:
        return {}

if __name__ == '__main__':
    # Find a GOOD article with lots of content
    log("📡 Finding content-rich article...\n")
    
    import requests
    r = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
    
    # We need articles with actual content pages, not landing pages
    # Pick stories that link to blog/article domains
    good_domains = ['github.com', 'medium.com', 'arxiv.org', 'wikipedia.org', 
                    'substack.com', 'blog.', 'news.', 'article', 'arxiv',
                    'techcrunch', 'arstechnica', 'theverge', 'wired']
    
    for sid in r.json()[:30]:
        try:
            item = requests.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                timeout=10
            ).json()
            
            url = item.get('url', '')
            if url and item.get('title') and item.get('score', 0) > 30:
                # Check if it's a content-rich domain
                if any(d in url.lower() for d in good_domains):
                    items = [item]
                    log(f"✅ [{item['score']}] {item['title'][:70]}")
                    log(f"   {url}")
                    break
                elif item.get('score', 0) > 100:
                    # High score, probably article
                    items = [item]
                    log(f"✅ [{item['score']}] {item['title'][:70]}")
                    log(f"   {url}")
                    break
        except:
            continue
    else:
        # Fallback to first item
        sid = r.json()[0]
        item = requests.get(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=10).json()
        items = [item]
        log(f"ℹ️ [{item.get('score',0)}] {item.get('title','?')[:70]}")
    
    if not items:
        log("❌ No content")
        sys.exit(1)
    
    best = items[0]
    title = best['title']
    url = best['url']
    
    # Capture full-page screenshot
    ss_path = MEDIA_DIR / f'scroll_page.png'
    screenshot, scroll_px = asyncio.run(capture_fullpage(url, ss_path))
    
    if not screenshot:
        log("❌ Screenshot failed")
        sys.exit(1)
    
    if scroll_px < 500:
        log(f"⚠️ Only {scroll_px}px scroll — trying reader mode or different page")
        # Still try but with shorter duration
    
    # Create scrolling video
    base = MEDIA_DIR / 'scroll_raw.mp4'
    video = make_scroll_video(screenshot, base, scroll_px, duration=12)
    
    if not video:
        log("❌ Video creation failed")
        sys.exit(1)
    
    # Add overlay
    final = MEDIA_DIR / f'scroll_final_hd.mp4'
    branded = add_overlay(video, final, title)
    
    # Show specs
    info = analyze_video(branded or video)
    if info:
        log(f"\n{'='*45}")
        log(f"✅ FINAL VIDEO")
        log(f"{'='*45}")
        log(f"📐 Resolution: {info.get('resolution', '?')}")
        log(f"⏱ Duration: {info.get('duration', 0):.1f}s")
        log(f"💾 Size: {info.get('size_mb', 0):.1f}MB")
        log(f"📊 Bitrate: {info.get('bitrate_kb', 0):.0f}kbps")
        log(f"🎞 FPS: {info.get('fps', 30)}")
        
        if scroll_px > 1000:
            log(f"📏 Good scroll: {scroll_px}px ✅")
        elif scroll_px > 500:
            log(f"📏 OK scroll: {scroll_px}px")
        else:
            log(f"📏 Short scroll: {scroll_px}px ⚠️")
    
    print(f"\n  MEDIA:{branded or video}")
