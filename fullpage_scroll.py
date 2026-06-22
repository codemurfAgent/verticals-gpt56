#!/usr/bin/env python3
"""
ULTIMATE scrolling video approach:
1. Take a FULL-PAGE screenshot at 1080px wide (native desktop quality)
2. Use FFmpeg to pan/scroll through the screenshot (crop a 1080x1920 window)
3. Result: perfect text quality, smooth scrolling, no upscaling

This gives the best possible text readability.
"""
import subprocess, sys, json, os, math, re
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def capture_fullpage(url: str, output_path: Path, viewport_width=1080):
    """
    Capture a full-page screenshot at 1080px width.
    Returns (screenshot_path, page_height, scroll_area)
    """
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        
        page = await browser.new_page(
            viewport={'width': viewport_width, 'height': 1920},
            device_scale_factor=1,
        )
        
        log(f"🌐 Loading page...")
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        # Get page dimensions
        page_height = await page.evaluate('document.body.scrollHeight')
        viewport_h = await page.evaluate('window.innerHeight')
        max_scroll = max(0, page_height - viewport_h)
        
        log(f"📄 Page: {page_height}px tall, viewport: {viewport_h}px")
        log(f"📏 Scroll area: {max_scroll}px")
        
        if max_scroll < 500:
            log(f"⚠️ Very short page")
        
        # Take FULL PAGE screenshot
        log(f"📸 Full-page screenshot at {viewport_width}px width...")
        await page.screenshot(
            path=str(output_path),
            full_page=True,  # This captures the entire page!
        )
        
        await browser.close()
        
        if output_path.exists():
            size_kb = output_path.stat().st_size // 1024
            log(f"✅ Screenshot: {output_path.name} ({size_kb}KB, {page_height}px tall)")
            return output_path, page_height, max_scroll
        
        return None, 0, 0

def scroll_through_screenshot(screenshot_path: Path, output_path: Path, 
                                page_height: int, scroll_px: int,
                                viewport_h=1920, duration_secs=15, fps=30):
    """
    Create a video that smoothly scrolls through a full-page screenshot.
    Uses FFmpeg's crop filter to extract a 1080x1920 window and pan down.
    """
    if not screenshot_path.exists():
        log("❌ Screenshot not found")
        return None
    
    total_quality = screenshot_path.stat().st_size / 1024  # KB
    log(f"🎬 Creating scrolling video ({duration_secs}s)...")
    
    # For the scrolling effect, we use the crop filter to move a viewport-sized
    # window down the full-page image.
    
    # The approach: create a video where the crop window starts at y=0 and
    # moves to y=max_scroll over the video duration.
    
    # FFmpeg can do this with the 'crop' and 'setpts' filters, but the cleanest
    # way is to generate a filter that uses the 't' (time) variable
    
    # At time t (0 to duration), scroll_position = (t/duration) * scroll_px
    # crop=1080:1920:0:scroll_position
    
    # We add easing (ease-out) for more natural feel
    # start at 0: hold 1s, then scroll to bottom: arrive at end, hold 1s
    
    hold_start = 1.0  # seconds to hold at top
    hold_end = 1.5    # seconds to hold at bottom
    scroll_time = duration_secs - hold_start - hold_end
    
    log(f"  Hold start: {hold_start}s | Scroll: {scroll_time:.0f}s | Hold end: {hold_end}s")
    
    # FFmpeg expression for scrolling:
    # if(t < hold_start, 0, if(t > duration - hold_end, scroll_px, 
    #    (t - hold_start) / (duration - hold_start - hold_end) * scroll_px))
    
    scroll_expression = (
        f"if(lt(t,{hold_start}),0,"
        f"if(gt(t,{duration_secs - hold_end}),{scroll_px},"
        f"(t-{hold_start})/({duration_secs - hold_start - hold_end})*{scroll_px}))"
    )
    
    # Full filter chain:
    # 1. Crop 1080x1920 from the screenshot, scrolling down
    # 2. Add subtle Ken Burns zoom (1.0 -> 1.02) for motion feel
    # 3. Add bottom overlay bar with gradient
    
    # For simplicity, let's do crop + drawtext
    # The drawtext will show what content we're viewing
    
    cmd = [
        FFMPEG, '-y',
        '-i', str(screenshot_path),
        '-vf', (
            f"crop=1080:1920:0:'{scroll_expression}',"
            "format=yuv420p"
        ),
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '18',
        '-pix_fmt', 'yuv420p',
        '-r', str(fps),
        '-t', str(duration_secs),
        str(output_path),
    ]
    
    log(f"  Running FFmpeg (this may take a moment)...")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg error: {r.stderr[-300:]}")
        return None
    
    if output_path.exists():
        size_mb = output_path.stat().st_size / 1024 / 1024
        log(f"✅ Video: {size_mb:.1f}MB")
        return output_path
    
    return None

def add_brand_overlay(video_path: Path, output_path: Path, 
                      title: str, source: str):
    """Add title, source label, and gradient bar."""
    
    # Escape for FFmpeg drawtext
    safe_title = title.replace("'", "'\\\\''").replace(":", "\\:").replace("%", "\\\\%")
    safe_source = source.replace("'", "'\\\\''").replace(":", "\\:").replace("%", "\\\\%")
    
    # Truncate title
    display_title = safe_title[:80] if len(safe_title) > 80 else safe_title
    
    # Build filter: gradient bar at bottom + title + source
    filter_complex = (
        # Semi-transparent bar at bottom
        "[0:v]drawbox=x=0:y=ih-140:w=iw:h=140:color=black@0.55:t=fill,"
        # Title text
        f"drawtext=text='{display_title}':"
        "fontcolor=white:fontsize=28:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "x=(w-text_w)/2:y=ih-100:"
        "box=0:boxcolor=black@0:boxborderw=0,"
        # Source label
        f"drawtext=text='Source: {safe_source}':"
        "fontcolor=#ff6600:fontsize=18:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
        "x=(w-text_w)/2:y=ih-55:"
        "box=0:boxcolor=black@0:boxborderw=0"
    )
    
    cmd = [
        FFMPEG, '-y',
        '-i', str(video_path),
        '-vf', filter_complex,
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '20',
        '-pix_fmt', 'yuv420p',
        str(output_path),
    ]
    
    log(f"📝 Adding overlay...")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    
    if r.returncode != 0:
        log(f"⚠️ Overlay issue, using original")
        import shutil
        shutil.copy(video_path, output_path)
        return output_path
    
    if output_path.exists():
        return output_path
    return video_path

def analyze_video(path: Path) -> dict:
    r = subprocess.run([
        'ffprobe', '-v', 'quiet', '-print_format', 'json',
        '-show_format', '-show_streams', str(path),
    ], capture_output=True, text=True, timeout=5)
    try:
        d = json.loads(r.stdout)
        info = {}
        for s in d.get('streams', []):
            if s['codec_type'] == 'video':
                info['resolution'] = f"{s['width']}x{s['height']}"
                info['codec'] = s['codec_name']
                num, den = s.get('r_frame_rate', '30/1').split('/')
                info['fps'] = float(num) / float(den)
        fmt = d.get('format', {})
        info['duration'] = float(fmt.get('duration', 0))
        info['size_mb'] = int(fmt.get('size', 0)) / 1024 / 1024
        info['bitrate_kb'] = int(fmt.get('bit_rate', 0)) / 1000
        return info
    except:
        return {}

async def test_site(url, name, duration=12):
    """Test full-page screenshot + scroll for one site."""
    log(f"\n{'='*50}")
    log(f"📰 {name}")
    log(f"{'='*50}")
    log(f"🔗 {url}")
    
    # 1. Capture full-page screenshot
    ss_path = MEDIA_DIR / f'scroll_ss_{name[:20].lower().replace(" ","_").replace("/","_")}.png'
    screenshot, page_h, scroll_px = await capture_fullpage(url, ss_path)
    
    if not screenshot or scroll_px < 300:
        log(f"❌ Page too short ({scroll_px}px)")
        return None
    
    # 2. Create scrolling video
    base_video = MEDIA_DIR / f'scroll_raw_{name[:15].lower().replace(" ","_").replace("/","_")}.mp4'
    result = scroll_through_screenshot(
        screenshot, base_video,
        page_height=page_h,
        scroll_px=scroll_px,
        viewport_h=1920,
        duration_secs=duration,
    )
    
    if not result:
        return None
    
    # 3. Add overlay
    final = MEDIA_DIR / f'scroll_final_{name[:15].lower().replace(" ","_").replace("/","_")}.mp4'
    branded = add_brand_overlay(base_video, final, name, "Hacker News")
    
    # Cleanup
    if base_video.exists() and branded:
        base_video.unlink()
    
    return branded or result

if __name__ == '__main__':
    log("📡 Fetching real trending content...\n")
    
    import requests
    r = requests.get(
        "https://hacker-news.firebaseio.com/v0/topstories.json",
        timeout=10
    )
    top_ids = r.json()[:10]
    
    items = []
    for sid in top_ids:
        try:
            item = requests.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                timeout=10
            ).json()
            if item.get('url') and item.get('title') and item.get('score', 0) > 50:
                item['source'] = 'Hacker News'
                items.append(item)
                log(f"• [{item['score']}] {item['title'][:70]}")
            if len(items) >= 3:
                break
        except:
            continue
    
    if not items:
        log("❌ No items found")
        sys.exit(1)
    
    best = items[0]
    log(f"\n✅ Picked: {best['title']}")
    log(f"   Score: {best['score']} | URL: {best['url']}")
    
    # Capture scrolling video
    result = asyncio.run(test_site(best['url'], best['title'], duration=15))
    
    if result:
        info = analyze_video(result)
        if info:
            log(f"\n{'='*50}")
            log(f"✅ FINAL VIDEO")
            log(f"{'='*50}")
            log(f"📐 Resolution: {info.get('resolution', '?')}")
            log(f"⏱ Duration: {info.get('duration', 0):.1f}s")
            log(f"💾 Size: {info.get('size_mb', 0):.1f}MB")
            log(f"📊 Bitrate: {info.get('bitrate_kb', 0):.0f}kbps")
            log(f"🎞 FPS: {info.get('fps', 30)}")
        
        print(f"\n  📁 {result}")
        print(f"  MEDIA:{result}")
    else:
        log("❌ Failed to create video")
