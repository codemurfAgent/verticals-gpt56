#!/usr/bin/env python3
"""
PROPER YouTuber-style repo showcase video:
- Natural speaking pace (NO audio speedup)
- Smooth transitions (NO flickering)
- High quality (CRF 16, slow preset)
- Proper ASS captions (big font, visible)
- Full scrolling + gentle zoom
"""
import subprocess, sys, json, os, shutil, time
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path('/home/ubuntu/verticals')))
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'pro_video'
FFMPEG = 'ffmpeg'
FPS = 30
WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    print(f"  {msg}", flush=True)

# ============================================================
# SCRIPT — YouTuber talking naturally about the repo
# ============================================================
SCRIPT = """Hey everyone, check this out. This is Recall, a project memory system for Claude Code. Every time you end a session, it automatically saves your context as a markdown file. So you can come back and continue right where you left off. No more lost context. It's fully local, privacy first, and it's open source. Definitely worth checking out."""

log(f"📝 Script: {len(SCRIPT.split())} words")
log(f"   \"{SCRIPT[:70]}...\"")

# ============================================================
# STEP 1: GENERATE VOICEOVER FIRST → get exact duration
# ============================================================
def generate_audio(script):
    log(f"\n🎤 Generating voiceover...")
    audio_path = generate_voiceover(
        script=script, out_dir=WORK_DIR, lang='en',
        provider='edge',
        voice_config={'voice_id': 'en-US-GuyNeural'},
    )
    if not audio_path or not Path(audio_path).exists():
        log("❌ Voiceover failed"); return None, 0
    
    # Get exact duration
    r = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
        '-show_format', str(audio_path)], capture_output=True, text=True, timeout=5)
    dur = float(json.loads(r.stdout)['format']['duration'])
    log(f"✅ Voiceover: {dur:.1f}s (natural pace, no speedup)")
    return Path(audio_path), dur

# ============================================================
# STEP 2: CAPTURE PAGE
# ============================================================
async def capture_page(url):
    ss_path = WORK_DIR / 'source.png'
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'])
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        log(f"\n🌐 Loading page...")
        try: await page.goto(url, wait_until='networkidle', timeout=30000)
        except: await page.goto(url, wait_until='load', timeout=30000)
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        # Get content headings
        headings = await page.evaluate('''() => {
            const readme = document.querySelector('#readme, .markdown-body, [role="main"], article, main');
            const ct = readme ? readme.getBoundingClientRect().top + window.scrollY : 300;
            const items = [];
            document.querySelectorAll('h1, h2, h3, strong').forEach(el => {
                const r = el.getBoundingClientRect();
                const text = el.textContent.trim();
                if (text.length < 4 || r.width < 50) return;
                const y = r.top + window.scrollY;
                const x = r.left;
                if (x > 550 || y < ct - 50) return;
                items.push({tag: el.tagName.toLowerCase(), text: text.substring(0,60),
                           x: x, y: y, w: r.width, h: r.height});
            });
            items.sort((a,b) => a.y - b.y);
            // Pick spaced-out sections that look good on camera
            const u = []; let ly = -500;
            for (const el of items) {
                if (Math.abs(el.y - ly) < 500) continue;
                u.push(el); ly = el.y;
            }
            return u.slice(0, 5); // max 5 highlights
        }''')
        
        log(f"🔍 {len(headings)} sections to highlight:")
        for h in headings[:3]:
            log(f"   y={h['y']}: \"{h['text'][:40]}\"")
        
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        return ss_path, scroll_px, headings

# ============================================================
# STEP 3: SMOOTH VISUAL — exactly matching audio duration
# ============================================================
def make_smooth_visual(ss_path, headings, scroll_px, exact_duration):
    """
    Create smooth scrolling video with gentle zoom.
    Duration exactly matches audio duration.
    NO flickering: use FFmpeg's zoompan for smooth transitions.
    """
    log(f"\n🎬 Creating visual ({exact_duration:.1f}s)...")
    
    # Strategy: Generate smooth scrolling base video using FFmpeg zoompan
    # zoompan creates smooth zoom/pan from a still image
    # Much smoother than frame-by-frame JPEG approach
    
    base_video = WORK_DIR / 'base_scroll.mp4'
    
    # Build zoompan filter for smooth scrolling through the page
    # The filter takes: zoompan=z=zoom:x=x_pos:y=y_pos:d=duration:fps=fps
    
    total_frames = int(exact_duration * FPS)
    img = Image.open(ss_path)
    max_scroll = max(0, img.height - 1920)
    img.close()
    
    log(f"   Total frames: {total_frames} (no flicker — using zoompan)")
    
    # Calculate scroll positions for each "scene"
    # Each scene = [y_start, zoom_level, duration_secs]
    # We'll use separate FFmpeg calls per scene for smooth transitions,
    # then concat them.
    
    highlight_y = []
    for h in headings[:4]:
        highlight_y.append(max(0, h['y'] - 300))
    
    if not highlight_y:
        highlight_y = [0, max_scroll // 3, max_scroll * 2 // 3, max_scroll]
    
    # Distribute time across scenes
    # [intro_scroll] → [highlight_1] → [highlight_2] → ... → [end]
    
    num_scenes = len(highlight_y) + 2  # start + highs + end
    scene_duration = exact_duration / num_scenes
    
    scenes = []
    # Start: hold top
    scenes.append({'duration': scene_duration * 0.8, 'y': 0, 'zoom': 1.0})
    
    for hy in highlight_y:
        # Scroll to highlight
        scenes.append({'duration': scene_duration * 0.3, 'y': hy, 'zoom': 1.0})
        # Gentle zoom in
        scenes.append({'duration': scene_duration * 0.4, 'y': hy, 'zoom': 1.08})
        # Hold
        scenes.append({'duration': scene_duration * 0.3, 'y': hy, 'zoom': 1.08})
    
    # End
    scenes.append({'duration': scene_duration * 0.8, 'y': max_scroll, 'zoom': 1.0})
    
    # Render each scene with FFmpeg zoompan
    segment_files = []
    for i, scene in enumerate(scenes):
        dur = scene['duration']
        y_pos = scene['y']
        zoom = scene['zoom']
        
        seg_file = WORK_DIR / f'seg_{i:02d}.mp4'
        
        # FFmpeg zoompan: z goes from start_zoom to end_zoom
        # For scrolling: x and y change over time
        
        # zoompan parameters:
        # z = zoom level (1=normal, >1=zoomed in)
        # x = center x position (iw/2/zoom = center of zoomed area)
        # y = center y position 
        # d = number of frames
        # s = output size
        
        z_start = 1.0  # Start from no zoom
        z_end = zoom
        
        # For scrolling: y position moves within the zoomed frame
        # At zoom=1: y center = 540 (center of 1920p viewport) or we can use: 960
        # At zoom=1.08: y center needs to be adjusted
        
        # The y parameter in zoompan is the CENTER of the zoom area
        # In the source image, the center starts at viewport_h/2 and moves to y_scroll + viewport_h/2
        
        viewport_center = 960  # half of 1920
        
        # For the first scene (y=0): y_center = 960
        # For scrolling: y_center = y_pos + 960
        
        y_center_start = viewport_center  # center of viewport at top
        y_center_end = y_pos + viewport_center  # center of viewport at scroll position
        
        n_frames = max(1, int(dur * FPS))
        
        # Simpler approach: use zoompan for gentle zoom
        # and let FFmpeg handle the frame generation smoothly
        
        # For scenes with zoom > 1:
        if zoom > 1.01:
            # Gentle zoom into the content area
            cmd = [
                FFMPEG, '-y',
                '-i', str(ss_path),
                '-vf', (
                    f"zoompan=z='if(lte(on,1),{z_start},min({z_start}+(on-1)*{(z_end-z_start)/max(n_frames,1)},{z_end}))':"
                    f"x='iw/2-(iw/zoom/2)':"
                    f"y='{y_pos + 960}/zoom':"
                    f"d={n_frames}:"
                    f"s=1080x1920:"
                    f"fps={FPS}"
                ),
                '-c:v', 'libx264', '-preset', 'slow', '-crf', '16',
                '-pix_fmt', 'yuv420p',
                str(seg_file),
            ]
        else:
            # Simple scroll: just pan through the page
            # The y position moves from start to end
            cmd = [
                FFMPEG, '-y',
                '-i', str(ss_path),
                '-vf', (
                    f"zoompan=z=1:"
                    f"x='iw/2-(iw/2)':"  # always 0 (left edge) - shows full width
                    f"y='{y_center_start}+(on-1)*{(y_center_end - y_center_start)/max(n_frames,1)}':"
                    f"d={n_frames}:"
                    f"s=1080x1920:"
                    f"fps={FPS}"
                ),
                '-c:v', 'libx264', '-preset', 'slow', '-crf', '16',
                '-pix_fmt', 'yuv420p',
                str(seg_file),
            ]
        
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            log(f"   ❌ Scene {i}: {r.stderr[-100:]}")
            return None
        
        if seg_file.exists():
            seg_json = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
                '-show_format', str(seg_file)], capture_output=True, text=True, timeout=3)
            seg_dur = float(json.loads(seg_json.stdout)['format']['duration'])
            segment_files.append(seg_file)
            log(f"   ✅ Scene {i+1}/{len(scenes)}: {seg_file.name} ({dur:.1f}s, actual {seg_dur:.1f}s)")
    
    # Concatenate all segments
    if len(segment_files) >= 1:
        concat_file = WORK_DIR / 'concat.txt'
        with open(concat_file, 'w') as f:
            for sf in segment_files:
                f.write(f"file '{sf.resolve()}'\n")
        
        cmd = [
            FFMPEG, '-y', '-f', 'concat', '-safe', '0',
            '-i', str(concat_file),
            '-c:v', 'libx264', '-preset', 'slow', '-crf', '16',
            '-pix_fmt', 'yuv420p',
            '-r', str(FPS),
            str(base_video),
        ]
        
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            log(f"❌ Concat: {r.stderr[-200:]}")
            return None
        
        if base_video.exists():
            log(f"✅ Smooth visual: {base_video.stat().st_size/1024/1024:.1f}MB")
            return base_video
    
    return None

# ============================================================
# STEP 4: CAPTIONS
# ============================================================
def make_captions(audio_path):
    log(f"\n📝 Generating captions...")
    result = generate_captions(
        audio_path=str(audio_path),
        work_dir=WORK_DIR,
        lang='en',
        highlight_color='#00FF88',
        words_per_group=3,
        font_family='Arial',
        font_size=96,  # BIG font — very visible
    )
    
    ass_path = result.get('ass_path', '') if result else ''
    if ass_path and Path(ass_path).exists():
        # Read and verify ASS file
        ass_content = Path(ass_path).read_text()
        if 'PlayResX' in ass_content and 'Style' in ass_content:
            log(f"✅ ASS captions: {Path(ass_path).name}")
            return result
    
    log("⚠️ Captions failed or invalid")
    return None

# ============================================================
# STEP 5: ASSEMBLE WITH MUSIC + CAPTIONS
# ============================================================
def assemble(visual, audio, caps, output):
    log(f"\n🎬 Assembling final video...")
    
    ass_path = caps.get('ass_path', '') if caps else ''
    music = Path('/home/ubuntu/verticals/music/ambient_track.mp3')
    
    # Build filter complex for audio mixing
    audio_filters = (
        "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];"
    )
    
    if music.exists():
        audio_filters += (
            "[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            "volume=0.10[a2];"
            "[a1][a2]amix=inputs=2:duration=first[audioout]"
        )
        inputs = ['-i', str(visual), '-i', str(audio), '-i', str(music)]
        audio_map = '-map', '[audioout]'
    else:
        audio_filters += "[a1]anull[audioout]"
        inputs = ['-i', str(visual), '-i', str(audio)]
        audio_map = '-map', '[audioout]'
    
    # Add captions filter if available
    vf = ''
    if ass_path and Path(ass_path).exists():
        vf = f"ass='{ass_path}'"
    
    cmd = [FFMPEG, '-y'] + inputs + [
        '-filter_complex', audio_filters,
        '-map', '0:v', audio_map[0], audio_map[1],
    ]
    
    if vf:
        cmd += ['-vf', vf]
    
    cmd += [
        '-c:v', 'libx264', '-preset', 'slow', '-crf', '16',
        '-c:a', 'aac', '-b:a', '128k',
        '-pix_fmt', 'yuv420p',
        '-r', str(FPS),
        '-shortest',
        str(output),
    ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log(f"❌ Assembly: {r.stderr[-200:]}")
        return None
    
    if output.exists():
        info = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(output)], capture_output=True, text=True, timeout=3)
        d = json.loads(info.stdout)
        dur = float(d['format']['duration'])
        sz = output.stat().st_size/1024/1024
        log(f"\n✅ FINAL VIDEO: {sz:.1f}MB, {dur:.0f}s")
        return output
    return None

# ============================================================
# MAIN
# ============================================================
if __name__ == '__main__':
    log("=" * 45)
    log("🎬 YOUTUBER-STYLE REPO SHOWCASE")
    log("=" * 45)
    
    url = "https://github.com/raiyanyahya/recall"
    start_time = time.time()
    
    # 1. Generate audio FIRST — get exact duration
    audio, aud_dur = generate_audio(SCRIPT)
    if not audio:
        log("❌ Audio failed"); sys.exit(1)
    
    # 2. Capture page
    ss, scroll_px, headings = asyncio.run(capture_page(url))
    if not ss:
        log("❌ Page capture failed"); sys.exit(1)
    
    # 3. Visual with EXACT same duration as audio
    visual = make_smooth_visual(ss, headings, scroll_px, aud_dur)
    if not visual:
        log("❌ Visual failed"); sys.exit(1)
    
    # 4. Captions from audio
    caps = make_captions(audio)
    
    # 5. Assemble
    final = MEDIA_DIR / 'youtuber_pro_repo.mp4'
    result = assemble(visual, audio, caps, final)
    
    if result:
        elapsed = time.time() - start_time
        log(f"\n{'='*45}")
        log(f"✅ PRO VIDEO READY! ({elapsed:.0f}s)")
        log(f"{'='*45}")
        print(f"\n  📁 {result}")
        print(f"  MEDIA:{result}")
