#!/usr/bin/env python3
"""Test real scrolling video from a website using Playwright + FFmpeg.

Takes MANY screenshots while scrolling through a page, then stitches into
a smooth scrolling video at 30fps.
"""
import subprocess, sys, json, tempfile, os, time, shutil
from pathlib import Path

WORKDIR = Path('/home/ubuntu/verticals')
OUTPUT = Path.home() / '.verticals' / 'media' / 'test_scroll.mp4'
FRAMES_DIR = Path.home() / '.verticals' / 'media' / 'scroll_frames'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

def ensure_playwright():
    """Make sure playwright browser is installed."""
    r = subprocess.run(
        [sys.executable, '-m', 'playwright', 'install', 'chromium'],
        capture_output=True, text=True, timeout=120
    )
    if r.returncode != 0:
        log(f"⚠️ Playwright install: {r.stderr[:200]}")
    else:
        log("✅ Playwright chromium ready")

def capture_scroll_frames(url: str, viewport_w=540, viewport_h=960, step_px=200):
    """
    Open webpage, scroll through content, capture screenshots at each step.
    Uses portrait-ish viewport (540x960), scrolls step_px at a time.
    Returns list of frame paths.
    """
    import asyncio
    from playwright.async_api import async_playwright

    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    
    # Clear old frames
    for f in FRAMES_DIR.glob("*.png"):
        f.unlink()
    
    frames = []
    
    async def _capture():
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                channel='chrome',  # Use existing Google Chrome
            )
            page = await browser.new_page(
                viewport={'width': viewport_w, 'height': viewport_h},
            )
            
            log(f"🌐 Navigating to {url}")
            try:
                await page.goto(url, wait_until='networkidle', timeout=30000)
            except:
                await page.goto(url, wait_until='load', timeout=30000)
            
            await page.wait_for_timeout(2000)  # Let render settle
            
            # Get page height
            page_height = await page.evaluate('document.body.scrollHeight')
            scroll_height = await page.evaluate('window.innerHeight')
            max_scroll = max(0, page_height - scroll_height)
            
            log(f"📄 Page height: {page_height}px, max scroll: {max_scroll}px")
            
            # Scroll step by step and capture
            current = 0
            shot_idx = 0
            while current <= max_scroll:
                # Scroll
                await page.evaluate(f'window.scrollTo(0, {current})')
                await page.wait_for_timeout(100)  # Let images/lazy-load settle
                
                # Screenshot
                frame_path = FRAMES_DIR / f'frame_{shot_idx:04d}.png'
                await page.screenshot(path=str(frame_path), full_page=False)
                
                if frame_path.exists() and frame_path.stat().st_size > 2000:
                    frames.append(frame_path)
                    shot_idx += 1
                    if shot_idx % 5 == 0:
                        log(f"📸 Frame {shot_idx}: scroll {current}/{max_scroll}")
                else:
                    log(f"⚠️ Small/bad frame at scroll {current}")
                
                current += step_px
            
            await browser.close()
            log(f"📸 Total frames captured: {len(frames)}")
    
    asyncio.run(_capture())
    return frames

def frames_to_video(frames: list[Path], output: Path, fps=30):
    """Stitch frames into a smooth video. Repeat frames for smooth slow scroll."""
    if not frames:
        log("❌ No frames to convert")
        return None
    
    # For smooth scrolling, we need to hold each frame for a few frames
    # At 30fps, if we have N screenshots, each should last ~2-3 frames
    # for a natural scroll feel
    
    # Create a concat file for FFmpeg
    concat_file = FRAMES_DIR / 'concat.txt'
    
    with open(concat_file, 'w') as f:
        for i, frame in enumerate(frames):
            # Each frame holds for 2 frames at 30fps for smooth scroll
            if i == 0:
                # First frame holds a bit longer
                duration = 5
            elif i == len(frames) - 1:
                # Last frame holds a bit longer
                duration = 5
            else:
                # Middle frames: 2 frames each at 30fps
                duration = 3
            f.write(f"file '{frame.resolve()}'\n")
            f.write(f"duration {duration/30:.3f}\n")
        # Last frame needs to be written again for ffmpeg concat
        f.write(f"file '{frames[-1].resolve()}'\n")
    
    # Also add some Ken Burns zoom effect for more video-like feel
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat',
        '-safe', '0',
        '-i', str(concat_file),
        '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p',
        '-preset', 'fast',
        '-crf', '20',
        '-r', str(fps),
        '-vf', 'scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black',
        str(output),
    ]
    
    log(f"🎬 Running FFmpeg...")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg error: {r.stderr[-300:]}")
        return None
    
    if output.exists():
        size_mb = output.stat().st_size / 1024 / 1024
        log(f"✅ Video created: {output} ({size_mb:.1f}MB)")
        return output
    
    return None

def video_info(path: Path):
    """Get video metadata."""
    r = subprocess.run([
        FFMPEG, '-i', str(path),
        '-f', 'null', '-',
    ], capture_output=True, text=True, timeout=10)
    # Parse output
    for line in r.stderr.splitlines():
        if 'Stream' in line and 'Video' in line:
            log(f"🎥 {line.strip()}")
        if 'Duration' in line:
            log(f"⏱ {line.strip()}")
    return r.stderr

if __name__ == '__main__':
    # Ensure Playwright
    ensure_playwright()
    
    # 1. Get real content from HN
    log("\n📡 Fetching trending content...")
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
        if item.get('url') and item.get('title'):
            items.append(item)
        if len(items) >= 3:
            break
    
    if not items:
        log("❌ No HN items found")
        sys.exit(1)
    
    best = items[0]
    log(f"\n📰 {best['title']}")
    log(f"🔗 {best['url']}")
    
    # 2. Capture scrolling frames
    log(f"\n🎥 Capturing browser scroll video...")
    frames = capture_scroll_frames(best['url'], viewport_w=540, viewport_h=960, step_px=250)
    
    if len(frames) < 3:
        log("❌ Not enough frames captured")
        sys.exit(1)
    
    # 3. Convert to video
    log(f"\n🎬 Creating scrolling video...")
    result = frames_to_video(frames, OUTPUT, fps=30)
    
    if result:
        log(f"\n✅ VIDEO READY: {OUTPUT}")
        info = video_info(OUTPUT)
        
        # Also generate a side-by-side or overlay version with text
        log(f"\n🎬 Done! File: {OUTPUT}")
        print(f"\n  MEDIA:{OUTPUT}")
    else:
        log("❌ Failed to create video")
