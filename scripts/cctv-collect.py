import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request
import concurrent.futures as cf

SOURCES = [
    "https://raw.githubusercontent.com/mentarisaga/iptv/master/streams/cn.m3u",
    "https://iptv.445569.xyz/live.m3u",
]
UA = {"User-Agent": "Mozilla/5.0 (compatible; cctv-collect/1.0)"}
MIN_OK = 30
GROUPS = {"cctv": "央视", "weishi": "卫视", "local": "地方"}


def fetch(url, timeout=40, tries=2):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as exc:
            last = exc
    print(f"::warning::源拉取失败 {url}：{last}")
    return ""


def parse(text):
    items, lines, i = [], [l.strip() for l in text.splitlines() if l.strip()], 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#EXTINF"):
            url = lines[i + 1] if i + 1 < len(lines) and not lines[i + 1].startswith("#") else ""
            name = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            if url:
                items.append({"inf": line, "url": url, "name": name})
            i += 2
            continue
        i += 1
    return items


def classify(name):
    if re.search(r"CCTV|央视|中央电视台|CGTN", name):
        return "cctv"
    if "卫视" in name:
        return "weishi"
    if re.search(r"频道|广播电视台|电视台|新闻综合|都市|影视|公共|少儿|经济|生活|影视频道|卫视", name):
        return "local"
    return ""


def probe(url):
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=9) as r:
            if getattr(r, "status", 200) != 200:
                return False
            head = r.read(600)
            return head.lstrip().startswith(b"#EXTM3U")
    except Exception:
        return False


def main():
    seen_url, seen_name, buckets = set(), set(), {"cctv": [], "weishi": [], "local": []}
    for src in SOURCES:
        text = fetch(src)
        if not text:
            continue
        for it in parse(text):
            group = classify(it["name"])
            if not group:
                continue
            key_url = it["url"].strip()
            key_name = (group, it["name"])
            if key_url in seen_url or key_name in seen_name:
                continue
            seen_url.add(key_url)
            seen_name.add(key_name)
            buckets[group].append(it)
        print(f"源 {src} 候选：央视 {len(buckets['cctv'])} / 卫视 {len(buckets['weishi'])} / 地方 {len(buckets['local'])}")

    candidates = [it for g in ("cctv", "weishi", "local") for it in buckets[g]]
    if len(candidates) < MIN_OK:
        print(f"::warning::候选数量不足（{len(candidates)} < {MIN_OK}），本次不生成文件，仓库保持现状")
        return 0

    with cf.ThreadPoolExecutor(max_workers=24) as ex:
        results = list(ex.map(lambda it: probe(it["url"]), candidates))

    ok = {"cctv": [], "weishi": [], "local": []}
    for it, alive in zip(candidates, results):
        if alive:
            ok[classify(it["name"])].append(it)

    total = sum(len(v) for v in ok.values())
    print(f"探测可用：央视 {len(ok['cctv'])} / 卫视 {len(ok['weishi'])} / 地方 {len(ok['local'])}（总 {total}/{len(candidates)}）")
    if total < MIN_OK:
        print(f"::warning::可用频道不足（{total} < {MIN_OK}），本次不覆盖现有文件")
        return 0

    header = '#EXTM3U x-tvg-url="https://itv.sspai.dedyn.io/epg.xml.gz"\n'
    written = []
    for key, fname in (("cctv", "CCTV.m3u"), ("weishi", "Weishi.m3u"), ("local", "Local.m3u")):
        rows = sorted(ok[key], key=lambda x: x["name"])
        body = header + "".join(f"{it['inf']}\n{it['url']}\n" for it in rows)
        pathlib.Path(fname).write_text(body, encoding="utf-8")
        written.append(fname)
        print(f"{fname}: {len(rows)} 条")

    merged = header + "".join(f"{it['inf']}\n{it['url']}\n" for it in ok["cctv"] + ok["weishi"] + ok["local"])
    pathlib.Path("CCTV-Local.m3u").write_text(merged, encoding="utf-8")
    written.append("CCTV-Local.m3u")
    print(f"CCTV-Local.m3u: {total} 条")

    pathlib.Path("cctv-stats.json").write_text(
        json.dumps({"cctv": len(ok["cctv"]), "weishi": len(ok["weishi"]), "local": len(ok["local"]), "total": total},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    written.append("cctv-stats.json")
    print("生成：" + ", ".join(written))
    return 0


if __name__ == "__main__":
    sys.exit(main())