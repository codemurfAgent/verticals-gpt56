#!/usr/bin/env python3
"""
Real scrolling video from websites — takes multiple screenshots while scrolling
through a real webpage, then creates smooth scrolling video with FFmpeg.

Features:
- Smooth scrolling through real website content
- Readable text at 1080x1920
- Highlighting important content
- Brand overlay with title/source
"""
import subprocess, sys, json, os, time, re
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
OUTPUT = MEDIA_DIR / 'browser_scroll_demo.mp4'
FRAMES_DIR = MEDIA_DIR / 'scroll_frames_pro'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def capture_smooth_scroll_frames(url: str, out_dir: Path, fps=30, scroll_duration=12):
    """
    Open a webpage, scroll through it smoothly taking many screenshots.
    Uses 1080x1920 viewport for readable text.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("frame_*.png"):
        f.unlink()
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        
        page = await browser.new_page(
            viewport={'width': 1080, 'height': 1920},
            device_scale_factor=1,
        )
        
        log(f"🌐 Navigating...")
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)  # Let everything render
        
        # Get page height
        page_height = await page.evaluate('document.body.scrollHeight')
        viewport_height = await page.evaluate('window.innerHeight')
        
        # Limit reasonable scroll area
        max_scroll = max(0, min(page_height - viewport_height, 20000))
        
        log(f"📄 Page: {page_height}px tall, scrolling {max_scroll}px")
        
        # Calculate total frames at target FPS
        total_frames = fps * scroll_duration  # e.g., 360 for 12s at 30fps
        
        # For smoother scrolling, we take screenshots at unique scroll positions
        # then interpolate in FFmpeg. But Playwright screenshots are slow,
        # so we take fewer frames and let FFmpeg do optical flow? No, just more frames.
        
        # Take a screenshot at every scroll position
        # We capture about 60 positions for smooth scrolling
        num_positions = min(80, total_frames // 3)
        scroll_step = max(1, max_scroll // num_positions)
        
        log(f"📸 Capturing {num_positions} frames (step={scroll_step}px)...")
        
        frames = []
        current = 0
        shot_idx = 0
        
        # Start from the very top
        for i in range(num_positions + 1):
            await page.evaluate(f'window.scrollTo(0, {current})')
            await page.wait_for_timeout(80)  # Let lazy content load
            
            frame_path = out_dir / f'frame_{shot_idx:04d}.png'
            await page.screenshot(path=str(frame_path), full_page=False)
            
            if frame_path.exists() and frame_path.stat().st_size > 3000:
                frames.append(frame_path)
                shot_idx += 1
                if shot_idx % 10 == 0:
                    log(f"  Frame {shot_idx}/{num_positions} ({current}/{max_scroll}px)")
            else:
                log(f"  ⚠️ Bad frame at scroll {current}")
            
            current = min(current + scroll_step, max_scroll)
        
        await browser.close()
        
        log(f"✅ Captured {len(frames)} frames")
        return frames

def create_smooth_scroll_video(frames: list[Path], output: Path, target_fps=30):
    """Create a smooth scrolling video from frames using FFmpeg."""
    if len(frames) < 3:
        log("❌ Too few frames")
        return None
    
    log(f"🎬 Creating video from {len(frames)} frames...")
    
    # Approach: Create concat file with frame durations
    # Each frame holds for ~3-4 video frames for smooth feel
    total_frames_needed = len(frames) * 4  # 4 video frames per source frame
    single_duration = 4 / target_fps  # seconds each source frame appears
    
    concat_file = FRAMES_DIR / 'concat.txt'
    with open(concat_file, 'w') as f:
        for i, frame in enumerate(frames):
            # First and last frames hold longer
            if i == 0:
                dur = 0.5  # 0.5s hold at start
            elif i == len(frames) - 1:
                dur = 1.0  # 1s hold at end
            else:
                dur = single_duration
            f.write(f"file '{frame.resolve()}'\n")
            f.write(f"duration {dur:.3f}\n")
        # FFmpeg concat needs last frame referenced twice
        f.write(f"file '{frames[-1].resolve()}'\n")
    
    # Build video with subtle Ken Burns zoom for motion feel
    filter_chain = (
        # Add slight Ken Burns zoom-in (goes from 1.0 to 1.03)
        "[0:v]scale=1100:1960:flags=lanczos,"
        "crop=1080:1920,"
        # Overlay gradient at bottom for text readability
        "drawtext=text='':fontsize=1"  # dummy, we'll add titles later
    )
    
    # Simpler approach: just stitch frames and add branded overlay
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat',
        '-safe', '0',
        '-i', str(concat_file),
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '20',
        '-pix_fmt', 'yuv420p',
        '-r', str(target_fps),
        str(output),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg error: {r.stderr[-300:]}")
        return None
    
    if output.exists():
        return output
    return None

def add_text_overlay(video_path: Path, output_path: Path, title: str, source: str):
    """Add title and source text overlay to the video."""
    # Escape text for FFmpeg drawtext
    title = title.replace("'", "'\\\\''").replace(":", "\\:")
    source = source.replace("'", "'\\\\''").replace(":", "\\:")
    
    # Truncate title for display
    display_title = title[:80] if len(title) > 80 else title
    
    filter_complex = (
        # Bottom gradient bar for text readability
        "[0:v]drawbox=x=0:y=ih-120:w=iw:h=120:color=black@0.6:t=fill,"
        # Title text
        f"drawtext=text='{display_title}':"
        "fontcolor=white:fontsize=32:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "x=(w-text_w)/2:y=ih-100:"
        "box=0,"
        # Source label
        f"drawtext=text='{source}':"
        "fontcolor=#ff6600:fontsize=20:"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
        "x=(w-text_w)/2:y=ih-50:"
        "box=0"
    )
    
    cmd = [
        FFMPEG, '-y',
        '-i', str(video_path),
        '-vf', filter_complex,
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '22',
        '-pix_fmt', 'yuv420p',
        str(output_path),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"⚠️ Overlay error: {r.stderr[-200:]}")
        # Return original if overlay fails
        if output_path != video_path:
            import shutil
            shutil.copy(video_path, output_path)
        return video_path
    
    if output_path.exists():
        return output_path
    return video_path

def analyze_video(path: Path) -> dict:
    """Get video metadata."""
    r = subprocess.run([
        'ffprobe', '-v', 'quiet', '-print_format', 'json',
        '-show_format', '-show_streams', str(path),
    ], capture_output=True, text=True, timeout=10)
    
    try:
        data = json.loads(r.stdout)
        info = {}
        for s in data.get('streams', []):
            if s['codec_type'] == 'video':
                info['resolution'] = f"{s['width']}x{s['height']}"
                info['codec'] = s['codec_name']
                num, den = s.get('r_frame_rate', '30/1').split('/')
                info['fps'] = float(num) / float(den)
        
        fmt = data.get('format', {})
        info['duration'] = float(fmt.get('duration', 0))
        info['size_mb'] = int(fmt.get('size', 0)) / 1024 / 1024
        info['bitrate_kb'] = int(fmt.get('bit_rate', 0)) / 1000
        return info
    except:
        return {}

if __name__ == '__main__':
    # 1. Fetch real HN content
    log("📡 Fetching trending content...")
    import requests
    
    r = requests.get(
        "https://hacker-news.firebaseio.com/v0/topstories.json",
        timeout=10
    )
    top_ids = r.json()[:5]
    
    items = []
    for sid in top_ids:
        item = requests.get(
            f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
            timeout=10
        ).json()
        if item.get('url') and item.get('title') and item.get('score', 0) > 30:
            item['source'] = 'Hacker News'
            items.append(item)
        if len(items) >= 2:
            break
    
    if not items:
        log("❌ No content found")
        sys.exit(1)
    
    best = items[0]
    title = best['title']
    url = best['url']
    source = "Hacker News"
    
    log(f"📰 {title}")
    log(f"🔗 {url}")
    
    # 2. Capture frames
    log(f"\n🎥 Capturing smooth scroll video...")
    frames = asyncio.run(capture_smooth_scroll_frames(url, FRAMES_DIR, scroll_duration=12))
    
    if len(frames) < 5:
        log("❌ Not enough frames")
        sys.exit(1)
    
    # 3. Create video
    log(f"\n🎬 Creating scrolling video...")
    base_video = OUTPUT.parent / 'base_scroll.mp4'
    result = create_smooth_scroll_video(frames, base_video)
    
    if not result:
        log("❌ Video creation failed")
        sys.exit(1)
    
    # 4. Add text overlay
    log(f"📝 Adding title overlay...")
    final = add_text_overlay(base_video, OUTPUT, title, source)
    
    # 5. Report
    info = analyze_video(final or OUTPUT)
    if info:
        log(f"\n✅ FINAL VIDEO SPECS:")
        log(f"   📐 Resolution: {info.get('resolution', '?')}")
        log(f"   ⏱ Duration: {info.get('duration', 0):.1f}s")
        log(f"   💾 Size: {info.get('size_mb', 0):.1f}MB")
        log(f"   📊 Bitrate: {info.get('bitrate_kb', 0):.0f}kbps")
        log(f"   🎞 FPS: {info.get('fps', 30)}")
    
    print(f"\n  📁 File: {OUTPUT}")
    print(f"  MEDIA:{OUTPUT}")
    
    # Cleanup base
    if base_video.exists() and OUTPUT.exists():
        base_video.unlink()
