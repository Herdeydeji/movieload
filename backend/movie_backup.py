"""AI-powered drama/movie downloader that scrapes catalogs from thenkiri.com
and dramakey.com, resolves download links, and downloads episodes via aria2c.

Updated modular structure:
- scrapers: site-specific catalog parsers
- config: configuration settings
- AI agent loop with Groq LLM
- TUI interface for user interaction
"""
import os
import time
from dotenv import load_dotenv

# Load .env file if present (works even if terminal env injection is disabled)
load_dotenv(override=True)
import json
import asyncio
import subprocess
from urllib.parse import quote_plus

from groq import Groq

from playwright.async_api import async_playwright

from movie_agent.config import (
    AD_DOMAINS,
    MAX_RETRIES,
    AI_MODEL,
    ARIA2C_PATH,
    DOWNLOADS_BASE,
    AI_TIMEOUT,
    HEADLESS_BROWSER,
)
from movie_agent.scrapers.thenkiri_scraper import fetch_catalog as thenkiri_fetch
from movie_agent.scrapers.dramakey_scraper import fetch_catalog as dramakey_fetch


# ---------------------------------------------------------------------------
# 1. ENHANCED CATALOG SCRAPER & SEARCH ENGINE (Multi-selector fallback)
# ---------------------------------------------------------------------------


async def fetch_catalog(
    site_choice: str,
    max_items: int = 40,
    search_query: str = "",
) -> list[dict]:
    """Fetch the catalog from the selected site.

    Args:
        site_choice: "1" for thenkiri.com (KDRAMA), "2" for dramakey.com (CDRAMA).
        max_items: Maximum number of items to return.
        search_query: Optional search term; if provided, appends ?s=<query>.

    Returns:
        List of dicts with keys: title, url, year, episodes.
    """
    if site_choice == "1":
        return await thenkiri_fetch(
            site_choice=site_choice,
            max_items=max_items,
            search_query=search_query,
        )
    else:
        return await dramakey_fetch(
            site_choice=site_choice,
            max_items=max_items,
            search_query=search_query,
        )


# ---------------------------------------------------------------------------
# 2. AGENT TOOLS
# ---------------------------------------------------------------------------


async def fetch_page_links(url: str) -> list[dict]:
    """Load a drama page URL, block ads, and return host download links.

    Only accepts URLs from thenkiri.com or dramakey.com to prevent
    navigation to invalid domains.
    """
    # Validate URL is from a supported site
    valid_sites = ["thenkiri.com", "dramakey.com"]
    if not any(site in url for site in valid_sites):
        print(f"[!] Invalid URL domain: {url}. Only thenkiri.com and dramakey.com are supported.")
        return []

    print(f"\n[AI Tool Execution] Inspecting drama page: {url}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS_BROWSER, slow_mo=500
        )
        context = await browser.new_context()

        # Block ad domains
        await context.route(
            "**/*",
            lambda route, req: (
                route.abort()
                if any(ad in req.url for ad in AD_DOMAINS)
                else route.continue_()
            ),
        )

        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(3000)

        extracted_data = await page.evaluate(
            r"""() => {
            const anchors = Array.from(document.querySelectorAll('a[href]'));
            return anchors.map(a => ({
                text: a.innerText.trim(),
                href: a.href
            })).filter(item =>
                item.href.includes('downloadwella') ||
                item.href.includes('pixeldrain') ||
                item.href.includes('mega.nz') ||
                item.href.includes('drive.google') ||
                item.href.endsWith('.mp4') ||
                item.href.endsWith('.mkv')
            );
        }"""
        )

        await browser.close()
        return extracted_data


def download_episodes(
    episode_urls: list[str],
    folder_name: str,
) -> str:
    """Resolve direct video URLs from host landing pages and download them.

    Args:
        episode_urls: List of host landing page URLs or video URLs.
        folder_name: Folder name to store episodes (relative to DOWNLOADS_BASE).

    Returns:
        Status message describing the download result.
    """
    print(
        f"\n[AI Tool Execution] Resolving direct video URLs "
        f"for {len(episode_urls)} episode host links..."
    )

    resolved_direct_urls: list[str] = []

    async def resolve_all():
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=HEADLESS_BROWSER, slow_mo=500
            )
            context = await browser.new_context()

            for idx, page_url in enumerate(episode_urls, 1):
                print(
                    f" -> Resolving Episode {idx}/{len(episode_urls)}: {page_url}"
                )
                success = False

                for attempt in range(1, 4):  # Try up to 3 times per episode
                    page = await context.new_page()
                    try:
                        # If already a direct video URL, just add it
                        if (
                            page_url.endswith(".mp4")
                            or page_url.endswith(".mkv")
                        ) and not page_url.endswith(".html"):
                            resolved_direct_urls.append(page_url)
                            success = True
                            await page.close()
                            break

                        await page.goto(page_url, wait_until="domcontentloaded", timeout=25000)
                        await page.wait_for_timeout(2000)

                        # Trigger download button / form submit via JS
                        await page.evaluate(
                            r"""() => {
                            const freeInput = document.querySelector("input[name='method_free']");
                            if (freeInput) freeInput.click();

                            const downloadForm = document.querySelector("form[name='F1'], form[action*='download']");
                            if (downloadForm) downloadForm.submit();
                        }"""
                        )

                        await page.wait_for_timeout(4000)

                        # Scrape direct file link
                        direct_link = await page.evaluate(
                            r"""() => {
                            const links = Array.from(document.querySelectorAll('a[href]'));
                            const fileLink = links.find(a =>
                                (a.href.includes('/d/') ||
                                 a.href.includes('dwbe') ||
                                 a.href.includes('fsmc') ||
                                 a.href.endsWith('.mkv') ||
                                 a.href.endsWith('.mp4'))
                                && !a.href.endsWith('.html')
                                && !a.href.includes('faq')
                                && !a.href.includes('terms')
                            );
                            return fileLink ? fileLink.href : null;
                        }"""
                        )

                        if direct_link:
                            print(
                                f"    [SUCCESS] Found Direct Link: {direct_link}"
                            )
                            resolved_direct_urls.append(direct_link)
                            success = True
                            await page.close()
                            break
                        else:
                            print(
                                f"    [!] Attempt {attempt}: "
                                f"Direct link not found yet, retrying..."
                            )

                    except Exception as e:
                        print(f"    [!] Attempt {attempt} error: {e}")

                    await page.close()
                    await asyncio.sleep(2)

                # If all 3 attempts fail, skip the HTML landing page entirely
                # so aria2c doesn't download junk
                if not success:
                    print(
                        f"    [-] CRITICAL: Failed to resolve Episode {idx}. "
                        f"Skipping to prevent HTML download."
                    )

            await browser.close()

    asyncio.run(resolve_all())

    if not resolved_direct_urls:
        return "Failed to resolve any valid video stream URLs."

    output_dir = os.path.join(DOWNLOADS_BASE, folder_name)
    os.makedirs(output_dir, exist_ok=True)

    list_file = os.path.join(output_dir, "episodes.txt")

    with open(list_file, "w") as f:
        for url in resolved_direct_urls:
            f.write(f"{url}\n")

    print(
        f"\n[+] Starting multi-threaded download into '{output_dir}'..."
    )
    cmd = [
        ARIA2C_PATH,
        "-i",
        list_file,
        "-d",
        output_dir,
        "-j",
        "2",
        "-x",
        "8",
        "-s",
        "8",
        "--auto-file-renaming=true",
    ]
    subprocess.run(cmd)
    return f"Successfully processed and downloaded valid files to {output_dir}"


# ---------------------------------------------------------------------------
# 3. GROQ TOOL SCHEMAS & AGENT LOOP
# ---------------------------------------------------------------------------


tools = [
    {
        "type": "function",
        "function": {
            "name": "fetch_page_links",
            "description": "Load a drama page URL, block ads, and return host download links.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The drama page URL to analyze."}
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "download_episodes",
            "description": "Resolve landing page host URLs into direct video links "
                           "and download them into a folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "episode_urls": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of host landing page URLs or video URLs.",
                    },
                    "folder_name": {
                        "type": "string",
                        "description": "Folder name to store episodes.",
                    },
                },
                "required": ["episode_urls", "folder_name"],
            },
        },
    },
]


def run_ai_agent(user_prompt: str):
    """Run the Groq AI agent loop with tool call support.

    Executes the AI agent that can call `fetch_page_links` and
    `download_episodes` tools to accomplish downloader tasks.

    Args:
        user_prompt: The user's task prompt describing what to download.
    """
    client = Groq()
    model_id = AI_MODEL

    messages = [
        {
            "role": "system",
            "content": "You are an automated AI media downloader agent. "
                       "Execute task requests by invoking appropriate tools.",
        },
        {
            "role": "user",
            "content": user_prompt,
        },
    ]

    print(f"[+] User Prompt: {user_prompt}\n")

    while True:
        response = None
        for attempt in range(1, 10):
            try:
                response = client.chat.completions.create(
                    model=model_id,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                )
                break
            except Exception as e:
                err_msg = str(e)
                if "429" in err_msg or "rate_limit" in err_msg:
                    print(
                        f"[!] Groq rate limit reached. Pausing 10 seconds..."
                        f" (Attempt {attempt}/10)"
                    )
                    time.sleep(10)
                elif "503" in err_msg or "service_unavailable" in err_msg:
                    print(
                        f"[!] Groq server busy. Retrying in 5 seconds..."
                        f" (Attempt {attempt}/10)"
                    )
                    time.sleep(5)
                else:
                    raise e

        if not response:
            print("[-] Groq API request failed after retries.")
            break

        response_message = response.choices[0].message
        messages.append(response_message)

        if response_message.tool_calls:
            for tool_call in response_message.tool_calls:
                fn_name = tool_call.function.name
                fn_args = json.loads(tool_call.function.arguments)
                print(f"[+] AI Decision: Call tool '{fn_name}'")

                if fn_name == "fetch_page_links":
                    result = asyncio.run(fetch_page_links(fn_args["url"]))
                elif fn_name == "download_episodes":
                    result = download_episodes(
                        fn_args["episode_urls"],
                        fn_args["folder_name"],
                    )
                else:
                    result = "Unknown tool."

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": fn_name,
                        "content": json.dumps({"result": result}),
                    }
                )
        else:
            print(f"\n[AI Response]: {response_message.content}")
            break


# ---------------------------------------------------------------------------
# 4. TUI INTERFACE LOOP WITH OPTIONAL SEARCH
# ---------------------------------------------------------------------------


def main():
    """Main entry point for the AI Drama Downloader TUI interface."""
    print("=" * 70)
    print("         AI DRAMA DOWNLOADER - DETAILED CATALOG & SEARCH")
    print("=" * 70)
    print(" Select Genre / Source:")
    print("   [1] KDRAMA (thenkiri.com)")
    print("   [2] CDRAMA (dramakey.com)")
    print("=" * 70)

    choice = input("\nEnter choice (1 or 2): ").strip()
    if choice not in ["1", "2"]:
        print("[-] Invalid choice. Exiting.")
        return

    # Prompt user for optional search query
    search_input = input(
        "\nEnter movie name to search (or press ENTER for full catalog): "
    ).strip()

    # Step 1: Fetch Catalog or Search Results
    catalog = asyncio.run(
        fetch_catalog(choice, max_items=40, search_query=search_input)
    )

    if not catalog:
        print(
            f"[-] No movie results found matching '{search_input}'."
        )
        return

    # Step 2: Display Detailed Cleaned Catalog Options
    print("\n" + "=" * 110)
    print(
        f"{'#':<3} | {'Year':<6} | {'Status / Episode Info':<30} | {'Drama Title'}"
    )
    print("-" * 110)

    for idx, item in enumerate(catalog, 1):
        year = str(item.get("year") or "2026")
        episodes = str(item.get("episodes") or "Complete")[:28]
        title = str(item.get("title") or "Untitled")[:60]
        print(
            f"{idx:<3} | {year:<6} | {episodes:<30} | {title}"
        )
    print("=" * 110)

    # Step 3: User Selection
    selected_num = input(
        f"\nSelect a drama number to download (1-{len(catalog)}): "
    ).strip()
    try:
        selected_idx = int(selected_num) - 1
        if selected_idx < 0 or selected_idx >= len(catalog):
            raise ValueError()
    except ValueError:
        print("[-] Invalid selection number.")
        return

    selected_drama = catalog[selected_idx]
    clean_folder_name = "".join(
        [c if c.isalnum() else "_" for c in selected_drama["title"]]
    )[:30]

    # Step 4: Execute AI Agent Pipeline
    # Use search query based on drama title - AI must use the selected site's search URL
    selected_site_url = "https://thenkiri.com/" if choice == "1" else "https://dramakey.com/chinese-drama-menu-dramakey/"
    search_query = selected_drama['title']
    prompt = (
        f"Search the drama site at '{selected_site_url}' for '{search_query}'. "
        f"Extract all episode download links from the results, resolve them, "
        f"and download all episodes into a folder named '{clean_folder_name}'."
    )
    run_ai_agent(prompt)


if __name__ == "__main__":
    main()