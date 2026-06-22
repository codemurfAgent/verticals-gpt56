#!/usr/bin/env python3
"""Browser recording — navigate to real websites and capture screenshots/video."""
import json, os, subprocess, tempfile, time, shutil
from pathlib import Path
from typing import Optional

BROWSER_FRAMES_DIR = Path.home() / '.verticals' / 'media' / 'browser_recording'
BROWSER_FRAMES_DIR.mkdir(parents=True, exist_ok=True)

def _run_agent_browser(args: list[str], timeout: int = 30) -> str:
    """Run agent-browser command and return output."""
    try:
        r = subprocess.run(
            ['agent-browser'] + args,
            capture_output=True, text=True, timeout=timeout,
            env={**os.environ, 'NODE_PATH': '/usr/local/lib/node_modules'}
        )
        return r.stdout
    except FileNotFoundError:
        return ''
    except subprocess.TimeoutExpired:
        return ''

def record_website(url: str, output_dir: Optional[Path] = None, max_shots: int = 5) -> list[Path]:
    """
    Navigate to a real website, take sequential screenshots.
    Returns list of screenshot paths.
    """
    out_dir = Path(output_dir or BROWSER_FRAMES_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"  Opening browser: {url[:60]}...")
    
    # Open the browser and navigate
    result = _run_agent_browser([
        'navigate', url,
        '--wait', '3000',  # wait 3s for page load
        '--width', '1080',
        '--height', '1920',
    ], timeout=20)
    
    if not result:
        print(f"  ⚠️ Browser failed, using fallback")
        return []
    
    # Wait for page to fully render
    time.sleep(2)
    
    # Take screenshots at different scroll positions
    screenshots = []
    for i in range(max_shots):
        shot_path = out_dir / f"shot_{i:02d}.png"
        
        if i > 0:
            # Scroll down a bit
            _run_agent_browser([
                'scroll', '0', str(400 * i),  # scroll down
                '--wait', '1000',
            ], timeout=10)
        
        # Take screenshot
        _run_agent_browser([
            'screenshot', str(shot_path),
        ], timeout=15)
        
        if shot_path.exists() and shot_path.stat().st_size > 5000:
            screenshots.append(shot_path)
            print(f"  📸 Shot {i+1}: {shot_path.name} ({shot_path.stat().st_size//1024}KB)")
        else:
            break
    
    # Convert screenshots to 1080x1920 portrait
    converted = []
    for shot in screenshots:
        conv_path = shot.parent / f"frame_{shot.stem}.jpg"
        subprocess.run([
            'ffmpeg', '-y', '-i', str(shot),
            '-vf', 'scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920',
            '-q:v', '2', str(conv_path),
        ], capture_output=True, timeout=20)
        if conv_path.exists():
            converted.append(conv_path)
    
    # Clean up raw PNGs
    for shot in screenshots:
        shot.unlink(missing_ok=True)
    
    return converted

def record_topic_screenshots(topic: dict, niche: str = 'tech') -> list[Path]:
    """Record screenshots of a real website for use as video b-roll."""
    url = topic.get('url', '')
    if not url:
        return []
    
    print(f"\n  🎥 Recording website: {url[:60]}")
    return record_website(url)

if __name__ == '__main__':
    # Test with a real site
    shots = record_website('https://github.com/karpathy/autoresearch')
    print(f"\nCaptured {len(shots)} screenshots:")
    for s in shots:
        print(f"  {s} ({s.stat().st_size//1024}KB)")
