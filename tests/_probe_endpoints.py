# -*- coding: utf-8 -*-
"""临时诊断 v7：用注册表新密钥验证 enable_thinking 参数口径与延迟。用后删除。"""
import json
import subprocess
import time
import urllib.error
import urllib.request

ps = "(Get-ItemProperty -Path 'HKCU:\\Environment' -Name DASHSCOPE_API_KEY).DASHSCOPE_API_KEY"
key = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                     capture_output=True, text=True, timeout=30).stdout.strip()

URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"

CASES = [
    ("默认(思考开)", {"model": "qwen3.8-flash",
                      "messages": [{"role": "user", "content": "花屏怎么办？"}],
                      "temperature": 0.0, "max_tokens": 128}),
    ("enable_thinking=false", {"model": "qwen3.8-flash",
                               "messages": [{"role": "user", "content": "花屏怎么办？"}],
                               "temperature": 0.0, "max_tokens": 128,
                               "enable_thinking": False}),
]

for name, body in CASES:
    req = urllib.request.Request(URL, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 method="POST", headers={
                                     "Content-Type": "application/json",
                                     "Authorization": "Bearer " + key,
                                 })
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8"))
        dt = time.time() - t0
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        usage = data.get("usage") or {}
        print(f"[{name}] 延迟={dt:.2f}s finish={data['choices'][0].get('finish_reason')} "
              f"content长度={len(msg.get('content') or '')} "
              f"有reasoning={bool(msg.get('reasoning_content'))} "
              f"usage={json.dumps(usage, ensure_ascii=False)}")
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")[:200].replace(key, "***")
        print(f"[{name}] HTTP {e.code} {txt}")
    except Exception as e:  # noqa: BLE001
        print(f"[{name}] ERR {type(e).__name__} {str(e)[:100]}")
