import asyncio
import sys

from crawl import CustomException, crawl_site_async
from json_report import write_json_report


async def main() -> int:
    argmts = sys.argv
    if len(argmts) < 4:
        print("Missing arguments. Usage: uv run main.py URL max_concurrency max_pages")
        return 1
    elif len(argmts) > 4:
        print("Too many arguments provided. Usage: uv run main.py URL max_concurrency max_pages")
        return 1
    else:
        try:
            base_url = argmts[1]
            max_concurrency = int(argmts[2])
            max_pages = int(argmts[3])
            if max_concurrency < 1 or max_pages < 1:
                print("max_concurrency and max_pages must be positive integers")
                return 1
        except (ValueError, TypeError) as e:
            print(f"{e}")
            return 1

        print(f"starting async crawl of: {base_url} max_concurrency: {max_concurrency} max_pages: {max_pages}")
    try:
        result = await crawl_site_async(base_url, max_concurrency, max_pages)

    except CustomException as e:
        print(f"Error fetching HTML from {base_url}: {e!s}")
        return 1

    if result:
        print(f"Crawling complete. Found {len(result)} pages.")
        write_json_report(result)
        return 0
    else:
        print("Found 0 pages")
    return 1



if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
