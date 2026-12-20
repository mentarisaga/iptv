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
    """解析 m3u：一条 EXTINF 后可能跟多条 URL（多源合并格式）。"""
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


def is_platform(group, name):
    return any(p in group or p in name for p in PLATFORM_GROUPS)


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
    """连续两次独立取流都成功才判定可用，规避一次性令牌/瞬时抖动。"""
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
        if not name or is_sports(group, name):
            return
        if group.startswith("🦧温馨提示"):
            return
        key = (group, name)
        entry = channels.setdefault(key, {"inf": item["inf"], "name": name, "group": group,
                                          "urls": [], "plat": is_platform(group, name)})
        if item["url"] not in entry["urls"]:
            entry["urls"].append(item["url"])

    for text in (fetch(BASE),):
        for it in parse_blocks(text):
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
        prev_count = sum(1 for l in prev_text.splitlines() if l.startswith("#EXTINF"))
        for it in parse_blocks(prev_text):
            add(it)  # 上游停更/删条目时，作为后备候选补回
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
        plat = channels[key]["plat"]
        if plat:
            s = plat_stat.setdefault(channels[key]["group"], [0, 0])
            s[1] += 1
            s[0] += int(ok)
        if ok:
            ok_by_key.setdefault(key, []).append(url)

    kept = {}
    for key, ch in channels.items():
        good = ok_by_key.get(key, [])
        if ch["plat"] and not good and plat_stat.get(ch["group"], [0, 1])[0] == 0:
            kept[key] = ch["urls"][:MAX_URLS_PER_CHANNEL]  # 机房探活对平台流整体无效，按上游存在保留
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

    order, seen = [], set()
    for key in channels:
        if key in kept and key not in seen:
            seen.add(key)
            order.append(key)

    tips_pool = [u for u in TIP_CANDIDATES if probe(u)] or TIP_CANDIDATES[:1]
    now = time.localtime()
    stamp = time.strftime("%Y-%m-%d %H:%M", now)
    day = time.strftime("%m-%d", now)
    tip_group = f"🦧温馨提示 {day}"

    out = ['#EXTM3U x-tvg-url="https://itv.sspai.dedyn.io/epg.xml.gz" catchup="append" '
           'catchup-source="?playseek=${(b)yyyyMMddHHmmss}-${(e)yyyyMMddHHmmss}"\n']
    out.append(f'#EXTINF:-1 tvg-id="更新时间" tvg-name="更新时间" group-title="{tip_group}",更新时间 {stamp}\n{tips_pool[0]}\n')
    for i, url in enumerate(tips_pool[1:], 1):
        out.append(f'#EXTINF:-1 tvg-id="温馨提示{i}" tvg-name="温馨提示{i}" group-title="{tip_group}",温馨提示{i}\n{url}\n')

    txt, groups = [], {}
    for key in order:
        ch = channels[key]
        group, name = ch["group"] or "其他", ch["name"]
        inf = re.sub(r",[^,]*$", f",{name}", ch["inf"])
        out.append(inf + "\n")
        for url in kept[key]:
            out.append(url + "\n")
        groups.setdefault(group, []).append((name, kept[key][0]))
    for g in sorted(groups):
        for name, url in sorted(groups[g]):
            txt.append(f"{g},{name},{url}")

    pathlib.Path("KuTV.m3u").write_text("".join(out), encoding="utf-8")
    pathlib.Path("KuTV.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    multi = sum(1 for key in order if len(kept[key]) > 1)
    pathlib.Path("KuTV-README.md").write_text(
        f"# KuTV 自动更新（每 6 小时）\n\n### 最后更新 {stamp} CST\n\n"
        f"- 频道 {len(order)} 个，可用线路 {total_urls} 条（同频道多源合并 {multi} 个，壳内切换）\n"
        f"- 每条线路发布前实测可用；本轮不可用的自动剔除，上游停更但实测仍可用的继续保留\n"
        f"- 埋堆堆等无可用频道信息的分组不生成\n"
        f"- [M3U 播放列表](KuTV.m3u)\n- [TXT 播放列表](KuTV.txt)\n",
        encoding="utf-8")
    log(f"已更新：频道 {len(order)}，线路 {total_urls}，多源频道 {multi}，提示分组「{tip_group}」")
    return 0


if __name__ == "__main__":
    sys.exit(main())