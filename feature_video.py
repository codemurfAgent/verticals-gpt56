#!/usr/bin/env python3
"""
Feature showcase video - full pipeline with voiceover + captions.
Explains the features of this video generation pipeline.
"""
import subprocess, sys, json, os, math, shutil
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

# Add verticals to path for TTS + captions
sys.path.insert(0, str(Path('/home/ubuntu/verticals')))
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'feature_video'
FFMPEG = 'ffmpeg'
FPS = 30

WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    print(f"  {msg}", flush=True)

# ============================================================
# STEP 1: SCRIPT
# ============================================================
SCRIPT = """Introducing our automated video pipeline. A powerful system that creates engaging content from real web data.

First, it fetches trending stories from Hacker News, GitHub, and Google News. Real content, not AI generated.

Then it opens the actual website in a browser and captures a full page screenshot.

The pipeline scrolls through the content smoothly, pausing at key headings so you can read. 

And when it reaches an important section, it zooms in gently. Like a browser zoom, nothing gets cut off.

The highlight sections include headings, code blocks, and key features from the page.

After capturing the visual, the system adds voiceover narration using Edge TTS. Natural and clear.

It also generates word level captions with Whisper, perfectly synced to the speech.

Background music completes the experience.

Finally, the video is automatically uploaded to YouTube. On a schedule. Twenty four seven.

From real content to finished video, all automated. No AI generated fluff. Just real web content, beautifully presented."""

# Split into sections for timing
SCRIPT_SECTIONS = [s.strip() for s in SCRIPT.split('\n\n') if s.strip()]

log(f"📝 Script: {len(SCRIPT_SECTIONS)} sections, {len(SCRIPT.split())} words")

# ============================================================
# STEP 2: CAPTURE BROWSER CONTENT
# ============================================================
async def capture_page(url, title):
    """Get page screenshot + headings for the video visual."""
    ss_path = WORK_DIR / 'source_page.png'
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'])
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        
        log(f"🌐 Loading: {title}")
        try: await page.goto(url, wait_until='networkidle', timeout=30000)
        except: await page.goto(url, wait_until='load', timeout=30000)
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        # Get headings
        headings = await page.evaluate('''() => {
            const readme = document.querySelector('#readme, .markdown-body, [role="main"], article, main');
            const contentTop = readme ? readme.getBoundingClientRect().top + window.scrollY : 300;
            const items = [];
            document.querySelectorAll('h1, h2, h3').forEach(el => {
                const r = el.getBoundingClientRect();
                const text = el.textContent.trim();
                if (text.length < 2 || r.width < 40) return;
                const y = r.top + window.scrollY;
                const x = r.left;
                if (x > 550 || y < contentTop - 50) return;
                items.push({
                    tag: el.tagName.toLowerCase(),
                    text: text.substring(0, 70),
                    x: x, y: y, w: r.width, h: r.height
                });
            });
            items.sort((a, b) => a.y - b.y);
            const unique = []; let lastY = -400;
            for (const el of items) {
                if (Math.abs(el.y - lastY) < 400) continue;
                unique.push(el); lastY = el.y;
            }
            return unique;
        }''')
        
        log(f"🔍 Found {len(headings)} headings")
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        return ss_path, scroll_px, headings

# ============================================================
# STEP 3: GENERATE SCROLLING VISUAL
# ============================================================
def make_visual(screenshot, headings, scroll_px, output_video):
    """Create the scrolling video with gentle zoom on headings."""
    img = Image.open(screenshot)
    frames_dir = WORK_DIR / 'visual_frames'
    frames_dir.mkdir(exist_ok=True)
    
    # Build scene plan with timed sections
    total_words = len(SCRIPT.split())
    words_per_sec = 2.8  # speaking rate
    total_duration = total_words / words_per_sec  # ~35-40 seconds
    
    scenes = []
    # Start
    scenes.append(('scroll', 0, max(2.0, total_duration * 0.05)))
    
    # For each section, scroll to a heading and pause
    section_time = total_duration / len(SCRIPT_SECTIONS)
    
    for i in range(min(len(headings), len(SCRIPT_SECTIONS))):
        h = headings[i]
        scroll_y = max(0, h['y'] - 300)
        
        scenes.append(('scroll', scroll_y, section_time * 0.3))
        scenes.append(('zoom', scroll_y, 1.1, section_time * 0.7))  # gentle zoom + hold
    
    # End
    scenes.append(('scroll', scroll_px, 2.0))
    
    # Render frames
    total_frames = sum(int(dur * FPS) for _, *rest in scenes 
                       for dur in ([rest[-1]] if len(rest) == 2 else [rest[-1]]))
    
    log(f"🎬 Rendering {total_frames} frames ({total_frames/FPS:.0f}s)...")
    
    current_y = 0
    current_zoom = 1.0
    frame_idx = 0
    
    with open(frames_dir / 'concat.txt', 'w') as concat:
        for scene in scenes:
            action = scene[0]
            if action == 'scroll':
                target_y = scene[1]
                duration = scene[2]
                n = int(duration * FPS)
                
                for f in range(n):
                    y = int(current_y + (target_y - current_y) * ((f+1)/n))
                    y = max(0, min(y, img.height - 1920))
                    crop = (0, y, 1080, y + 1920)
                    frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    fp = frames_dir / f'f_{frame_idx:06d}.jpg'
                    frame.save(fp, 'JPEG', quality=85)
                    concat.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                    frame_idx += 1
                current_y = target_y
                current_zoom = 1.0
                
            elif action == 'zoom':
                target_y = scene[1]
                zoom = scene[2]
                duration = scene[3]
                n = int(duration * FPS)
                
                halfway = n // 2
                for f in range(n):
                    progress = (f + 1) / n
                    y = max(0, min(target_y, img.height - 1920))
                    
                    if f < halfway:
                        # Zoom in
                        p = (f + 1) / halfway
                        z = 1.0 + (zoom - 1.0) * (p * p)
                    elif f == halfway:
                        z = zoom  # Hold
                    else:
                        p = (f - halfway) / (n - halfway)
                        z = zoom + (1.0 - zoom) * (p * p)
                    
                    if z <= 1.01:
                        crop = (0, y, 1080, y + 1920)
                    else:
                        cw = int(1080 / z)
                        ch = int(1920 / z)
                        cx = max(0, (1080 - cw) // 2)
                        cy = max(0, min(y + (1920 - ch) // 2, img.height - ch))
                        # Keep heading visible
                        if cx > 65: cx = max(0, 65 - 40)
                        crop = (cx, cy, cx + cw, cy + ch)
                    
                    frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    fp = frames_dir / f'f_{frame_idx:06d}.jpg'
                    frame.save(fp, 'JPEG', quality=85)
                    concat.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                    frame_idx += 1
                
                current_zoom = zoom
                current_y = target_y
        
        # Last frame ref
        concat.write(f"file '{(frames_dir / f'f_{frame_idx-1:06d}.jpg').resolve()}'\n")
    
    # Stitch to video
    visual_out = WORK_DIR / 'visual_only.mp4'
    cmd = [FFMPEG, '-y', '-f', 'concat', '-safe', '0',
           '-i', str(frames_dir / 'concat.txt'),
           '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
           '-pix_fmt', 'yuv420p', '-r', str(FPS), str(visual_out)]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log(f"❌ Visual FFmpeg: {r.stderr[-200:]}")
        return None, 0
    
    # Get actual duration
    info = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
        '-show_format', str(visual_out)], capture_output=True, text=True, timeout=3)
    dur = float(json.loads(info.stdout)['format']['duration'])
    
    log(f"✅ Visual: {visual_out.name} ({dur:.0f}s)")
    
    # Cleanup frames
    for f in frames_dir.glob("f_*.jpg"):
        f.unlink()
    
    return visual_out, dur

# ============================================================
# STEP 4: GENERATE VOICEOVER
# ============================================================
def make_voiceover(script, duration):
    """Generate voiceover using Edge TTS, time-stretched to match duration."""
    log(f"🎤 Generating voiceover...")
    
    vo_out = WORK_DIR / 'voiceover.mp3'
    
    # Use Edge TTS
    result = generate_voiceover(
        script=script,
        out_dir=WORK_DIR,
        lang='en',
        provider='edge',
        voice_config={'voice_id': 'en-US-GuyNeural'},
    )
    
    if result and Path(result).exists():
        # Check duration
        info = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(result)], capture_output=True, text=True, timeout=3)
        d = json.loads(info.stdout)
        audio_dur = float(d['format']['duration'])
        log(f"✅ Voiceover: {audio_dur:.1f}s")
        
        # If audio is shorter than video, stretch it to match
        if audio_dur < duration * 0.8 and audio_dur > 5:
            # Stretch audio to fit video duration
            tempo = audio_dur / duration
            if tempo < 0.5: tempo = 0.5  # don't stretch too much
            if tempo > 2.0: tempo = 2.0
            
            stretched = WORK_DIR / 'voiceover_stretched.mp3'
            subprocess.run([
                FFMPEG, '-y', '-i', str(result),
                '-filter:a', f'atempo={tempo:.3f}',
                '-c:a', 'libmp3lame', '-q:a', '2',
                str(stretched)
            ], capture_output=True, timeout=30)
            
            if stretched.exists():
                shutil.copy(stretched, vo_out)
                result = vo_out
        
        return Path(result)
    else:
        log("⚠️ TTS failed, using fallback")
        return None

# ============================================================
# STEP 5: GENERATE CAPTIONS
# ============================================================
def make_captions(audio_path):
    """Generate word-level captions using Whisper."""
    log(f"📝 Generating captions...")
    
    result = generate_captions(
        audio_path=str(audio_path),
        work_dir=WORK_DIR,
        lang='en',
        highlight_color='#FFFFFF',
        words_per_group=3,
        font_family='Arial',
        font_size=72,
    )
    
    srt_path = result.get('srt_path', '')
    ass_path = result.get('ass_path', '')
    
    if srt_path and Path(srt_path).exists():
        log(f"✅ SRT captions: {Path(srt_path).name}")
    if ass_path and Path(ass_path).exists():
        log(f"✅ ASS captions: {Path(ass_path).name}")
    
    return result

# ============================================================
# STEP 6: ASSEMBLE FINAL VIDEO
# ============================================================
def assemble(visual_path, audio_path, captions, output_path):
    """Combine visual + voiceover + captions + music."""
    log(f"🎬 Assembling final video...")
    
    ass_path = captions.get('ass_path', '')
    srt_path = captions.get('srt_path', '')
    
    # Use ASS captions with styling
    filter_complex = ""
    if ass_path and Path(ass_path).exists():
        filter_complex = f"ass='{ass_path}'"
    
    # Add background music
    music_path = Path('/home/ubuntu/verticals/music') / 'ambient_track.mp3'
    if not music_path.exists():
        # Also check common locations
        for p in Path('/home/ubuntu/verticals').rglob('*.mp3'):
            if 'ambient' in p.name.lower() or 'bgm' in p.name.lower():
                music_path = p
                break
    
    # Combine video + audio + music + captions using filter_complex
    # We need: video, voiceover (main audio), music (secondary audio with ducking)
    
    if music_path.exists():
        # Mix voiceover + music with music volume ducked
        cmd = [
            FFMPEG, '-y',
            '-i', str(visual_path),
            '-i', str(audio_path),
            '-i', str(music_path),
            '-filter_complex', (
                '[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];'
                '[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,'
                'volume=0.15[a2];'
                '[a1][a2]amix=inputs=2:duration=first:dropout_transition=2[audio]'
            ),
            '-map', '0:v', '-map', '[audio]',
        ]
        
        if filter_complex:
            cmd += ['-vf', filter_complex]
        
        cmd += [
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
            '-c:a', 'aac', '-b:a', '128k',
            '-pix_fmt', 'yuv420p',
            '-r', str(FPS),
            str(output_path),
        ]
    else:
        cmd = [FFMPEG, '-y', '-i', str(visual_path), '-i', str(audio_path)]
        if filter_complex:
            cmd += ['-vf', filter_complex]
        cmd += [
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
            '-c:a', 'aac', '-b:a', '128k',
            '-pix_fmt', 'yuv420p',
            '-r', str(FPS),
            '-shortest',
            str(output_path),
        ]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log(f"❌ Assembly: {r.stderr[-200:]}")
        return None
    
    if output_path.exists():
        info = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(output_path)], capture_output=True, text=True, timeout=3)
        d = json.loads(info.stdout)
        log(f"✅ FINAL VIDEO: {output_path.stat().st_size/1024/1024:.1f}MB, {d['format']['duration']}s")
        return output_path
    return None

# ============================================================
# MAIN
# ============================================================
if __name__ == '__main__':
    log("=" * 45)
    log("🎬 FEATURE SHOWCASE VIDEO - FULL PIPELINE")
    log("=" * 45)
    
    # Pick a good content page as visual backdrop
    # Use GitHub trending or a long README
    url = "https://github.com/raiyanyahya/recall"
    title = "Recall - Project Memory for Claude Code"
    
    # Step 2: Capture page
    ss, scroll_px, headings = asyncio.run(capture_page(url, title))
    if not ss:
        log("❌ Page capture failed")
        sys.exit(1)
    
    # Step 3: Make visual (scrolling + zoom)
    visual, visual_dur = make_visual(ss, headings, scroll_px, 
                                      WORK_DIR / 'visual_only.mp4')
    if not visual:
        log("❌ Visual generation failed")
        sys.exit(1)
    
    # Adjust visual duration to match script timing
    # Calculate script reading time
    words = len(SCRIPT.split())
    estimated_speech_dur = words / 2.8  # ~2.8 words/sec
    
    log(f"⏱ Visual: {visual_dur:.0f}s | Speech need: ~{estimated_speech_dur:.0f}s")
    
    # Step 4: Generate voiceover
    audio = make_voiceover(SCRIPT, visual_dur)
    if not audio:
        log("⚠️ Voiceover failed, continuing without audio")
        # Create silent audio
        audio = WORK_DIR / 'silent.mp3'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo',
                       '-t', str(visual_dur), str(audio)], capture_output=True, timeout=10)
    
    # Step 5: Generate captions from audio
    captions = make_captions(audio)
    
    # Step 6: Assemble
    log(f"\n{'='*45}")
    log(f"🎬 ASSEMBLING FINAL VIDEO")
    log(f"{'='*45}")
    
    final = MEDIA_DIR / 'feature_showcase_video.mp4'
    result = assemble(visual, audio, captions, final)
    
    if result:
        info = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(result)], capture_output=True, text=True, timeout=3)
        d = json.loads(info.stdout)
        dur = float(d['format']['duration'])
        size = int(d['format']['size'])/1024/1024
        
        log(f"\n{'='*45}")
        log(f"✅ FEATURE VIDEO READY!")
        log(f"{'='*45}")
        log(f"📐 1080x1920 | {dur:.0f}s | {size:.1f}MB")
        log(f"🎤 Voiceover: Edge TTS (GuyNeural)")
        log(f"📝 Captions: Whisper word-level + ASS styling")
        log(f"🎵 Music: Ambient background")
        log(f"🖼 Visual: Real website scrolling + gentle zoom")
        log(f"📰 Content: Real (not AI generated)")
        
        print(f"\n  MEDIA:{result}")
    else:
        log("❌ Assembly failed")
