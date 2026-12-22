import concurrent.futures as cf
import pathlib
import re
import sys
import time
import urllib.request

BASE = "https://iptv.445569.xyz/live.m3u"
PLATFORM_SRC = ("https://raw.githubusercontent.com/iTCoffe/Collect-iTV/main/KuTV.m3u",
                "https://cdn.jsdelivr.net/gh/iTCoffe/Collect-iTV@main/KuTV.m3u")
EXTRA_SRC = ("https://raw.githubusercontent.com/zilong7728/Collect-IPTV/main/best_sorted.m3u",
             "https://cdn.jsdelivr.net/gh/zilong7728/Collect-IPTV@main/best_sorted.m3u")
SELF_FILES = ["CCTV.m3u", "Weishi.m3u", "Local.m3u"]
PREV_FILE = "KuTV.m3u"
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 12; Pixel 5) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0 Mobile Safari/537.36",
      "Accept": "*/*"}
MIN_CHANNELS = 800
MIN_RATIO = 0.75
MAX_URLS_PER_CHANNEL = 4

TIP_GROUP = "温馨提示"
# 这类通用名在不同城市/站点含义不同，不跨分组合并
GENERIC_NAMES = {"新闻综合", "综合频道", "都市频道", "公共频道", "影视", "生活", "经济", "公共", "新闻", "综合"}
PLATFORM_GROUPS = ("抖音", "快手", "虎牙", "斗鱼", "埋堆堆")
SPORTS = ("英超", "西甲", "意甲", "德甲", "法甲", "比甲", "荷甲", "葡超", "苏超", "瑞士超", "法国杯",
          "欧冠", "欧联", "亚冠", "世界杯", "欧洲杯", "亚洲杯", "NCAA", "NBA", "CBA", "西篮甲", "意篮",
          "阿乙", "西乙", "赛事", "回放", "足球", "篮球", "体育", "球赛", "网球", "排球", "斯诺克",
          "F1", "MMA", "UFC")

PROVINCES = {
    "guangxi": "广西", "guangdong": "广东", "hunan": "湖南", "zhejiang": "浙江", "jiangsu": "江苏",
    "anhui": "安徽", "shandong": "山东", "henan": "河南", "hebei": "河北", "shanxi": "山西",
    "shaanxi": "陕西", "sichuan": "四川", "yunnan": "云南", "guizhou": "贵州", "gansu": "甘肃",
    "qinghai": "青海", "ningxia": "宁夏", "xinjiang": "新疆", "xizang": "西藏", "tibet": "西藏",
    "liaoning": "辽宁", "jilin": "吉林", "heilongjiang": "黑龙江", "hubei": "湖北", "jiangxi": "江西",
    "fujian": "福建", "hainan": "海南", "chongqing": "重庆", "tianjin": "天津", "beijing": "北京",
    "shanghai": "上海", "neimenggu": "内蒙古", "shenzhen": "深圳", "xiamen": "厦门", "qingdao": "青岛",
}

TIP_CANDIDATES = [
    "https://cloudflare.tv/hls/live.m3u8",
    "https://icloud.ifanr.pp.ua/温馨提示.mp4",
]

# 每条提示必须绑定不同线路：壳端按 URL 去重，同 URL 的多条会被吞掉
TIP_LINES = [
    "更新时间：{stamp}",
    "本源为收集全网公开源，所有免费，遇收费请退款并差评（更新 {stamp}）",
    "提示和文字幕：不可播时挂梯可用",
]


def log(msg):
    print(msg, flush=True)


def fetch(urls, timeout=40, tries=3):
    if isinstance(urls, str):
        urls = (urls,)
    last = None
    for url in urls:
        for _ in range(tries):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                    return r.read().decode("utf-8", "replace")
            except Exception as exc:
                last = exc
    log(f"::warning::拉取失败 {urls[0]}：{last}")
    return ""


def parse_blocks(text):
    items, lines = [], [l.strip() for l in text.splitlines() if l.strip()]
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#EXTINF"):
            i += 1
            urls = []
            while i < len(lines) and not lines[i].startswith("#"):
                urls.append(lines[i])
                i += 1
            name = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            m = re.search(r'group-title="([^"]*)"', line)
            for url in urls:
                items.append({"inf": line, "url": url, "name": name, "group": m.group(1) if m else ""})
            continue
        i += 1
    return items


def cn_name(name):
    raw = name.strip()
    low = raw.lower().replace(" ", "").replace("-", "").replace("_", "")
    m = re.match(r"^(cctv|cgtn)(\d+)?(.*)$", low)
    if m:
        head = "CGTN" if m.group(1) == "cgtn" else "CCTV"
        num = m.group(2) or ""
        tail = re.sub(r"[^a-z0-9+]", "", m.group(3) or "")
        suffix = {"plus": "+", "4k": "4K", "8k": "8K", "hd": "高清"}.get(tail, "")
        return f"{head}-{num}{suffix}" if num else f"{head}{suffix}"
    for key, province in PROVINCES.items():
        if low.startswith(key) and ("weishi" in low or "tv" in low or "satellite" in low):
            return f"{province}卫视" + ("高清" if "hd" in low else "")
    if low.endswith("weishi"):
        return raw[:-6] + "卫视"
    return raw


def is_sports(group, name):
    blob = f"{group} {name}"
    return any(k in blob for k in SPORTS)


def dedupe_name(name):
    """同台不同画质/后缀归一：东方卫视4K→东方卫视。"""
    n = re.sub(r"(高清|超清|蓝光|HD|4K|8K)$", "", name.strip()) or name.strip()
    return n


def canon_group(group, name):
    """央视统一归「央视」；卫视统一归「卫视频道」；其它保留站点原始分类。"""
    if name.startswith("CCTV") or name.startswith("CGTN"):
        return "央视频道"
    if name.endswith("卫视"):
        return "卫视频道"
    return group or "其他"


def is_platform(group, name):
    return any(p in group or p in name for p in PLATFORM_GROUPS)


def natkey(text):
    """频道名自然序：CCTV-1 < CCTV-2 < CCTV-10。"""
    return re.sub(r"\d+", lambda m: m.group().zfill(5), text)


def probe_once(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12) as r:
            if getattr(r, "status", 200) != 200:
                return False
            body = r.read(3000)
            low = body.lower()
            return b"#extm3u" in low or b"#extinf" in low or body[:1] == b"\x47"
    except Exception:
        return False


def probe(url):
    if not probe_once(url):
        if not probe_once(url):
            return False
        return probe_once(url)
    time.sleep(1.2)
    return probe_once(url)


def collect():
    channels = {}

    def add(item):
        group, name = item["group"], cn_name(item["name"])
        if not name or is_sports(group, name) or TIP_GROUP in group:
            return
        cname = dedupe_name(name)
        cgroup = canon_group(group, name)
        cgroup = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", cgroup or "")
        if not cgroup:
            cgroup = "其他频道"
        key = (group, cname) if cname in GENERIC_NAMES else cname
        entry = channels.setdefault(key, {"inf": item["inf"], "name": cname, "group": cgroup,
                                          "urls": [], "plat": is_platform(cgroup, cname)})
        if cgroup != entry["group"] and cgroup in ("央视频道", "卫视频道"):
            entry["group"] = cgroup
        if item["url"] not in entry["urls"]:
            entry["urls"].append(item["url"])

    for it in parse_blocks(fetch(BASE)):
        add(it)
    for f in SELF_FILES:
        p = pathlib.Path(f)
        if p.exists():
            for it in parse_blocks(p.read_text(encoding="utf-8", errors="replace")):
                add(it)
    for it in parse_blocks(fetch(EXTRA_SRC)):
        add(it)
    for it in parse_blocks(fetch(PLATFORM_SRC)):
        add(it)

    upstream_channels = len(channels)
    prev = pathlib.Path(PREV_FILE)
    prev_count = 0
    if prev.exists():
        prev_text = prev.read_text(encoding="utf-8", errors="replace")
        prev_count = sum(1 for l in prev_text.splitlines() if l.startswith("#EXTINF") and TIP_GROUP not in l)
        for it in parse_blocks(prev_text):
            add(it)
    log(f"上游频道 {upstream_channels} 个；并入上轮 {prev_count} 个候选，去重后 {len(channels)} 个")
    return channels, prev_count


def main():
    channels, prev_count = collect()
    if not channels:
        log("::warning::未采到任何频道，本次不写文件")
        return 0

    todo = [(k, u) for k, ch in channels.items() for u in ch["urls"][:MAX_URLS_PER_CHANNEL]]
    log(f"待探活 URL {len(todo)} 条")
    with cf.ThreadPoolExecutor(max_workers=48) as ex:
        results = list(ex.map(lambda kv: (kv[0], kv[1], probe(kv[1])), todo))

    ok_by_key, plat_stat = {}, {}
    for key, url, ok in results:
        if channels[key]["plat"]:
            s = plat_stat.setdefault(channels[key]["group"], [0, 0])
            s[1] += 1
            s[0] += int(ok)
        if ok:
            ok_by_key.setdefault(key, []).append(url)

    kept = {}
    for key, ch in channels.items():
        good = ok_by_key.get(key, [])
        if ch["plat"] and not good and plat_stat.get(ch["group"], [0, 1])[0] == 0:
            kept[key] = ch["urls"][:MAX_URLS_PER_CHANNEL]
        elif good:
            kept[key] = good[:MAX_URLS_PER_CHANNEL]
    for group, (ok, total) in plat_stat.items():
        log(f"平台分组 {group}：探活 {ok}/{total}")
    total_urls = sum(len(v) for v in kept.values())
    log(f"探活后频道 {len(kept)} 个（原候选 {len(channels)}），可用线路 {total_urls} 条")

    floor = max(MIN_CHANNELS, int(prev_count * MIN_RATIO))
    if len(kept) < floor or total_urls < 400:
        log(f"::warning::低于闸门（{len(kept)} < {floor} 或线路 {total_urls} < 400），保留上一版，不覆盖")
        return 0

    buckets = {}
    for key, ch in channels.items():
        if key in kept:
            buckets.setdefault(ch["group"] or "其他", []).append((ch["name"], key))

    tip_urls = []
    for u in TIP_CANDIDATES:
        if u not in tip_urls and probe(u):
            tip_urls.append(u)
    if len(tip_urls) < len(TIP_LINES):
        for k in kept:
            for u in kept[k]:
                if u not in tip_urls:
                    tip_urls.append(u)
                if len(tip_urls) >= len(TIP_LINES):
                    break
            if len(tip_urls) >= len(TIP_LINES):
                break
    if not tip_urls:
        tip_urls = [TIP_CANDIDATES[0]]
    now = time.localtime()
    stamp = time.strftime("%y/%m/%d/%H:%M", now)

    parts = ['#EXTM3U x-tvg-url="https://itv.sspai.dedyn.io/epg.xml.gz" catchup="append" '
             'catchup-source="?playseek=${(b)yyyyMMddHHmmss}-${(e)yyyyMMddHHmmss}"\n']
    for i, tip in enumerate(TIP_LINES):
        text = tip.format(stamp=stamp)
        url = tip_urls[i] if i < len(tip_urls) else tip_urls[0]
        parts.append(f'#EXTINF:-1 tvg-id="{text}" tvg-name="{text}" group-title="{TIP_GROUP}",{text}\n{url}\n')

    txt, multi = [], 0
    def group_rank(g):
        if TIP_GROUP in g:
            return 0
        if g == "央视频道":
            return 1
        if g == "卫视频道":
            return 2
        if any(p in g for p in PLATFORM_GROUPS) or g.endswith("直播"):
            return 4
        return 3

    for group in sorted(buckets, key=lambda g: (group_rank(g), natkey(g))):
        for name, key in sorted(buckets[group], key=lambda kv: natkey(kv[0])):
            ch = channels[key]
            src = ch["inf"]
            grp = ch["group"]
            if 'group-title="' in src:
                inf = re.sub(r'group-title="[^"]*"', f'group-title="{grp}"', src, count=1)
            else:
                head, sep, tail = src.partition(",")
                inf = f'{head} group-title="{grp}"' + (sep + tail if sep else "")
            inf = re.sub(r",[^,]*$", f",{name}", inf)
            parts.append(inf + "\n")
            for url in kept[key]:
                parts.append(url + "\n")
            if len(kept[key]) > 1:
                multi += 1
            txt.append(f"{group},{name},{kept[key][0]}")

    n = sum(len(v) for v in buckets.values())
    pathlib.Path("KuTV.m3u").write_text("".join(parts), encoding="utf-8")
    pathlib.Path("KuTV.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    readme = (
        f"# KuTV 自动更新（每 6 小时）\n\n### 最后更新 {stamp}\n\n"
        f"- 频道 {n} 个，可用线路 {total_urls} 条（多源合并 {multi} 个，壳内切换）\n"
        f"- 分组与组内频道按名称序号升序排列（CCTV-1 → CCTV-2 → …）\n"
        f"- 每条线路发布前连续两次取流成功才写入；不可用即剔除，上游停更但实测可用则保留\n"
        f"- 温馨提示分组：免费声明、更新时间、不可播时挂梯提示\n\n"
        f"## 订阅地址（主用 + 备用）\n\n"
        f"- raw 主用（缓存约 5 分钟）\n"
        f"  - M3U：`https://raw.githubusercontent.com/mentarisaga/iptv/master/KuTV.m3u`\n"
        f"  - TXT：`https://raw.githubusercontent.com/mentarisaga/iptv/master/KuTV.txt`\n"
        f"- jsDelivr 备用（全球 CDN，缓存约 12 小时，必要时手动刷新）\n"
        f"  - M3U：`https://cdn.jsdelivr.net/gh/mentarisaga/iptv@master/KuTV.m3u`\n"
        f"  - TXT：`https://cdn.jsdelivr.net/gh/mentarisaga/iptv@master/KuTV.txt`\n"
        f"- 刷新 jsDelivr 缓存：`https://purge.jsdelivr.net/gh/mentarisaga/iptv@master/KuTV.m3u`\n"
    )
    pathlib.Path("KuTV-README.md").write_text(readme, encoding="utf-8")
    log(f"已更新：频道 {n}，线路 {total_urls}，多源频道 {multi}，分组 {len(buckets)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())