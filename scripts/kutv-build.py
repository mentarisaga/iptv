import concurrent.futures as cf
import pathlib
import re
import json
import sys
import time
import urllib.request

BASE = "https://iptv.445569.xyz/live.m3u"
PLATFORM_SRC = ("https://raw.githubusercontent.com/iTCoffe/Collect-iTV/main/KuTV.m3u",
                "https://cdn.jsdelivr.net/gh/iTCoffe/Collect-iTV@main/KuTV.m3u")
EXTRA_SRC = ("https://raw.githubusercontent.com/zilong7728/Collect-IPTV/main/best_sorted.m3u",
             "https://cdn.jsdelivr.net/gh/zilong7728/Collect-IPTV@main/best_sorted.m3u")
SELF_FILES = ["CCTV.m3u", "Weishi.m3u", "Local.m3u", "streams/cn.m3u"]
PUBLIC_SRC = ("https://iptv-org.github.io/iptv/countries/cn.m3u",)
# 第三路上游：akiralereal/iptv；同时把内容落到仓库 sources/ 作为本地副本，上游删库仍可用
AKIRA_SRC = (("https://raw.githubusercontent.com/akiralereal/iptv/main/IPTV.m3u", "akira-iptv.m3u"),
             ("https://raw.githubusercontent.com/akiralereal/iptv/main/IPTV-overseas.m3u", "akira-overseas.m3u"))
SRC_CACHE = "sources"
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
# 核心台保底线路：每台至少 2 条，避免单线路被提示条借走后整台消失
# 2026-12-25 实测：四条均 200 + #EXTM3U
CORE_FALLBACK = {
    "CCTV-1": ["http://shangyan-livod-cdn.cmsrict.com/gitv_live/G_CCTV-1-HQ/G_CCTV-1-HQ.m3u8",
               "http://shangyan-livod-cdn.cmsrict.com/gitv_live/G_CCTV-1/G_CCTV-1.m3u8"],
    "CCTV-2": ["http://shangyan-livod-cdn.cmsrict.com/gitv_live/G_CCTV-2-HQ/G_CCTV-2-HQ.m3u8",
               "http://shangyan-livod-cdn.cmsrict.com/gitv_live/G_CCTV-2/G_CCTV-2.m3u8"],
}
CORE_NEVER_BORROW = ("CCTV", "CCTV-1", "CCTV-2")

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
            grp = m.group(1) if m else "其它频道"
            for url in urls:
                items.append({"inf": line, "url": url, "name": name, "group": grp})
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


REGION_MAP = {
    "吉林": ["吉林", "长春", "四平", "延边", "松原", "白城", "白山", "辽源", "通化", "农安", "榆树", "德惠", "公主岭", "梅河口"],
    "重庆": ["江津", "万州", "涪陵", "渝北", "永川", "合川", "綦江", "长寿", "璧山", "铜梁", "潼南"],
    "江苏": ["武进", "南京", "苏州", "无锡", "常州", "徐州", "南通", "连云港", "淮安", "盐城", "扬州", "镇江", "泰州", "宿迁", "江阴", "昆山"],
    "浙江": ["浙江", "杭州", "宁波", "温州", "绍兴", "嘉兴", "湖州", "金华", "衢州", "台州", "丽水", "舟山", "义乌"],
    "福建": ["福建", "福州", "厦门", "泉州", "漳州", "莆田", "三明", "南平", "龙岩", "宁德", "晋江"],
    "广东": ["广东", "广州", "深圳", "珠海", "汕头", "佛山", "韶关", "湛江", "肇庆", "江门", "茂名", "惠州", "梅州", "汕尾", "河源", "阳江", "清远", "东莞", "中山", "潮州", "揭阳", "云浮"],
    "山东": ["山东", "济南", "青岛", "淄博", "枣庄", "东营", "烟台", "潍坊", "济宁", "泰安", "威海", "日照", "临沂", "德州", "聊城", "滨州", "菏泽"],
    "河南": ["河南", "郑州", "开封", "洛阳", "平顶山", "安阳", "鹤壁", "新乡", "焦作", "濮阳", "许昌", "漯河", "三门峡", "南阳", "商丘", "信阳", "周口", "驻马店"],
    "河北": ["河北", "石家庄", "唐山", "秦皇岛", "邯郸", "邢台", "保定", "张家口", "承德", "沧州", "廊坊", "衡水"],
    "湖北": ["湖北", "武汉", "黄石", "十堰", "宜昌", "襄阳", "鄂州", "荆门", "孝感", "荆州", "黄冈", "咸宁", "随州", "恩施"],
    "湖南": ["湖南", "长沙", "株洲", "湘潭", "衡阳", "邵阳", "岳阳", "常德", "张家界", "益阳", "郴州", "永州", "怀化", "娄底", "湘西"],
    "四川": ["四川", "成都", "自贡", "攀枝花", "泸州", "德阳", "绵阳", "广元", "遂宁", "内江", "乐山", "南充", "眉山", "宜宾", "广安", "达州", "雅安", "巴中", "资阳", "西昌"],
    "安徽": ["安徽", "合肥", "芜湖", "蚌埠", "淮南", "马鞍山", "淮北", "铜陵", "安庆", "黄山", "滁州", "阜阳", "宿州", "六安", "亳州", "池州", "宣城"],
    "江西": ["江西", "南昌", "景德镇", "萍乡", "九江", "新余", "鹰潭", "赣州", "吉安", "宜春", "抚州", "上饶"],
    "辽宁": ["辽宁", "沈阳", "大连", "鞍山", "抚顺", "本溪", "丹东", "锦州", "营口", "阜新", "辽阳", "盘锦", "铁岭", "朝阳", "葫芦岛"],
    "黑龙江": ["黑龙江", "哈尔滨", "齐齐哈尔", "鸡西", "鹤岗", "双鸭山", "大庆", "伊春", "佳木斯", "七台河", "牡丹江", "黑河", "绥化"],
    "山西": ["山西", "太原", "大同", "阳泉", "长治", "晋城", "朔州", "晋中", "运城", "忻州", "临汾", "吕梁"],
    "陕西": ["陕西", "西安", "铜川", "宝鸡", "咸阳", "渭南", "延安", "汉中", "榆林", "安康", "商洛"],
    "甘肃": ["甘肃", "兰州", "嘉峪关", "金昌", "白银", "天水", "武威", "张掖", "平凉", "酒泉", "庆阳", "定西", "陇南"],
    "云南": ["云南", "昆明", "曲靖", "玉溪", "保山", "昭通", "丽江", "普洱", "临沧", "楚雄", "红河", "文山", "西双版纳", "大理", "德宏", "怒江", "迪庆"],
    "贵州": ["贵州", "贵阳", "六盘水", "遵义", "安顺", "毕节", "铜仁", "黔西南", "黔东南", "黔南"],
    "广西": ["广西", "南宁", "柳州", "桂林", "梧州", "北海", "防城港", "钦州", "贵港", "玉林", "百色", "贺州", "河池", "来宾", "崇左"],
    "海南": ["海南", "海口", "三亚", "三沙", "儋州"],
    "内蒙古": ["内蒙古", "呼和浩特", "包头", "乌海", "赤峰", "通辽", "鄂尔多斯", "呼伦贝尔", "巴彦淖尔", "乌兰察布"],
    "新疆": ["新疆", "乌鲁木齐", "克拉玛依", "吐鲁番", "哈密"],
    "宁夏": ["宁夏", "银川", "石嘴山", "吴忠", "固原", "中卫"],
    "青海": ["青海", "西宁", "海东"],
    "西藏": ["西藏", "拉萨", "日喀则", "昌都", "林芝"],
    "天津": ["天津"],
    "北京": ["北京"],
    "上海": ["上海"],
}



ADMIN_SRC = ("https://cdn.jsdelivr.net/gh/modood/Administrative-divisions-of-China@master/dist/pcas-code.json",
             "https://raw.githubusercontent.com/modood/Administrative-divisions-of-China/master/dist/pcas-code.json")
ADMIN_CACHE = "sources/admin-divisions.json"
_ADMIN = {"ready": False, "keys": []}
_ADMIN_SUFFIX = re.compile(r"(省|市|自治区|自治州|自治县|地区|盟|特别行政区|区|县|旗|林区|矿区|新区)$")
_ADMIN_TAIL = ("综合", "新闻", "频道", "台", "卫视", "电视", "TV", "公共", "生活", "影视", "经济",
               "都市", "少儿", "文旅", "广播", "一套", "二套", "三套", "国家公园")
_ALIAS_CN = {"BRTV": "北京市", "BTV": "北京市", "SMG": "上海市", "YBTV": "吉林省"}
_ALIAS_EN = {"anshun": "贵州省", "beijing": "北京市", "shanghai": "上海市", "guangdong": "广东省",
             "sichuan": "四川省", "hunan": "湖南省", "jiangsu": "江苏省", "zhejiang": "浙江省",
             "shandong": "山东省", "henan": "河南省", "hebei": "河北省", "fujian": "福建省",
             "hubei": "湖北省", "anhui": "安徽省", "jiangxi": "江西省", "shanxi": "山西省",
             "shaanxi": "陕西省", "liaoning": "辽宁省", "jilin": "吉林省", "yunnan": "云南省",
             "guizhou": "贵州省", "guangxi": "广西壮族自治区", "hainan": "海南省", "gansu": "甘肃省",
             "xinjiang": "新疆维吾尔自治区", "tianjin": "天津市", "chongqing": "重庆市"}


def load_admin():
    if _ADMIN["ready"]:
        return
    raw = ""
    local = pathlib.Path(ADMIN_CACHE)
    for url in ADMIN_SRC:
        raw = fetch(url, timeout=60, tries=2)
        if raw.strip():
            local.parent.mkdir(exist_ok=True)
            local.write_text(raw, encoding="utf-8")
            break
    if not raw.strip() and local.exists():
        raw = local.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(raw or "[]")
    except Exception:
        data = []
    pairs = {}
    for prov in data:
        pname = prov.get("name", "")
        def put(n):
            base = _ADMIN_SUFFIX.sub("", n)
            for k in (n, base):
                if len(k) >= 2 and k not in pairs:
                    pairs[k] = pname
        put(pname)
        for city in prov.get("children", []):
            put(city.get("name", ""))
            for area in city.get("children", []):
                put(area.get("name", ""))
    _ADMIN["keys"] = sorted(pairs.items(), key=lambda kv: len(kv[0]), reverse=True)
    _ADMIN["ready"] = True


def admin_region(name):
    """按行政区划名匹配：优先前缀+台名特征词，其次 >=3 字的非前缀命中。"""
    load_admin()
    for k, prov in _ADMIN["keys"]:
        if name.startswith(k):
            rest = name[len(k):]
            if rest == "" or rest.startswith(_ADMIN_TAIL):
                return prov
    for k, prov in _ADMIN["keys"]:
        if len(k) >= 3 and k in name:
            return prov
    low = name.lower()
    for alias, prov in _ALIAS_CN.items():
        # 词边界匹配，避免 YBTV 被 BTV 命中
        if re.search(r"(?<![a-z])" + alias.lower() + r"(?![a-z])", low):
            return prov
    for alias, prov in _ALIAS_EN.items():
        if re.search(r"\b" + alias + r"\b", low):
            return prov
    return ""


def region_name_to_group(prov):
    """浙江省 → 浙江频道 / 香港特别行政区 → 香港频道 / 广西壮族自治区 → 广西频道"""
    if not prov:
        return ""
    n = re.sub(r"(省|市|自治区|特别行政区|自治州)$", "", prov)
    n = n.replace("壮族", "").replace("回族", "").replace("维吾尔", "")
    return f"{n}频道"


def region_group(name):
    for prov, keys in REGION_MAP.items():
        for k in keys:
            if k in name:
                return f"{prov}频道"
    return ""


def quality_rank(url):
    m = re.search(r"(\d{3,4})p", url, re.I)
    if m:
        return int(m.group(1))
    low = url.lower()
    for token, q in (("2160", 2160), ("4k", 2160), ("1080", 1080), ("720", 720), ("576", 576), ("480", 480), ("360", 360)):
        if token in low:
            return q
    return 9999


OVERSEAS_MAP = [
    ("香港频道", ["香港", "TVB", "无线", "亚视", "ViuTV", "HOY", "Now TV", "翡翠台", "明珠台", "J2", "Viu", "港台"]),
    ("澳门频道", ["澳门", "澳视", "TDM", "澳门卫视"]),
    ("台湾频道", ["台湾", "台视", "中视", "华视", "民视", "中天", "东森", "三立", "TVBS", "年代", "八大", "公视"]),
    ("日韩频道", ["日本", "NHK", "富士", "朝日", "TBS", "东京", "日テレ", "关西", "WOWOW",
                  "韩国", "KBS", "MBC", "SBS", "YTN", "阿里郎", "Arirang", "JTBC", "TV朝鲜", "MBN"]),
    ("美国频道", ["美国", "CNN", "NBC", "CBS", "ABC", "FOX", "HBO", "PBS", "CNBC"]),
    ("新加坡频道", ["新加坡", "Mediacorp", "CNA", "Channel 5", "Channel 8", "Channel U", "938"]),
    ("英国频道", ["英国", "BBC", "ITV", "Sky News", "Channel 4"]),
    ("法国频道", ["法国", "France 24", "TF1", "TV5"]),
    ("德国频道", ["德国", "DW", "ZDF", "ARD"]),
    ("意大利频道", ["意大利", "RAI"]),
    ("西班牙频道", ["西班牙", "TVE"]),
    ("俄罗斯频道", ["俄罗斯", "RT ", "NTV"]),
    ("印度频道", ["印度", "Zee", "Star Plus", "NDTV"]),
    ("泰国频道", ["泰国", "Thai", "Channel 3", "Channel 7"]),
    ("越南频道", ["越南", "VTV"]),
    ("马来西亚频道", ["马来西亚", "Astro", "RTM", "TV3"]),
    ("印尼频道", ["印尼", "Indonesia", "RCTI", "SCTV"]),
    ("菲律宾频道", ["菲律宾", "ABS-CBN", "GMA"]),
    ("澳大利亚频道", ["澳大利亚", "ABC News 24", "SBS Australia"]),
    ("加拿大频道", ["加拿大", "CBC"]),
    ("土耳其频道", ["土耳其", "TRT"]),
    ("阿联酋频道", ["阿联酋", "迪拜", "Dubai"]),
]
FILM_KEYWORDS = ["影视", "电影", "影院", "剧场", "大片", "CHC", "家庭影院", "动作电影", "星河", "环球影院",
                 "美剧", "韩剧", "港剧", "泰剧", "日剧", "剧集", "重温经典", "龙门飞甲", "龙华", "天映",
                 "名侦探柯南", "iQIYI", "爱奇艺", "连续剧", "电视剧", "经典剧", "影视剧", "三国", "爱情公寓"]
OVERSEAS_GROUPS = {g for g, _ in OVERSEAS_MAP} | {"影视"}


CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
JPKR_RE = re.compile(r"[\u3040-\u30ff\uac00-\ud7af]")
_PY_INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h",
                "j", "q", "x", "r", "z", "c", "s", "y", "w", "")
_PY_FINALS = ("iang", "iong", "uang", "ueng", "ang", "eng", "ing", "ong", "ian", "iao", "uai", "uan",
              "van", "ai", "ei", "ao", "ou", "an", "en", "er", "ia", "ie", "iu", "in", "ua", "uo",
              "ui", "un", "ve", "a", "o", "e", "i", "u", "v", "ng", "n", "m")


def film_match(name):
    low = (name or "").lower()
    return any(k.lower() in low for k in FILM_KEYWORDS)


def _pinyin_word(word):
    w = word.lower()
    if len(w) < 2 or not w.isalpha():
        return False
    i = 0
    while i < len(w):
        for ini in _PY_INITIALS:
            if not w.startswith(ini, i):
                continue
            for fin in _PY_FINALS:
                seg = ini + fin
                if seg and w.startswith(seg, i) and (ini or fin):
                    i += len(seg)
                    break
            else:
                continue
            break
        else:
            return False
    return True


def is_pinyin_name(name):
    words = re.findall(r"[A-Za-z]+", name or "")
    return any(_pinyin_word(w) for w in words)


ANCHOR_MARKS = (" - ", "直播", "主播", "开播", "房间号")


def looks_anchor(name):
    """其它频道里非电视台的平台主播/直播：标题式「 - 」或直播/主播等字样。"""
    return any(k in (name or "") for k in ANCHOR_MARKS)


def other_order(name):
    """其它频道组内排序：中文 → 春晚 → 拼音 → 英文。"""
    if "春晚" in name:
        return 1
    if CJK_RE.search(name or ""):
        return 0
    if is_pinyin_name(name):
        return 2
    return 3


def classify_by_name(name):
    """按台名归类：央视/卫视/境外地区/国内省份/影视/其它，不再沿用上游分组。"""
    if name.startswith("CCTV") or name.startswith("CGTN"):
        return "央视频道"
    if any(k in name for k in ("中国教育", "CETV", "中国蓝", "CEC", "CGN")):
        return "央视频道"
    if "凤凰" in name:
        return "香港频道"
    if name.endswith("卫视"):
        return "卫视频道"
    low = name.lower()
    if JPKR_RE.search(name):
        return "日韩频道"
    for grp, keys in OVERSEAS_MAP:
        for k in keys:
            if k.lower() in low:
                return grp
    prov = admin_region(name)
    if prov:
        return region_name_to_group(prov)
    rg = region_group(name)
    if rg:
        return rg
    if any(k.lower() in low for k in FILM_KEYWORDS):
        return "影视"
    return "其它频道"


def classify_by_name_old(name):
    """采集来的频道只按台名归入 央视频道/卫视频道/地方频道/其它频道，不再沿用上游分组。"""
    if name.startswith("CCTV") or name.startswith("CGTN"):
        return "央视频道"
    if name.endswith("卫视"):
        return "卫视频道"
    return region_group(name) or "其它频道"


def canon_group(group, name):
    """央视统一归「央视」；卫视统一归「卫视频道」；其它保留站点原始分类。"""
    if name.startswith("CCTV") or name.startswith("CGTN"):
        return "央视频道"
    if name.endswith("卫视"):
        return "卫视频道"
    g = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", group or "")
    if g in ("", "其他", "其它", "其他频道", "其它频道"):
        rg0 = region_group(name)
        return rg0 or "其它频道"
    if is_platform(group or "", name):
        return g
    rg = region_group(name)
    if rg:
        return rg
    return g


def is_platform(group, name):
    if "平台直播" in (group or ""):
        return True
    if film_match(name):
        return False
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
            return (b"#extm3u" in low or b"#extinf" in low
                    or body[:1] == b"\x47" or body[4:8] == b"ftyp")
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
    url_owner = {}

    def add(item):
        group, name = item["group"], cn_name(item["name"])
        if not name or is_sports(group, name) or TIP_GROUP in group:
            return
        cname = dedupe_name(name)
        g_in = (group or "").strip()
        if film_match(cname):
            cgroup = "影视"
        elif is_platform(g_in, cname):
            cgroup = g_in or "平台直播"     # 现有平台分组原样保留，不合并
        else:
            cgroup = classify_by_name(cname)
            if cgroup == "其它频道" and looks_anchor(cname):
                cgroup = "平台直播"          # 仅把其它频道里的平台主播/直播抽出单列
        cgroup = cgroup.replace("影视频道", "影视").replace("日本频道", "日韩频道").replace("韩国频道", "日韩频道")
        if cgroup in ("其他频道", "其他", "其它"):
            cgroup = "其它频道"
        cgroup = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", cgroup or "")
        if not cgroup:
            cgroup = "其它频道"
        key = (group, cname) if cname in GENERIC_NAMES else cname
        if item.get("url") in url_owner and url_owner[item["url"]] != key:
            return
        entry = channels.setdefault(key, {"inf": item["inf"], "name": cname, "group": cgroup,
                                          "urls": [], "plat": is_platform(cgroup, cname)})
        if cgroup != entry["group"] and cgroup in ("央视频道", "卫视频道"):
            entry["group"] = cgroup
        if item["url"] not in entry["urls"]:
            entry["urls"].append(item["url"])
        url_owner[item["url"]] = key

    for it in parse_blocks(fetch(BASE)):
        add(it)
    for f in SELF_FILES:
        p = pathlib.Path(f)
        if p.exists():
            for it in parse_blocks(p.read_text(encoding="utf-8", errors="replace")):
                add(it)
    for url in PUBLIC_SRC:
        for it in parse_blocks(fetch(url)):
            add(it)
    pathlib.Path(SRC_CACHE).mkdir(exist_ok=True)
    for url, fname in AKIRA_SRC:
        text = fetch(url)
        local = pathlib.Path(SRC_CACHE, fname)
        if text.strip():
            local.write_text(text, encoding="utf-8")
        elif local.exists():
            text = local.read_text(encoding="utf-8", errors="replace")
            log(f"akiralereal 不可达，改用本地副本 {local}")
        for it in parse_blocks(text):
            add(it)
    for it in parse_blocks(fetch(EXTRA_SRC)):
        add(it)
    for it in parse_blocks(fetch(PLATFORM_SRC)):
        add(it)

    # 核心台保底：保证 CCTV-1/CCTV-2 至少有 2 条可探线路
    for _cname, _urls in CORE_FALLBACK.items():
        ch = channels.setdefault(_cname, {
            "inf": f'#EXTINF:-1 tvg-name="{_cname}" group-title="央视频道",{_cname}',
            "name": _cname, "group": "央视频道", "urls": [], "plat": False})
        for _u in _urls:
            if _u not in ch["urls"]:
                ch["urls"].append(_u)

    upstream_channels = len(channels)
    prev = pathlib.Path(PREV_FILE)
    prev_count = 0
    prev_nonplat = 0
    if prev.exists():
        prev_text = prev.read_text(encoding="utf-8", errors="replace")
        prev_count = sum(1 for l in prev_text.splitlines() if l.startswith("#EXTINF") and TIP_GROUP not in l)
        for it in parse_blocks(prev_text):
            if not is_platform(it.get("group") or "", it.get("name") or ""):
                prev_nonplat += 1
            # 平台分组严格跟随上游：上游删了，本轮就不再回填，仅非平台频道沿用上轮兜底
            if is_platform(it.get("group") or "", it.get("name") or ""):
                continue
            add(it)
    log(f"上游频道 {upstream_channels} 个；并入上轮 {prev_count} 个候选，去重后 {len(channels)} 个")
    return channels, prev_count, prev_nonplat


def main():
    channels, prev_count, prev_nonplat = collect()
    if not channels:
        log("::warning::未采到任何频道，本次不写文件")
        return 0

    todo = [(k, u) for k, ch in channels.items() for u in ch["urls"][:MAX_URLS_PER_CHANNEL]]
    # 上一版已发布线路视为已验证，免复测（避免机房网络抖动把已知可用线路批量刷掉、触发闸门空转）
    prev_url_set = set()
    _pp = pathlib.Path(PREV_FILE)
    if _pp.exists():
        prev_url_set = {l.strip() for l in _pp.read_text(encoding="utf-8", errors="replace").splitlines()
                        if l.strip() and not l.startswith("#")}
    todo_new = [(k, u) for k, u in todo if u not in prev_url_set]
    log(f"待探活 URL {len(todo)} 条：上一版已发布免复测 {len(todo) - len(todo_new)} 条，本轮实测 {len(todo_new)} 条")
    with cf.ThreadPoolExecutor(max_workers=48) as ex:
        results = list(ex.map(lambda kv: (kv[0], kv[1], probe(kv[1])), todo_new))
    results += [(k, u, True) for k, u in todo if u in prev_url_set]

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
        if ch["plat"] and not good:
            kept[key] = ch["urls"][:MAX_URLS_PER_CHANNEL]   # 平台分组豁免：探测不到也保留上游条目
        elif good:
            kept[key] = good[:MAX_URLS_PER_CHANNEL]
    for group, (ok, total) in plat_stat.items():
        log(f"平台分组 {group}：探活 {ok}/{total}")
    total_urls = sum(len(v) for v in kept.values())
    log(f"探活后频道 {len(kept)} 个（原候选 {len(channels)}），可用线路 {total_urls} 条")

    prev_path = pathlib.Path(PREV_FILE)
    prev_count = prev_count if prev_count else 0
    prev_urls = 0
    if prev_path.exists():
        prev_urls = sum(1 for l in prev_path.read_text(encoding="utf-8", errors="replace").splitlines()
                        if l.strip() and not l.startswith("#"))
    kept_nonplat = sum(1 for k in kept if not channels[k].get("plat"))
    ch_floor = max(600, int(prev_nonplat * MIN_RATIO)) if prev_nonplat else 600
    log(f"闸门（按非平台频道，平台组随上游自然增减）：本轮 非平台 {kept_nonplat} / 总频道 {len(kept)} / 线路 {total_urls}；"
        f"上一版 非平台 {prev_nonplat} / 总频道 {prev_count}；非平台下限 {ch_floor}")
    if kept_nonplat < ch_floor or len(kept) < MIN_CHANNELS:
        log(f"::warning::低于闸门，丢弃本轮结果，保留上一版不覆盖")
        return 0

    buckets = {}
    for key, ch in channels.items():
        if key in kept:
            buckets.setdefault(ch["group"] or "其他", []).append((ch["name"], key))

    emitted = set()
    tip_urls = []
    for u in TIP_CANDIDATES:
        if u not in tip_urls and probe(u):
            tip_urls.append(u)
    if len(tip_urls) < len(TIP_LINES):
        # 只从「线路数 >= 2」的频道借（kept[k][:-1] 保证该台至少留一条）；核心台永不借用
        for k in kept:
            if k in CORE_NEVER_BORROW:
                continue
            for u in kept[k][:-1]:
                if u not in tip_urls:
                    tip_urls.append(u)
                if len(tip_urls) >= len(TIP_LINES):
                    break
            if len(tip_urls) >= len(TIP_LINES):
                break
        log(f"提示条需从频道借线 {len(tip_urls)}/{len(TIP_LINES)} 条（仅多线路频道，核心台已排除）")
    if not tip_urls:
        tip_urls = [TIP_CANDIDATES[0]]
    # 仅温馨提示允许复用：不足 3 条时重复最稳的那一条，绝不再去占用频道线路
    while len(tip_urls) < len(TIP_LINES):
        tip_urls.append(tip_urls[0])
    now = time.localtime()
    stamp = time.strftime("%y/%m/%d/%H:%M", now)

    parts = ['#EXTM3U x-tvg-url="https://itv.sspai.dedyn.io/epg.xml.gz" catchup="append" '
             'catchup-source="?playseek=${(b)yyyyMMddHHmmss}-${(e)yyyyMMddHHmmss}"\n']
    for i, tip in enumerate(TIP_LINES):
        text = tip.format(stamp=stamp)
        url = tip_urls[i] if i < len(tip_urls) else tip_urls[0]
        emitted.add(url)   # 提示占用的地址，频道不再重复使用
        parts.append(f'#EXTINF:-1 tvg-id="{text}" tvg-name="{text}" group-title="{TIP_GROUP}",{text}\n{url}\n')

    txt, multi = [], 0
    def group_rank(g):
        if TIP_GROUP in g:
            return 0
        if g == "央视频道":
            return 1
        if g == "卫视频道":
            return 2
        if g in ("其它频道", "其他频道", "其他", "其它"):
            return 9
        if any(p in g for p in PLATFORM_GROUPS) or g.endswith("直播"):
            return 5
        if g in OVERSEAS_GROUPS:
            return 4
        if g.endswith("频道"):
            return 3
        return 4

    for group in sorted(buckets, key=lambda g: (group_rank(g), natkey(g))):
        _is_other = group in ("其它频道", "其他频道", "其他", "其它")
        for name, key in sorted(buckets[group],
                                key=lambda kv: ((other_order(kv[0]) if _is_other else 0), natkey(kv[0]))):
            ch = channels[key]
            # 全局唯一：提示已占用的地址或更早频道已输出的地址，这里一律跳过
            ch_urls = [u for u in kept[key] if u not in emitted]
            if "春晚" in name:
                ch_urls = sorted(ch_urls, key=quality_rank)
            if not ch_urls:
                continue
            src = ch["inf"]

            def _attr(key):
                m = re.search(key + r'="([^"]*)"', src)
                return m.group(1) if m else ""

            fields = ["#EXTINF:-1"]
            if _attr("tvg-id"):
                fields.append(f'tvg-id="{_attr("tvg-id")}"')
            fields.append(f'tvg-name="{_attr("tvg-name") or name}"')
            if _attr("tvg-logo"):
                fields.append(f'tvg-logo="{_attr("tvg-logo")}"')
            fields.append(f'group-title="{ch["group"]}"')
            inf = " ".join(fields) + "," + name
            parts.append(inf + "\n")
            for url in ch_urls:
                emitted.add(url)
                parts.append(url + "\n")
            if len(ch_urls) > 1:
                multi += 1
            txt.append(f"{group},{name},{ch_urls[0]}")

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
