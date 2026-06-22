#!/usr/bin/env python3
"""Real content sources — no AI-generated fluff."""
import requests, json, re
from datetime import datetime
from pathlib import Path
from typing import Optional

CACHE_DIR = Path.home() / '.verticals' / 'content_cache'
CACHE_DIR.mkdir(parents=True, exist_ok=True)

def _cached_get(url: str, cache_name: str, ttl: int = 1800) -> dict:
    """Fetch with caching (30 min default)."""
    cache_path = CACHE_DIR / f"{cache_name}.json"
    if cache_path.exists():
        age = datetime.now().timestamp() - cache_path.stat().st_mtime
        if age < ttl:
            return json.loads(cache_path.read_text())
    
    r = requests.get(url, timeout=15, headers={'User-Agent': 'Mozilla/5.0'})
    r.raise_for_status()
    data = r.json() if 'application/json' in r.headers.get('Content-Type','') else {'text': r.text}
    cache_path.write_text(json.dumps(data, indent=2))
    return data

def fetch_hackernews_trending(min_score: int = 50) -> list[dict]:
    """Get trending tech stories from Hacker News (free, no key)."""
    ids = _cached_get(
        "https://hacker-news.firebaseio.com/v0/topstories.json",
        "hn_top", ttl=1800
    )
    if isinstance(ids, list):
        ids = ids[:30]  # top 30
    
    stories = []
    for sid in ids[:30]:
        try:
            item = _cached_get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                f"hn_item_{sid}", ttl=3600
            )
            if item.get('score', 0) >= min_score and item.get('title'):
                stories.append({
                    'title': item['title'],
                    'url': item.get('url', f"https://news.ycombinator.com/item?id={sid}"),
                    'score': item.get('score', 0),
                    'source': 'Hacker News',
                    'description': item.get('title', ''),
                })
        except:
            continue
    return stories[:15]

def fetch_github_trending(language: str = 'python') -> list[dict]:
    """Get trending GitHub repos."""
    data = _cached_get(
        f"https://api.github.com/search/repositories?q=created:>2026-01-01+language:{language}&sort=stars&order=desc&per_page=10",
        f"github_trending_{language}", ttl=3600
    )
    repos = []
    for item in data.get('items', [])[:10]:
        repos.append({
            'title': f"{item['full_name']} — {item['description'] or ''}",
            'url': item['html_url'],
            'score': item['stargazers_count'],
            'source': 'GitHub Trending',
            'description': item.get('description', '') or '',
        })
    return repos

def fetch_google_news(query: str = "tech news India") -> list[dict]:
    """Get real news from Google News RSS (free)."""
    import feedparser
    url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
    feed = feedparser.parse(url)
    articles = []
    for entry in feed.entries[:10]:
        articles.append({
            'title': entry.title,
            'url': entry.link,
            'source': 'Google News',
            'description': entry.get('summary', entry.title)[:300],
            'published': entry.get('published', ''),
        })
    return articles

def fetch_real_content(topic: str = "tech") -> list[dict]:
    """Fetch real content from multiple sources, return best items."""
    all_items = []
    
    try: all_items.extend(fetch_hackernews_trending())
    except Exception as e: print(f"  HN failed: {e}")
    
    try: all_items.extend(fetch_github_trending())
    except Exception as e: print(f"  GitHub failed: {e}")
    
    try: all_items.extend(fetch_google_news(topic))
    except Exception as e: print(f"  Google News failed: {e}")
    
    # Sort by score
    all_items.sort(key=lambda x: x.get('score', 0) or 0, reverse=True)
    return all_items[:10]

def pick_best_topic(items: list[dict]) -> Optional[dict]:
    """Pick the single best item for a video."""
    if not items:
        return None
    # Pick highest-scored or most recent
    best = items[0]
    
    # Format script from real content
    title = best['title']
    # Clean title - remove trailing URLs, garbage
    title = re.sub(r'\s+https?://\S+', '', title).strip()
    # Truncate
    if len(title) > 80:
        title = title[:77] + '...'
    
    return {
        'title': title,
        'url': best.get('url', ''),
        'source': best.get('source', ''),
        'description': best.get('description', title),
        'score': best.get('score', 0),
    }

if __name__ == '__main__':
    items = fetch_real_content("AI technology India")
    print(f"Found {len(items)} real stories:")
    for i, item in enumerate(items[:5]):
        print(f"\n{i+1}. [{item['source']}] {item['title'][:80]}")
        print(f"   Score: {item.get('score', 'N/A')}")
        print(f"   URL: {item.get('url', '')[:80]}")
