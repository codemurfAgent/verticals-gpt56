#!/usr/bin/env python3
"""Record a real scrolling video from a website using Playwright native video recording."""
import subprocess, sys, json, tempfile, os, time, shutil
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

WORKDIR = Path('/home/ubuntu/verticals')
MEDIA_DIR = Path.home() / '.verticals' / 'media'
OUTPUT = MEDIA_DIR / 'browser_scroll.mp4'
FRAMES_DIR = MEDIA_DIR / 'scroll_frames'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def record_scrolling_video(url: str, title: str, duration_secs=15):
    """
    Use Playwright's native video recording to capture smooth scrolling
    through a real web page. Then post-process with FFmpeg.
    """
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    for f in FRAMES_DIR.glob("*"):
        f.unlink()
    
    video_dir = FRAMES_DIR / 'raw_video'
    video_dir.mkdir(exist_ok=True)
    for f in video_dir.glob("*"):
        f.unlink()
    
    async with async_playwright() as p:
        # Launch with existing Chrome
        browser = await p.chromium.launch(
            headless=True,
            channel='chrome',
            args=[
                '--no-sandbox',
                '--disable-gpu',
                '--disable-dev-shm-usage',
                '--autoplay-policy=no-user-gesture-required',
            ]
        )
        
        # Create context with video recording at full HD
        # Using 1080x1920 so text is readable without upscaling
        context = await browser.new_context(
            viewport={'width': 1080, 'height': 1920},
            record_video_dir=str(video_dir),
            record_video_size={'width': 1080, 'height': 1920},
            locale='en-US',
            device_scale_factor=1,
        )
        
        page = await context.new_page()
        
        log(f"🌐 Navigating to: {title[:60]}")
        log(f"🔗 {url}")
        
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(2000)
        
        # Get page metrics
        page_height = await page.evaluate('document.body.scrollHeight')
        scroll_height = await page.evaluate('window.innerHeight')
        max_scroll = max(0, page_height - scroll_height)
        
        log(f"📄 Page height: {page_height}px, viewport: {scroll_height}px")
        
        # Smooth scroll from top to bottom over the specified duration
        # We'll scroll in small steps with delays to simulate smooth scrolling
        scroll_steps = 60  # number of scroll positions
        step_size = max(1, max_scroll // scroll_steps)
        delay_between_steps = (duration_secs * 1000) // scroll_steps  # ms
        
        log(f"🔄 Scrolling {max_scroll}px in {scroll_steps} steps...")
        
        current = 0
        for i in range(scroll_steps + 1):
            await page.evaluate(f'window.scrollTo(0, {current})')
            await page.wait_for_timeout(delay_between_steps)
            current = min(current + step_size, max_scroll)
        
        # Wait a moment at the bottom
        await page.wait_for_timeout(1000)
        
        # Close page to flush video
        await page.close()
        await context.close()
        
        # Get the recorded video path
        video_path = None
        for f in sorted(video_dir.glob("*.webm")):
            video_path = f
            break
        
        if not video_path:
            log("⚠️ No video recorded by Playwright")
            await browser.close()
            return None
        
        log(f"📹 Raw video: {video_path} ({video_path.stat().st_size//1024}KB)")
        await browser.close()
        return video_path

def post_process_video(raw_video: Path, output: Path, title_text: str):
    """Convert raw video to final portrait format with text overlay."""
    
    # Step 1: Scale to 1080x1920 portrait, add title overlay
    filter_complex = (
        "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=#1a1a2e"
    )
    
    log("🎬 Post-processing with FFmpeg...")
    
    cmd = [
        FFMPEG, '-y',
        '-i', str(raw_video),
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '22',
        '-vf', (
            "scale=1080:1920:force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=#1a1a2e,"
            f"drawtext=text='{title_text[:80]}':"
            "fontcolor=white:fontsize=28:"
            "x=(w-text_w)/2:y=h-80:"
            "box=1:boxcolor=black@0.5:boxborderw=10,"
            "drawtext=text='Trending on Hacker News':"
            "fontcolor=#ff6600:fontsize=18:"
            "x=(w-text_w)/2:y=h-40"
        ),
        '-pix_fmt', 'yuv420p',
        '-r', '30',
        str(output),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg error: {r.stderr[-300:]}")
        return None
    
    if output.exists():
        size_mb = output.stat().st_size / 1024 / 1024
        log(f"✅ Final video: {output} ({size_mb:.1f}MB)")
        return output
    
    return None

def analyze_video(path: Path):
    """Get video metadata."""
    r = subprocess.run([
        'ffprobe', '-v', 'quiet', '-print_format', 'json',
        '-show_format', '-show_streams', str(path),
    ], capture_output=True, text=True, timeout=10)
    
    try:
        data = json.loads(r.stdout)
        streams = data.get('streams', [])
        fmt = data.get('format', {})
        
        info = {}
        for s in streams:
            if s['codec_type'] == 'video':
                info['resolution'] = f"{s['width']}x{s['height']}"
                info['codec'] = s['codec_name']
                info['fps'] = eval(s.get('r_frame_rate', '30/1'))
        
        info['duration'] = float(fmt.get('duration', 0))
        info['size_mb'] = int(fmt.get('size', 0)) / 1024 / 1024
        info['bitrate_kb'] = int(fmt.get('bit_rate', 0)) / 1000
        
        return info
    except:
        return {}

if __name__ == '__main__':
    # 1. Fetch real trending content
    log("📡 Fetching trending content...")
    import requests
    
    r = requests.get(
        "https://hacker-news.firebaseio.com/v0/topstories.json",
        timeout=10
    )
    top_ids = r.json()[:10]
    
    items = []
    for sid in top_ids:
        item = requests.get(
            f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
            timeout=10
        ).json()
        if item.get('url') and item.get('title'):
            item['source'] = 'Hacker News'
            items.append(item)
        if len(items) >= 3:
            break
    
    if not items:
        log("❌ No HN items found")
        sys.exit(1)
    
    best = items[0]
    title = best['title']
    url = best['url']
    
    log(f"📰 {title}")
    log(f"🔗 {url}")
    
    # 2. Record scrolling video
    log(f"\n🎥 Recording browser scrolling video (~10s)...")
    raw_video = asyncio.run(record_scrolling_video(url, title, duration_secs=10))
    
    if not raw_video:
        log("❌ No video recorded")
        sys.exit(1)
    
    # 3. Post-process
    log(f"\n🎬 Post-processing...")
    result = post_process_video(raw_video, OUTPUT, title)
    
    if result:
        info = analyze_video(result)
        if info:
            log(f"\n✅ VIDEO SPECS:")
            log(f"   Resolution: {info.get('resolution', '?')}")
            log(f"   Duration: {info.get('duration', 0):.1f}s")
            log(f"   Size: {info.get('size_mb', 0):.1f}MB")
            log(f"   Bitrate: {info.get('bitrate_kb', 0):.0f}kbps")
            log(f"   FPS: {info.get('fps', 30)}")
        
        print(f"\n  MEDIA:{OUTPUT}")
    else:
        log("❌ Post-processing failed")
