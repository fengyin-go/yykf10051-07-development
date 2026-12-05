# 路面检测协作台

检测员协同记录路面裂缝、坑槽和车辙检测数据，分段评定路况等级并核对养护建议。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 路段划分 | `segment` | 路段 | 路段编号、起点桩号、终点桩号 |
| 裂缝记录 | `crack` | 裂缝 | 裂缝编号、裂缝类型、裂缝长度 |
| 坑槽标记 | `pothole` | 坑槽 | 坑槽编号、坑槽面积、坑槽深度 |
| 车辙测量 | `rut` | 车辙 | 车辙编号、车辙深度、车辙宽度 |
| 路况评级 | `grade` | 路况评级 | 评级编号、路段编号、评定等级 |
| 养护方案 | `repair` | 养护方案 | 方案编号、病害类型、处置措施 |
| 纹理检测 | `texture` | 纹理 | 纹理编号、构造深度、摩擦系数 |
| 弯沉检测 | `deflection` | 弯沉 | 弯沉编号、弯沉数值、加载轴重 |
| 芯样采集 | `core` | 芯样 | 芯样编号、采集位置、芯样直径 |
| 标线评估 | `marking` | 标线 | 标线编号、标线类型、逆反射值 |
| 排水设施 | `drainage` | 排水设施 | 设施编号、设施类型、堵塞程度 |
| 材料取样 | `material` | 材料取样 | 取样编号、材料类型、取样日期 |
| 接缝检查 | `joint` | 接缝 | 接缝编号、接缝类型、嵌缝料状态 |
| 日常巡查 | `patrol` | 巡查 | 巡查编号、巡查路线、巡查日期 |
| 抗滑检测 | `skid` | 抗滑检测 | 检测编号、摆式摩擦值、检测速度 |
| 平整度测量 | `roughness` | 平整度 | 测量编号、IRI值、测量长度 |
| 桥面检测 | `bridge` | 桥面 | 桥面编号、桥面铺装、伸缩缝状态 |
| 气候记录 | `climate` | 气候 | 记录日期、气温读数、降水量值 |
| 完工验收 | `accept` | 完工验收 | 验收编号、养护方案、验收日期 |
| 费用台账 | `budget` | 费用台账 | 台账编号、费用类别、发生金额 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 裂缝桩号-方向检索与选段领办交接

裂缝模块（`crack`）在通用登记/动作之外提供专项工作台
（前端路由 `/crack` → `frontend/src/views/CrackHandoverView.vue`，
后端领域逻辑在 `app/services/crack.py`，桩号/方向解析在 `app/services/station.py`，
路由在 `app/routers/crack_workflow.py`，注册顺序先于通用资源路由）。

核心不变量：

- 桩号统一换算米制坐标（`K20+990 = 20990`），裂缝可以是点（起终点相同）或跨分界区间。
- 检索按「实际路段范围 ∩ 桩号条件」与**行车方向严格相等**联合过滤；
  同桩号的反向记录不会混入正向结果。
- 一条跨分界裂缝在 `crack` 模块中始终只有一个身份（同一 id/裂缝编号），
  在两个路段视图里都按原身份定位，不拆成两条裂缝。
- 选段领办 → 同一调度批次 → 办理时按确定性规则
  「裂缝原身份起点锚点所在路段 → 重叠长度 → 路段起点 → 路段 id」
  选出**唯一补测主办**，其余合格领办以跨分界重叠范围为依据任**协办**；
  胜者与请求到达先后无关，批次办理与凭据签发幂等，并发由 sqlite
  `BEGIN IMMEDIATE` 文档事务串行化，跨分界裂缝一次批次只产生一份主办凭据。
- 凭据保存当次主办范围、协办依据、全部/主办侧原检索坐标；
  受理人按选段凭据确认接收后生成生效接收记录，每条选段带桩号范围快照，
  后续分界更正/拆段仍可还原当时采用的桩号范围。
- 凭据归段结果通过 `CrackService.sync_attribution()` 同步到 `segment`
  记录的 `归段结果` 字段，病害交接清单（`/api/crack/handover-list`）
  以同一工作流数据为准。

主要接口（业务失败沿用 `{ok:false,message}` 约定）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/crack/segment-search`（别名 `/api/crack/search`） | 按 `segment_id`/`segment_no`、`direction`、`station`、`station_from/to` 联合检索，返回每条裂缝的 `span`、`query_match` 与 `segment_hits` 重叠归段 |
| `POST /api/crack/register` | 登记带桩号/方向的裂缝（校验身份唯一、桩号可解析、方向合法）；通用 `POST /api/crack` 也接受 `{values}` 或平铺中文字段 |
| `POST /api/crack/demo-scenario` | 幂等载入 K20+000/K21+000 两路段与 K20+990 东西行点缝、K20+990～K21+030 跨缝 |
| `GET /api/crack/handover-list`（别名 `/handover`） | 病害交接清单，按 `segment_id`/`direction`/`status` 过滤，含归段分组、批次、凭据、接收 |
| `POST /api/crack/{crack_id}/claims`（别名 `/claim`，或 `POST /api/crack/claims` 带 `crack_id`） | 按路段选段领办；校验重叠、方向、能力，同裂缝同路段并发重复领取归并 |
| `GET /api/crack/claims` | 领办记录列表 |
| `POST /api/crack/batches`（别名 `/dispatch-batches`） | 用 `claim_ids` 提交同一调度批次（也支持 `crack_id`+`segment_ids`） |
| `GET /api/crack/batches`、`GET /api/crack/batches/{id}` | 批次列表/详情（含领办与凭据） |
| `POST /api/crack/batches/{id}/process`（别名 `/handle`、`/dispatch` 及 `/dispatch-batches/...`） | 确定性办理并签发唯一主办凭据，重复调用幂等 |
| `GET /api/crack/credentials`、`GET /api/crack/credentials/{id}` | 主办凭据列表/详情（主办范围、协办依据、排序、原检索坐标） |
| `POST /api/crack/credentials/{id}/receive`（别名 `/confirm`、`/accept`；或 `POST /api/crack/receipts` 带 `credential_id`） | 受理人按选段凭据确认接收，生成带桩号快照的生效接收记录 |
| `GET /api/crack/receipts` | 接收记录列表 |
| `POST /api/segment/{id}/boundary` | 更正路段分界桩号并留痕，随后自动刷新归段同步 |
| `PUT /api/segment/{id}` | 更新路段字段 |
| `POST /api/segment/{id}/receive-attribution` | 路段划分侧接收归段结果 |

验收场景的自动化核验见 `backend/tests/test_crack_handover.py`
（含并发领办/并发办理、方向隔离、跨段定位、唯一凭据、快照还原与历史占用）。

