#!/usr/bin/env python3
"""Quick GPT-5.6 article video - use Playwright + our V1 pipeline."""
import subprocess, sys, json, os
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

sys.path.insert(0, '/home/ubuntu/verticals')
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'gpt56_video'
FFMPEG = 'ffmpeg'
FPS = 30
WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg): print(f"  {msg}", flush=True)

SCRIPT = "OpenAI is preparing to launch GPT-5.6 in late June 2026. This is a meaningful leap over GPT-5.5 with advanced agentic workflows. Meanwhile Chinese AI labs are developing low cost models to rival top Western AI. The competition is heating up fast. This is going to change everything."

async def capture(url):
    ss = WORK_DIR / 'source.png'
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, channel='chrome',
            args=['--no-sandbox','--disable-gpu','--disable-dev-shm-usage'])
        page = await browser.new_page(viewport={'width':1080,'height':1920})
        try: await page.goto(url, wait_until='networkidle', timeout=30000)
        except: await page.goto(url, wait_until='load', timeout=30000)
        await page.wait_for_timeout(3000)
        h = await page.evaluate('document.body.scrollHeight')
        vh = await page.evaluate('window.innerHeight')
        sp = max(0, h - vh)
        log(f"Page: {h}px, scroll: {sp}px")
        
        # Get headings
        hd = await page.evaluate('''() => {
            const ct = 200; const items = [];
            document.querySelectorAll('h1, h2, h3, h4, strong').forEach(el => {
                const r = el.getBoundingClientRect();
                const t = el.textContent.trim();
                if(t.length<3||r.width<40)return;
                const y=r.top+window.scrollY,x=r.left;
                if(x>550||y<ct-50)return;
                items.push({tag:el.tagName.toLowerCase(),text:t.substring(0,60),x:x,y:y,w:r.width,h:r.height});
            });
            items.sort((a,b)=>a.y-b.y);
            const u=[];let ly=-400;
            for(const el of items){if(Math.abs(el.y-ly)<400)continue;u.push(el);ly=el.y;}
            return u.slice(0,5);
        }''')
        log(f"Headings: {len(hd)}")
        
        await page.screenshot(path=str(ss), full_page=True)
        await browser.close()
        return ss, sp, hd

log("GPT-5.6 Video")
url = "https://www.geeky-gadgets.com/gpt-5-6-june-2026-release/"

# 1. Audio first
log("\n1. Voiceover...")
audio = generate_voiceover(script=SCRIPT, out_dir=WORK_DIR, lang='en',
    provider='edge', voice_config={'voice_id': 'en-US-GuyNeural'})
r = subprocess.run(['ffprobe','-v','quiet','-print_format','json','-show_format',str(audio)], capture_output=True,text=True,timeout=3)
ad = float(json.loads(r.stdout)['format']['duration'])
log(f"  Audio: {ad:.1f}s")

# 2. Capture page
log("\n2. Capturing page...")
ss, sp, headings = asyncio.run(capture(url))

# 3. Generate frames
log("\n3. Generating frames...")
img = Image.open(ss)
IMG_H = img.height
total_dur = ad
num_t = min(5, max(1, len(headings)))
seg_dur = total_dur * 0.85 / max(num_t, 1)

frames_dir = WORK_DIR / 'frames'
frames_dir.mkdir(exist_ok=True)

plan = [('scroll', 400, 1.0, total_dur * 0.1)]
targets = headings[:num_t]
prev_y = 0
for hy_obj in targets:
    hy = hy_obj['y'] if isinstance(hy_obj, dict) else hy_obj
    view_y = max(0, hy - 200)
    plan.append(('scroll', view_y, 1.0, seg_dur * 0.15))
    plan.append(('zoom_hold', view_y, 1.8, seg_dur * 0.85))
plan.append(('scroll', min(sp, 5000), 1.0, total_dur * 0.05))

fi = 0
cy = 0
with open(frames_dir / 'concat.txt', 'w') as concat:
    for ptype, y_pos, zoom, dur in plan:
        n = max(1, int(dur * FPS))
        if ptype == 'scroll':
            ys, ye = cy, y_pos
            for f in range(n):
                p = (f+1)/n
                y = int(ys + (ye - ys) * p)
                y = max(0, min(y, IMG_H - 1920))
                img.crop((0, y, 1080, y+1920)).save(frames_dir/f'f_{fi:06d}.jpg','JPEG',quality=90)
                concat.write(f"file '{(frames_dir/f'f_{fi:06d}.jpg').resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
            cy = y_pos
        elif ptype == 'zoom_hold':
            y = y_pos
            cw, ch = int(1080/zoom), int(1920/zoom)
            cx = min(65, 1080-cw)
            crop_y = max(0, min(y - int(ch*0.25), IMG_H - ch))
            for f in range(n):
                cropped = img.crop((cx, crop_y, cx+cw, crop_y+ch)).resize((1080,1920), Image.LANCZOS)
                cropped.save(frames_dir/f'f_{fi:06d}.jpg','JPEG',quality=90)
                concat.write(f"file '{(frames_dir/f'f_{fi:06d}.jpg').resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
    concat.write(f"file '{(frames_dir/f'f_{fi-1:06d}.jpg').resolve()}'\n")

log(f"  {fi} frames")

# 4. Stitch
log("\n4. Stitching...")
base = WORK_DIR / 'base.mp4'
subprocess.run([FFMPEG,'-y','-f','concat','-safe','0','-i',str(frames_dir/'concat.txt'),
    '-c:v','libx264','-preset','fast','-crf','16','-pix_fmt','yuv420p','-r','30',str(base)],
    capture_output=True,timeout=60)
for f in frames_dir.glob("f_*.jpg"): f.unlink()

# 5. Captions
log("\n5. Captions...")
caps = generate_captions(audio_path=str(audio), work_dir=WORK_DIR, lang='en',
    highlight_color='#00FF88', words_per_group=3, font_family='Arial', font_size=96)
ass_path = caps.get('ass_path','') if caps else ''

# 6. Assemble
log("\n6. Assembling...")
final = MEDIA_DIR / 'gpt56_video.mp4'
music = Path('/home/ubuntu/verticals/music/ambient_track.mp3')

if music.exists() and ass_path and Path(ass_path).exists():
    cmd = [FFMPEG,'-y','-i',str(base),'-i',str(audio),'-i',str(music),
        '-filter_complex','[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a1];[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.10[a2];[a1][a2]amix=inputs=2:duration=first[audioout]',
        '-map','0:v','-map','[audioout]','-vf',f"ass='{ass_path}'",
        '-c:v','libx264','-preset','slow','-crf','16','-c:a','aac','-b:a','128k','-pix_fmt','yuv420p','-shortest',str(final)]
elif ass_path and Path(ass_path).exists():
    cmd = [FFMPEG,'-y','-i',str(base),'-i',str(audio),'-vf',f"ass='{ass_path}'",
        '-c:v','libx264','-preset','slow','-crf','16','-c:a','aac','-shortest',str(final)]
else:
    cmd = [FFMPEG,'-y','-i',str(base),'-i',str(audio),'-c:v','copy','-c:a','aac','-shortest',str(final)]

r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
if final.exists():
    d = json.loads(subprocess.run(['ffprobe','-v','quiet','-print_format','json','-show_format',str(final)],capture_output=True,text=True,timeout=3).stdout)
    dur = float(d['format']['duration']); sz = final.stat().st_size/1024/1024
    log(f"\n✅ GPT-5.6 VIDEO!")
    log(f"📐 1080x1920 | {dur:.0f}s | {sz:.1f}MB")
    log(f"🎤 Voiceover | 📝 Captions {'✅' if ass_path else '❌'} | 🎵 Music {'✅' if music.exists() else '❌'}")
    print(f"\n  MEDIA:{final}")
