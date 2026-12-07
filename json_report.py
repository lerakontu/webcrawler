import json

from crawl import PageData


def write_json_report(page_data: dict[str, PageData], filename: str = "report.json"):
    if not page_data:
        print("No data to write to JSON")
        return
    page_records = []
    for url in sorted(page_data):
        page_records.append(page_data[url])
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(page_records, f, indent=2)
    print(f"Report written to {filename}")
