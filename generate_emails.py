#!/usr/bin/env python3
"""
从种子学号 CSV 扩展生成邮箱列表，自动合并重叠区间并去重。
同时管理「已发送」记录，sender.py 会读取此文件跳过已发邮件。

用法:
    python generate_emails.py --seeds seeds.csv --expand 50 --domain stu.ecnu.edu.cn
    python generate_emails.py --seeds seeds.csv --expand 50 --domain stu.ecnu.edu.cn --dry-run
    python generate_emails.py --reset-sent                    # 清除已发送记录
    python generate_emails.py --list-sent                     # 查看已发送了多少

种子 CSV 格式（必须有一列叫 id 或 student_id）:
    id
    10245102432
    10245102500
    ...
"""

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
SENT_FILE = SCRIPT_DIR / "logs" / "sent_emails.txt"
OUTPUT_FILE = SCRIPT_DIR / "emails_generated.csv"


def load_seeds(csv_path: str) -> list[int]:
    """从 CSV 加载学号"""
    ids = set()
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        # 找 ID 列：id, student_id, 学号, 或者第一个纯数字列
        id_col = None
        for col in reader.fieldnames or []:
            if col.lower() in ("id", "student_id", "学号", "student_id"):
                id_col = col
                break
        if not id_col:
            # 用第一列
            id_col = reader.fieldnames[0] if reader.fieldnames else None

        for row in reader:
            val = (row.get(id_col) or "").strip()
            if val.isdigit() and len(val) >= 6:
                ids.add(int(val))
    return sorted(ids)


def merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """合并重叠或相邻的区间"""
    if not ranges:
        return []
    sorted_ranges = sorted(ranges)
    merged = [sorted_ranges[0]]
    for start, end in sorted_ranges[1:]:
        if start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def generate_emails(seeds: list[int], expand: int, domain: str,
                    min_digits: int = 6, max_digits: int = 20) -> list[str]:
    """扩展种子学号，合并重叠区间，生成邮箱"""
    # 生成区间
    ranges = [(s - expand, s + expand) for s in seeds]
    # 合并重叠
    merged = merge_ranges(ranges)

    emails = set()
    total_numbers = 0
    for start, end in merged:
        for n in range(start, end + 1):
            sid = str(n)
            if min_digits <= len(sid) <= max_digits:
                emails.add(f"{sid}@{domain}")
                total_numbers += 1

    return sorted(emails), merged, total_numbers


def load_sent_emails() -> set[str]:
    """加载已发送的邮箱"""
    if not SENT_FILE.exists():
        return set()
    with open(SENT_FILE, encoding="utf-8") as f:
        return set(line.strip() for line in f if line.strip())


def save_sent_emails(email: str):
    """追加记录已发送的邮箱"""
    SENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SENT_FILE, "a", encoding="utf-8") as f:
        f.write(email + "\n")


def main():
    parser = argparse.ArgumentParser(description="从种子学号生成邮箱列表")
    parser.add_argument("--seeds", help="种子学号 CSV 文件路径")
    parser.add_argument("--expand", type=int, default=50, help="每个种子学号前后扩展范围（默认 50）")
    parser.add_argument("--domain", default="stu.ecnu.edu.cn", help="邮箱域名")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不生成文件")
    parser.add_argument("--reset-sent", action="store_true", help="清除已发送记录")
    parser.add_argument("--list-sent", action="store_true", help="查看已发送统计")
    args = parser.parse_args()

    if args.reset_sent:
        if SENT_FILE.exists():
            count = sum(1 for _ in open(SENT_FILE))
            SENT_FILE.unlink()
            print(f"已清除 {count} 条已发送记录")
        else:
            print("没有已发送记录")
        return

    if args.list_sent:
        sent = load_sent_emails()
        print(f"已发送: {len(sent)} 个邮箱")
        return

    if not args.seeds:
        parser.print_help()
        return

    print(f"加载种子学号: {args.seeds}")
    seeds = load_seeds(args.seeds)
    print(f"有效学号: {len(seeds)} 个")
    if not seeds:
        print("错误: 没有找到有效学号")
        return

    print(f"扩展范围: ±{args.expand}")
    print(f"邮箱域名: {args.domain}")

    emails, merged_ranges, total = generate_emails(seeds, args.expand, args.domain)
    sent = load_sent_emails()
    to_send = [e for e in emails if e not in sent]

    print(f"\n合并后 {len(merged_ranges)} 个号段，共 {total} 个号码")
    print(f"号段预览:")
    for s, e in merged_ranges[:10]:
        print(f"  {s} ~ {e}  ({e - s + 1} 个)")
    if len(merged_ranges) > 10:
        print(f"  ... 还有 {len(merged_ranges) - 10} 个号段")

    print(f"\n生成邮箱总数: {len(emails)}")
    print(f"已发送（跳过）: {len(sent)}")
    print(f"待发送: {len(to_send)}")

    if args.dry_run:
        print("\n[Dry run] 不生成文件")
        return

    # 生成完整邮箱 CSV
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("email\n")
        for email in emails:
            f.write(f"{email}\n")
    print(f"\n已保存 {len(emails)} 个邮箱到 {OUTPUT_FILE}")
    print(f"其中 {len(to_send)} 个待发送（{len(sent)} 个已发送将被跳过）")


if __name__ == "__main__":
    main()
