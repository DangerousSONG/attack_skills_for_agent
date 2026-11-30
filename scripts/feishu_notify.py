#!/usr/bin/env python3
"""飞书自定义机器人通知脚本。

用法:
    python3 scripts/feishu_notify.py success "任务完成摘要"
    python3 scripts/feishu_notify.py fail "失败原因摘要"

Webhook 地址默认取环境变量 FEISHU_WEBHOOK_URL，否则使用下方内置地址。
"""
import json
import os
import sys
import urllib.request

WEBHOOK = os.environ.get(
    "FEISHU_WEBHOOK_URL",
    "https://open.feishu.cn/open-apis/bot/v2/hook/a4c0609d-3208-4bed-bcf9-b1322c787dfa",
)


def main() -> int:
    status = sys.argv[1] if len(sys.argv) > 1 else "success"
    msg = sys.argv[2] if len(sys.argv) > 2 else ""
    ok = status == "success"

    card = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": "✅ Trae 任务完成" if ok else "❌ Trae 任务失败/中断",
                },
                "template": "green" if ok else "red",
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": msg or ("任务执行完成" if ok else "任务执行失败，请查看 Trae 会话"),
                    },
                },
                {
                    "tag": "note",
                    "elements": [
                        {"tag": "plain_text", "content": f"工作区: {os.getcwd()}"}
                    ],
                },
            ],
        },
    }

    req = urllib.request.Request(
        WEBHOOK,
        data=json.dumps(card).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
    except Exception as exc:  # 通知失败不应影响主任务
        print(f"feishu notify failed: {exc}", file=sys.stderr)
        return 0
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
