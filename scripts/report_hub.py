#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""om-report-hub —— 用户手册报告登记与索引。

一份报告一个文件，版本活在文件里；reports.json 是唯一清单；index.html 由脚本渲染。

子命令：
    init     建 reports.json（新项目开工时由 om-source-audit 调用）
    add      登记或迭代一份报告（产出报告的 skill 收尾时调用）
    annotate 按清单给每个 HTML 注入 meta 与「报告档案」块（幂等）
    build    交叉校验 + 渲染 index.html
    check    只校验，不改文件

用法：
    python report_hub.py init --project-dir . --project-code DEMO-OM-001 --vehicle DEMO
    python report_hub.py add --project-dir . --kind base-info --path DEMO_基础信息报告.html \
        --version v2.2 --date 2026-12-08 --change "补 C27 七条证据" --basis "质保表核查"
    python report_hub.py annotate --project-dir .
    python report_hub.py build --project-dir .
"""
import argparse
import html
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

# kind, 显示名, 归属阶段, 产出技能
KINDS = [
    ("base-info", "基础信息报告", 1, "om-source-audit"),
    ("availability", "资料可用性判定", 1, "om-source-audit"),
    ("param-diff", "参数差异报告", 1, "om-source-audit"),
    ("plan", "新说明书撰写建议", 2, "om-plan-writer"),
    ("toc-proposal", "目录提案", 2, "om-toc-proposal"),
    ("review", "审校报告", 4, "manual-review-checker"),
    ("reference", "方法 / 参考文档", 9, "—"),
    ("other", "其他", 9, "—"),
]
KIND_MAP = {k: (label, stage, skill) for k, label, stage, skill in KINDS}
STATUSES = ["草稿", "现行", "已定稿", "已取代"]
# 每个项目必备的标准报告（缺任一项 check 报「标准缺项」）
STANDARD_REPORTS = ["base-info", "availability", "param-diff"]
# 不做口径基线校验的 kind（方法 / 参考文档、其他）
NO_BASELINE_KINDS = ("reference", "other")

MARK_S = "<!-- omr:start -->"
MARK_E = "<!-- omr:end -->"

CSS_TOKENS = ("--bg:#f6f7f4;--card:#fff;--line:#e3e4df;--ink:#1f241f;--muted:#6b716b;"
              "--accent:#0f6e5c;--accent-bg:#e1f5ee;--ok:#2f6b1d;--ok-bg:#eaf3de;"
              "--warn:#b25b12;--warn-bg:#faeeda;--bad:#a32d2d;--bad-bg:#fcebeb;"
              "--info:#185fa5;--info-bg:#e6f1fb;--mut:#5f5e5a;--mut-bg:#f1efe8")


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jsave(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")


def manifest_path(project_dir):
    return Path(project_dir) / "om-project" / "reports.json"


def load_manifest(project_dir, must=True):
    p = manifest_path(project_dir)
    if not p.exists():
        if must:
            sys.exit(f"[错] 找不到清单：{p}\n     先跑 init，或确认项目目录正确。")
        return None
    return jload(p)


def vkey(entry):
    """版本 + 日期排序键，用于判现行。"""
    m = re.match(r"v?(\d+)(?:\.(\d+))?", str(entry.get("version", "v1")))
    a = int(m.group(1)) if m else 0
    b = int(m.group(2)) if m and m.group(2) else 0
    return (str(entry.get("date", "")), a, b)


def resolve_current(reports):
    """同 kind 多条时，最新一条标现行，其余标已取代（就地改 status 副本）。"""
    by_kind = {}
    for r in reports:
        by_kind.setdefault(r.get("kind", "other"), []).append(r)
    for kind, items in by_kind.items():
        if len(items) > 1:
            items.sort(key=vkey, reverse=True)
            for i, r in enumerate(items):
                if i > 0 and r.get("status") != "草稿":
                    r["status"] = "已取代"
    return reports


def scan_html(project_dir):
    d = Path(project_dir)
    skip = {"index.html"}
    out = []
    for p in sorted(d.glob("*.html")):
        if p.name.lower() in skip:
            continue
        out.append(p.name)
    return out


def check(project_dir, reports, baseline=None):
    """四类校验：断链 / 未登记 / 多版本 / 口径待回灌（+ 标准报告缺项）。

    断链按文件系统判断，xlsx 等非 HTML 报告同样适用；
    未登记只扫 *.html，避免把附件类 xlsx（清单、数据表）误报成未登记。
    待回灌：reports.json 顶层 baseline 晚于某报告的 based_on（或报告未声明 based_on）。
    """
    d = Path(project_dir)
    files = set(scan_html(project_dir))
    listed = {r["path"] for r in reports}
    broken = [r for r in reports if not (d / r["path"]).exists()]
    unlisted = sorted(files - listed)
    dup = {}
    for r in reports:
        dup.setdefault(r.get("kind", "other"), []).append(r)
    multi = {k: v for k, v in dup.items() if len(v) > 1}
    stale, undeclared = [], []
    if baseline:
        for r in reports:
            if r.get("status") == "已取代" or r.get("kind") in NO_BASELINE_KINDS or r.get("frozen"):
                continue
            bo = r.get("based_on")
            if not bo:
                undeclared.append(r)
            elif str(bo) < str(baseline):
                stale.append(r)
    present = {r.get("kind") for r in reports}
    missing_std = [k for k in STANDARD_REPORTS if k not in present]
    return {"broken": broken, "unlisted": unlisted, "multi": multi,
            "stale": stale, "undeclared": undeclared, "missing_std": missing_std,
            "baseline": baseline, "total": len(reports), "ok": len(reports) - len(broken)}


def build_archive_block(r, width=1440):
    label, stage, skill = KIND_MAP.get(r.get("kind", "other"), ("其他", 9, "—"))
    st = r.get("status", "现行")
    st_color = {"现行": "#2f6b1d", "已定稿": "#185fa5", "草稿": "#b25b12",
                "已取代": "#a32d2d"}.get(st, "#5f5e5a")
    hist = r.get("history") or []
    rows = "".join(
        f'<tr><td style="padding:5px 8px;border:1px solid #e3e4df;white-space:nowrap">{html.escape(str(h.get("version","")))}</td>'
        f'<td style="padding:5px 8px;border:1px solid #e3e4df;white-space:nowrap">{html.escape(str(h.get("date","")))}</td>'
        f'<td style="padding:5px 8px;border:1px solid #e3e4df">{html.escape(str(h.get("change","")))}</td>'
        f'<td style="padding:5px 8px;border:1px solid #e3e4df;color:#6b716b">{html.escape(str(h.get("basis","")))}</td></tr>'
        for h in hist
    ) or ('<tr><td colspan="4" style="padding:6px 8px;border:1px solid #e3e4df;color:#6b716b">'
          '尚无修订记录</td></tr>')
    return (
        f'{MARK_S}\n<div id="omr-archive" style="max-width:{width}px;margin:0 auto;padding:14px 20px 0">\n'
        f'<div style="background:#fff;border:1px solid #e3e4df;border-left:3px solid #0f6e5c;'
        f'border-radius:8px;padding:10px 14px;font-family:\'Segoe UI\',\'Microsoft YaHei\',system-ui,sans-serif;'
        f'font-size:12.5px;color:#1f241f;line-height:1.7">\n'
        f'<div><strong style="color:#0f6e5c">报告档案</strong>'
        f' · 类型：{html.escape(label)}'
        f' · 当前版本：<b>{html.escape(str(r.get("version","")))}</b>'
        f' · 编制日期：{html.escape(str(r.get("date","")))}'
        f' · 状态：<span style="color:{st_color};font-weight:500">{html.escape(st)}</span>'
        f' · 归属：{"参考文档" if stage >= 9 else "阶段 %d / %s" % (stage, html.escape(skill))}'
        + (f' · 口径基线：{html.escape(str(r.get("based_on")))}' if r.get("based_on") else '')
        + '</div>\n'
        f'<details style="margin-top:6px"><summary style="cursor:pointer;color:#0f6e5c">'
        f'修订记录（{len(hist)} 条）</summary>\n'
        f'<table style="width:100%;border-collapse:collapse;margin-top:8px;font-size:12px">'
        f'<thead><tr>'
        f'<th style="background:#e1f5ee;text-align:left;padding:5px 8px;border:1px solid #e3e4df;font-weight:500">版本</th>'
        f'<th style="background:#e1f5ee;text-align:left;padding:5px 8px;border:1px solid #e3e4df;font-weight:500">日期</th>'
        f'<th style="background:#e1f5ee;text-align:left;padding:5px 8px;border:1px solid #e3e4df;font-weight:500">变更事项</th>'
        f'<th style="background:#e1f5ee;text-align:left;padding:5px 8px;border:1px solid #e3e4df;font-weight:500">依据</th>'
        f'</tr></thead><tbody>{rows}</tbody></table>\n'
        f'</details>\n</div>\n</div>\n{MARK_E}'
    )


def cmd_init(a):
    p = manifest_path(a.project_dir)
    if p.exists() and not a.force:
        print(f"[跳过] 清单已存在：{p}")
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    jsave(p, {
        "project": a.project_code or "",
        "vehicle": a.vehicle or "",
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "baseline": "",
        "reports": [],
    })
    print(f"[完成] 已建清单：{p}")


def cmd_add(a):
    m = load_manifest(a.project_dir)
    label, stage, skill = KIND_MAP.get(a.kind, ("其他", 9, "—"))
    reports = m["reports"]
    cur = next((r for r in reports if r.get("kind") == a.kind), None)
    hist = (cur.get("history") if cur else []) or []
    if a.change:
        hist = [{"version": a.version, "date": a.date, "change": a.change,
                 "basis": a.basis or ""}] + hist
    entry = {
        "kind": a.kind,
        "title": a.title or (cur or {}).get("title") or label,
        "path": a.path,
        "version": a.version,
        "date": a.date,
        "status": a.status,
        "stage": stage,
        "skill": skill,
        "summary": a.summary if a.summary is not None else (cur or {}).get("summary", ""),
        "based_on": a.based_on or (cur or {}).get("based_on", ""),
        "history": hist,
    }
    if cur:
        cur.update(entry)
    else:
        reports.append(entry)
    m["reports"] = resolve_current(reports)
    m["updated"] = datetime.now().strftime("%Y-%m-%d")
    jsave(manifest_path(a.project_dir), m)
    print(f"[完成] {label} → {a.path}（{a.version} / {a.date} / {a.status}）")


def cmd_baseline(a):
    m = load_manifest(a.project_dir)
    old = m.get("baseline", "")
    m["baseline"] = a.date
    m["updated"] = datetime.now().strftime("%Y-%m-%d")
    jsave(manifest_path(a.project_dir), m)
    print(f"[完成] 口径基线：{old or '（未设）'} → {a.date}")
    print("       下一步：跑 check 看哪些报告「待回灌」，回灌后给该报告 add --based-on " + a.date)


def cmd_annotate(a):
    m = load_manifest(a.project_dir)
    d = Path(a.project_dir)
    n = 0
    for r in m["reports"]:
        f = d / r["path"]
        if f.suffix.lower() not in (".html", ".htm"):
            print(f"[跳过] 非 HTML，无需注入：{r['path']}")
            continue
        if not f.exists():
            print(f"[跳过] 文件不存在：{r['path']}")
            continue
        s = f.read_text(encoding="utf-8")
        mw = re.search(r"\.wrap\{[^}]*max-width:(\d+)px", s)
        block = build_archive_block(r, int(mw.group(1)) if mw else 1440)
        if MARK_S in s:
            s = re.sub(re.escape(MARK_S) + r".*?" + re.escape(MARK_E), lambda _: block, s, flags=re.S)
        elif "<body>" in s:
            s = s.replace("<body>", "<body>\n" + block, 1)
        else:
            s = re.sub(r"(<body[^>]*>)", lambda mm: mm.group(1) + "\n" + block, s, count=1)
        meta = {"kind": r["kind"], "version": r["version"], "date": r["date"],
                "status": r["status"], "title": r["title"]}
        if r.get("based_on"):
            meta["based_on"] = r["based_on"]
        raw = json.dumps(meta, ensure_ascii=False).replace("&", "&amp;").replace("'", "&#39;")
        tag = f'<meta name="om-report" content=\'{raw}\'>'
        if 'name="om-report"' in s:
            s = re.sub(r'<meta name="om-report"[^>]*>', lambda _: tag, s)
        elif "</head>" in s:
            s = s.replace("</head>", tag + "\n</head>", 1)
        f.write_text(s, encoding="utf-8")
        n += 1
        print(f"[完成] 注入：{r['path']}")
    print(f"[汇总] 处理 {n} 份")


def cmd_check(a):
    m = load_manifest(a.project_dir)
    c = check(a.project_dir, m["reports"], m.get("baseline"))
    print(f"清单 {c['total']} 条，可打开 {c['ok']} 条 · 口径基线 {c['baseline'] or '（未设）'}")
    if c["broken"]:
        print("\n[断链] 清单有、文件无：")
        for r in c["broken"]:
            print(f"  - {r['kind']} → {r['path']}")
    if c["unlisted"]:
        print("\n[未登记] 文件在、清单无：")
        for f in c["unlisted"]:
            print(f"  - {f}")
    if c["multi"]:
        print("\n[多版本] 同类型存在多份：")
        for k, v in c["multi"].items():
            print(f"  - {k}: " + ", ".join(x["path"] for x in v))
    if c["stale"]:
        print("\n[待回灌] 口径基线落后（based_on < baseline）：")
        for r in c["stale"]:
            print(f"  - {r.get('title','')}（{r['path']}）：based_on {r.get('based_on','')} < {c['baseline']}")
    if c["undeclared"]:
        print("\n[未声明基线] 报告未写 based_on：")
        for r in c["undeclared"]:
            print(f"  - {r.get('title','')}（{r['path']}）")
    if c["missing_std"]:
        print("\n[标准缺项] 本项目必备报告未登记：")
        for k in c["missing_std"]:
            print(f"  - {k}（{KIND_MAP.get(k, ('','',''))[0]}）")
    if not (c["broken"] or c["unlisted"] or c["multi"] or c["stale"] or c["undeclared"] or c["missing_std"]):
        print("校验通过：无断链、无未登记、无重复版本、无待回灌、无标准缺项。")


INDEX_CSS = """
:root{__TOKENS__}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font-family:"Segoe UI","Microsoft YaHei",system-ui,sans-serif;font-size:13.5px;line-height:1.6}
.wrap{max-width:1180px;margin:0 auto;padding:30px 20px 70px}
h1{font-size:22px;margin:2px 0 6px;font-weight:500}
.meta{color:var(--muted);font-size:12.5px}
.kpis{display:flex;gap:12px;margin:18px 0 6px;flex-wrap:wrap}
.kpi{flex:1;min-width:130px;background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:12px 14px}
.kpi .n{font-size:26px;font-weight:500;line-height:1.2}
.kpi .l{font-size:12px;color:var(--muted);margin-top:2px}
.k-ok .n{color:var(--ok)}.k-warn .n{color:var(--warn)}.k-bad .n{color:var(--bad)}
h2{font-size:16px;margin:32px 0 10px;font-weight:500;color:var(--accent);
border-bottom:2px solid var(--accent);padding-bottom:6px}
.card{display:block;background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:14px 16px;margin:10px 0;text-decoration:none;color:inherit;transition:border-color .15s}
.card:hover{border-color:var(--accent)}
.card.off{background:#fbfbf9;opacity:.72}
.card .top{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.card .t{font-size:15px;font-weight:500}
.card .s{font-size:12px;color:var(--muted);margin-top:4px}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11.5px}
.b-ok{background:var(--ok-bg);color:var(--ok)}
.b-warn{background:var(--warn-bg);color:var(--warn)}
.b-bad{background:var(--bad-bg);color:var(--bad)}
.b-info{background:var(--info-bg);color:var(--info)}
.b-mut{background:var(--mut-bg);color:var(--mut)}
.mono{font-family:Consolas,monospace;font-size:11.5px;color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th{background:var(--accent-bg);text-align:left;padding:7px 8px;border:1px solid var(--line);font-weight:500}
td{padding:6px 8px;border:1px solid var(--line);vertical-align:top}
.empty{color:var(--muted);font-size:12.5px;padding:8px 0}
"""


def cmd_build(a):
    m = load_manifest(a.project_dir)
    reports = resolve_current(m["reports"])
    c = check(a.project_dir, reports, m.get("baseline"))
    stale_ids = {id(r) for r in c["stale"]}
    undecl_ids = {id(r) for r in c["undeclared"]}
    label_of = lambda r: KIND_MAP.get(r.get("kind", "other"), ("其他", 9, "—"))[0]
    order = lambda r: (KIND_MAP.get(r.get("kind", "other"), ("", 9, ""))[1], -int(re.match(r"v?(\d+)", str(r.get("version","v1"))).group(1)) if re.match(r"v?(\d+)", str(r.get("version","v1"))) else 0)

    def status_badge(st):
        cls = {"现行": "b-ok", "已定稿": "b-info", "草稿": "b-warn", "已取代": "b-mut"}.get(st, "b-mut")
        return f'<span class="badge {cls}">{html.escape(st)}</span>'

    cards = []
    for r in sorted(reports, key=order):
        off = ' off' if r.get("status") == "已取代" else ''
        hist = r.get("history") or []
        last = hist[0] if hist else None
        s = html.escape(r.get("summary", "") or "")
        cards.append(
            f'<a class="card{off}" href="{html.escape(r["path"], quote=True)}" target="_blank">'
            f'<div class="top"><span class="t">{html.escape(r.get("title",""))}</span>'
            f'<span class="badge b-mut">{html.escape(label_of(r))}</span>'
            f'{status_badge(r.get("status","现行"))}'
            + ('<span class="badge b-warn">待回灌</span>' if id(r) in stale_ids else '')
            + ('<span class="badge b-warn">未声明基线</span>' if id(r) in undecl_ids else '')
            + ('<span class="badge b-mut">临时产物 · 不回灌</span>' if r.get("frozen") else '')
            + f'<span class="mono">{html.escape(str(r.get("version","")))} · {html.escape(str(r.get("date","")))}</span></div>'
            f'<div class="s">{s}</div>'
            + (f'<div class="s">最近变更：{html.escape(str(last.get("change","")))}</div>' if last else '')
            + '</a>'
        )

    changes = []
    for r in reports:
        for h in (r.get("history") or [])[:1]:
            changes.append((str(h.get("date", "")), r.get("title", ""), str(h.get("version", "")), str(h.get("change", ""))))
    changes.sort(reverse=True)
    rows = "".join(
        f'<tr><td style="white-space:nowrap">{html.escape(d)}</td><td>{html.escape(t)}</td>'
        f'<td style="white-space:nowrap">{html.escape(v)}</td><td>{html.escape(ch)}</td></tr>'
        for d, t, v, ch in changes[:8]
    ) or '<tr><td colspan="4" class="empty">暂无变更记录</td></tr>'

    un_rows = "".join(f'<div class="card off"><div class="top"><span class="t">{html.escape(f)}</span>'
                      f'<span class="badge b-warn">未登记</span></div>'
                      f'<div class="s">文件存在但 reports.json 无记录，请补登或删除</div></div>'
                      for f in c["unlisted"])
    br_rows = "".join(f'<div class="card off"><div class="top"><span class="t">{html.escape(r["path"])}</span>'
                      f'<span class="badge b-bad">断链</span></div>'
                      f'<div class="s">清单有记录但文件不存在</div></div>' for r in c["broken"])

    warn_block = ""
    if c["unlisted"] or c["broken"]:
        warn_block += '<h2>待处理</h2>' + br_rows + un_rows
    if c["stale"] or c["undeclared"]:
        st_rows = "".join(
            f'<div class="card off"><div class="top"><span class="t">{html.escape(r.get("title",""))}</span>'
            f'<span class="badge b-warn">待回灌</span>'
            f'<span class="mono">{html.escape(r["path"])} · based_on {html.escape(str(r.get("based_on","（未声明）")))} &lt; 基线 {html.escape(str(c["baseline"]))}</span></div>'
            f'<div class="s">口径基线已前进，该报告仍是旧口径；回灌后 add 并填 --based-on {html.escape(str(c["baseline"]))}</div></div>'
            for r in (c["stale"] + c["undeclared"]))
        warn_block += '<h2>口径待回灌</h2>' + st_rows
    if c["missing_std"]:
        ms_rows = "".join(
            f'<div class="card off"><div class="top"><span class="t">{html.escape(KIND_MAP.get(k, ("","",""))[0])}</span>'
            f'<span class="badge b-warn">标准缺项</span><span class="mono">{html.escape(k)}</span></div>'
            f'<div class="s">本项目必备报告，清单无记录</div></div>' for k in c["missing_std"])
        warn_block += '<h2>标准报告缺项</h2>' + ms_rows

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(m.get('vehicle') or '')} 报告总览</title>
<style>{INDEX_CSS.replace('__TOKENS__', CSS_TOKENS)}</style>
</head><body><div class="wrap">
<h1>{html.escape(m.get('vehicle') or '')} 报告总览</h1>
<div class="meta">项目 {html.escape(m.get('project') or '—')} · 生成于 {now} · 清单 om-project/reports.json · 口径基线 {html.escape(str(m.get('baseline') or '（未设）'))}</div>
<div class="kpis">
<div class="kpi k-ok"><div class="n">{c['total']}</div><div class="l">已登记报告</div></div>
<div class="kpi k-ok"><div class="n">{sum(1 for r in reports if r.get('status') in ('现行','已定稿'))}</div><div class="l">现行 / 已定稿</div></div>
<div class="kpi k-warn"><div class="n">{len(c['unlisted'])}</div><div class="l">未登记文件</div></div>
<div class="kpi k-bad"><div class="n">{len(c['broken'])}</div><div class="l">断链</div></div>
<div class="kpi k-warn"><div class="n">{len(c['stale']) + len(c['undeclared'])}</div><div class="l">待回灌</div></div>
</div>
<h2>最近变更</h2>
<table><thead><tr><th>日期</th><th>报告</th><th>版本</th><th>变更事项</th></tr></thead><tbody>{rows}</tbody></table>
<h2>全部报告</h2>
{''.join(cards) if cards else '<div class="empty">清单为空</div>'}
{warn_block}
<div class="meta" style="margin-top:36px">由 om-report-hub 生成 · 手工改动会被下次 build 覆盖 · 报告版本以文件内「报告档案」为准</div>
</div></body></html>"""
    out = Path(a.project_dir) / "index.html"
    out.write_text(doc, encoding="utf-8")
    print(f"[完成] 索引：{out}")
    print(f"[校验] 清单 {c['total']} 条 / 未登记 {len(c['unlisted'])} / 断链 {len(c['broken'])} / 待回灌 {len(c['stale']) + len(c['undeclared'])} / 标准缺项 {len(c['missing_std'])}")
    if c["stale"]:
        print("       待回灌：" + "、".join(f"{r.get('title','')}({r.get('based_on','')})" for r in c["stale"]))
    if c["undeclared"]:
        print("       未声明基线：" + "、".join(r.get("title", "") for r in c["undeclared"]))
    if c["missing_std"]:
        print("       标准缺项：" + "、".join(c["missing_std"]))
    if c["unlisted"]:
        print("       未登记：" + "、".join(c["unlisted"]))
    if c["broken"]:
        print("       断链：" + "、".join(r["path"] for r in c["broken"]))


def main():
    ap = argparse.ArgumentParser(description="om-report-hub")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init"); p.add_argument("--project-dir", default=".")
    p.add_argument("--project-code", default=""); p.add_argument("--vehicle", default="")
    p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_init)

    p = sub.add_parser("add"); p.add_argument("--project-dir", default=".")
    p.add_argument("--kind", required=True, choices=[k for k, *_ in KINDS])
    p.add_argument("--path", required=True); p.add_argument("--version", required=True)
    p.add_argument("--date", required=True); p.add_argument("--status", default="现行", choices=STATUSES)
    p.add_argument("--title", default=""); p.add_argument("--summary", default=None)
    p.add_argument("--change", default=""); p.add_argument("--basis", default="")
    p.add_argument("--based-on", default="", dest="based_on",
                   help="该报告内容对齐的口径基线日期（YYYY-MM-DD）；回灌后与 baseline 一致")
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("baseline"); p.add_argument("--project-dir", default=".")
    p.add_argument("--date", required=True, help="口径基线日期 YYYY-MM-DD（决定台账里最新一条决定的日期）")
    p.set_defaults(fn=cmd_baseline)

    p = sub.add_parser("annotate"); p.add_argument("--project-dir", default=".")
    p.set_defaults(fn=cmd_annotate)

    p = sub.add_parser("build"); p.add_argument("--project-dir", default=".")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("check"); p.add_argument("--project-dir", default=".")
    p.set_defaults(fn=cmd_check)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
