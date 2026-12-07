import asyncio
from types import TracebackType
from typing import Self, TypedDict
from urllib.parse import urljoin, urlsplit

import aiohttp
from bs4 import BeautifulSoup, Tag


class CustomException(Exception):
    pass

class HTTPError(CustomException): # inherits from CustomException to prevent errors escaping
    pass

class HTTPStatusError(CustomException):
    pass

class PageData(TypedDict):
    url: str
    heading: str
    first_paragraph: str
    outgoing_links: list[str]
    image_urls: list[str]

def normalize_url(url: str) -> str | None:
    parsed = urlsplit(url.strip()) # to prevent trailing white spaces
    address = f"{parsed.netloc}{parsed.path}"
    address = address.rstrip("/") # to prevent a backslash added after an empty path
    return address.lower() # to normalize to lower case

def get_heading_from_html(html: str) -> str:
    soup = BeautifulSoup(html, 'html.parser')
    htagtext = soup.find("h1") or soup.find("h2")
    return htagtext.getText(strip=True) if isinstance(htagtext, Tag) else ""

def get_first_paragraph_from_html(html: str) -> str:
    soup = BeautifulSoup(html, 'html.parser')
    main_section = soup.find("main")
    if isinstance(main_section, Tag):
        first_p = main_section.find("p")
    else:
        first_p = soup.find("p")

    return first_p.get_text(strip=True) if isinstance(first_p, Tag) else ""

def get_urls_from_html(html, base_url) -> list[str]:
    result = []
    soup = BeautifulSoup(html, 'html.parser')
    url_list = soup.find_all("a")
    for link in url_list:
        if not isinstance(link, Tag):
                continue
        url = link.get("href")
        if isinstance(url, str) and url:
            try:
                absourl = urljoin(base_url, url)
                result.append(absourl)
            except CustomException as e:
                print(f"{e!s}: {url}")
    return result

def get_images_from_html(html, base_url) -> list[str]:
    result = []
    soup = BeautifulSoup(html, 'html.parser')
    img_list = soup.find_all("img")
    for image in img_list:
        if not isinstance(image, Tag):
            continue
        image_path = image.get("src")
        if isinstance(image_path, str):
            try:
                absoimg = urljoin(base_url, image_path)
                result.append(absoimg)
            except CustomException as e:
                print(f"{e!s}: {image_path}")
    return result

def extract_page_data(html: str, page_url: str) -> PageData:
    return {
        "url": page_url,
        "heading": get_heading_from_html(html),
        "first_paragraph": get_first_paragraph_from_html(html),
        "outgoing_links": get_urls_from_html(html, page_url),
        "image_urls": get_images_from_html(html, page_url),
    }

class AsyncCrawler:
    def __init__(self, base_url: str, max_concurrency: int, max_pages: int) -> None:
        self.base_url = base_url
        self.base_domain = urlsplit(base_url).netloc # (netloc includes port)
        self.page_data: dict[str, PageData] = {}
        self.visited: set[str] = set()
        self.lock = asyncio.Lock() # currently shared by add_page_visit and page_data update in crawl_page
        self.max_concurrency = max_concurrency
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.session: aiohttp.ClientSession | None  = None
        self.max_pages: int = max_pages
        self.should_stop: bool = False
        self.all_tasks: set[asyncio.Task] = set()

    async def __aenter__(self) -> Self:
        self.session = aiohttp.ClientSession(headers={"User-Agent": "BootCrawler/1.0"})
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: TracebackType | None) -> None:
        if self.session:
            await self.session.close()
            self.session = None

    async def add_page_visit(self, normalized_url) -> bool:
        if self.should_stop:
            return False
        async with self.lock: # code here runs only one at a time across all tasks. It prevents duplicate crawls
            if normalized_url in self.visited:
                return False
            if len(self.visited) >= self.max_pages:
                self.should_stop = True
                print("Reached maximum number of pages to crawl.")
                return False
            self.visited.add(normalized_url)
            return True # marks a page as visited before fetching (it prevents duplicate crawls even if two tasks race)

    async def get_html(self, url) -> str:
        try:
            if self.session is None:
                raise CustomException("session not initialized — use 'async with AsyncCrawler(...)'")
            async with self.session.get(url) as resp:
                if resp.status >= 400:
                    raise HTTPStatusError(f"HTTP error: {resp.status} {resp.reason}")
                content_type = resp.headers.get("content-type", "")
                if "text/html" not in content_type:
                    raise HTTPError(f"non-HTML response: {content_type}")
                return await resp.text()
        except aiohttp.ClientError as e:
            raise CustomException(f"network error while fetching {url}: {e}") from e

    async def safe_get_html(self, url: str) -> str | None:
        try:
            return await self.get_html(url)
        except CustomException as e:
            print(f"{e}")
            return None

    async def crawl_page(self, current_url: str | None = None) -> dict[str, PageData]:
        if self.should_stop:
            return self.page_data
        if current_url is None:
            current_url = self.base_url
        if urlsplit(current_url).netloc != self.base_domain: # to skip url not belonging to base_url domain
            return self.page_data
        # use normalized as key in page_data but keep the current_url (unnormalized) with "https://" to use it as a new address to visit
        normalized = normalize_url(current_url) or ""
        if not await self.add_page_visit(normalized): # if normalized hasn't been added to page_data because it was already there: skip this url
            return self.page_data
        print(f"Crawling: {current_url}")
        async with self.semaphore: # using semaphore to limit concurrent requests to max_concurrency
            html = await self.safe_get_html(current_url)
        if html is not None: # in case a valid page with an empty body check is not None
            data = extract_page_data(html, current_url)
            async with self.lock: #using lock to prevent 2 tasks updating at the same time
                self.page_data[normalized] = data # here we add the extracted data to dictionary with normalized key
            #For each URL, create a task to crawl it and the semaphore is what actually limits how many requests happen at the same time
            tasks = []
            for link in data["outgoing_links"]:
                task = asyncio.create_task(self.crawl_page(link))
                tasks.append(task)
                self.all_tasks.add(task)
                # def on_done(t): # a different solution to discard tasks (instead of try: finally: ) because tasks are discarded when done or raised
                #     self.all_tasks.discard(t)
                # task.add_done_callback(on_done)
            if tasks:
                try:
                    await asyncio.gather(*tasks, return_exceptions=True)
                finally:
                    for task in tasks:
                        self.all_tasks.discard(task)
            # if tasks: # if using  task.add_done_callback(on_done) uncomment these lines
            #     await asyncio.gather(*tasks, return_exceptions=True) # wait for all tasks
        return self.page_data

    async def crawl(self) -> dict[str, PageData]: # one clean entry point to crawl the base url
        await self.crawl_page()
        return self.page_data

async def crawl_site_async(base_url: str, max_concurrency: int, max_pages: int) -> dict[str, PageData]:
    async with AsyncCrawler(base_url, max_concurrency, max_pages) as crawler: #use the AsyncCrawler as an async context manager so its session gets created and closed properly.
        return await crawler.crawl()
