#!/usr/bin/env python3
"""
Test scrolling video with MOBILE viewport for natural scrolling feel.
At 390x844 like iPhone, content stacks vertically = real scrolling.
Then scale up to 1080x1920 for final output.
"""
import subprocess, sys, json, os
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FRAMES_DIR = MEDIA_DIR / 'scroll_mobile_test'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def capture_mobile_scroll(url, name):
    """Mobile viewport, scroll through entire page, capture frames."""
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    for f in FRAMES_DIR.glob("fr_*.png"):
        f.unlink()
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        
        # Mobile viewport - content wraps, creates natural scrolling
        page = await browser.new_page(
            viewport={'width': 390, 'height': 844},  # iPhone 14 size
        )
        
        log(f"🌐 {name}")
        log(f"🔗 {url}")
        
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        page_height = await page.evaluate('document.body.scrollHeight')
        viewport_h = await page.evaluate('window.innerHeight')
        max_scroll = max(0, page_height - viewport_h)
        
        log(f"📄 Page: {page_height}px | Viewport: {viewport_h}px")
        log(f"📏 Scroll area: {max_scroll}px 🎯")
        
        if max_scroll < 2000:
            log(f"⚠️ Short page: {max_scroll}px scroll")
        else:
            log(f"✅ Good scroll distance!")
        
        # Capture frames at scroll positions - every ~120px for smooth feel
        step = max(40, min(150, max_scroll // 50))
        log(f"📸 Capturing ~{max_scroll // step} frames (step={step}px)...")
        
        frames = []
        current = 0
        idx = 0
        
        while current <= max_scroll:
            await page.evaluate(f'window.scrollTo(0, {current})')
            await page.wait_for_timeout(60)
            
            fp = FRAMES_DIR / f'fr_{idx:04d}.png'
            await page.screenshot(path=str(fp), full_page=False)
            
            if fp.exists() and fp.stat().st_size > 2000:
                frames.append(fp)
                idx += 1
                if idx % 10 == 0:
                    log(f"  Frame {idx}: scroll {current}/{max_scroll}")
            
            current += step
        
        await browser.close()
        log(f"✅ {len(frames)} frames")
        return frames, max_scroll

def make_video(frames, output, scroll_px):
    """Create smooth scrolling video, scale to 1080x1920."""
    if len(frames) < 3:
        log("❌ Too few frames")
        return None
    
    # Calculate duration based on scroll distance
    # 1000px = ~3s scroll time
    scroll_speed = 350  # px per second of video
    total_time = max(6, min(25, scroll_px / scroll_speed))
    
    # Each frame duration with easing (hold last frame)
    single_dur = total_time / len(frames)
    
    log(f"🎬 Creating {total_time:.0f}s video from {len(frames)} frames...")
    
    concat = FRAMES_DIR / 'c.txt'
    with open(concat, 'w') as f:
        for i, fr in enumerate(frames):
            dur = 1.5 if i == len(frames) - 1 else single_dur
            f.write(f"file '{fr.resolve()}'\n")
            f.write(f"duration {dur:.3f}\n")
        f.write(f"file '{frames[-1].resolve()}'\n")
    
    # Scale from 390x844 to 1080x1920 with high quality
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat', '-safe', '0',
        '-i', str(concat),
        '-vf', 'scale=1080:1920:flags=lanczos',
        '-c:v', 'libx264',
        '-preset', 'slow',  # Better quality for the upscale
        '-crf', '18',       # High quality
        '-pix_fmt', 'yuv420p',
        '-r', '30',
        str(output),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg: {r.stderr[-200:]}")
        return None
    
    if output.exists():
        size_mb = output.stat().st_size / 1024 / 1024
        log(f"✅ Video: {size_mb:.1f}MB")
        return output
    return None

if __name__ == '__main__':
    log("📡 Testing multiple content sources...\n")
    
    # Test different sites to find good scrolling candidates
    tests = [
        ("https://github.com/karpathy/LLM101n", "Karpathy LLM101n"),
        ("https://news.ycombinator.com/", "Hacker News"),
        ("https://github.com/trending", "GitHub Trending"),
    ]
    
    results = []
    
    for url, name in tests:
        log(f"{'─'*45}")
        log(f"Testing: {name}")
        log(f"{'─'*45}")
        
        frames, scroll = asyncio.run(capture_mobile_scroll(url, name))
        
        if len(frames) > 10 and scroll > 1000:
            out = MEDIA_DIR / f'scroll_mobile_{name[:15].lower().replace(" ","_").replace("/","_")}.mp4'
            result = make_video(frames, out, scroll)
            
            if result:
                info = subprocess.run([
                    'ffprobe', '-v', 'quiet', '-print_format', 'json',
                    '-show_format', '-show_streams', str(out),
                ], capture_output=True, text=True, timeout=5)
                d = json.loads(info.stdout)
                s = d['streams'][0]
                dur = float(d['format']['duration'])
                log(f"✅ {name}: {s['width']}x{s['height']}, {dur:.0f}s, {int(d['format']['size'])/1024/1024:.1f}MB")
                results.append((name, out, scroll, dur))
        
        log("")
    
    if results:
        log(f"\n{'='*45}")
        log("RESULTS:")
        log(f"{'='*45}")
        for name, path, scroll, dur in results:
            log(f"  ✅ {name}: {scroll}px scroll, {dur:.0f}s video")
            print(f"  MEDIA:{path}")
