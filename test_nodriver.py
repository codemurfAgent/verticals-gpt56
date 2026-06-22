import asyncio
from pathlib import Path

import nodriver as uc


SCREENSHOT_PATH = Path("/home/ubuntu/.verticals/media/nodriver_test_hn.png")


async def main() -> None:
    SCREENSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)

    browser = await uc.start(
        headless=True,
        browser_executable_path="/usr/bin/google-chrome-stable",
    )

    try:
        page = await browser.get("https://news.ycombinator.com/")
        await page.sleep(3)

        await page.save_screenshot(
            filename=str(SCREENSHOT_PATH),
            format="png",
            full_page=True,
        )

        title = await page.evaluate("document.title", return_by_value=True)
        stories = await page.evaluate(
            """
            Array.from(document.querySelectorAll('.titleline > a'))
              .slice(0, 3)
              .map((el) => el.textContent.trim())
            """,
            return_by_value=True,
        )

        print(f"Page title: {title}")
        print("First 3 stories:")
        for idx, story in enumerate(stories or [], start=1):
            print(f"{idx}. {story}")
        print(f"Screenshot: {SCREENSHOT_PATH}")
    finally:
        browser.stop()


if __name__ == "__main__":
    asyncio.run(main())
