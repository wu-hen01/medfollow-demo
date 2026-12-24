"""启动脚本：python run.py [--port 8000] [--seed]"""
from __future__ import annotations

import argparse

import uvicorn

from medfollow.api import create_app
from medfollow.config import load_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="随访小助手 · 医疗 Agent Demo")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    parser.add_argument("--seed", action="store_true", help="启动前载入虚构演示数据（幂等）")
    args = parser.parse_args()

    settings = load_settings()
    app = create_app(settings)
    if args.seed:
        seeded = app.state.service.seed_demo()
        print(f"演示数据：新建 {seeded.created} 份，已存在跳过 {seeded.skipped} 份")

    print(f"随访小助手已启动：http://{args.host}:{args.port}")
    print(f"SQLite：{settings.db_path}")
    print(f"LLM 增强：{'已配置 ' + settings.openai_model if settings.llm_configured else '未配置（本地规则模式仍可离线运行）'}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
