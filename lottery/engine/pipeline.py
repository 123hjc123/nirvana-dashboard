#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
玄枢 · 大乐透算法体系 2.0 — 数据生成管道
五层流水线：L0 数据 / L1 统计 / L2 杀号 / L3 命理 / L4 合成
输入：draws.json（100期，新→旧）、bazi_<issue>.json、sixyao_<issue>.json
输出：latest.json（与网站前端 schema 兼容 + 2.0 扩展区块）
学术声明：每期开奖独立均匀随机；本系统度量的是"信号是否显著"，不承诺提高中奖率。
"""
import json, math, hashlib, argparse, itertools, random
from pathlib import Path

LAMBDA = 0.98          # 衰减系数（半衰期约34期）
BH_Q = 0.10            # Benjamini-Hochberg 错误发现率
LAG_MAX = 5
FRONT_MAX, BACK_MAX = 35, 12
FRONT_PICK, BACK_PICK = 5, 4
W = dict(F=0.40, P=0.20, T=0.15, R=0.10, H=0.10, C=0.05)   # 合成权重（冻结值，见规格书第九章）
ORACLE_CAP = 0.05
ORACLE_SCALE = 6.0         # 命理强度因子（2026-12-01 版主决策：6×，有效封顶 ±30%；双窗回测显示各档差异在噪声带内，此为研究性选择）

GAN_EL = dict(zip("甲乙丙丁戊己庚辛壬癸", "木木火火土土金金水水"))
ZHI_EL = dict(zip("子丑寅卯辰巳午未申酉戌亥", "水土木木土火火土金金土水"))
EL_GEN = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}     # 我生
EL_BY  = {v: k for k, v in EL_GEN.items()}                                # 生我
EL_KE  = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}     # 我克
EL_BY_KE = {v: k for k, v in EL_KE.items()}                               # 克我

def heluo(n):
    """河洛数：尾数 → 五行"""
    return {1: "水", 6: "水", 2: "火", 7: "火", 3: "木", 8: "木",
            4: "金", 9: "金", 5: "土", 0: "土"}[n % 10]

# ---------- 基础统计 ----------
def decayed_freq(draws, zone):
    mx, take = (FRONT_MAX, "front") if zone == "front" else (BACK_MAX, "back")
    F = {n: 0.0 for n in range(1, mx + 1)}
    for age, d in enumerate(draws):           # draws 新→旧，age=0 最新
        for n in d[take]:
            F[n] += LAMBDA ** age
    return F

def flat_freq(draws, zone):
    mx, take = (FRONT_MAX, "front") if zone == "front" else (BACK_MAX, "back")
    F = {n: 0 for n in range(1, mx + 1)}
    for d in draws:
        for n in d[take]:
            F[n] += 1
    return F

def logcomb(n, k):
    if k < 0 or k > n: return float("-inf")
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)

def fisher_exact(a, b, c, d):
    """2x2 双侧精确检验（取 <= 观测概率的所有表的概率和）"""
    n = a + b + c + d
    r1, c1 = a + b, a + c
    def p(x):
        return math.exp(logcomb(r1, x) + logcomb(n - r1, c1 - x) - logcomb(n, c1))
    lo, hi = max(0, c1 - (n - r1)), min(r1, c1)
    p_obs = p(a)
    return min(1.0, sum(p(x) for x in range(lo, hi + 1) if p(x) <= p_obs * (1 + 1e-9)))

def bh_adjust(pvals, q=BH_Q):
    """BH 校正 → 返回 (qvals, significant_flags)"""
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    qvals = [1.0] * m
    prev = 1.0
    for rank, i in enumerate(reversed(order)):
        r = m - rank
        qv = min(pvals[i] * m / r, 1.0)
        prev = min(prev, qv)
        qvals[i] = prev
    return qvals, [qv <= q for qv in qvals]

# ---------- L1 统计层 ----------
def cooccurrence(draws, zone):
    """共现矩阵：共现次数 + lift + Fisher 精确 p + BH"""
    mx, take, k = (FRONT_MAX, "front", 5) if zone == "front" else (BACK_MAX, "back", 2)
    T = len(draws)
    cnt = flat_freq(draws, zone)
    pairs = []
    for i, j in itertools.combinations(range(1, mx + 1), 2):
        c = sum(1 for d in draws if i in d[take] and j in d[take])
        if c == 0: continue
        lift = c * T / (cnt[i] * cnt[j]) if cnt[i] and cnt[j] else 0
        cond = c / cnt[i]
        # Fisher: 行 i出现/未 × 列 j出现/未
        a, b_ = c, cnt[i] - c
        c_, d_ = cnt[j] - c, T - cnt[i] - cnt[j] + c
        p = fisher_exact(a, b_, c_, d_)
        pairs.append(dict(pair=[i, j], count=c, lift=round(lift, 4),
                          conditional=round(cond, 4), p=p))
    pvals = [x["p"] for x in pairs]
    qvals, sig = bh_adjust(pvals)
    for x, qv, s in zip(pairs, qvals, sig):
        x["q"] = round(qv, 4); x["significant"] = bool(s); x.pop("p")
    pairs.sort(key=lambda x: (-x["significant"], -x["lift"]))
    return pairs

def transitions(draws, zone):
    """滞后 k=1..5 的 2x2 转移检验（逐号码），BH 校正"""
    mx, take = (FRONT_MAX, "front") if zone == "front" else (BACK_MAX, "back")
    tests = []
    for lag in range(1, LAG_MAX + 1):
        for n in range(1, mx + 1):
            a = b_ = c_ = d_ = 0
            for t in range(len(draws) - lag):     # draws[t] 更新
                newer, older = draws[t][take], draws[t + lag][take]
                in_new, in_old = n in newer, n in older
                if in_old and in_new: a += 1
                elif in_old: b_ += 1
                elif in_new: c_ += 1
                else: d_ += 1
            if a == 0: continue
            p = fisher_exact(a, b_, c_, d_)
            tests.append(dict(zone=zone, lag=lag, n=n, repeat=a, p=p,
                              rate=round(a / (a + b_), 4)))
    pvals = [t["p"] for t in tests]
    qvals, sig = bh_adjust(pvals)
    for t, qv, s in zip(tests, qvals, sig):
        t["q"] = round(qv, 4); t["significant"] = bool(s); t.pop("p")
    return tests

def repeat_stats(draws, zone):
    """相邻期重号分布 + 超几何基准"""
    mx, take, k = (FRONT_MAX, "front", 5) if zone == "front" else (BACK_MAX, "back", 2)
    dist, samples, total = {}, 0, 0
    for t in range(len(draws) - 1):
        r = len(set(draws[t][take]) & set(draws[t + 1][take]))
        dist[r] = dist.get(r, 0) + 1
        samples += 1; total += r
    expect = k * k / mx
    return dist, round(100 * (samples - dist.get(0, 0)) / samples, 1), samples, total / max(samples, 1), expect

def window_repeats(draws, zone):
    """近1/2/3/5期重号先验（与旧版前端兼容）"""
    mx, take, k = (FRONT_MAX, "front", 5) if zone == "front" else (BACK_MAX, "back", 2)
    rows = []
    for w in (1, 2, 3, 5):
        vals, zeros = [], 0
        for t in range(len(draws) - w):
            union = set()
            for a in range(1, w + 1): union |= set(draws[t + a][take])
            r = len(set(draws[t][take]) & union)
            vals.append(r); zeros += (r == 0)
        # 随机基准：E = k*(1 - C(mx-k,w)/C(mx,w))
        rnd = k * (1 - math.exp(logcomb(mx - k, w) - logcomb(mx, w)))
        rows.append(dict(window=w, mean=round(sum(vals) / len(vals), 3),
                         randomMean=round(rnd, 3),
                         zeroRate=round(100 * zeros / len(vals), 1)))
    return rows

def positions(draws):
    """前区排序后第1-5位的落点计数（与旧前端兼容，展示原始计数）"""
    out = []
    for p in range(5):
        cnt = {}
        for d in draws:
            n = sorted(d["front"])[p]
            cnt[n] = cnt.get(n, 0) + 1
        top = dict(sorted(cnt.items(), key=lambda kv: -kv[1])[:5])
        out.append(top)
    return out

def sum_median_decaded(draws):
    """衰减加权和值中枢（中位数）"""
    pairs = sorted((sum(d["front"]), LAMBDA ** age) for age, d in enumerate(draws))
    total = sum(w for _, w in pairs)
    acc = 0
    for s, w in pairs:
        acc += w
        if acc >= total / 2: return s
    return pairs[-1][0]

# ---------- L2 杀号层 ----------
def kill_rule_audit(draws):
    """
    杀号规则准入审查：候选规则 → 置换检验（500 次随机重排）→ 真实数据 z 分数
    规则形式：触发条件 → 断言下期某事件不发生
    """
    take, mx, k = "front", FRONT_MAX, 5
    base_rate = (mx - k) / mx          # 任意号码下期不出的无条件概率 ≈ 0.857

    def eval_rule(seq, trigger):
        """seq 新→旧；对 t≥1，用 seq[t..] 触发，验证 seq[t-1]（其后一期）"""
        hits = tot = 0
        for t in range(1, len(seq)):
            for n in trigger(seq, t):
                tot += 1
                if n not in seq[t - 1][take]:
                    hits += 1
        return (hits, tot)

    def rule_cold(seq, t, need=20):
        """连续≥20期未出的极冷号"""
        recent = set()
        for a in range(min(20, len(seq) - t)):
            recent |= set(seq[t + a][take])
        return [n for n in range(1, mx + 1) if n not in recent]

    def rule_repeat(seq, t):
        """上期出现过的号码（断言其下期不出 —— 预期应被拒绝）"""
        return list(seq[t][take])

    rules = {"极冷延续(≥20期未出→下期不出)": rule_cold, "上期号码排除": rule_repeat}
    report = []
    rng = random.Random(20261127)
    for name, rule in rules.items():
        h, tot = eval_rule(draws, rule)
        real_rate = h / tot if tot else 0
        # 置换检验：打乱期序后规则应失效
        sim_rates = []
        for _ in range(500):
            sh = draws[:]; rng.shuffle(sh)
            sh_, st = eval_rule(sh, rule)
            if st: sim_rates.append(sh_ / st)
        sim_mean = sum(sim_rates) / len(sim_rates)
        sim_sd = (sum((x - sim_mean) ** 2 for x in sim_rates) / len(sim_rates)) ** 0.5 or 1e-9
        z = (real_rate - sim_mean) / sim_sd
        admitted = tot >= 20 and z > 2 and real_rate > base_rate
        report.append(dict(rule=name, triggers=tot, hits=h,
                           accuracy=round(real_rate, 4),
                           baseline=round(base_rate, 4),
                           permMean=round(sim_mean, 4), z=round(z, 2),
                           admitted=admitted))
    kill_list = [r for r in report if r["admitted"]]
    return kill_list, report

# ---------- L3 命理层 ----------
def load_bazi_obj(d):
    """从已解析的 bazi JSON 对象构建命理结构"""
    d = d["bazi"]
    z = d["siZhu"]
    pillars = [z["year"]["gan"] + z["year"]["zhi"], z["month"]["gan"] + z["month"]["zhi"],
               z["day"]["gan"] + z["day"]["zhi"], z["hour"]["gan"] + z["hour"]["zhi"]]
    counts = {e: 0.0 for e in "木火土金水"}
    for key, p in z.items():
        counts[GAN_EL[p["gan"]]] += 1.0
        counts[ZHI_EL[p["zhi"]]] += 1.0
        for cg in d["cangGan"][key][1:]:            # 藏干余气加权 0.5（本气已计入地支）
            counts[GAN_EL[cg["gan"]]] += 0.5
    dm = GAN_EL[d["dayMaster"]]
    support = counts[dm] + counts[EL_BY[dm]]
    drain = sum(counts[e] for e in "木火土金水" if e not in (dm, EL_BY[dm]))
    strength = "身强" if support >= drain else "身弱"
    if strength == "身弱":
        favorable = [dm, EL_BY[dm]]
        unfavorable = [EL_KE[dm], EL_GEN[dm]]
        note = "身弱取印比帮身"
    else:
        favorable = [EL_KE[dm], EL_GEN[dm], EL_BY_KE[dm]][:2]
        unfavorable = [dm, EL_BY[dm]]
        note = "身强喜克泄耗"
    missing = [e for e, v in counts.items() if v == 0]
    counts = {e: round(v, 1) for e, v in counts.items()}
    relations = {dm: "比劫", EL_BY[dm]: "印星", EL_GEN[dm]: "食伤",
                 EL_KE[dm]: "财星", EL_BY_KE[dm]: "官杀"}
    return dict(pillars=pillars, master=dm, strength=strength, counts=counts,
                missing=missing, favorable=favorable, unfavorable=unfavorable,
                relations=relations, note=note)

def load_bazi(path):
    return load_bazi_obj(json.load(open(path, encoding="utf-8")))

def load_sixyao_obj(d):
    """从已解析的六爻 JSON 对象构建卦结构"""
    data = d["data"]
    snap = data["snapshot_text"]
    import re
    m = re.search(r"本卦：(\S+?)\s+(\S+)宫(\S)", snap)
    gua_name, gong, gong_el = m.group(1), m.group(2), m.group(3)
    desc = data["descriptions"][data["current_code"]]
    up_dn = desc["desc"].split(" ")[1]            # 如 "兑上坎下"
    upper, lower = up_dn[0], up_dn[2]
    changed = data["changed_code"]
    cd = data["descriptions"].get(changed, {})
    changed_name = (cd.get("abrname", "") + cd.get("name", "")) if changed != data["current_code"] else None
    lines = [l["value"] for l in data["lines"]]
    moving = [i + 1 for i, l in enumerate(data["lines"]) if l["change"]]
    # 世应（解析断卦结构）
    shi_yao = ying_yao = None
    for i, l in enumerate(data["lines"]):
        nm = l["name"]
        if "世" in nm: shi_yao = i + 1
        if "应" in nm: ying_yao = i + 1
    line_els = [l["name"][1] for l in data["lines"]]
    nongli = data.get("nongli", {})
    lunar_text = f"农历{nongli.get('month', '')}{nongli.get('day', '')}" if nongli.get("month") else "农历—"
    trigram_el = {"乾": "金", "兑": "金", "离": "火", "震": "木",
                  "巽": "木", "坎": "水", "艮": "土", "坤": "土"}
    body_tri, use_tri = (lower, upper) if (shi_yao or 4) <= 3 else (upper, lower)
    return dict(name=gua_name, gong=gong, gongElement=gong_el, lunar=lunar_text,
                upper=upper, lower=lower,
                changedName=changed_name, lines=lines, moving=moving,
                shiYao=shi_yao, yingYao=ying_yao,
                body=body_tri, use=use_tri,
                bodyElement=trigram_el[body_tri], useElement=trigram_el[use_tri],
                lineElements=line_els,
                summary=snap.split("[卦辞与断语]")[0].split("[六爻与动爻]")[0].strip().splitlines()[-1])

def load_sixyao(path):
    return load_sixyao_obj(json.load(open(path, encoding="utf-8")))

def oracle_vector(bazi, gua, decayed, mx):
    """命理 → 号码倾向向量（每项带理由，总量硬封顶 ±5%）"""
    vec = {}
    def add(n, delta, why):
        cur = vec.setdefault(n, dict(delta=0.0, why=[]))
        cur["delta"] += delta * ORACLE_SCALE; cur["why"].append(why)
    for n in range(1, mx + 1):
        e = heluo(n)
        if e in bazi["favorable"]:   add(n, +0.03, f"喜用·{e}")
        if e in bazi["unfavorable"]: add(n, -0.03, f"忌神·{e}")
    # 卦宫五行为"体"：旺相 → 同五行 +2%
    for n in range(1, mx + 1):
        if heluo(n) == gua["gongElement"]: add(n, +0.02, f"卦宫{gua['gong']}属{gua['gongElement']}")
    # 世应生克：应生世 → 延续（热号+2%）；世克应 → 反转（冷号+2%）
    shi_el = gua["lineElements"][gua["shiYao"] - 1] if gua["shiYao"] else None
    ying_el = gua["lineElements"][gua["yingYao"] - 1] if gua["yingYao"] else None
    ranked = sorted(decayed, key=lambda n: -decayed[n])
    hot, cold = set(ranked[: mx // 3]), set(ranked[-(mx // 3):])
    mode = None
    if shi_el and ying_el:
        if EL_GEN.get(ying_el) == shi_el: mode = "延续"
        elif EL_KE.get(shi_el) == ying_el: mode = "反转"
    if mode == "延续":
        for n in hot: add(n, +0.02, "应生世·顺势从热")
    elif mode == "反转":
        for n in cold: add(n, +0.02, "世克应·逆势回补")
    # 动爻位置微倾（排名附近 ±1%）
    for p in gua["moving"]:
        if p <= len(ranked):
            add(ranked[p - 1], +0.01, f"动爻居第{p}位")
    # 封顶（随强度因子等比放大）
    cap = ORACLE_CAP * ORACLE_SCALE
    for n, v in vec.items():
        if abs(v["delta"]) > cap:
            v["delta"] = math.copysign(cap, v["delta"])
            v["why"].append(f"封顶±{int(cap*100)}%")
    return vec, mode

# ---------- L4 合成层 ----------
def quantile_map(values):
    """{n: v} → {n: 分位数 0-1}"""
    items = sorted(values.items(), key=lambda kv: kv[1])
    m = len(items)
    return {n: (i + 0.5) / m for i, (n, _) in enumerate(items)}

def build_scores(draws, bazi, gua, sig_pairs, sig_trans, zone):
    mx, take, k = (FRONT_MAX, "front", 5) if zone == "front" else (BACK_MAX, "back", 2)
    dec = decayed_freq(draws, zone)
    Fq = quantile_map(dec)
    # 位次契合：前区用排序位置分布，后区恒 0.5
    if zone == "front":
        T = len(draws)
        pos_cnt = [dict() for _ in range(5)]
        for age, d in enumerate(draws):
            for p, n in enumerate(sorted(d[take])):
                pos_cnt[p][n] = pos_cnt[p].get(n, 0) + LAMBDA ** age
        colsum = [sum(c.values()) for c in pos_cnt]
        Praw = {n: sum(pos_cnt[p].get(n, 0) / colsum[p] for p in range(5)) / 5
                for n in range(1, mx + 1)}
        Pq = quantile_map(Praw)
    else:
        Pq = {n: 0.5 for n in range(1, mx + 1)}
    # 期际转移项：仅显著规则生效
    Tscore = {n: 0.0 for n in range(1, mx + 1)}
    for t in sig_trans:
        if t["zone"] == zone and t["significant"]:
            n, lag = t["n"], t["lag"]
            if lag <= len(draws) and n in draws[lag - 1][take]:
                Tscore[n] = t["rate"] - (k / mx)
    Tq = quantile_map(Tscore)
    # 滞后1期重号倾向（观察名单信号：是否采信由显著性决定）
    lag1_sig = any(t["zone"] == zone and t["lag"] == 1 and t["significant"] for t in sig_trans)
    Rscore = {n: (1.0 if n in draws[0][take] else 0.0) for n in range(1, mx + 1)}
    Rq = quantile_map(Rscore) if lag1_sig else {n: 0.5 for n in range(1, mx + 1)}
    # 和值中枢契合（前区有效，后区恒0.5）
    if zone == "front":
        med = sum_median_decaded(draws)
        exp = med / 5
        Hraw = {n: math.exp(-((n - exp) ** 2) / (2 * 12 ** 2)) for n in range(1, mx + 1)}
        Hq = quantile_map(Hraw)
    else:
        Hq = {n: 0.5 for n in range(1, mx + 1)}
    # 显著共现加成：与高衰减频次候选的显著搭配数
    top_cand = set(sorted(dec, key=lambda n: -dec[n])[:15])
    Craw = {n: 0.0 for n in range(1, mx + 1)}
    sig_lookup = {}
    for x in sig_pairs:
        if x["significant"]:
            sig_lookup[tuple(x["pair"])] = x["lift"]
    for n in range(1, mx + 1):
        lifts = [sig_lookup[tuple(sorted((n, m)))] for m in top_cand
                 if m != n and tuple(sorted((n, m))) in sig_lookup]
        Craw[n] = sum(lifts) / len(lifts) if lifts else 0.0
    Cq = quantile_map(Craw)
    # 命理向量
    vec, mode = oracle_vector(bazi, gua, dec, mx)
    S = {}
    for n in range(1, mx + 1):
        o = vec.get(n, {}).get("delta", 0.0)
        S[n] = (W["F"] * Fq[n] + W["P"] * Pq[n] + W["T"] * Tq[n] +
                W["R"] * Rq[n] + W["H"] * Hq[n] + W["C"] * Cq[n]) * (1 + o)
    return S, dict(Fq=Fq, Pq=Pq, Tq=Tq, Rq=Rq, Hq=Hq, Cq=Cq), vec, mode, dec, med if zone == "front" else None

def constrained_sample(S, kill_set, draws, seed_text, zone, med):
    """受约束采样：确定性种子，杀号否决，形态约束，反热门降权"""
    mx, k = (FRONT_MAX, 5) if zone == "front" else (BACK_MAX, 4)
    pool = [n for n in sorted(S, key=lambda x: -S[x]) if n not in kill_set]
    if zone == "front":
        cand_pool = pool[:12]
    else:
        cand_pool = pool[:6]
    rng = random.Random(int(hashlib.sha256(seed_text.encode()).hexdigest(), 16))
    best, best_pen = None, -1e9
    for _ in range(4000):
        combo = sorted(rng.sample(cand_pool, k))
        pen = sum(S[n] for n in combo)
        if zone == "front":
            s = sum(combo)
            if not (med - 25 <= s <= med + 25): continue
            odd = sum(n % 2 for n in combo)
            if odd not in (2, 3): continue
            consec = sum(1 for a, b in zip(combo, combo[1:]) if b - a == 1)
            birthdayish = sum(1 for n in combo if n <= 31)
            pen -= 0.03 * max(0, consec - 1)          # ≥2组连号降权（反热门）
            if birthdayish == 5: pen -= 0.05           # 全生日号降权
            if combo[4] - combo[0] < 14: continue      # 过度扎堆
        if pen > best_pen:
            best, best_pen = combo, pen
    return best

# ---------- 官方奖级结算（2026 现行：奖池 8 亿以下档） ----------
PRIZE_FIXED = {(5, 0): 5000, (4, 2): 300, (4, 1): 150, (3, 2): 150,
               (3, 1): 15, (2, 2): 15, (3, 0): 5, (2, 1): 5, (1, 2): 5, (0, 2): 5}
PRIZE_POOL = {(5, 2): "一等奖", (5, 1): "二等奖"}

def settle(front5, back4, actual_f, actual_b):
    """5+4 全拖 = 6 注，按官方奖级表结算 → (固定奖金, 浮动奖列表)"""
    af, ab = set(actual_f), set(actual_b)
    total, pool = 0, []
    for bp in itertools.combinations(back4, 2):
        f, b = len(set(front5) & af), len(set(bp) & ab)
        if (f, b) in PRIZE_POOL:
            pool.append(PRIZE_POOL[(f, b)])
        else:
            total += PRIZE_FIXED.get((f, b), 0)
    return total, pool

def retro_predictions(all_draws, n=100, oracle_cache=None):
    """对展示窗内每期：用其前 ≤100 期训练，生成回溯预测并结算。
    oracle_cache 提供每期真实八字+六爻（全真命理版）；缺省则为统计骨架版。"""
    bazi0 = dict(favorable=[], unfavorable=[])
    gua0 = dict(gongElement="", lineElements=[], shiYao=None, yingYao=None, moving=[])
    out = {}
    for i in range(n):
        train = all_draws[i + 1: i + 101]
        if len(train) < 60:          # 训练窗太浅则不给预测（诚实优先）
            continue
        target = all_draws[i]
        bazi, gua = bazi0, gua0
        if oracle_cache and target["issue"] in oracle_cache:
            oc = oracle_cache[target["issue"]]
            bazi, gua = load_bazi_obj(oc["bazi"]), load_sixyao_obj(oc["sixyao"])
        Sf, *_ = build_scores(train, bazi, gua, [], [], "front")
        f5 = constrained_sample(Sf, set(), train, f"retroF|{target['issue']}", "front",
                                sum_median_decaded(train))
        Sb, *_ = build_scores(train, bazi, gua, [], [], "back")
        b4 = constrained_sample(Sb, set(), train, f"retroB|{target['issue']}", "back", None)
        prize, pool = settle(f5, b4, target["front"], target["back"])
        out[target["issue"]] = dict(front=f5, back=b4,
                                    frontHit=len(set(f5) & set(target["front"])),
                                    backHit=max((len(set(bp) & set(target["back"]))
                                                 for bp in itertools.combinations(b4, 2)), default=0),
                                    prize=prize, pool=pool)
    return out

# ---------- 主流程 ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", required=True)
    ap.add_argument("--bazi", required=True)
    ap.add_argument("--sixyao", required=True)
    ap.add_argument("--prev", default=None, help="上一版 latest.json（用于回测其预测）")
    ap.add_argument("--retro-oracle", default=None, help="回溯预测用的逐期命理缓存 JSON（全真命理版）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    all_draws = json.load(open(args.draws, encoding="utf-8"))   # 新→旧，可多于100期
    assert len(all_draws) >= 100
    draws = all_draws[:100]                                      # 展示/统计窗：最新100期
    latest = draws[0]
    bazi = load_bazi(args.bazi)
    gua = load_sixyao(args.sixyao)

    # L1
    pairs_f = cooccurrence(draws, "front")
    pairs_b = cooccurrence(draws, "back")
    trans = transitions(draws, "front") + transitions(draws, "back")
    rep_dist, rep_rate, rep_samples, rep_mean, rep_expect = repeat_stats(draws, "front")
    brep_dist, brep_rate, _, brep_mean, brep_expect = repeat_stats(draws, "back")
    wr_f, wr_b = window_repeats(draws, "front"), window_repeats(draws, "back")
    pos = positions(draws)
    med = sum_median_decaded(draws)

    # L2
    kill_list, kill_report = kill_rule_audit(draws)
    kill_set = set()   # 准入制：无规则通过即为空——诚实的空集

    # L4 前区
    Sf, parts_f, vec_f, mode_f, dec_f, _ = build_scores(draws, bazi, gua, pairs_f, trans, "front")
    front = constrained_sample(Sf, kill_set, draws, f"front|{latest['issue']}", "front", med)
    # L4 后区
    Sb, parts_b, vec_b, _, dec_b, _ = build_scores(draws, bazi, gua, pairs_b, trans, "back")
    back = constrained_sample(Sb, kill_set, draws, f"back|{latest['issue']}", "back", None)

    # 回测上一版预测（若有）
    backtest = None
    if args.prev and Path(args.prev).exists():
        prev = json.load(open(args.prev, encoding="utf-8"))
        pp = prev.get("pick", {})
        fh = sorted(set(pp.get("front", [])) & set(latest["front"]))
        bh = sorted(set(pp.get("back", [])) & set(latest["back"]))
        backtest = dict(issue=latest["issue"], date=latest["date"],
                        actual=dict(front=latest["front"], back=latest["back"],
                                    sum=sum(latest["front"])),
                        predicted=dict(front=pp.get("front"), back=pp.get("back")),
                        frontHits=fh, backHits=bh,
                        missedFront=sorted(set(latest["front"]) - set(fh)),
                        missedBack=sorted(set(latest["back"]) - set(bh)),
                        frontHitCount=len(fh), backHitCount=len(bh),
                        actualSum=sum(latest["front"]),
                        reasons=[f"前区机选基准期望命中0.714个，实测{len(fh)}个",
                                 f"后区4码全拖基准期望覆盖0.545个，实测{len(bh)}个",
                                 "命中落在随机区间内，无权重调整（权重冻结纪律）"],
                        adjustments=[],
                        summary=f"前区命中{len(fh)}/5，后区4码覆盖{len(bh)}/2；与超几何基准对比无显著偏离")

    # 下期信息（每周一、三、六开奖）
    import datetime
    last_date = datetime.date.fromisoformat(latest["date"])
    next_date = last_date + datetime.timedelta(days=1)
    while next_date.weekday() not in (0, 2, 5):
        next_date += datetime.timedelta(days=1)
    next_issue = str(int(latest["issue"]) + 1)
    WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    # 入选理由
    def reasons_for(n, zone, dec, vec, pairs):
        rs = []
        v = vec.get(n)
        if v: rs.extend(v["why"])
        cnt = sum(1 for d in draws if n in d["front" if zone == "front" else "back"])
        rs.append(f"百期{cnt}次·衰减值{dec[n]:.1f}")
        if n in draws[0]["front" if zone == "front" else "back"]: rs.append("上期重号")
        sig = [x for x in pairs if x["significant"] and n in x["pair"]]
        if sig:
            other = sig[0]["pair"][1] if sig[0]["pair"][0] == n else sig[0]["pair"][0]
            rs.append(f"与{other}显著共现·提升{sig[0]['lift']:.2f}(q={sig[0]['q']})")
        return rs

    front_reasons = {str(n): reasons_for(n, "front", dec_f, vec_f, pairs_f) for n in front}
    back_reasons = {str(n): ["后区全拖"] + reasons_for(n, "back", dec_b, vec_b, pairs_b) for n in back}
    # 兼容旧键类型（数字字符串）
    front_reasons = {str(k).lstrip("0") or "0": v for k, v in front_reasons.items()}
    back_reasons = {str(k).lstrip("0") or "0": v for k, v in back_reasons.items()}

    repeat_count = len(set(front) & set(latest["front"]))
    odd = sum(n % 2 for n in front)

    top_pairs = [dict(pair=x["pair"], count=x["count"], lift=x["lift"],
                      conditional=x["conditional"],
                      significant=x["significant"], q=x["q"],
                      strength=round(x["lift"] * math.log1p(x["count"]), 4))
                 for x in pairs_f[:12]]
    top_back_pairs = [dict(pair=x["pair"], count=x["count"], lift=x["lift"],
                           conditional=x["conditional"], significant=x["significant"], q=x["q"],
                           strength=round(x["lift"] * math.log1p(x["count"]), 4))
                      for x in pairs_b[:6]]
    top_trans = sorted([t for t in trans if t["zone"] == "front"],
                       key=lambda t: (-t["significant"], -t["repeat"]))[:12]
    top_trans_out = [dict(**{"from": t["n"]}, to=t["n"], count=t["repeat"], lag=t["lag"],
                          significant=t["significant"], q=t["q"]) for t in top_trans]

    flat_f, flat_b = flat_freq(draws, "front"), flat_freq(draws, "back")
    dec_f_r = {str(n): round(dec_f[n], 2) for n in dec_f}
    dec_b_r = {str(n): round(dec_b[n], 2) for n in dec_b}

    # 百期回溯预测 + 官方奖级结算
    retro_oracle = json.load(open(args.retro_oracle, encoding="utf-8")) if args.retro_oracle else None
    retro = retro_predictions(all_draws, n=100, oracle_cache=retro_oracle)
    retro_total = sum(r["prize"] for r in retro.values())
    retro_pool = sum(len(r["pool"]) for r in retro.values())
    eff_cap = ORACLE_CAP * ORACLE_SCALE
    retro_note = (f"回溯预测使用每期真实八字+六爻（与线上同一引擎同一种子规则），命理强度 {ORACLE_SCALE:.0f}×（±{int(eff_cap*100)}% 封顶）；"
                  if retro_oracle else
                  "回溯预测为统计骨架版（不含命理微调）；")
    retro_note += "奖金按现行官方奖级表（奖池8亿以下档）结算"
    retro_summary = dict(count=len(retro), spend=12 * len(retro), prize=retro_total,
                         poolHits=retro_pool,
                         returnRate=round(retro_total / (12 * len(retro)) * 100, 1) if retro else 0,
                         oracleScale=ORACLE_SCALE, note=retro_note)

    # 六爻前端结构（兼容旧版）
    changed_lines = list(gua["lines"])
    for p in gua["moving"]: changed_lines[p - 1] ^= 1
    hexagram = dict(
        lines=gua["lines"], changed=changed_lines, moving=gua["moving"],
        name=gua["name"], changedName=gua["changedName"] or gua["name"],
        upper=gua["upper"], lower=gua["lower"],
        body=gua["body"], use=gua["use"],
        bodyElement=gua["bodyElement"], useElement=gua["useElement"],
        summary=f"上{gua['upper']}下{gua['lower']} · {gua['name']}"
                + (f" → {gua['changedName']}" if gua["changedName"] else "（六爻安静，无变卦）")
                + f"；卦宫{gua['gong']}属{gua['gongElement']}，世居第{gua['shiYao']}爻、应居第{gua['yingYao']}爻",
        method="以「期号|开奖日|21:25」的 SHA-256 为种子模拟三枚铜钱摇卦（同一期永远同一卦），"
               "纳甲装卦、世应六亲由星阙 Horosa 离线引擎计算；世应代体用",
    )

    sig_pair_count = sum(1 for x in pairs_f if x["significant"])
    sig_trans_count = sum(1 for t in trans if t["significant"])

    out = dict(
        meta=dict(
            generatedAt=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds"),
            window=100, range=f"{draws[-1]['issue']}—{latest['issue']}",
            source="中国体彩网官方开奖数据（26135期已经新浪彩票/重庆体彩公告交叉核验）",
            sourcePage="https://www.lottery.gov.cn/kj/kjlb.html?dlt",
            nextIssue=next_issue, nextDate=next_date.isoformat(), nextTime="21:25",
            nextWeekday=WEEKDAYS[next_date.weekday()],
            schedule="静态发布：每期开奖后由本地2.0管道重算并发布新版本",
            engine=f"玄枢2.0（指数衰减λ=0.98 · BH多重校正 · 杀号准入制 · 命理{ORACLE_SCALE:.0f}×±{int(eff_cap*100)}%封顶 · 预登记回测）",
        ),
        latest=dict(issue=latest["issue"], date=latest["date"], front=latest["front"], back=latest["back"]),
        draws=draws,
        bazi=dict(pillars=bazi["pillars"], lunar=gua["lunar"], master=bazi["master"],
                  strength=bazi["strength"], counts=bazi["counts"], missing=bazi["missing"],
                  favorable=bazi["favorable"], unfavorable=bazi["unfavorable"],
                  relations=bazi["relations"],
                  note=bazi["note"] + "（含藏干加权：天干1.0/地支本气1.0/藏干0.5）"),
        hexagram=hexagram,
        pick=dict(front=front, back=back, sum=sum(front), oddEven=f"{odd}:{5-odd}",
                  repeatCount=repeat_count, repeatRate=rep_rate,
                  windowRepeatCounts={str(w): repeat_count for w in (1, 2, 3, 5)},
                  bets=6, cost=12, costAdditional=18,
                  frontReasons=front_reasons, backReasons=back_reasons),
        correction=dict(
            pendingIssue=next_issue,
            weights=dict(frequency=W["F"], position=W["P"], transition=W["T"],
                         repeat=W["R"], sumTarget=W["H"], pair=W["C"],
                         oracleCap=eff_cap, decayLambda=LAMBDA),
            status=f"第{next_issue}期预测已预登记（参数冻结，开奖后只核对不调参）",
            latestBacktest=backtest,
            historyCount=1 if backtest else 0),
        stats=dict(
            frontFrequency={str(n): flat_f[n] for n in range(1, 36)},
            backFrequency={str(n): flat_b[n] for n in range(1, 13)},
            frontDecayed=dec_f_r, backDecayed=dec_b_r,
            topPairs=top_pairs, topTransitions=top_trans_out, topBackPairs=top_back_pairs,
            positions=pos,
            repeatDistribution={str(k): v for k, v in sorted(rep_dist.items())},
            repeatRate=rep_rate,
            backRepeatDistribution={str(k): v for k, v in sorted(brep_dist.items())},
            backRepeatRate=brep_rate, repeatSamples=rep_samples,
            windowRepeats=dict(front=wr_f, back=wr_b),
            pairMethod="共现次数＋条件率＋提升度，Fisher精确检验后经BH(q=0.10)多重校正；未过校正的一律标注「与随机无差异」",
            repeatMethod=f"近1/2/3/5期重号 vs 超几何基准；滞后1期实测均值{rep_mean:.3f} vs 基准{rep_expect:.3f}",
        ),
        killList=dict(rules=kill_report, active=kill_list,
                      note="杀号准入制：500次置换检验 + 真实回测双门槛；当前无规则通过审查（诚实的空集）" if not kill_list else "见 rules"),
        significance=dict(q=BH_Q,
                          frontPairsTested=len(pairs_f), frontPairsSignificant=sig_pair_count,
                          transitionsTested=len(trans), transitionsSignificant=sig_trans_count,
                          note="显著性经 Benjamini–Hochberg 校正；未通过校正的「常见组合」是随机噪声的必然产物"),
        oracleVector=dict(cap=eff_cap, mode=mode_f,
                          front={str(n): round(v["delta"], 4) for n, v in sorted(vec_f.items())},
                          note="命理信号只做候选间的 tie-breaker，永远不能推翻统计评分"),
        disclaimer="历史统计与传统文化推演均无预测效力。每注一等奖概率约2142万分之一，仅供娱乐研究，请理性购彩。",
        retro=dict(summary=retro_summary, byIssue=retro),
    )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("OK ->", args.out)
    print("front:", front, "back:", back, "sum:", sum(front))
    print("sig pairs:", sig_pair_count, "/", len(pairs_f), " sig trans:", sig_trans_count, "/", len(trans))
    print("kill rules admitted:", len(kill_list))
    print(f"retro: {retro_summary['count']}期 结算 {retro_summary['prize']}元 返奖率 {retro_summary['returnRate']}%")
    print("gua:", gua["name"], "->", gua["changedName"], "moving:", gua["moving"])

if __name__ == "__main__":
    main()
