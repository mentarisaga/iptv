# KuTV 自动更新（每 6 小时）

### 最后更新 26/12/20/10:20

- 频道 1802 个，可用线路 1982 条（多源合并 104 个，壳内切换）
- 分组与组内频道按名称序号升序排列（CCTV-1 → CCTV-2 → …）
- 每条线路发布前连续两次取流成功才写入；不可用即剔除，上游停更但实测可用则保留
- 温馨提示分组：免费声明、更新时间、不可播时挂梯提示

## 订阅地址（主用 + 备用）

- raw 主用（缓存约 5 分钟）
  - M3U：`https://raw.githubusercontent.com/mentarisaga/iptv/master/KuTV.m3u`
  - TXT：`https://raw.githubusercontent.com/mentarisaga/iptv/master/KuTV.txt`
- jsDelivr 备用（全球 CDN，缓存约 12 小时，必要时手动刷新）
  - M3U：`https://cdn.jsdelivr.net/gh/mentarisaga/iptv@master/KuTV.m3u`
  - TXT：`https://cdn.jsdelivr.net/gh/mentarisaga/iptv@master/KuTV.txt`
- 刷新 jsDelivr 缓存：`https://purge.jsdelivr.net/gh/mentarisaga/iptv@master/KuTV.m3u`
