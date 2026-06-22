#!/usr/bin/env python3
"""
Quick test: capture scrolling video from a content-rich page.
Picks the best HN article with long content.
"""
import subprocess, sys, json, os, time, re
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FRAMES_DIR = MEDIA_DIR / 'scroll_test_frames'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def test_scroll(url, name):
    """Open page, measure, capture frames scrolling from top to bottom."""
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    for f in FRAMES_DIR.glob("*.png"):
        f.unlink()
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        
        page = await browser.new_page(
            viewport={'width': 1080, 'height': 1920},
        )
        
        log(f"🌐 {name}")
        log(f"🔗 {url}")
        
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        # Get page info
        page_height = await page.evaluate('document.body.scrollHeight')
        viewport = await page.evaluate('window.innerHeight')
        max_scroll = max(0, page_height - viewport)
        
        log(f"📄 Page: {page_height}px, Viewport: {viewport}px")
        log(f"📏 Scroll area: {max_scroll}px")
        
        if max_scroll < 500:
            log(f"⚠️ Very short page! Only {max_scroll}px scrollable")
        
        # Capture frames at every 100px for a good scrolling effect
        step = min(150, max(20, max_scroll // 60))
        log(f"📸 Capturing every {step}px...")
        
        frames = []
        current = 0
        idx = 0
        while current <= max_scroll:
            await page.evaluate(f'window.scrollTo(0, {current})')
            await page.wait_for_timeout(50)
            
            fp = FRAMES_DIR / f'fr_{idx:04d}.png'
            await page.screenshot(path=str(fp), full_page=False)
            
            if fp.exists() and fp.stat().st_size > 3000:
                frames.append(fp)
                idx += 1
                if idx % 15 == 0:
                    log(f"  Frame {idx}: scroll {current}/{max_scroll}")
            
            current += step
        
        await browser.close()
        
        log(f"✅ {len(frames)} frames captured")
        return frames, page_height, max_scroll

def make_video(frames, output, scroll_px):
    """Create scrolling video from frames."""
    if len(frames) < 3:
        return None
    
    # Each frame = ~4 video frames at 30fps for smooth scroll
    # Longer pages get fewer holds per frame (faster scroll)
    total_time = min(20, max(8, scroll_px / 80))  # 8-20s based on scroll distance
    
    single_dur = max(0.05, total_time / len(frames))
    
    concat = FRAMES_DIR / 'c.txt'
    with open(concat, 'w') as f:
        for i, fr in enumerate(frames):
            dur = 1.0 if i == len(frames) - 1 else single_dur
            f.write(f"file '{fr.resolve()}'\n")
            f.write(f"duration {dur:.3f}\n")
        f.write(f"file '{frames[-1].resolve()}'\n")
    
    log(f"🎬 Creating video ({total_time:.0f}s, {len(frames)} frames)...")
    
    cmd = [
        FFMPEG, '-y',
        '-f', 'concat', '-safe', '0',
        '-i', str(concat),
        '-c:v', 'libx264',
        '-preset', 'fast', '-crf', '20',
        '-pix_fmt', 'yuv420p', '-r', '30',
        str(output),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    
    if r.returncode != 0:
        log(f"❌ FFmpeg: {r.stderr[-200:]}")
        return None
    
    if output.exists():
        return output
    return None

if __name__ == '__main__':
    # Use a known content-rich URL
    test_urls = [
        ("https://github.com/karpathy/LLM101n", "GitHub: LLM101n by Karpathy"),
        ("https://arstechnica.com/", "Ars Technica news"),
        ("https://news.ycombinator.com/", "Hacker News home"),
    ]
    
    for url, name in test_urls:
        log(f"\n{'='*50}")
        log(f"Testing: {name}")
        log(f"{'='*50}")
        
        frames, page_h, scroll = asyncio.run(test_scroll(url, name))
        
        if len(frames) > 5:
            out = MEDIA_DIR / f'scroll_test_{name[:20].lower().replace(" ","_")}.mp4'
            result = make_video(frames, out, scroll)
            
            if result:
                info = subprocess.run([
                    'ffprobe', '-v', 'quiet', '-print_format', 'json',
                    '-show_format', '-show_streams', str(out),
                ], capture_output=True, text=True, timeout=5)
                d = json.loads(info.stdout)
                s = d['streams'][0]
                log(f"✅ Video: {s['width']}x{s['height']}, {d['format']['duration']}s, {int(d['format']['size'])/1024/1024:.1f}MB")
                print(f"\n  MEDIA:{out}")
            else:
                log(f"❌ Failed to make video")
        else:
            log(f"❌ Too few frames ({len(frames)})")
        
        break  # Just test one for now
