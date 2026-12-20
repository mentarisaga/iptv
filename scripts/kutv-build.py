import concurrent.futures as cf
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

BASE = "https://iptv.445569.xyz/live.m3u"
PLATFORM_SRC = ("https://raw.githubusercontent.com/iTCoffe/Collect-iTV/main/KuTV.m3u",
                "https://cdn.jsdelivr.net/gh/iTCoffe/Collect-iTV@main/KuTV.m3u")
EXTRA_SRC = ("https://raw.githubusercontent.com/zilong7728/Collect-IPTV/main/best_sorted.m3u",
             "https://cdn.jsdelivr.net/gh/zilong7728/Collect-IPTV@main/best_sorted.m3u")
SELF_FILES = ["CCTV.m3u", "Weishi.m3u", "Local.m3u"]
UA = {"User-Agent": "Mozilla/5.0 (compatible; kutv-build/2.0)"}
MIN_CHANNELS = 800
MIN_URLS = 400
MAX_URLS_PER_CHANNEL = 4

PLATFORM_GROUPS = ("抖音", "快手", "虎牙", "斗鱼", "埋堆堆")
SPORTS = ("英超", "西甲", "意甲", "德甲", "法甲", "比甲", "荷甲", "葡超", "苏超", "瑞士超", "法国杯",
          "欧冠", "欧联", "亚冠", "世界杯", "欧洲杯", "亚洲杯", "NCAA", "NBA", "CBA", "西篮甲", "意篮",
          "阿乙", "西乙", "赛事", "回放", "足球", "篮球", "体育", "球赛", "网球", "排球", "斯诺克",
          "F1", "MMA", "UFC", "英超直播")

PROVINCES = {
    "guangxi": "广西", "guangdong": "广东", "hunan": "湖南", "zhejiang": "浙江", "jiangsu": "江苏",
    "anhui": "安徽", "shandong": "山东", "henan": "河南", "hebei": "河北", "shanxi": "山西",
    "shaanxi": "陕西", "sichuan": "四川", "yunnan": "云南", "guizhou": "贵州", "gansu": "甘肃",
    "qinghai": "青海", "ningxia": "宁夏", "xinjiang": "新疆", "xizang": "西藏", "tibet": "西藏",
    "liaoning": "辽宁", "jilin": "吉林", "heilongjiang": "黑龙江", "hubei": "湖北", "jiangxi": "江西",
    "fujian": "福建", "hainan": "海南", "chongqing": "重庆", "tianjin": "天津", "beijing": "北京",
    "shanghai": "上海", "neimenggu": "内蒙古", "shenzhen": "深圳", "xiamen": "厦门", "qingdao": "青岛",
}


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
    print(f"::warning::拉取失败 {urls[0]}：{last}")
    return ""


def parse(text):
    items, lines, i = [], [l.strip() for l in text.splitlines() if l.strip()], 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#EXTINF"):
            url = lines[i + 1] if i + 1 < len(lines) and not lines[i + 1].startswith("#") else ""
            name = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            group = ""
            m = re.search(r'group-title="([^"]*)"', line)
            if m:
                group = m.group(1)
            if url:
                items.append({"inf": line, "url": url, "name": name, "group": group})
            i += 2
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
        return f"{head}-{num}" if num else head
    for key, province in PROVINCES.items():
        if low.startswith(key) and ("weishi" in low or "tv" in low or "satellite" in low):
            suffix = ""
            if "hn" in low.replace(key, "")[:4] or "hd" in low:
                suffix = "高清"
            return f"{province}卫视{suffix}"
    if raw.lower().endswith("weishi"):
        return raw[:-6] + "卫视"
    return raw


def is_sports(group, name):
    blob = f"{group} {name}"
    return any(k in blob for k in SPORTS)


def probe(url):
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=9) as r:
            if getattr(r, "status", 200) != 200:
                return False
            return r.read(600).lstrip().startswith(b"#EXTM3U")
    except Exception:
        return False


def collect():
    channels = {}

    def add(it):
        group, name = it["group"], cn_name(it["name"])
        if not name:
            return
        if is_sports(group, name):
            return
        key = (group, name)
        plat = any(p in group or p in name for p in PLATFORM_GROUPS)
        entry = channels.setdefault(key, {"inf": it["inf"], "name": name, "group": group, "urls": [], "plat": plat})
        entry["plat"] = entry["plat"] or plat
        if it["url"] not in entry["urls"]:
            entry["urls"].append(it["url"])

    base = fetch(BASE)
    for it in parse(base):
        add(it)

    for f in SELF_FILES:
        p = pathlib.Path(f)
        if p.exists():
            for it in parse(p.read_text(encoding="utf-8", errors="replace")):
                add(it)

    extra = fetch(EXTRA_SRC)
    for it in parse(extra):
        add(it)

    platform = fetch(PLATFORM_SRC)
    for it in parse(platform):
        add(it)

    print(f"合并去重后频道 {len(channels)} 个，URL {sum(len(v['urls']) for v in channels.values())} 条")
    return channels


def main():
    channels = collect()
    if not channels:
        print("::warning::未采到任何频道，本次不写文件")
        return 0

    # 五大平台（抖音/快手/虎牙/斗鱼/埋堆堆）的流需要 App 端 UA/签名，机房探活必然误杀，按上游存在与否决定去留
    urls = [(key, u) for key, ch in channels.items() for u in ch["urls"][:MAX_URLS_PER_CHANNEL] if not ch.get("plat")]
    print(f"待探活 URL {len(urls)} 条（另 {sum(1 for v in channels.values() if v.get('plat'))} 个平台频道按上游存在保留）")
    with cf.ThreadPoolExecutor(max_workers=32) as ex:
        alive = list(ex.map(lambda kv: (kv[0], kv[1], probe(kv[1])), urls))

    kept = {k: v["urls"][:MAX_URLS_PER_CHANNEL] for k, v in channels.items() if v.get("plat")}
    for key, url, ok in alive:
        if ok:
            kept.setdefault(key, []).append(url)

    dropped = len(channels) - len(kept)
    total_urls = sum(len(v) for v in kept.values())
    print(f"探活后频道 {len(kept)} 个（剔除 {dropped}），可用 URL {total_urls} 条")
    if len(kept) < MIN_CHANNELS or total_urls < MIN_URLS:
        print(f"::warning::低于闸门（频道 {len(kept)}/{MIN_CHANNELS}，URL {total_urls}/{MIN_URLS}），本次不覆盖现有文件")
        return 0

    order, seen = [], set()
    for key in channels:
        if key in kept and key not in seen:
            seen.add(key)
            order.append(key)

    header = '#EXTM3U x-tvg-url="https://itv.sspai.dedyn.io/epg.xml.gz" catchup="append" catchup-source="?playseek=${(b)yyyyMMddHHmmss}-${(e)yyyyMMddHHmmss}"\n'
    tips = [
        ('温馨提示', 'https://icloud.ifanr.pp.ua/温馨提示.mp4'),
        ('谨防诈骗', 'https://icloud.ifanr.pp.ua/温馨提示.mp4'),
        ('禁止蕉绿', 'https://icloud.ifanr.pp.ua/温馨提示.mp4'),
        ('Cloudflare TV', 'https://cloudflare.tv/hls/live.m3u8'),
    ]
    out = [header]
    for name, url in tips:
        out.append(f'#EXTINF:-1 tvg-id="{name}" tvg-name="{name}" tvg-logo="https://logo.ifanr.dedyn.io/tv/{name.replace(" ", "")}.png" group-title="🦧温馨提示",{name}\n{url}\n')

    txt = []
    groups = {}
    for key in order:
        ch = channels[key]
        group, name = ch["group"] or "其他", ch["name"]
        inf = re.sub(r",[^,]*$", f",{name}", ch["inf"])
        out.append(inf + "\n")
        for url in kept[key]:
            out.append(url + "\n")
        groups.setdefault(group, []).append((name, kept[key][0]))

    for group in sorted(groups):
        for name, url in sorted(groups[group]):
            txt.append(f"{group},{name},{url}")

    pathlib.Path("KuTV.m3u").write_text("".join(out), encoding="utf-8")
    pathlib.Path("KuTV.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    stamp = time.strftime("%Y-%m-%d %H:%M:%S CST", time.localtime())
    pathlib.Path("KuTV-README.md").write_text(
        f"# KuTV 自动更新（每 6 小时）\n\n### 更新于 {stamp}\n\n"
        f"- 频道 {len(order)} 个，可用线路 {total_urls} 条（同频道多源已合并）\n"
        f"- 五大平台（抖音/快手/虎牙/斗鱼/埋堆堆）随上游存在而保留、上游无该分组即自动消失\n"
        f"- [M3U 播放列表](KuTV.m3u)\n- [TXT 播放列表](KuTV.txt)\n",
        encoding="utf-8")
    print(f"已生成 KuTV.m3u / KuTV.txt / KuTV-README.md：频道 {len(order)} 个，线路 {total_urls} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())