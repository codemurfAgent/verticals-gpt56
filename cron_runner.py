#!/usr/bin/env python3
"""Verticals cron runner - generates and uploads a YouTube Short every run"""
import os, sys, subprocess, json
from pathlib import Path

WORKDIR = Path('/home/ubuntu/verticals')
CONFIG = Path.home() / '.verticals' / 'config.json'
TOPICS_FILE = Path.home() / '.verticals' / 'topic_queue.json'

def get_next_topic():
    """Rotate through topics"""
    topics = [
        "AI tools for small business India",
        "Latest AI news this week",
        "How to start online business India",
        "Website tips for small business",
        "Digital marketing for local business",
        "AI automation for entrepreneurs",
        "Tech trends in India 2026",
    ]
    if TOPICS_FILE.exists():
        data = json.loads(TOPICS_FILE.read_text())
        idx = data.get('index', 0)
    else:
        data = {'index': 0}
        idx = 0
    
    topic = topics[idx % len(topics)]
    data['index'] = idx + 1
    TOPICS_FILE.write_text(json.dumps(data))
    return topic

def run_verticals():
    topic = get_next_topic()
    print(f"🎬 Generating video for: {topic}")
    
    # Use better Groq model for reliable JSON output
    env = os.environ.copy()
    env.setdefault("GROQ_MODEL", "llama-3.3-70b-versatile")
    
    result = subprocess.run(
        [sys.executable, '-m', 'verticals', 'run',
         '--topic', topic,
         '--niche', 'tech'],
        cwd=WORKDIR,
        capture_output=True, text=True, timeout=600,
        env=env,
    )
    
    print(result.stdout[-1000:])
    if result.stderr:
        # Only show warnings, not errors if exit was ok
        pass
    
    # Check for uploaded URL
    for line in result.stdout.splitlines():
        if 'youtu.be/' in line or 'youtube.com/' in line:
            url = line.strip()
            print(f"\n✅ Published: {url}")
            return url
    
    if result.returncode != 0:
        print(f"❌ Failed: {result.stderr[-300:]}")
        return None
    
    # Maybe video was created but upload has issues
    media_dir = Path.home() / '.verticals' / 'media'
    mp4s = sorted(media_dir.glob('verticals_*_en.mp4'))
    if mp4s:
        print(f"📁 Video exists: {mp4s[-1]}")
    
    return None

if __name__ == '__main__':
    run_verticals()
