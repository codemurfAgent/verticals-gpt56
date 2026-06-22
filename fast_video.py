#!/usr/bin/env python3
"""
Fast video generator: Pillow crops + single FFmpeg concat.
No per-frame FFmpeg calls. Much faster.
"""
import subprocess, sys, json, os
from pathlib import Path
from PIL import Image
from concurrent.futures import ThreadPoolExecutor
import asyncio
from playwright.async_api import async_playwright

sys.path.insert(0, '/home/ubuntu/verticals')
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'fast_video'
FFMPEG = 'ffmpeg'
FPS = 30
WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    print(f"  {msg}", flush=True)

# YouTuber script
SCRIPT = "Hey everyone, check this out. This is Recall, a project memory system for Claude Code. Every time you end a session, it automatically saves your context as a markdown file. So you can come back and continue right where you left off. No more lost context. It is fully local, privacy first, and it is open source. Definitely worth checking out."

# Headings from the repo page
HEADINGS = [
    (1135, "Recall - fully-local project memory"),
    (1364, "Why Recall"),
    (1972, "Does not Claude Code already have memory"),
    (2912, "How it works"),
    (3411, "The summarizer"),
    (3863, "Commands"),
    (4603, "Privacy and security"),
    (5322, "Committing .recall"),
]

# Step 1: Generate audio
log("Step 1: Voiceover...")
audio = generate_voiceover(script=SCRIPT, out_dir=WORK_DIR, lang='en',
    provider='edge', voice_config={'voice_id': 'en-US-GuyNeural'})
r = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
    '-show_format', str(audio)], capture_output=True, text=True, timeout=3)
audio_dur = float(json.loads(r.stdout)['format']['duration'])
log(f"  Audio: {audio_dur:.1f}s")

# Step 2: Get source screenshot
ss = MEDIA_DIR / 'pro_video' / 'source.png'
if not ss.exists():
    log("Capturing page...")
    async def cap():
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, channel='chrome',
                args=['--no-sandbox','--disable-gpu','--disable-dev-shm-usage'])
            page = await browser.new_page(viewport={'width':1080,'height':1920})
            await page.goto("https://github.com/raiyanyahya/recall", wait_until='networkidle', timeout=30000)
            await page.wait_for_timeout(3000)
            await page.screenshot(path=str(ss), full_page=True)
            await browser.close()
    asyncio.run(cap())

img = Image.open(ss)
IMG_H = img.height
log(f"Source: {img.size[0]}x{img.size[1]}")

# Step 3: Build frame plan (all frames in memory)
log(f"\nStep 2: Building {len(HEADINGS)} zoom targets...")
total_dur = audio_dur
num_targets = min(6, len(HEADINGS))

# Scene plan: [(type, y_pos, zoom, duration)]
plan = []
plan.append(('scroll', 800, 1.0, total_dur * 0.1))  # intro scroll

targets = HEADINGS[:num_targets]
seg_dur = total_dur * 0.85 / num_targets  # leave 15% for intro+outro

prev_y = 0
for i, (hy, label) in enumerate(targets):
    view_y = max(0, hy - 200)
    
    # Scroll from previous position
    plan.append(('scroll', view_y, 1.0, seg_dur * 0.15))
    
    # Zoom IN and HOLD (1.8x zoom for readable text)
    # At 1.8x: crop 600x1067, scale to 1080x1920
    # crop_x=65 to show left-aligned heading
    plan.append(('zoom_hold', view_y, 1.8, seg_dur * 0.85))
    prev_y = view_y

plan.append(('scroll', 6200, 1.0, total_dur * 0.05))  # outro

# Step 4: Generate all frames with Pillow (FAST)
log(f"\nStep 3: Generating frames...")
total_frames = sum(int(d * FPS) for _, _, _, d in plan)
log(f"  Total: {total_frames} frames ({total_frames/FPS:.0f}s)")

frames_dir = WORK_DIR / 'frames'
frames_dir.mkdir(exist_ok=True)

fi = 0  # frame index
current_y = 0

with open(frames_dir / 'concat.txt', 'w') as concat:
    for ptype, y_pos, zoom, dur in plan:
        n = int(dur * FPS)
        if n < 1:
            n = 1
        
        if ptype == 'scroll':
            y_start = current_y
            y_end = y_pos
            
            for f in range(n):
                progress = (f + 1) / n
                y = int(y_start + (y_end - y_start) * progress)
                y = max(0, min(y, IMG_H - 1920))
                
                crop = img.crop((0, y, 1080, y + 1920))
                fp = frames_dir / f'f_{fi:06d}.jpg'
                crop.save(fp, 'JPEG', quality=90)
                concat.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
            
            current_y = y_end
        
        elif ptype == 'zoom_hold':
            y = y_pos
            zoom_lvl = zoom
            
            # At 1.8x zoom: show 600x1067 of source, scaled to 1080x1920
            crop_w = int(1080 / zoom_lvl)  # 600
            crop_h = int(1920 / zoom_lvl)  # 1067
            
            # Position to show heading text (which is at x=65-80, left-aligned)
            crop_x = 65  # show from left edge of heading
            # But ensure crop doesn't go past image edge
            crop_x = min(crop_x, 1080 - crop_w)
            
            # Position y so heading is in upper portion
            crop_y = max(0, min(y - int(crop_h * 0.25), IMG_H - crop_h))
            
            # All frames in this segment are the SAME (zoom hold)
            for f in range(n):
                cropped = img.crop((crop_x, crop_y, crop_x + crop_w, crop_y + crop_h))
                scaled = cropped.resize((1080, 1920), Image.LANCZOS)
                fp = frames_dir / f'f_{fi:06d}.jpg'
                scaled.save(fp, 'JPEG', quality=90)
                concat.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
    
    # Last frame ref
    concat.write(f"file '{(frames_dir / f'f_{fi-1:06d}.jpg').resolve()}'\n")

log(f"  Generated {fi} frames")

# Step 5: Stitch with FFmpeg
log(f"\nStep 4: Stitching...")
base_video = WORK_DIR / 'base_video.mp4'
r = subprocess.run([
    FFMPEG, '-y', '-f', 'concat', '-safe', '0',
    '-i', str(frames_dir / 'concat.txt'),
    '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
    '-pix_fmt', 'yuv420p', '-r', str(FPS),
    str(base_video),
], capture_output=True, text=True, timeout=120)

if r.returncode != 0:
    log(f"❌ Stitch: {r.stderr[-200:]}")
    sys.exit(1)

log(f"  Base: {base_video.stat().st_size/1024/1024:.1f}MB")

# Clean up frames
for f in frames_dir.glob("f_*.jpg"): f.unlink()

# Step 6: Captions
log(f"\nStep 5: Captions...")
caps = generate_captions(
    audio_path=str(audio),
    work_dir=WORK_DIR,
    lang='en',
    highlight_color='#00FF88',
    words_per_group=3,
    font_family='Arial',
    font_size=96,
)
ass_path = caps.get('ass_path', '') if caps else ''

# Step 7: Assemble with audio + captions + music
log(f"\nStep 6: Final assembly...")
final = MEDIA_DIR / 'fast_final_video.mp4'
music = Path('/home/ubuntu/verticals/music/ambient_track.mp3')

if music.exists() and ass_path:
    cmd = [
        FFMPEG, '-y',
        '-i', str(base_video), '-i', str(audio), '-i', str(music),
        '-filter_complex', (
            '[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];'
            '[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,'
            'volume=0.10[a2];'
            '[a1][a2]amix=inputs=2:duration=first[audioout]'
        ),
        '-map', '0:v', '-map', '[audioout]',
        '-vf', f"ass='{ass_path}'",
        '-c:v', 'libx264', '-preset', 'slow', '-crf', '16',
        '-c:a', 'aac', '-b:a', '128k',
        '-pix_fmt', 'yuv420p',
        '-shortest', str(final),
    ]
elif ass_path:
    cmd = [FFMPEG, '-y', '-i', str(base_video), '-i', str(audio),
           '-vf', f"ass='{ass_path}'",
           '-c:v', 'libx264', '-preset', 'slow', '-crf', '16',
           '-c:a', 'aac',
           '-shortest', str(final)]
else:
    cmd = [FFMPEG, '-y', '-i', str(base_video), '-i', str(audio),
           '-c:v', 'copy', '-c:a', 'aac',
           '-shortest', str(final)]

r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

if final.exists():
    d = json.loads(subprocess.run(['ffprobe','-v','quiet','-print_format','json',
        '-show_format', str(final)], capture_output=True, text=True, timeout=3).stdout)
    dur = float(d['format']['duration'])
    sz = final.stat().st_size/1024/1024
    
    # Verification frames
    log(f"\nStep 7: Verification...")
    vf = MEDIA_DIR / 'verify_frames'
    vf.mkdir(exist_ok=True)
    for ts in [1, 3, 6, 9, 12, 15, 18, 21]:
        out = vf / f'v_{ts}s.jpg'
        subprocess.run([FFMPEG, '-y', '-i', str(final),
            '-vf', f'select=gte(t\\,{ts})', '-frames:v', '1',
            str(out)], capture_output=True, timeout=5)
        if out.exists():
            log(f"  {ts}s: {out.stat().st_size//1024}KB")
    
    log(f"\n{'='*45}")
    log(f"✅ FAST VIDEO READY!")
    log(f"{'='*45}")
    log(f"📐 1080x1920 | {dur:.0f}s | {sz:.1f}MB")
    log(f"🎤 Natural voiceover ({audio_dur:.0f}s)")
    log(f"📝 ASS captions: {'✅' if ass_path else '❌'}")
    log(f"🎵 Background music: {'✅' if music.exists() else '❌'}")
    log(f"🔍 Zoom: 1.8x on {num_targets} headings")
    print(f"\n  MEDIA:{final}")
