#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CI 自包含命理引擎：八字（lunar-python）+ 六爻纳甲（内置表，确定性种子摇卦）
产出与本地引擎（mingpan / 星阙 Horosa）同构的 JSON，供 pipeline.py 消费。
六爻纳甲表已经星阙真实输出交叉校验（泽水困 / 泽风大过两案全等）。
"""
import json, hashlib
from lunar_python import Solar

GAN = "甲乙丙丁戊己庚辛壬癸"
ZHI = "子丑寅卯辰巳午未申酉戌亥"
GAN_EL = dict(zip(GAN, "木木火火土土金金水水"))
ZHI_EL = dict(zip(ZHI, "水土木木土火火土金金土水"))

TRI_BITS = {"乾": (1,1,1), "兑": (1,1,0), "离": (1,0,1), "震": (1,0,0),
            "巽": (0,1,1), "坎": (0,1,0), "艮": (0,0,1), "坤": (0,0,0)}   # 初→上
TRI_EL = {"乾": "金", "兑": "金", "离": "火", "震": "木",
          "巽": "木", "坎": "水", "艮": "土", "坤": "土"}

# 八宫卦序：每宫八卦 (上卦,下卦,卦名)，世爻位次固定为 [6,1,2,3,4,5,4,3]
PALACES = {
 "乾": [("乾","乾","乾为天"),("乾","巽","天风姤"),("乾","艮","天山遁"),("乾","坤","天地否"),
        ("巽","坤","风地观"),("艮","坤","山地剥"),("离","坤","火地晋"),("离","乾","火天大有")],
 "坎": [("坎","坎","坎为水"),("坎","兑","水泽节"),("坎","震","水雷屯"),("坎","离","水火既济"),
        ("兑","离","泽火革"),("震","离","雷火丰"),("坤","离","地火明夷"),("坤","坎","地水师")],
 "艮": [("艮","艮","艮为山"),("艮","离","山火贲"),("艮","乾","山天大畜"),("艮","兑","山泽损"),
        ("离","兑","火泽睽"),("乾","兑","天泽履"),("巽","兑","风泽中孚"),("巽","艮","风山渐")],
 "震": [("震","震","震为雷"),("震","坤","地雷豫"),("震","坎","雷水解"),("震","巽","雷风恒"),
        ("坤","巽","地风升"),("坎","巽","水风井"),("兑","巽","泽风大过"),("兑","震","泽雷随")],
 "巽": [("巽","巽","巽为风"),("巽","乾","风天小畜"),("巽","离","风火家人"),("巽","震","风雷益"),
        ("乾","震","天雷无妄"),("离","震","火雷噬嗑"),("艮","震","山雷颐"),("艮","巽","山风蛊")],
 "离": [("离","离","离为火"),("离","艮","火山旅"),("离","巽","火风鼎"),("离","坎","火水未济"),
        ("艮","坎","山水蒙"),("巽","坎","风水涣"),("乾","坎","天水讼"),("乾","离","天火同人")],
 "坤": [("坤","坤","坤为地"),("坤","震","地雷复"),("坤","兑","地泽临"),("坤","乾","地天泰"),
        ("震","乾","雷天大壮"),("兑","乾","泽天夬"),("坎","乾","水天需"),("坎","坤","水地比")],
 "兑": [("兑","兑","兑为泽"),("兑","坎","泽水困"),("兑","坤","地泽萃"),("兑","艮","泽山咸"),
        ("坎","艮","水山蹇"),("坤","艮","地山谦"),("震","艮","雷山小过"),("震","兑","雷泽归妹")],
}
SHI_SEQ = [6, 1, 2, 3, 4, 5, 4, 3]
GUA_TABLE = {}
for gong, seq in PALACES.items():
    for i, (up, dn, name) in enumerate(seq):
        GUA_TABLE[(up, dn)] = dict(name=name, gong=gong, shi=SHI_SEQ[i])

# 纳甲（初→三爻为内卦，四→上爻为外卦）
NAJIA_IN = {"乾": ["子","寅","辰"], "坎": ["寅","辰","午"], "艮": ["辰","午","申"], "震": ["子","寅","辰"],
            "巽": ["丑","亥","酉"], "离": ["卯","丑","亥"], "坤": ["未","巳","卯"], "兑": ["巳","卯","丑"]}
NAJIA_OUT = {"乾": ["午","申","戌"], "坎": ["申","戌","子"], "艮": ["戌","子","寅"], "震": ["午","申","戌"],
             "巽": ["未","巳","卯"], "离": ["酉","未","巳"], "坤": ["丑","亥","酉"], "兑": ["亥","酉","未"]}

KE = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}     # 我克
GEN = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}    # 我生

def liuqin(gong_el, yao_el):
    if yao_el == gong_el: return "兄弟"
    if GEN[yao_el] == gong_el: return "父母"      # 生我
    if GEN[gong_el] == yao_el: return "子孙"      # 我生
    if KE[gong_el] == yao_el: return "妻财"       # 我克
    return "官鬼"                                  # 克我

def seeded_lines(seed_text):
    """SHA-256 种子模拟三枚铜钱；同一期永远同一卦"""
    h = hashlib.sha256(seed_text.encode()).digest()
    lines = []
    for i in range(6):
        s = sum(3 if (h[i*3+j] & 1) else 2 for j in range(3))
        if s == 6:   lines.append(dict(value=0, change=True))    # 老阴动
        elif s == 7: lines.append({"value": 1, "change": False}) # 少阳
        elif s == 8: lines.append({"value": 0, "change": False}) # 少阴
        else:        lines.append({"value": 1, "change": True})  # 老阳动
    return lines

def code_of(lines):
    return "".join(str(l["value"]) for l in lines)

def trigram_of(bits3):
    for name, b in TRI_BITS.items():
        if tuple(bits3) == b: return name
    raise ValueError(bits3)

def build_sixyao_json(issue, date_str, time_str, question):
    lines = seeded_lines(f"{issue}|{date_str}|{time_str}")
    lower = trigram_of([l["value"] for l in lines[:3]])
    upper = trigram_of([l["value"] for l in lines[3:]])
    g = GUA_TABLE[(upper, lower)]
    changed = [dict(l) for l in lines]
    for l in changed:
        if l["change"]: l["value"] ^= 1
    has_moving = any(l["change"] for l in lines)
    cg = GUA_TABLE[(trigram_of([l["value"] for l in changed[3:]]),
                    trigram_of([l["value"] for l in changed[:3]]))] if has_moving else g
    gong_el = TRI_EL[g["gong"]]
    zhis = NAJIA_IN[lower] + NAJIA_OUT[upper]
    shi, ying = g["shi"], (g["shi"] + 2) % 6 + 1
    named_lines = []
    for i, (l, z) in enumerate(zip(lines, zhis)):
        mark = "世" if i + 1 == shi else ("应" if i + 1 == ying else "")
        nl = dict(l)
        nl["name"] = f"{z}{ZHI_EL[z]}{liuqin(gong_el, ZHI_EL[z])}{mark}"
        nl["change"] = bool(l["change"])
        nl["value"] = l["value"]
        named_lines.append(nl)
    cur_code, chg_code = code_of(lines), code_of(changed)
    # 农历（起课时刻）
    y, m, dd = map(int, date_str.split("-"))
    hh, mm = map(int, time_str.split(":"))
    lunar = Solar.fromYmdHms(y, m, dd, hh, mm, 0).getLunar()
    descs = {cur_code: {"name": g["name"][2:] if len(g["name"]) > 2 else g["name"],
                        "abrname": g["name"][:2], "desc": f"{g['name']} {upper}上{lower}下"}}
    if has_moving and chg_code != cur_code:
        chg_upper = trigram_of([l["value"] for l in changed[3:]])
        chg_lower = trigram_of([l["value"] for l in changed[:3]])
        descs[chg_code] = {"name": cg["name"][2:] if len(cg["name"]) > 2 else cg["name"],
                           "abrname": cg["name"][:2],
                           "desc": f"{cg['name']} {chg_upper}上{chg_lower}下"}
    snap = (f"[卦象]\n本卦：{g['name']}  {g['gong']}宫{gong_el}\n"
            f"之卦(变卦)：{'无动爻,卦不变' if not has_moving else cg['name']}\n"
            f"[六爻与动爻]\n" +
            "\n".join(f"第{i+1}爻：{'阳' if l['value'] else '阴'}爻（{'动' if l['change'] else '静'}），爻名:{l['name']}"
                      for i, l in enumerate(named_lines)) +
            "\n[卦辞与断语]\n（CI 引擎：六爻表内置，略卦辞）")
    return {
        "ok": True, "tool": "sixyao-ci",
        "data": {
            "nongli": {"month": lunar.getMonthInChinese() + "月", "day": lunar.getDayInChinese()},
            "current_code": cur_code, "changed_code": chg_code,
            "lines": named_lines,
            "descriptions": descs,
            "snapshot_text": snap,
        },
    }

def build_bazi_json(date_str, time_str):
    y, m, dd = map(int, date_str.split("-"))
    hh, mm = map(int, time_str.split(":"))
    ec = Solar.fromYmdHms(y, m, dd, hh, mm, 0).getLunar().getEightChar()
    gz = dict(
        year=ec.getYear(), month=ec.getMonth(), day=ec.getDay(), hour=ec.getTime())
    hides = dict(year=ec.getYearHideGan(), month=ec.getMonthHideGan(),
                 day=ec.getDayHideGan(), hour=ec.getTimeHideGan())
    si = {}
    cang = {}
    for k in ("year", "month", "day", "hour"):
        si[k] = {"gan": gz[k][0], "zhi": gz[k][1]}
        cang_list = hides[k] if hides[k] else [gz[k][1] and ZHI[ZHI.index(gz[k][1])]]
        # 主气统一用藏干首元素（lunar-python 以主气开头）
        cang[k] = [{"gan": g} for g in (hides[k] or [])]
        if not cang[k]:
            cang[k] = [{"gan": "己"}]  # 不会发生，保底
    return {"bazi": {
        "siZhu": si,
        "dayMaster": gz["day"][0],
        "cangGan": cang,
    }}

if __name__ == "__main__":
    # 自检：与星阙 Horosa 两例真实输出比对
    s = build_sixyao_json("26136", "2026-11-28", "21:25", "test")
    d = s["data"]
    assert d["descriptions"][d["current_code"]]["desc"] == "泽水困 兑上坎下", d["descriptions"][d["current_code"]]
    names = [l["name"] for l in d["lines"]]
    assert names == ["寅木妻财世", "辰土父母", "午火官鬼", "亥水子孙应", "酉金兄弟", "未土父母"], names
    assert [i + 1 for i, l in enumerate(d["lines"]) if l["change"]] == [6]
    s2 = build_sixyao_json("26137", "2026-11-30", "21:25", "test")
    d2 = s2["data"]
    assert d2["descriptions"][d2["current_code"]]["desc"] == "泽风大过 兑上巽下"
    chg = d2["descriptions"][d2["changed_code"]]
    assert "雷风恒" in (chg["abrname"] + chg["name"]), chg
    b = build_bazi_json("2026-11-30", "21:25")["bazi"]
    assert (b["siZhu"]["day"]["gan"], b["siZhu"]["day"]["zhi"]) == ("戊", "申")
    assert b["siZhu"]["hour"]["gan"] + b["siZhu"]["hour"]["zhi"] == "癸亥"
    assert b["cangGan"]["day"] == [{"gan": "庚"}, {"gan": "壬"}, {"gan": "戊"}], b["cangGan"]["day"]
    print("oracle_ci self-test OK: 泽水困/泽风大过两案与星阙输出全等，四柱与 mingpan 一致")
