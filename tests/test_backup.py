# -*- coding: utf-8 -*-
"""T-01 备份/还原测试（TDD 先行）。

覆盖：
  正常：备份→改动→还原，数据一致；
  安全：默认备份目录必须在工作区 backup/ 且不在 C 盘；
  异常：显式指定 C 盘路径时拒绝并报错。
"""
from pathlib import Path

import pytest

import backup as backup_mod
from app import db as appdb


def _make_db(path):
    conn = appdb.connect(path)
    appdb.init_db(conn)
    # iter-v3.2：init_db 会 seed admin/admin，先清空再插
    conn.execute("DELETE FROM users")
    from app.svc.auth_svc import hash_password
    for uname in ('u1', 'u2'):
        h, salt = hash_password('testpass')
        role = 'engineer' if uname == 'u1' else 'viewer'  # iter-v3.2 新角色集
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status, must_change_password, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', 0, datetime('now'), datetime('now'))",
            (uname + '_id', uname, h, salt, role))
    conn.commit()
    conn.close()


def test_backup_and_restore(tmp_path):
    """备份→改库→还原，内容与备份时一致（真实还原演练）。"""
    db_path = tmp_path / "medtech.db"
    backup_root = tmp_path / "backup"
    _make_db(db_path)

    backup_file = backup_mod.backup_db(db_path, backup_root)
    assert backup_file.exists()

    # 改动数据库（模拟误删）
    conn = appdb.connect(db_path)
    conn.execute("DELETE FROM users")
    conn.commit()
    n_after_delete = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    conn.close()
    assert n_after_delete == 0

    backup_mod.restore_db(backup_file, db_path)
    conn = appdb.connect(db_path)
    names = [r[0] for r in conn.execute("SELECT username FROM users ORDER BY username")]
    conn.close()
    assert names == ["u1", "u2"]  # 与备份时一致


def test_no_c_drive():
    """默认备份目录必须位于工作区 backup/，且不在 C 盘（用户规则一）。"""
    settings = backup_mod.load_settings()
    backup_dir = Path(settings.backup_dir).resolve()
    assert not str(backup_dir).lower().startswith("c:")
    assert backup_dir.name == "backup"
    assert str(backup_dir).startswith(str(Path(settings.project_root).resolve()))


def test_reject_c_drive_backup(tmp_path):
    """显式配置 C 盘备份路径时必须拒绝（安全边界）。"""
    with pytest.raises(ValueError):
        backup_mod.load_settings(env={"MEDTECH_BACKUP_DIR": r"C:\Users\Public\backup"})
