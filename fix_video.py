#!/usr/bin/env python3
"""
PROPER video: crop-based scrolling + zoom.
No zoompan (wrong behavior on tall images).
Uses FFmpeg crop + scale for clean results.
"""
import subprocess, sys, json, os
from pathlib import Path
import asyncio
from playwright.async_api import async_playwright

sys.path.insert(0, '/home/ubuntu/verticals')
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'pro_fix'
FFMPEG = 'ffmpeg'
FPS = 30
WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    print(f"  {msg}", flush=True)

# Script (YouTuber style)
SCRIPT = "Hey everyone, check this out. This is Recall, a project memory system for Claude Code. Every time you end a session, it automatically saves your context as a markdown file. So you can come back and continue right where you left off. No more lost context. It is fully local, privacy first, and it is open source. Definitely worth checking out."

# Headings from the page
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

# Step 1: Generate voiceover (get exact duration first)
log("Step 1: Voiceover...")
audio = generate_voiceover(script=SCRIPT, out_dir=WORK_DIR, lang='en',
    provider='edge', voice_config={'voice_id': 'en-US-GuyNeural'})

r = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
    '-show_format', str(audio)], capture_output=True, text=True, timeout=3)
audio_dur = float(json.loads(r.stdout)['format']['duration'])
log(f"  Audio: {audio_dur:.1f}s ({len(SCRIPT.split())} words)")

# Step 2: Take screenshot if needed
ss = MEDIA_DIR / 'pro_video' / 'source.png'
if not ss.exists():
    log("Need to capture page...")
    # Quick capture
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
    
log(f"Source: {ss} ({ss.stat().st_size//1024}KB)")

# Step 3: Build scenes with EXACT timing matching audio
total_dur = audio_dur
num_highlights = min(6, len(HEADINGS))
seg_dur = total_dur / (num_highlights + 2)  # intro + highlights + outro

log(f"\nStep 2: Building {num_highlights+2} scenes ({seg_dur:.1f}s each)...")

scenes = []
# Intro: scroll from top to first content
scenes.append({'action': 'scroll', 'y_start': 0, 'y_end': 800, 'zoom': 1.0, 'dur': seg_dur * 0.7})

targets = HEADINGS[:num_highlights]
for i, (hy, label) in enumerate(targets):
    # Position heading in upper portion of viewport
    view_y = max(0, hy - 250)
    
    # Scroll to heading (normal zoom)
    scenes.append({'action': 'scroll', 'y_start': None, 'y_end': view_y, 'zoom': 1.0, 'dur': seg_dur * 0.2})
    
    # ZOOM IN on heading: show at 2.0x so text is LARGE
    # At 2.0x: crop 540x960 and scale to 1080x1920
    # crop_x = position to show the heading text (which starts at about x=80)
    scenes.append({'action': 'zoom_hold', 'y': view_y, 'zoom': 2.0, 
                   'crop_x': 80, 'dur': seg_dur * 0.8})

# Outro: scroll to bottom
scenes.append({'action': 'scroll', 'y_start': None, 'y_end': 6200, 'zoom': 1.0, 'dur': seg_dur * 0.7})

# Render scenes
seg_files = []
current_y = 0

for i, sc in enumerate(scenes):
    seg = WORK_DIR / f'seg_{i:03d}.mp4'
    n_frames = max(1, int(sc['dur'] * FPS))
    
    if sc['action'] == 'scroll':
        y_start = sc['y_start'] if sc['y_start'] is not None else current_y
        y_end = sc['y_end']
        
        # For each frame, interpolate y position and apply crop
        # Use select + loop to create multiple frames with varying y
        # Or simpler: use setpts + crop with expression
        
        # Approach: use a concat of individual crops
        work_dir2 = WORK_DIR / f'seg_{i:03d}'
        work_dir2.mkdir(exist_ok=True)
        concat_f = work_dir2 / 'c.txt'
        
        with open(concat_f, 'w') as cf:
            for f_idx in range(n_frames):
                p = (f_idx + 1) / n_frames
                y = int(y_start + (y_end - y_start) * p)
                y = max(0, min(y, 7216 - 1920))
                
                # Write frame as entry in concat
                frame_file = work_dir2 / f'f_{f_idx:04d}.jpg'
                # Use FFmpeg to crop and save
                subprocess.run([
                    FFMPEG, '-y', '-i', str(ss),
                    '-vf', f'crop=1080:1920:0:{y}',
                    '-frames:v', '1', '-q:v', '2',
                    str(frame_file),
                ], capture_output=True, timeout=5)
                
                cf.write(f"file '{frame_file.resolve()}'\n")
                cf.write(f"duration {1/FPS:.4f}\n")
            
            # Last frame ref inside with block
            cf.write(f"file '{(work_dir2 / f'f_{n_frames-1:04d}.jpg').resolve()}'\n")
        
        # Stitch
        subprocess.run([
            FFMPEG, '-y', '-f', 'concat', '-safe', '0',
            '-i', str(concat_f),
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
            '-pix_fmt', 'yuv420p', '-r', str(FPS),
            str(seg),
        ], capture_output=True, timeout=30)
        
        current_y = y_end
        
    elif sc['action'] == 'zoom_hold':
        y = sc['y']
        zoom = sc['zoom']
        crop_x = sc['crop_x']
        
        # At zoom=2.0: crop 540x960 and scale to 1080x1920
        # But 540 width might cut the wide headings (638px)
        # So use zoom=1.5 which gives 720x1280 crop - fits heading better
        if zoom >= 2.0:
            # Check heading width at this y position
            # Headings are about 638px wide at x=65
            # 540px crop won't fit 638px heading
            # Better: use 1.5x zoom (720px wide) which fits 638px heading with padding
            actual_zoom = 1.8
        else:
            actual_zoom = zoom
        
        crop_w = int(1080 / actual_zoom)
        crop_h = int(1920 / actual_zoom)
        
        # Ensure heading fits in crop
        # Heading is at x=65, width=638px → spans 65 to 703
        # With crop_x = 65 and crop_w = 600 (at 1.8x), we show 65 to 665
        # This covers most of the heading
        
        # But also position y so heading is centered in upper portion
        crop_y = max(0, min(y - int(crop_h * 0.3), 7216 - crop_h))
        
        # Use a single FFmpeg command with loop to create hold frames
        # Each frame is identical (same crop, same position)
        work_dir2 = WORK_DIR / f'seg_{i:03d}'
        work_dir2.mkdir(exist_ok=True)
        concat_f = work_dir2 / 'c.txt'
        
        with open(concat_f, 'w') as cf:
            for f_idx in range(n_frames):
                frame_file = work_dir2 / f'f_{f_idx:04d}.jpg'
                subprocess.run([
                    FFMPEG, '-y', '-i', str(ss),
                    '-vf', f'crop={crop_w}:{crop_h}:{crop_x}:{crop_y},scale=1080:1920:flags=lanczos',
                    '-frames:v', '1', '-q:v', '2',
                    str(frame_file),
                ], capture_output=True, timeout=5)
                
                cf.write(f"file '{frame_file.resolve()}'\n")
                cf.write(f"duration {1/FPS:.4f}\n")
            
            # Last frame ref inside with block
            cf.write(f"file '{(work_dir2 / f'f_{n_frames-1:04d}.jpg').resolve()}'\n")
        
        subprocess.run([
            FFMPEG, '-y', '-f', 'concat', '-safe', '0',
            '-i', str(concat_f),
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
            '-pix_fmt', 'yuv420p', '-r', str(FPS),
            str(seg),
        ], capture_output=True, timeout=30)
        
        log(f"  Zoom {actual_zoom:.1f}x at y={y}: crop({crop_x},{crop_y},{crop_w}x{crop_h})")
    
    if seg.exists():
        seg_files.append(seg)
        log(f"  Scene {i+1}: {sc['action']} ({sc['dur']:.1f}s)")

# Concat all scenes
log(f"\nStep 3: Concatenating {len(seg_files)} scenes...")
concat_list = WORK_DIR / 'scenes.txt'
with open(concat_list, 'w') as f:
    for sf in seg_files:
        f.write(f"file '{sf.resolve()}'\n")

base_video = WORK_DIR / 'base_video.mp4'
subprocess.run([
    FFMPEG, '-y', '-f', 'concat', '-safe', '0',
    '-i', str(concat_list),
    '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
    '-pix_fmt', 'yuv420p', '-r', str(FPS),
    str(base_video),
], capture_output=True, timeout=60)

if not base_video.exists():
    log("❌ Base video failed")
    sys.exit(1)

log(f"  Base: {base_video.stat().st_size/1024/1024:.1f}MB")

# Step 4: Captions
log(f"\nStep 4: Captions...")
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

# Step 5: Assemble with audio + captions
log(f"\nStep 5: Final assembly...")
final = MEDIA_DIR / 'fixed_final_video.mp4'
music = Path('/home/ubuntu/verticals/music/ambient_track.mp3')

if music.exists() and ass_path:
    cmd = [
        FFMPEG, '-y',
        '-i', str(base_video),
        '-i', str(audio),
        '-i', str(music),
        '-filter_complex', (
            '[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];'
            '[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,'
            'volume=0.10[a2];'
            '[a1][a2]amix=inputs=2:duration=first[audioout]'
        ),
        '-map', '0:v', '-map', '[audioout]',
        '-vf', f"ass='{ass_path}'",
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
        '-c:a', 'aac', '-b:a', '128k',
        '-pix_fmt', 'yuv420p', '-r', str(FPS),
        '-shortest',
        str(final),
    ]
elif ass_path:
    cmd = [FFMPEG, '-y', '-i', str(base_video), '-i', str(audio),
           '-vf', f"ass='{ass_path}'",
           '-map', '0:v', '-map', '1:a',
           '-c:v', 'copy', '-c:a', 'aac',
           '-shortest', str(final)]
else:
    cmd = [FFMPEG, '-y', '-i', str(base_video), '-i', str(audio),
           '-map', '0:v', '-map', '1:a',
           '-c:v', 'copy', '-c:a', 'aac',
           '-shortest', str(final)]

r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

if final.exists():
    d = json.loads(subprocess.run(['ffprobe','-v','quiet','-print_format','json',
        '-show_format', str(final)], capture_output=True, text=True, timeout=3).stdout)
    dur = float(d['format']['duration'])
    sz = final.stat().st_size/1024/1024
    
    # Extract verification frames
    log(f"\nStep 6: Verification frames...")
    vf_dir = MEDIA_DIR / 'fixed_check'
    vf_dir.mkdir(exist_ok=True)
    for ts in [1, 4, 8, 12, 16, 20]:
        out = vf_dir / f'check_{ts}s.jpg'
        subprocess.run([
            FFMPEG, '-y', '-i', str(final),
            '-vf', f'select=gte(t\\,{ts})', '-frames:v', '1',
            str(out),
        ], capture_output=True, timeout=5)
        if out.exists():
            sz2 = out.stat().st_size//1024
            log(f"  {ts}s: {sz2}KB -> MEDIA:{out}")
    
    log(f"\n{'='*45}")
    log(f"✅ FIXED VIDEO!")
    log(f"{'='*45}")
    log(f"📐 1080x1920 | {dur:.0f}s | {sz:.1f}MB")
    log(f"🎤 Natural voiceover")
    log(f"📝 ASS captions: {'✅' if ass_path else '❌'}")
    print(f"\n  MEDIA:{final}")
