#!/usr/bin/env python3
"""
Quick test: Direct FFmpeg pan/scroll over a full-page screenshot.
Much faster than frame-by-frame approach.
"""
import subprocess, sys, json
from pathlib import Path

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'

def log(msg): print(f"  {msg}", flush=True)

# Use a long page we already have, or find one
# First let's test with Karpathy's GitHub README (should be long)
test_url = "https://github.com/karpathy/LLM101n"

log(f"Testing: {test_url}")

# Take full-page screenshot first
import asyncio
from playwright.async_api import async_playwright

async def get_screenshot(url):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'])
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        await page.goto(url, wait_until='networkidle', timeout=30000)
        await page.wait_for_timeout(3000)
        h = await page.evaluate('document.body.scrollHeight')
        vh = await page.evaluate('window.innerHeight')
        scroll = max(0, h - vh)
        log(f"📄 Page: {h}px, Scroll: {scroll}px")
        out = MEDIA_DIR / 'test_fullpage.png'
        await page.screenshot(path=str(out), full_page=True)
        await browser.close()
        return out, scroll

ss, scroll_px = asyncio.run(get_screenshot(test_url))
log(f"✅ Screenshot: {ss} ({ss.stat().st_size//1024}KB)")

# Test FFmpeg crop expression approach
# Ease-out scroll: crop window moves from y=0 to y=scroll_px over the duration
duration = 15
hold_start = 1.0
hold_end = 1.5
scroll_time = duration - hold_start - hold_end

# FFmpeg expression using 't' (time) and 'nh' (input height)
# Scroll position as function of time:
# t < hold_start: 0
# t > duration - hold_end: scroll_px
# else: (t-hold_start)/scroll_time * scroll_px (with easing)

# But FFmpeg's if() function uses lt/gt/and/or syntax
# Simpler: just linear scroll with hold at ends
# crop=1080:1920:0:(t/15*scroll_px) - but this starts scrolling immediately

# Let's try the simplest approach first
exp = (
    f"'if(lt(t,{hold_start}),0,"
    f"if(gt(t,{duration-hold_end}),{scroll_px},"
    f"(t-{hold_start})/({duration-hold_start-hold_end})*{scroll_px}))'"
)

log(f"\n🎬 Testing FFmpeg crop scroll approach...")
log(f"   Scroll: {scroll_px}px over {scroll_time:.1f}s")

# Test FFmpeg crop expression
# Remove 'quotes and use simpler expression
# Actually let's try putting the expression directly
test_cmd = [
    FFMPEG, '-y',
    '-i', str(ss),
    '-vf', f"crop=1080:1920:0:'if(lt(t\\,{hold_start})\\,0\\,if(gt(t\\,{duration-hold_end})\\,{scroll_px}\\,min((t-{hold_start})*{scroll_px/scroll_time}\\,{scroll_px})))'",
    '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
    '-pix_fmt', 'yuv420p',
    '-t', str(duration),
    '-r', '30',
    str(MEDIA_DIR / 'test_crop_scroll.mp4'),
]

log(f"Running: ffmpeg -i test_fullpage.png -vf crop...")
r = subprocess.run(test_cmd, capture_output=True, text=True, timeout=120)

if r.returncode == 0:
    out = MEDIA_DIR / 'test_crop_scroll.mp4'
    if out.exists():
        size = out.stat().st_size / 1024 / 1024
        info = subprocess.run(['ffprobe', '-v', 'quiet', '-print_format', 'json',
            '-show_format', str(out)], capture_output=True, text=True, timeout=3)
        d = json.loads(info.stdout)['format']
        log(f"✅ SUCCESS! Video: {size:.1f}MB, {d['duration']}s")
        print(f"\n  MEDIA:{out}")
    else:
        log("⚠️ Output not found")
else:
    log(f"❌ FFmpeg stderr: {r.stderr[:500]}")
    log(f"❌ FFmpeg stdout: {r.stdout[:500]}")
