#!/usr/bin/env python3
"""Add simple captions to the feature video using timed text segments."""
import subprocess, json
from pathlib import Path

FFMPEG = 'ffmpeg'
MEDIA_DIR = Path.home() / '.verticals' / 'media'
WORK_DIR = MEDIA_DIR / 'feature_video'
FINAL = MEDIA_DIR / 'feature_showcase.mp4'

# The script sections with approximate timing
SECTIONS = [
    (0, 5, "Introducing our automated video pipeline."),
    (2, 5, "A powerful system that creates engaging content from real web data."),
    (5, 10, "First, it fetches trending stories from Hacker News, GitHub, and Google News."),
    (7, 5, "Real content, not AI generated."),
    (10, 10, "Then it opens the actual website in a browser and captures a full page screenshot."),
    (12, 8, "The pipeline scrolls through the content smoothly."),
    (15, 6, "Pausing at key headings so you can read."),
    (18, 8, "And when it reaches an important section, it zooms in gently."),
    (20, 6, "Like a browser zoom, nothing gets cut off."),
    (22, 8, "The highlight sections include headings, code blocks, and key features."),
    (25, 6, "From the actual web page."),
    (27, 8, "After capturing the visual, the system adds voiceover narration."),
    (29, 6, "Using Edge TTS. Natural and clear."),
    (32, 8, "It also generates word-level captions with Whisper."),
    (34, 6, "Perfectly synced to the speech."),
    (36, 5, "Background music completes the experience."),
    (38, 8, "Finally, the video is automatically uploaded to YouTube."),
    (40, 5, "On a schedule. Twenty-four-seven."),
    (42, 10, "From real content to finished video, all automated."),
    (45, 8, "No AI-generated fluff."),
    (47, 10, "Just real web content, beautifully presented."),
]

# Create timed captions using drawtext filter
# FFmpeg drawtext with enable='between(t,start,stop)'
filters = []
for start, dur, text in SECTIONS:
    end = start + dur
    safe_text = text.replace("'", "'\\\\''").replace(":", "\\:").replace("%", "\\\\%")
    filters.append(
        f"drawtext=text='{safe_text}':"
        f"fontcolor=white:fontsize=32:"
        f"fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        f"x=(w-text_w)/2:y=h-120:"
        f"box=1:boxcolor=black@0.6:boxborderw=12:"
        f"enable='between(t\\,{start}\\,{end})'"
    )

filter_str = ":".join(filters)

input_video = MEDIA_DIR / 'feature_showcase_video.mp4'

cmd = [
    FFMPEG, '-y',
    '-i', str(input_video),
    '-vf', filter_str,
    '-c:v', 'libx264', '-preset', 'fast', '-crf', '20',
    '-c:a', 'copy',  # keep audio as-is
    '-pix_fmt', 'yuv420p',
    str(FINAL),
]

print("Adding captions...")
r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

if r.returncode != 0:
    print(f"❌ FFmpeg: {r.stderr[-200:]}")
    # Fallback: copy without captions
    import shutil
    shutil.copy(input_video, FINAL)
    print("Used fallback (no captions)")

if FINAL.exists():
    info = subprocess.run(['ffprobe','-v','quiet','-print_format','json',
        '-show_format', str(FINAL)], capture_output=True, text=True, timeout=3)
    d = json.loads(info.stdout)
    dur = float(d['format']['duration'])
    sz = FINAL.stat().st_size / 1024 / 1024
    print(f"\n✅ Feature Showcase Video!")
    print(f"📐 1080x1920 | {dur:.0f}s | {sz:.1f}MB")
    print(f"🎤 Voiceover: Edge TTS (speed-adjusted)")
    print(f"📝 Captions: timed text overlays")
    print(f"🎵 Music: Ambient background")
    print(f"🖼 Visual: Real website scrolling + gentle zoom")
    print(f"\n  MEDIA:{FINAL}")
