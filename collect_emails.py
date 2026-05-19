#!/usr/bin/env python3
"""
从剪贴板收集邮箱地址，自动去重，保存到文件。
按 Ctrl+C 两次退出。
"""

import subprocess
import re
import sys
import time

OUTPUT_FILE = "collected_emails.txt"
email_pattern = re.compile(r'[\w.%+-]+@[\w.-]+\.[a-zA-Z]{2,}')
seen = set()

def get_clipboard():
    """获取 macOS 剪贴板文本"""
    result = subprocess.run(['pbpaste'], capture_output=True, text=True)
    return result.stdout.strip()

def main():
    print(f"正在监听剪贴板... 邮箱将保存到 {OUTPUT_FILE}")
    print("按 Ctrl+C 退出")
    last_clip = ""
    try:
        while True:
            clip = get_clipboard()
            if clip and clip != last_clip:
                emails = email_pattern.findall(clip)
                new = [e for e in emails if e not in seen]
                if new:
                    for e in new:
                        seen.add(e)
                        with open(OUTPUT_FILE, "a") as f:
                            f.write(e + "\n")
                        print(f"  + {e}")
                    print(f"  已收集 {len(seen)} 个唯一邮箱")
                last_clip = clip
            time.sleep(0.3)
    except KeyboardInterrupt:
        print(f"\n完成，共收集 {len(seen)} 个邮箱，已保存到 {OUTPUT_FILE}")

if __name__ == "__main__":
    main()
