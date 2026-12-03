#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CI 主控：抓官方开奖 → 生成八字/六爻 JSON（内置引擎）→ 调 pipeline.py 全量重算。
用法：python3 pipeline_ci.py --repo-root <仓库根目录>
依赖：lunar-python（pip）、pipeline.py、oracle_ci.py（同目录）
"""
import argparse, datetime, json, subprocess, sys, urllib.request
from pathlib import Path

API = ("https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
       "?gameNo=85&provinceId=0&pageSize=100&isVerify=1&pageNo={page}")
API_500 = "https://datachart.500.com/dlt/history/newinc/history.php?start={start}&end={end}"
NEED = 200          # 前 100 期统计窗 + 后 100 期回溯训练窗

def _fetch_sporttery(pages=2):
    """中国体彩网官方接口（境内 IP 可用；对境外机房 IP 返回 567 拦截）"""
    draws = []
    for page in range(1, pages + 1):
        req = urllib.request.Request(API.format(page=page), headers={
            "User-Agent": "Mozilla/5.0", "Referer": "https://www.lottery.gov.cn/"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        rows = data["value"]["list"]
        draws += [dict(issue=r["lotteryDrawNum"], date=r["lotteryDrawTime"],
                       front=[int(x) for x in r["lotteryDrawResult"].split()[:5]],
                       back=[int(x) for x in r["lotteryDrawResult"].split()[5:]])
                  for r in rows]
    return draws

def _fetch_500():
    """500彩票网数据频道（对 GitHub 境外 runner 友好的备份源）"""
    import re
    req = urllib.request.Request(API_500.format(start="00001", end="99999"), headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        html = r.read().decode("gb18030", errors="replace")
    draws = []
    for row in re.findall(r'<tr class="t_tr1">(.*?)</tr>', html, re.S):
        cells = [c.strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 16 or not cells[1].isdigit():
            continue
        draws.append(dict(issue=cells[1], date=cells[15],
                          front=[int(x) for x in cells[2:7]],
                          back=[int(x) for x in cells[7:9]]))
    draws.sort(key=lambda d: d["issue"], reverse=True)   # 新→旧
    return draws

def fetch_draws():
    """多源容错抓取最近 200 期，全部失败则抛错（响警报优于静默不更新）"""
    errors = []
    for name, fn in (("sporttery", _fetch_sporttery), ("500.com", _fetch_500)):
        try:
            draws = fn()[:NEED]
            assert len(draws) >= NEED, f"仅 {len(draws)} 期，期望 ≥{NEED}"
            print(f"[ci] 数据源 {name} 成功：{draws[0]['issue']}—{draws[-1]['issue']} 共 {len(draws)} 期")
            return draws
        except Exception as e:
            print(f"[ci] 数据源 {name} 失败：{e}")
            errors.append(f"{name}: {e}")
    raise RuntimeError("全部数据源失败：" + " | ".join(errors))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-root", required=True)
    args = ap.parse_args()
    root = Path(args.repo_root)
    engine = root / "lottery" / "engine"
    site_data = root / "lottery" / "data" / "latest.json"
    sys.path.insert(0, str(engine))
    import oracle_ci

    draws = fetch_draws()
    latest = draws[0]
    next_issue = str(int(latest["issue"]) + 1)
    # 下期开奖日：周一/三/六
    d = datetime.date.fromisoformat(latest["date"]) + datetime.timedelta(days=1)
    while d.weekday() not in (0, 2, 5):
        d += datetime.timedelta(days=1)
    next_date, next_time = d.isoformat(), "21:25"
    print(f"[ci] 最新 {latest['issue']}（{latest['date']}），下期 {next_issue}（{next_date} {next_time}）")

    json.dump(draws, open(engine / "draws.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(oracle_ci.build_bazi_json(next_date, next_time),
              open(engine / "bazi_ci.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(oracle_ci.build_sixyao_json(next_issue, next_date, next_time,
                                          f"超级大乐透第{next_issue}期开奖号码之象"),
              open(engine / "sixyao_ci.json", "w", encoding="utf-8"), ensure_ascii=False)

    # 回溯预测用的逐期命理缓存（全真命理版：展示窗每期真实八字+六爻）
    retro_cache = {}
    for t in draws[:100]:
        retro_cache[t["issue"]] = dict(
            bazi=oracle_ci.build_bazi_json(t["date"], "21:25"),
            sixyao=oracle_ci.build_sixyao_json(t["issue"], t["date"], "21:25",
                                               f"超级大乐透第{t['issue']}期开奖号码之象"))
    json.dump(retro_cache, open(engine / "retro_oracle_cache.json", "w", encoding="utf-8"),
              ensure_ascii=False)
    print(f"[ci] 回溯命理缓存 {len(retro_cache)} 期已生成")

    cmd = [sys.executable, str(engine / "pipeline.py"),
           "--draws", str(engine / "draws.json"),
           "--bazi", str(engine / "bazi_ci.json"),
           "--sixyao", str(engine / "sixyao_ci.json"),
           "--retro-oracle", str(engine / "retro_oracle_cache.json"),
           "--out", str(site_data)]
    if site_data.exists():
        cmd += ["--prev", str(site_data)]   # 读取旧预测做回测（读取早于写入，安全）
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    sys.stdout.write(r.stdout); sys.stderr.write(r.stderr)
    if r.returncode != 0:
        raise SystemExit(r.returncode)
    print("[ci] done ->", site_data)

if __name__ == "__main__":
    main()
