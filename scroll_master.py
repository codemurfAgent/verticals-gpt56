#!/usr/bin/env python3
"""
Reliable scrolling video using Pillow to crop frames + FFmpeg to stitch.
Full-page screenshot at 1080px width → scroll frames → smooth video.
Native text quality, no blur.
"""
import subprocess, sys, json, os, math
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def get_fullpage_screenshot(url: str, output_path: Path):
    """Full-page screenshot at 1080px width."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        await page.screenshot(path=str(output_path), full_page=True)
        await browser.close()
        
        if output_path.exists():
            return output_path, scroll_px
        return None, 0

def create_scroll_video(screenshot_path: Path, output_path: Path, 
                        scroll_px: int, duration=15):
    """
    Create smooth scrolling video from full-page screenshot.
    Uses Pillow to crop frames at varying scroll positions.
    """
    log(f"\n🎬 Generating scrolling video...")
    log(f"   Scroll distance: {scroll_px}px over {duration}s")
    
    # Open full-page image
    img = Image.open(screenshot_path)
    img_w, img_h = img.size
    log(f"   Full image: {img_w}x{img_h}")
    
    frames_dir = MEDIA_DIR / 'scroll_gen_frames'
    frames_dir.mkdir(parents=True, exist_ok=True)
    for f in frames_dir.glob("frame_*.png"):
        f.unlink()
    
    # Calculate frames
    fps = 30
    total_frames = fps * duration  # 450 frames for 15s
    
    hold_start_frames = int(1.0 * fps)   # 30 frames hold at top
    hold_end_frames = int(1.5 * fps)      # 45 frames hold at bottom
    scroll_frames = total_frames - hold_start_frames - hold_end_frames
    
    log(f"   Frames: {total_frames} total ({hold_start_frames} hold top + "
        f"{scroll_frames} scroll + {hold_end_frames} hold bottom)")
    
    # Generate frames by cropping
    vp_h = 1920  # Viewport height
    max_y = min(scroll_px, img_h - vp_h)  # Max crop Y position
    
    with open(frames_dir / 'concat.txt', 'w') as concat:
        for i in range(total_frames):
            # Calculate scroll position with easing
            if i < hold_start_frames:
                y_pos = 0  # Hold at top
            elif i >= total_frames - hold_end_frames:
                y_pos = max_y  # Hold at bottom
            else:
                # Ease-out cubic for natural scrolling
                progress = (i - hold_start_frames) / scroll_frames
                eased = 1 - (1 - progress) ** 3  # ease-out
                y_pos = int(eased * max_y)
            
            # Crop from screenshot
            frame = img.crop((0, y_pos, img_w, y_pos + vp_h))
            
            # Save as JPEG for speed (quality 95)
            frame_path = frames_dir / f'frame_{i:04d}.jpg'
            frame.save(frame_path, 'JPEG', quality=92)
            
            # Write concat entry
            concat.write(f"file '{frame_path.resolve()}'\n")
            concat.write(f"duration {1/fps:.4f}\n")
        
        # Last frame needs an extra reference for FFmpeg concat
        concat.write(f"file '{(frames_dir / f'frame_{total_frames-1:04d}.jpg').resolve()}'\n")
    
    log(f"   Generated {total_frames} frame crops")
    
    # Stitch into video
    log(f"   Stitching with FFmpeg...")
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat', '-safe', '0',
        '-i', str(frames_dir / 'concat.txt'),
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '18',
        '-pix_fmt', 'yuv420p',
        '-r', str(fps),
        str(output_path),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg: {r.stderr[-200:]}")
        return None
    
    if output_path.exists():
        size_mb = output_path.stat().st_size / 1024 / 1024
        log(f"✅ Video: {size_mb:.1f}MB")
        
        # Cleanup frames
        for f in frames_dir.glob("*.jpg"):
            f.unlink()
        
        return output_path
    return None

def add_overlay(video_path: Path, output_path: Path, title: str, source: str):
    """Add title and source overlay."""
    safe_title = title.replace(":", "\\:").replace("%", "\\\\%").replace("'", "'\\\\''")[:80]
    safe_source = source.replace(":", "\\:").replace("%", "\\\\%").replace("'", "'\\\\''")[:40]
    
    filter = (
        f"[0:v]drawbox=x=0:y=ih-140:w=iw:h=140:color=black@0.55:t=fill,"
        f"drawtext=text='{safe_title}':"
        "fontcolor=white:fontsize=28:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "x=(w-text_w)/2:y=ih-95:"
        "box=0,"
        f"drawtext=text='{safe_source}':"
        "fontcolor=#ff6600:fontsize=18:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
        "x=(w-text_w)/2:y=ih-55:"
        "box=0"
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
        info['bitrate_kb'] = int(fmt.get('bit_rate', 0)) / 1000
        return info
    except:
        return {}

if __name__ == '__main__':
    import requests
    
    log("📡 Finding content-rich articles...\n")
    
    r = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
    
    # Find articles and blog posts (not landing pages)
    content_domains = ['github.com', 'medium.com', 'arxiv.org', 'wikipedia.org',
                       'substack.com', 'blog.', 'arxiv.', 'techcrunch', 'arstechnica',
                       'theverge', 'wired.com', 'nature.com', 'science.org']
    
    found = None
    for sid in r.json()[:30]:
        try:
            item = requests.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                timeout=10
            ).json()
            url = item.get('url', '')
            if url and item.get('title') and item.get('score', 0) > 30:
                if any(d in url.lower() for d in content_domains):
                    found = item
                    log(f"📰 [{item['score']}] {item['title'][:70]}")
                    log(f"   {url}")
                    break
        except:
            continue
    
    if not found:
        # Use GitHub trending page as fallback
        found = {
            'title': 'GitHub Trending Repositories',
            'url': 'https://github.com/trending',
            'score': 999,
        }
        log(f"📰 GitHub Trending (fallback)")
    
    title = found['title']
    url = found['url']
    
    # Capture + scroll video
    ss_path = MEDIA_DIR / 'source_fullpage.png'
    screenshot, scroll_px = asyncio.run(get_fullpage_screenshot(url, ss_path))
    
    if not screenshot:
        log("❌ Screenshot failed")
        sys.exit(1)
    
    if scroll_px < 800:
        log(f"⚠️ Only {scroll_px}px scroll — video will be short")
    
    base = MEDIA_DIR / 'scroll_video_base.mp4'
    result = create_scroll_video(screenshot, base, scroll_px, duration=15)
    
    if not result:
        log("❌ Failed")
        sys.exit(1)
    
    # Add overlay
    final = MEDIA_DIR / 'scroll_video_final.mp4'
    branded = add_overlay(base, final, title, "via Codemurf Agent")
    
    # Show
    if branded:
        try: base.unlink()
        except: pass
        
        info = analyze_video(branded)
        if info:
            log(f"\n{'='*45}")
            log(f"✅ FINAL VIDEO")
            log(f"{'='*45}")
            log(f"📐 Resolution: {info.get('resolution', '?')}")
            log(f"⏱ Duration: {info.get('duration', 0):.1f}s")
            log(f"💾 Size: {info.get('size_mb', 0):.1f}MB")
            log(f"📊 Bitrate: {info.get('bitrate_kb', 0):.0f}kbps")
            log(f"🎞 FPS: {info.get('fps', 30)}")
        
        print(f"\n  MEDIA:{branded}")
    else:
        print(f"\n  MEDIA:{base}")
