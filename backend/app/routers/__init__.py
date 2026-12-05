"""业务路由汇总：通用资源路由按模块 key 分派到独立业务服务。

裂缝领办交接的显式路径必须先于通用 ``/{module}/{entry_id}`` 动态路由注册，
否则 /api/crack/search 之类的静态段会被当成 entry_id 校验。
"""
from __future__ import annotations

from app.routers import crack_workflow, resource

ROUTERS = [crack_workflow, resource]
