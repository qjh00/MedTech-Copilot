# -*- coding: utf-8 -*-
"""备份与还原演练脚本（T-01）。

备份 = 把 SQLite 库一致性复制到 backup/<时间戳>/ 下；还原 = 拷回并可校验。
备份目录强制使用工作区 backup/（默认），禁止 C 盘（用户规则一）。

用法（PowerShell）：
  .venv\\Scripts\\python.exe backend\\scripts\\backup.py backup
  .venv\\Scripts\\python.exe backend\\scripts\\backup.py restore --from backup\\<时间戳>\\medtech.db
"""
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# 允许直接以脚本方式运行：把 backend/ 加入导包路径
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings, load_settings  # noqa: E402

BACKUP_DB_NAME = "medtech.db"


def backup_db(db_path, backup_root=None, timestamp: str | None = None) -> Path:
    """备份数据库到 backup_root/<时间戳>/medtech.db，返回备份文件路径。

    使用 sqlite3 的 backup API（在线一致性备份）：即使库正在写入，
    拷出的副本也是完整一致的（比直接复制文件安全）。
    """
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在: {db_path}")

    if backup_root is None:
        backup_root = load_settings().backup_dir
    backup_root = Path(backup_root)

    ts = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    target_dir = backup_root / ts
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / BACKUP_DB_NAME

    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(target_file))
    try:
        src.backup(dst)  # 一致性快照复制
    finally:
        dst.close()
        src.close()
    return target_file


def restore_db(backup_file, db_path) -> None:
    """把备份文件还原回 db_path（覆盖）。"""
    backup_file = Path(backup_file)
    db_path = Path(db_path)
    if not backup_file.exists():
        raise FileNotFoundError(f"备份文件不存在: {backup_file}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_file, db_path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MedTech 数据库备份/还原")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backup", help="备份数据库到 backup/<时间戳>/")
    p_bak.add_argument("--db", default=None, help="数据库路径（默认取配置）")

    p_res = sub.add_parser("restore", help="从备份文件还原")
    p_res.add_argument("--from", dest="src", required=True, help="备份文件路径")
    p_res.add_argument("--db", default=None, help="还原目标路径（默认取配置）")

    args = parser.parse_args(argv)
    settings = load_settings()

    if args.cmd == "backup":
        db = Path(args.db) if args.db else settings.db_path
        out = backup_db(db, settings.backup_dir)
        print(f"backup -> {out}")
    else:
        db = Path(args.db) if args.db else settings.db_path
        restore_db(args.src, db)
        print(f"restored -> {db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
