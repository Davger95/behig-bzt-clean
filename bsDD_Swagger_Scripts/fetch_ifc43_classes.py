#!/usr/bin/env python3
import argparse, json, sys, time
import requests

API = "https://api.bsdd.buildingsmart.org/api/Dictionary/v1/Classes"
IFC43_URI = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3"

def fetch_page(uri: str, offset: int, limit: int = 1000, retries: int = 3, sleep_s: float = 1.5):
    params = {"Uri": uri, "Offset": offset, "Limit": limit}
    headers = {"Accept": "application/json"}  # ask for JSON
    for attempt in range(retries):
        r = requests.get(API, params=params, headers=headers, timeout=60)
        if r.status_code == 200:
            try:
                data = r.json()
                return data
            except Exception as ex:
                # fallback: maybe server returned text/plain (URIs separated by newline)
                text = r.text.strip()
                if text:
                    return [line.strip() for line in text.splitlines() if line.strip()]
                raise RuntimeError(f"Bad JSON at offset={offset}: {ex}")
        if r.status_code >= 500 or r.status_code in (408, 429):
            time.sleep(sleep_s * (attempt + 1))
            continue
        r.raise_for_status()
    raise RuntimeError(f"Failed after {retries} attempts (offset={offset})")

def normalize_items(raw):
    """
    Normalize the API result into a list of dicts: [{uri:<str>, code:<str>}...]
    Handles: list[str], list[dict], wrapped dicts with 'classes'/'Classes'
    """
    # Wrapped object?
    if isinstance(raw, dict):
        for key in ("classes", "Classes", "items", "Items", "value", "Value", "results"):
            if key in raw and isinstance(raw[key], list):
                raw = raw[key]
                break

    items = []
    if isinstance(raw, list):
        for it in raw:
            if isinstance(it, str):
                uri = it
                code = uri.rstrip("/").split("/")[-1]
                items.append({"uri": uri, "code": code})
            elif isinstance(it, dict):
                uri = it.get("uri") or it.get("Uri") or it.get("classUri") or it.get("ClassUri")
                code = it.get("code") or it.get("Code") or (uri.rstrip("/").split("/")[-1] if uri else None)
                if not uri:
                    # if dict but only has 'name' or so, skip
                    continue
                items.append({"uri": uri, "code": code})
    return items

def main():
    ap = argparse.ArgumentParser(description="Fetch IFC 4.3 classes from bSDD with pagination.")
    ap.add_argument("--uri", default=IFC43_URI, help="Dictionary URI (default: IFC 4.3)")
    ap.add_argument("--start-after", dest="start_after", default=None,
                    help="Resume: skip codes <= this value (e.g. IfcRoadPartREFUGEISLAND)")
    ap.add_argument("--limit", type=int, default=1000, help="Page size (max 1000)")
    ap.add_argument("--max-pages", dest="max_pages", type=int, default=999, help="Safety cap on pages")
    ap.add_argument("--out", default="ifc_classes_remaining.json", help="Output JSON file")
    args = ap.parse_args()

    out = []
    offset = 0
    pages = 0
    start_after = (args.start_after or "").strip()

    while pages < args.max_pages:
        raw = fetch_page(args.uri, offset=offset, limit=args.limit)
        items = normalize_items(raw)

        if not items:
            break

        # Filter strictly greater than the marker (alphabetical by code)
        for item in items:
            code = item["code"] or ""
            if start_after and code <= start_after:
                continue
            out.append({"uri": item["uri"], "code": code})

        # paging:
        got = len(items)
        pages += 1
        # The API is offset/limit-based; advance by 'limit'
        offset += args.limit
        if got < args.limit:
            # fewer than requested → probably end
            break

    # Deduplicate and sort
    dedup = {x["code"]: x for x in out if x.get("code")}
    out_list = sorted(dedup.values(), key=lambda x: x["code"])

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out_list, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(out_list)} classes to {args.out}")
    if start_after:
        print(f"(Filtered strictly to codes > {start_after})")

if __name__ == "__main__":
    main()
