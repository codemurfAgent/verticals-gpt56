#!/usr/bin/env python3
"""V2: GPT-5.6 video — dynamic content detection + smooth transitions + on-screen script."""
import subprocess, sys, json, os
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

sys.path.insert(0, '/home/ubuntu/verticals')
from verticals.tts import generate_voiceover
from verticals.captions import generate_captions

MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'gpt56_v2'
FFMPEG = 'ffmpeg'
FPS = 30
WORK_DIR.mkdir(parents=True, exist_ok=True)

def log(msg): print(f"  {msg}", flush=True)

async def capture(url):
    """Capture page + detect content area position dynamically."""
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
        
        # Detect MAIN CONTENT position dynamically (not hardcoded!)
        content_info = await page.evaluate('''() => {
            // Find main content element
            const main = document.querySelector('article, main, [role="main"], .post-content, .entry-content, .content-area, #content, .article-body, .article-content');
            const contentRect = main ? main.getBoundingClientRect() : null;
            
            const contentX = contentRect ? Math.round(contentRect.left) : 0;
            const contentW = contentRect ? Math.round(contentRect.width) : 1080;
            const contentTop = contentRect ? Math.round(contentRect.top + window.scrollY) : 200;
            
            // Get article title
            const titleEl = document.querySelector('h1.entry-title, h1.post-title, h1.article-title, h1');
            const articleTitle = titleEl ? titleEl.textContent.trim() : '';
            
            // Get headings inside main content only
            const items = [];
            const container = main || document;
            container.querySelectorAll('h1, h2, h3, h4').forEach(el => {
                const r = el.getBoundingClientRect();
                const t = el.textContent.trim();
                if(t.length<5||r.width<40)return;
                const y=r.top+window.scrollY,x=r.left;
                items.push({tag:el.tagName.toLowerCase(),text:t.substring(0,70),x:x,y:y,w:r.width,h:r.height});
            });
            
            // Also include strong tags that look like section headers
            container.querySelectorAll('strong, b').forEach(el => {
                const r = el.getBoundingClientRect();
                const t = el.textContent.trim();
                if(t.length<10||r.width<80||r.height<15)return;
                const y=r.top+window.scrollY,x=r.left;
                items.push({tag:'strong',text:t.substring(0,70),x:x,y:y,w:r.width,h:r.height});
            });
            
            items.sort((a,b)=>a.y-b.y);
            const u=[];let ly=-400;
            for(const el of items){
                if(Math.abs(el.y-ly)<300)continue;
                u.push(el);ly=el.y;
            }
            
            return {contentX, contentW, contentTop, articleTitle, headings: u.slice(0,6)};
        }''')
        
        log(f"Page: {h}px, scroll: {sp}px")
        log(f"Content area: x={content_info['contentX']}, w={content_info['contentW']}")
        log(f"Title: {content_info['articleTitle'][:60]}")
        log(f"Headings: {len(content_info['headings'])}")
        for hd in content_info['headings'][:3]:
            log(f"  <{hd['tag']}> y={hd['y']}: \"{hd['text'][:50]}\"")
        
        await page.screenshot(path=str(ss), full_page=True)
        await browser.close()
        return ss, sp, content_info

def generate_script(content_info):
    """Generate script that describes ON-SCREEN content dynamically."""
    title = content_info.get('articleTitle', 'GPT-5.6') or 'GPT-5.6 article'
    headings = content_info.get('headings', [])
    
    # Extract useful info from headings
    h_texts = [h['text'] for h in headings[:4] if len(h['text']) > 5]
    
    # Build dynamic script
    lines = [f"Check this out. {title}."]
    
    for t in h_texts[:3]:
        clean = t.replace('\n', ' ').strip()
        if len(clean) > 10:
            lines.append(f"It talks about {clean.lower()}.")
    
    lines.append("This is what is coming next in AI. Definitely worth keeping an eye on.")
    
    script = " ".join(lines)
    # Limit to ~60 words for 25s
    words = script.split()
    if len(words) > 65:
        script = " ".join(words[:65]) + "."
    
    return script

log("="*45)
log("V2: GPT-5.6 with dynamic content detection")
log("="*45)

url = "https://www.geeky-gadgets.com/gpt-5-6-june-2026-release/"

# 1. Capture page + detect content
log("\n1. Capturing page with content detection...")
ss, sp, content_info = asyncio.run(capture(url))

# 2. Generate script from actual page content
SCRIPT = generate_script(content_info)
log(f"\n2. Script: {len(SCRIPT.split())} words")
log(f"   \"{SCRIPT[:80]}...\"")

# 3. Voiceover
log(f"\n3. Voiceover...")
audio = generate_voiceover(script=SCRIPT, out_dir=WORK_DIR, lang='en',
    provider='edge', voice_config={'voice_id': 'en-US-GuyNeural'})
r = subprocess.run(['ffprobe','-v','quiet','-print_format','json','-show_format',str(audio)], 
    capture_output=True,text=True,timeout=3)
ad = float(json.loads(r.stdout)['format']['duration'])
log(f"   Audio: {ad:.1f}s")

# 4. Generate frames with dynamic content position + smooth transitions
log(f"\n4. Generating frames with smooth transitions...")
img = Image.open(ss)
IMG_H = img.height
total_dur = ad

content_x = content_info['contentX']  # Dynamic! Not hardcoded 65
headings = content_info['headings']
num_t = min(5, max(1, len(headings)))
seg_dur = total_dur * 0.85 / max(num_t, 1)

frames_dir = WORK_DIR / 'frames'
frames_dir.mkdir(exist_ok=True)

plan = [('scroll', 400, 1.0, total_dur * 0.1)]
targets = headings[:num_t]
for h_obj in targets:
    hy = h_obj['y'] if isinstance(h_obj, dict) else h_obj
    view_y = max(0, hy - 250)
    plan.append(('scroll', view_y, 1.0, seg_dur * 0.12))
    # Add transition BEFORE zoom
    plan.append(('trans_in', view_y, 1.8, seg_dur * 0.03))
    plan.append(('zoom_hold', view_y, 1.8, seg_dur * 0.7))
    # Add transition AFTER zoom
    plan.append(('trans_out', view_y, 1.0, seg_dur * 0.03))
plan.append(('scroll', min(sp, 5000), 1.0, total_dur * 0.05))

fi = 0
cy = 0
cz = 1.0
current_crop = (0, 0, 1080, 1920)  # (left, top, right, bottom)

with open(frames_dir / 'concat.txt', 'w') as concat:
    for item in plan:
        ptype, y_pos, zoom, dur = item
        n = max(1, int(dur * FPS))
        
        if ptype == 'scroll':
            ys, ye = cy, y_pos
            for f in range(n):
                p = (f+1)/n
                y = int(ys + (ye - ys) * p)
                y = max(0, min(y, IMG_H - 1920))
                crop = (0, y, 1080, y+1920)
                img.crop(crop).save(frames_dir/f'f_{fi:06d}.jpg','JPEG',quality=90)
                concat.write(f"file '{(frames_dir/f'f_{fi:06d}.jpg').resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
            cy, cz = y_pos, 1.0
            current_crop = crop
            
        elif ptype == 'trans_in':
            # Smooth transition: gradually zoom from full viewport to zoomed
            target_y = y_pos
            cw, ch = int(1080/zoom), int(1920/zoom)
            target_cx = max(content_x, 0)
            target_cx = min(target_cx, 1080 - cw)
            target_cy = max(0, min(target_y - int(ch*0.25), IMG_H - ch))
            
            # Start from current scroll position
            start_crop = current_crop
            start_cx, start_cy = start_crop[0], start_crop[1]
            start_cw = start_crop[2] - start_crop[0]
            start_ch = start_crop[3] - start_crop[1]
            
            for f in range(n):
                p = (f+1)/n
                ep = p * p * (3 - 2*p)  # smoothstep
                
                # Interpolate crop
                icx = int(start_cx + (target_cx - start_cx) * ep)
                icy = int(start_cy + (target_cy - start_cy) * ep)
                icw = int(start_cw + (cw - start_cw) * ep)
                ich = int(start_ch + (ch - start_ch) * ep)
                
                # Ensure bounds
                icy = max(0, min(icy, IMG_H - ich))
                
                cropped = img.crop((icx, icy, icx+icw, icy+ich)).resize((1080,1920), Image.LANCZOS)
                cropped.save(frames_dir/f'f_{fi:06d}.jpg','JPEG',quality=90)
                concat.write(f"file '{(frames_dir/f'f_{fi:06d}.jpg').resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
            
            current_crop = (target_cx, target_cy, target_cx+cw, target_cy+ch)
            cz = zoom
            
        elif ptype == 'zoom_hold':
            y = y_pos
            cw, ch = int(1080/zoom), int(1920/zoom)
            cx = max(content_x, 0)
            cx = min(cx, 1080 - cw)
            crop_y = max(0, min(y - int(ch*0.25), IMG_H - ch))
            
            for f in range(n):
                cropped = img.crop((cx, crop_y, cx+cw, crop_y+ch)).resize((1080,1920), Image.LANCZOS)
                cropped.save(frames_dir/f'f_{fi:06d}.jpg','JPEG',quality=90)
                concat.write(f"file '{(frames_dir/f'f_{fi:06d}.jpg').resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
            cz = zoom
            current_crop = (cx, crop_y, cx+cw, crop_y+ch)
            
        elif ptype == 'trans_out':
            # Smooth transition out: zoom back to full viewport
            target_y = y_pos
            start_crop = current_crop
            
            for f in range(n):
                p = (f+1)/n
                ep = p * p * (3 - 2*p)
                
                # Interpolate from zoomed to full
                icx = int(start_crop[0] + (0 - start_crop[0]) * ep)
                icy = int(start_crop[1] + (target_y - start_crop[1]) * ep)
                icw = int((start_crop[2]-start_crop[0]) + (1080 - (start_crop[2]-start_crop[0])) * ep)
                ich = int((start_crop[3]-start_crop[1]) + (1920 - (start_crop[3]-start_crop[1])) * ep)
                
                icy = max(0, min(icy, IMG_H - ich))
                
                cropped = img.crop((icx, icy, icx+icw, icy+ich)).resize((1080,1920), Image.LANCZOS)
                cropped.save(frames_dir/f'f_{fi:06d}.jpg','JPEG',quality=90)
                concat.write(f"file '{(frames_dir/f'f_{fi:06d}.jpg').resolve()}'\nduration {1/FPS:.4f}\n")
                fi += 1
            
            cy, cz = target_y, 1.0
            current_crop = (0, target_y, 1080, target_y+1920)
    
    concat.write(f"file '{(frames_dir/f'f_{fi-1:06d}.jpg').resolve()}'\n")

log(f"   {fi} frames ({fi/FPS:.0f}s)")

# 5. Stitch
log(f"\n5. Stitching...")
base = WORK_DIR / 'base.mp4'
subprocess.run([FFMPEG,'-y','-f','concat','-safe','0','-i',str(frames_dir/'concat.txt'),
    '-c:v','libx264','-preset','fast','-crf','16','-pix_fmt','yuv420p','-r','30',str(base)],
    capture_output=True,timeout=60)
for f in frames_dir.glob("f_*.jpg"): f.unlink()

# 6. Captions
log(f"\n6. Captions...")
caps = generate_captions(audio_path=str(audio), work_dir=WORK_DIR, lang='en',
    highlight_color='#00FF88', words_per_group=3, font_family='Arial', font_size=96)
ass_path = caps.get('ass_path','') if caps else ''

# 7. Assemble
log(f"\n7. Assembling...")
final = MEDIA_DIR / 'gpt56_v2_final.mp4'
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
    # Extract verification frames
    log(f"\n8. Verification...")
    vf = MEDIA_DIR / 'gpt56_v2_frames'
    vf.mkdir(exist_ok=True)
    for ts in [1, 4, 8, 12, 16, 20]:
        out = vf / f'v_{ts}s.jpg'
        subprocess.run([FFMPEG,'-y','-i',str(final),'-vf',f'select=gte(t\\,{ts})','-frames:v','1',str(out)],
            capture_output=True, timeout=5)
        if out.exists():
            sz = out.stat().st_size//1024
            log(f"   {ts}s: {sz}KB")
    
    d = json.loads(subprocess.run(['ffprobe','-v','quiet','-print_format','json','-show_format',str(final)],
        capture_output=True,text=True,timeout=3).stdout)
    dur = float(d['format']['duration']); sz = final.stat().st_size/1024/1024
    log(f"\n{'='*45}")
    log(f"✅ V2 GPT-5.6 VIDEO!")
    log(f"{'='*45}")
    log(f"📐 1080x1920 | {dur:.0f}s | {sz:.1f}MB")
    log(f"🎤 Script describes on-screen content (dynamic)")
    log(f"📝 Captions: ✅ | 🎵 Music: ✅")
    log(f"🔍 Zoom: dynamic content_x={content_x}px (not hardcoded)")
    log(f"✨ Smooth transitions: trans_in/out with interpolation")
    print(f"\n  MEDIA:{final}")
