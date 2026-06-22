#!/usr/bin/env python3
"""
DIAGNOSTIC: Test heading detection + zoom box calculation.
Extracts sample crops at zoom positions to verify content visibility.
"""
import subprocess, sys, json, os
from pathlib import Path
from PIL import Image
import asyncio
from playwright.async_api import async_playwright

MEDIA_DIR = Path.home() / '.verticals' / 'media'
FFMPEG = 'ffmpeg'

def log(msg):
    print(f"  {msg}", flush=True)

async def get_page_elements(url, title):
    """Get full-page screenshot + content element positions."""
    ss_path = MEDIA_DIR / 'diag_page.png'
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True, channel='chrome',
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        page = await browser.new_page(viewport={'width': 1080, 'height': 1920})
        
        log(f"\n{'='*50}")
        log(f"📰 {title}")
        log(f"🔗 {url}")
        
        try:
            await page.goto(url, wait_until='networkidle', timeout=30000)
        except:
            await page.goto(url, wait_until='load', timeout=30000)
        
        await page.wait_for_timeout(3000)
        
        page_h = await page.evaluate('document.body.scrollHeight')
        vp_h = await page.evaluate('window.innerHeight')
        scroll_px = max(0, page_h - vp_h)
        
        log(f"\n📄 Page: {page_h}px | Viewport: {vp_h}px | Scroll: {scroll_px}px")
        
        # Extract REAL content elements (skip GitHub UI)
        elements = await page.evaluate('''() => {
            const items = [];
            
            // Find the README / main content area
            const readme = document.querySelector('#readme, .markdown-body, [role="main"], article, main');
            const contentY = readme 
                ? readme.getBoundingClientRect().top + window.scrollY 
                : 300;
            
            console.log(`Content starts at y=${contentY}`);
            
            // Only look at h1, h2, h3 inside content area
            document.querySelectorAll('h1, h2, h3').forEach(el => {
                const r = el.getBoundingClientRect();
                const text = el.textContent.trim();
                if (text.length < 2) return;
                if (r.width < 40) return;
                
                const y = r.top + window.scrollY;
                
                items.push({
                    tag: el.tagName.toLowerCase(),
                    text: text.substring(0, 70),
                    x: r.left,
                    y: y,
                    width: r.width,
                    height: r.height,
                    contentY: contentY,
                    inContent: y >= contentY - 50,
                });
            });
            
            // Also add <strong> and <code> that are substantial
            document.querySelectorAll('strong, code, pre, h4, h5, h6').forEach(el => {
                const r = el.getBoundingClientRect();
                const text = el.textContent.trim();
                if (text.length < 3) return;
                if (r.width < 50 || r.height < 15) return;
                
                const y = r.top + window.scrollY;
                if (y < contentY - 50) return; // Skip if not in content
                
                items.push({
                    tag: el.tagName.toLowerCase(),
                    text: text.substring(0, 70),
                    x: r.left,
                    y: y,
                    width: r.width,
                    height: r.height,
                    contentY: contentY,
                    inContent: true,
                });
            });
            
            // Sort by y
            items.sort((a, b) => a.y - b.y);
            
            // Deduplicate close ones
            const unique = [];
            let lastY = -200;
            for (const el of items) {
                if (!el.inContent) continue;
                if (Math.abs(el.y - lastY) < 60) continue;
                unique.push(el);
                lastY = el.y;
            }
            
            return {elements: unique, contentY: contentY};
        }''')
        
        if isinstance(elements, dict):
            els = elements.get('elements', [])
            content_y = elements.get('contentY', 300)
        else:
            els = elements
            content_y = 300
        
        log(f"\n🔍 Found {len(els)} content elements (content starts at y={content_y}):")
        for i, el in enumerate(els):
            in_c = "✅" if el.get('inContent', True) else "❌"
            log(f"   {in_c} [{i}] <{el['tag']}> at ({el['x']},{el['y']}) {el['width']}x{el['height']}")
            log(f"       \"{el['text'][:55]}\"")
        
        # Take screenshot
        await page.screenshot(path=str(ss_path), full_page=True)
        await browser.close()
        
        return ss_path, scroll_px, els

def test_zoom_crops(screenshot_path, elements, scroll_px):
    """Test zoom box calculation and save sample crops."""
    img = Image.open(screenshot_path)
    log(f"\n📸 Full page: {img.size[0]}x{img.size[1]}")
    
    out_dir = MEDIA_DIR / 'diag_crops'
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # Pick targets (evenly spaced, max 6)
    targets = []
    min_gap = 500
    for el in elements:
        if targets and (el['y'] - targets[-1]['y']) < min_gap:
            continue
        if el['height'] < 15 or el['width'] < 50:
            continue
        if el['y'] < elements[0].get('contentY', 300) - 50:
            # Check if it's really in content
            pass
        targets.append(el)
        if len(targets) >= 6:
            break
    
    if not targets:
        # Fallback: use first 6 elements
        targets = elements[:6]
    
    log(f"\n🎯 Testing {len(targets)} zoom targets:")
    
    for i, el in enumerate(targets):
        elem_w = el['width']
        elem_h = el['height']
        elem_x = el['x']
        elem_y = el['y']
        
        # Calculate adaptive zoom level
        target_ratio = 0.5  # element should take ~half screen width
        padding = 1.8       # padding factor
        max_y_possible = scroll_px + 1920
        
        zoom_w = (target_ratio * 1080) / max(elem_w * padding, 1)
        zoom_h = 1920 / max(elem_h * padding * 2.5, 1)  # more height padding
        zoom = min(max(zoom_w, zoom_h, 1.5), 4.0)
        zoom = round(zoom * 2) / 2
        
        # Crop box centered on element
        crop_w = int(1080 / zoom)
        crop_h = int(1920 / zoom)
        crop_x = max(0, min(elem_x + elem_w//2 - crop_w//2, 1080 - crop_w))
        crop_y = max(0, min(elem_y + elem_h//2 - crop_h//2, max_y_possible - crop_h))
        
        # Also take a NORMAL view screenshot at same y for comparison
        normal_y = max(0, min(elem_y - 200, max_y_possible - 1920))
        
        # Save NORMAL view
        normal = img.crop((0, normal_y, 1080, normal_y + 1920))
        normal_out = out_dir / f'01_normal_{i:02d}.jpg'
        normal_resized = normal.resize((540, 960), Image.LANCZOS)  # smaller for preview
        normal_resized.save(normal_out, 'JPEG', quality=85)
        
        # Save ZOOM view
        zoomed = img.crop((crop_x, crop_y, crop_x + crop_w, crop_y + crop_h))
        zoom_out = out_dir / f'02_zoom_{i:02d}_{zoom:.1f}x.jpg'
        zoomed_resized = zoomed.resize((1080, 1920), Image.LANCZOS)
        zoomed_resized.save(zoom_out, 'JPEG', quality=92)
        
        log(f"\n   [{i}] <{el['tag']}> \"{el['text'][:45]}\"")
        log(f"       Element: ({elem_x},{elem_y}) {elem_w}x{elem_h}")
        log(f"       Zoom {zoom:.1f}x → crop ({crop_x},{crop_y},{crop_w}x{crop_h})")
        log(f"       Normal: {normal_out.name}")
        log(f"       Zoomed: {zoom_out.name}")
    
    # Create a side-by-side comparison image
    log(f"\n📊 Creating comparison images...")
    
    crop_files = sorted(out_dir.glob("*.jpg"))
    log(f"   {len(crop_files)} diagnostic images saved to {out_dir}")
    print(f"\n   📁 {out_dir}/")
    for f in crop_files[:4]:
        print(f"   MEDIA:{f}")
    
    img.close()

if __name__ == '__main__':
    # Test with multiple pages
    test_pages = [
        ("https://github.com/karpathy/LLM101n", "Karpathy LLM101n"),
        ("https://github.com/raiyanyahya/recall", "Recall - Claude Code memory"),
    ]
    
    for url, title in test_pages:
        screenshot, scroll_px, elements = asyncio.run(get_page_elements(url, title))
        
        if screenshot and elements:
            test_zoom_crops(screenshot, elements, scroll_px)
        else:
            log(f"❌ Failed for {title}")
