#!/usr/bin/env python3
"""
YouTuber-style video: naturally talks about GitHub repo content.
Proper visible captions using verticals pipeline.
Short ~20s video so Whisper doesn't timeout.
"""
import subprocess, sys, json, os, shutil
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path('/home/ubuntu/verticals')))
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'yt_video'
FFMPEG = 'ffmpeg'
FPS = 30
WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    print(f"  {msg}", flush=True)

# ============================================================
# STEP 1: YOUTUBER SCRIPT — naturally talks about the repo
# ============================================================
SCRIPT = """Check this out, this is Recall. It's a project memory system for Claude Code. Every time you end a session, it saves your context automatically. So you can pick up right where you left off. Nothing leaves your machine, it's fully local. And it just works. Open source too."""

log(f"📝 Script: {len(SCRIPT.split())} words")
log(f"   \"{SCRIPT[:60]}...\"")

# ============================================================
# STEP 2: CAPTURE PAGE + HEADINGS
# ============================================================
async def capture_page(url):
    ss_path = WORK_DIR / 'source.png'
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'])
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        log(f"🌐 Loading...")
        try: await page.goto(url, wait_until='networkidle', timeout=30000)
        except: await page.goto(url, wait_until='load', timeout=30000)
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        log(f"📄 Page: {page_h}px | Scroll: {scroll_px}px")
        
        # Get headings for zoom targets
        headings = await page.evaluate('''() => {
            const readme = document.querySelector('#readme, .markdown-body, [role="main"], article, main');
            const ct = readme ? readme.getBoundingClientRect().top + window.scrollY : 300;
            const items = [];
            document.querySelectorAll('h1, h2, h3, strong').forEach(el => {
                const r = el.getBoundingClientRect();
                const text = el.textContent.trim();
                if (text.length < 3 || r.width < 40) return;
                const y = r.top + window.scrollY;
                const x = r.left;
                if (x > 550 || y < ct - 50) return;
                items.push({tag: el.tagName.toLowerCase(), text: text.substring(0,60),
                           x: x, y: y, w: r.width, h: r.height});
            });
            items.sort((a,b) => a.y - b.y);
            const u = []; let ly = -400;
            for (const el of items) {
                if (Math.abs(el.y - ly) < 400) continue;
                u.push(el); ly = el.y;
            }
            return u;
        }''')
        
        log(f"🔍 {len(headings)} headings found")
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        return ss_path, scroll_px, headings

# ============================================================
# STEP 3: SHOOT VISUAL (scrolling + zoom)
# ============================================================
def make_visual(ss, headings, scroll_px, target_dur):
    """Create scrolling video with highlights on headings."""
    img = Image.open(ss)
    frames_dir = WORK_DIR / 'frames'
    frames_dir.mkdir(exist_ok=True)
    
    # Pick 4 key headings for zoom highlights
    targets = headings[:4] if len(headings) >= 4 else headings[:2]
    
    # Scene plan
    seg_dur = target_dur / max(len(targets) + 2, 4)  # per segment
    
    scenes = []
    scenes.append(('scroll', 0, seg_dur * 0.8))
    
    for i, h in enumerate(targets):
        sy = max(0, h['y'] - 250)
        scenes.append(('scroll', sy, seg_dur * 0.3))
        scenes.append(('zoomin', sy, seg_dur * 0.5))  # zoom + hold
        scenes.append(('zoomout', sy, seg_dur * 0.2))
    
    scenes.append(('scroll', scroll_px, seg_dur * 0.8))
    
    # Render
    total_f = sum(int(d * FPS) for _, *rest in scenes for d in [rest[-1]])
    log(f"🎬 {total_f} frames ({total_f/FPS:.0f}s)...")
    
    cy, cz = 0, 1.0
    fi = 0
    out_vid = WORK_DIR / 'visual.mp4'
    
    with open(frames_dir / 'c.txt', 'w') as c:
        for scene in scenes:
            act = scene[0]
            n = int(scene[-1] * FPS)
            
            for f in range(n):
                p = (f + 1) / n
                
                if act == 'scroll':
                    ty = int(scene[1])
                    y = int(cy + (ty - cy) * p)
                    y = max(0, min(y, img.height - 1920))
                    crop = (0, y, 1080, y + 1920)
                    frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    fp = frames_dir / f'f_{fi:06d}.jpg'
                    frame.save(fp, 'JPEG', quality=85)
                    c.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                    fi += 1
                    cy, cz = ty, 1.0
                
                elif act == 'zoomin':
                    ty = int(scene[1])
                    y = max(0, min(ty, img.height - 1920))
                    z = 1.0 + (0.15 * (p if p < 0.5 else 1 - (p - 0.5)))
                    if z > 1.01:
                        cw, ch = int(1080/z), int(1920/z)
                        cx = max(0, min(y + (1920-ch)//2, img.height - ch))
                        # Keep heading visible (left-aligned)
                        cx = max(0, (1080 - cw) // 2)
                        if cx > 65: cx = max(0, 65 - 40)
                        cy2 = max(0, min(y + (1920-ch)//2 - 100, img.height - ch))
                        crop = (cx, cy2, cx+cw, cy2+ch)
                    else:
                        crop = (0, y, 1080, y+1920)
                    frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    fp = frames_dir / f'f_{fi:06d}.jpg'
                    frame.save(fp, 'JPEG', quality=85)
                    c.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                    fi += 1
                    cz = z
                
                elif act == 'zoomout':
                    ty = int(scene[1])
                    z = max(0.1, 1.15 - p * 0.15)
                    y = max(0, min(ty, img.height - 1920))
                    if z > 1.01:
                        cw, ch = int(1080/z), int(1920/z)
                        cx = max(0, (1080 - cw)//2)
                        if cx > 65: cx = max(0, 65 - 40)
                        crop = (cx, y, cx+cw, y+ch)
                    else:
                        crop = (0, y, 1080, y+1920)
                    frame = img.crop(crop).resize((1080, 1920), Image.LANCZOS)
                    fp = frames_dir / f'f_{fi:06d}.jpg'
                    frame.save(fp, 'JPEG', quality=85)
                    c.write(f"file '{fp.resolve()}'\nduration {1/FPS:.4f}\n")
                    fi += 1
                    cz = z
        
        c.write(f"file '{(frames_dir / f'f_{fi-1:06d}.jpg').resolve()}'\n")
    
    # Stitch
    subprocess.run([FFMPEG, '-y', '-f', 'concat', '-safe', '0',
        '-i', str(frames_dir/'c.txt'),
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
        '-pix_fmt', 'yuv420p', '-r', str(FPS), str(out_vid)],
        capture_output=True, timeout=120)
    
    if out_vid.exists():
        log(f"✅ Visual: {out_vid.stat().st_size/1024/1024:.1f}MB")
        # Cleanup frames
        for f in frames_dir.glob("f_*.jpg"): f.unlink()
        return out_vid
    return None

# ============================================================
# STEP 4: VOICEOVER + CAPTIONS
# ============================================================
def make_audio(script):
    log(f"🎤 Voiceover...")
    result = generate_voiceover(
        script=script, out_dir=WORK_DIR, lang='en',
        provider='edge',
        voice_config={'voice_id': 'en-US-GuyNeural'},
    )
    if result and Path(result).exists():
        d = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(result)], capture_output=True, text=True, timeout=3)
        dur = float(json.loads(d.stdout)['format']['duration'])
        log(f"✅ Audio: {dur:.1f}s")
        return Path(result), dur
    return None, 0

def make_caps(audio_path):
    log(f"📝 Captions...")
    result = generate_captions(
        audio_path=str(audio_path),
        work_dir=WORK_DIR,
        lang='en',
        highlight_color='#00FF88',
        words_per_group=3,
        font_family='Arial',
        font_size=80,  # Bigger font
    )
    ass = result.get('ass_path', '')
    if ass and Path(ass).exists():
        log(f"✅ ASS captions: {Path(ass).name}")
        return result
    log("⚠️ Captions failed")
    return None

# ============================================================
# STEP 5: ASSEMBLE (with captions)
# ============================================================
def assemble(visual, audio, caps, output):
    log(f"🎬 Assembling...")
    
    ass_path = caps.get('ass_path', '') if caps else ''
    srt_path = caps.get('srt_path', '') if caps else ''
    
    music = Path('/home/ubuntu/verticals/music/ambient_track.mp3')
    
    if ass_path and Path(ass_path).exists():
        # With ASS captions + voiceover + music
        if music.exists():
            cmd = [
                FFMPEG, '-y',
                '-i', str(visual),
                '-i', str(audio),
                '-i', str(music),
                '-filter_complex', (
                    "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];"
                    "[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
                    "volume=0.12[a2];"
                    "[a1][a2]amix=inputs=2:duration=first[audio]"
                ),
                '-map', '0:v', '-map', '[audio]',
                '-vf', f"ass='{ass_path}'",
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
                '-c:a', 'aac', '-b:a', '128k',
                '-pix_fmt', 'yuv420p', '-r', str(FPS),
                '-shortest', str(output),
            ]
        else:
            cmd = [
                FFMPEG, '-y',
                '-i', str(visual), '-i', str(audio),
                '-vf', f"ass='{ass_path}'",
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
                '-c:a', 'aac', '-b:a', '128k',
                '-pix_fmt', 'yuv420p', '-r', str(FPS),
                '-shortest', str(output),
            ]
    else:
        # No captions
        if music.exists():
            cmd = [
                FFMPEG, '-y',
                '-i', str(visual), '-i', str(audio), '-i', str(music),
                '-filter_complex', (
                    "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];"
                    "[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
                    "volume=0.12[a2];"
                    "[a1][a2]amix=inputs=2:duration=first[audio]"
                ),
                '-map', '0:v', '-map', '[audio]',
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
                '-c:a', 'aac', '-b:a', '128k',
                '-pix_fmt', 'yuv420p', '-r', str(FPS),
                '-shortest', str(output),
            ]
        else:
            cmd = [FFMPEG, '-y', '-i', str(visual), '-i', str(audio),
                   '-c:v', 'copy', '-c:a', 'aac',
                   '-shortest', str(output)]
    
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log(f"❌ {r.stderr[-200:]}")
        return None
    
    if output.exists():
        d = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(output)], capture_output=True, text=True, timeout=3)
        info = json.loads(d.stdout)
        dur = float(info['format']['duration'])
        sz = output.stat().st_size/1024/1024
        log(f"✅ Final: {sz:.1f}MB, {dur:.0f}s")
        return output
    return None

# ============================================================
# MAIN
# ============================================================
if __name__ == '__main__':
    log("=" * 45)
    log("🎬 YOUTUBER-STYLE REPO VIDEO")
    log("=" * 45)
    
    url = "https://github.com/raiyanyahya/recall"
    
    # Step 2: Capture
    ss, scroll_px, headings = asyncio.run(capture_page(url))
    if not ss:
        log("❌ Failed"); sys.exit(1)
    
    # Step 3: Visual (estimate duration from script)
    words = len(SCRIPT.split())
    target_dur = max(15, words / 2.8)  # ~18s for 50 words
    
    visual = make_visual(ss, headings, scroll_px, target_dur)
    if not visual:
        log("❌ Visual failed"); sys.exit(1)
    
    # Check actual visual duration
    r = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
        '-show_format', str(visual)], capture_output=True, text=True, timeout=3)
    vis_dur = float(json.loads(r.stdout)['format']['duration'])
    log(f"⏱ Visual: {vis_dur:.0f}s | Script: ~{target_dur:.0f}s")
    
    # Step 4: Audio + Captions
    audio, aud_dur = make_audio(SCRIPT)
    if not audio:
        log("❌ Audio failed"); sys.exit(1)
    
    # Match audio to visual duration if needed
    if abs(aud_dur - vis_dur) > 2:
        tempo = aud_dur / vis_dur
        if 0.5 <= tempo <= 2.0:
            log(f"Adjusting audio tempo: {tempo:.3f}x")
            fast = WORK_DIR / 'audio_adjusted.mp3'
            subprocess.run([FFMPEG, '-y', '-i', str(audio),
                '-filter:a', f'atempo={tempo:.3f}',
                '-c:a', 'libmp3lame', '-q:a', '2', str(fast)],
                capture_output=True, timeout=30)
            if fast.exists():
                # Get new duration
                r2 = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
                    '-show_format', str(fast)], capture_output=True, text=True, timeout=3)
                new_dur = float(json.loads(r2.stdout)['format']['duration'])
                audio = fast
                log(f"  -> {new_dur:.1f}s")
                aud_dur = new_dur
    
    # Captions (only if audio matches visual well enough)
    caps = None
    if abs(aud_dur - vis_dur) < 5:
        caps = make_caps(audio)
    else:
        log(f"⚠️ Audio ({aud_dur:.0f}s) and visual ({vis_dur:.0f}s) too different, skipping captions")
    
    # Step 5: Assemble
    final = MEDIA_DIR / 'youtuber_repo_video.mp4'
    result = assemble(visual, audio, caps, final)
    
    if result:
        d = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
            '-show_format', str(result)], capture_output=True, text=True, timeout=3)
        info = json.loads(d.stdout)
        dur = float(info['format']['duration'])
        sz = result.stat().st_size/1024/1024
        
        log(f"\n{'='*45}")
        log(f"✅ YOUTUBER VIDEO READY!")
        log(f"{'='*45}")
        log(f"📐 1080x1920 | {dur:.0f}s | {sz:.1f}MB")
        log(f"🎤 Voiceover: YouTuber-style repo review")
        log(f"📝 Captions: {'✅ ASS styled' if caps else '❌ None'}")
        log(f"🎵 Music: Ambient BG")
        log(f"🖼 Visual: Scroll + gentle zoom on highlights")
        print(f"\n  MEDIA:{result}")
    else:
        log("❌ Assembly failed")
