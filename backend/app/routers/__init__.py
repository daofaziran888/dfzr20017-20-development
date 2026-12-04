"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, business, authorization

# 顺序敏感：authorization 提供 /api/authorization、/api/cooperation/{id}/...
# 等专用路径，必须先于通用资源路由 /api/{module} 注册，避免被动态路径吞掉。
ROUTERS = [business, authorization, resource]
