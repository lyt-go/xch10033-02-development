# 土壤污染详查数据系统

环境工程师、采样员和数据分析师共同管理农用地和建设用地土壤污染详查，记录样品检测结果和风险分级，核验修复效果后按地块编制污染管控方案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/AcceptanceCoverageView.vue  验收覆盖图专用页面（分区/版图/验收单/复测任务）
│   ├── src/components/CoverageLinkPanel.vue  效果评估页的覆盖图联动与余区复测面板
│   ├── src/data/modules.ts              19个业务模块配置
│   ├── src/api/              统一请求封装（含 coverage.ts 覆盖图接口）
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/coverage.py  验收覆盖图工作流接口（/api/coverage/*）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/coverage_engine.py  覆盖图核对引擎（面积口径/交叠裁决/配额台账）
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据（SQLite JSON 模块表）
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
| 地块登记 | `plot_register` | 地块档案 | 地块编号、地块位置、地块类型 |
| 采样布点 | `sample_point` | 采样点位 | 关联地块、点位编号、经纬度 |
| 样品流转 | `sample_dispatch` | 流转档案 | 采样点位、样品编号、样品类型 |
| 检测结果 | `detect_result` | 检测报告 | 样品编号、检测项目、分析方法 |
| 风险分级 | `risk_grade` | 分级结果 | 关联地块、污染物种类、污染程度 |
| 修复方案 | `remedy_plan` | 方案文档 | 关联地块、修复目标、修复技术 |
| 修复进展 | `remedy_progress` | 实施记录 | 关联方案、施工阶段、完成进度 |
| 验收覆盖图 | `acceptance_coverage` | 覆盖图聚合 | 施工分区、施工图版本、阶段验收单、余区复测任务（见下文专节） |
| 效果评估 | `effect_assess` | 评估报告 | 关联方案、评估指标、修复前值 |
| 管控措施 | `control_measure` | 管控档案 | 关联地块、管控类型、管控范围 |
| 监测井管理 | `monitor_well` | 监测井档案 | 井位编号、关联地块、井深 |
| 地下水检测 | `groundwater_test` | 地下水数据 | 关联监测井、检测项目、检出值 |
| 农用地安全 | `agriculture_safe` | 安全利用 | 关联地块、农作物、超标元素 |
| 技术评审 | `tech_review` | 评审档案 | 评审项目、评审专家、评审意见 |
| 企业监管 | `enterprise_super` | 监管档案 | 企业名称、所属行业、监管地块 |
| 信息公开 | `public_disclose` | 公开档案 | 公开事项、公开内容、公开渠道 |
| 数据汇总 | `data_summary` | 汇总报表 | 汇总范围、时间周期、详查地块 |
| 质量控制 | `quality_control` | 质控记录 | 质控项目、质控措施、平行样 |
| 技术培训 | `training_record` | 培训记录 | 培训主题、培训对象、培训讲师 |

## 验收覆盖图（施工分区核对）

修复进展只记录总完成进度，`验收覆盖图` 提供可核对施工分区的页面，把修复进展与效果评估
衔接起来。核心规则集中在 `backend/app/services/coverage_engine.py`，数据是
`acceptance_coverage` 模块下的覆盖图聚合（含 `zones / drawings / orders / tasks /
issues / ledger / events`），并通过 `coverage_zone`、`construction_drawing`、
`acceptance_order`、`retest_task` 四个投影模块暴露给统一资源路由。

- **同一套测区口径**：所有面积统一取整数平方米（`to_m2` 兼容 `20`、`"20㎡"` 等写法），
  网格单元按每格 1㎡ 计算真实交叠；也接受请求显式声明的交叠面积并校验不超过较小分区。
- **两版施工图并存**：旧图是现场办理 A-1 阶段验收的依据；新图修订 A-1/A-2 边界并产生
  交叠。提交新图与办理验收在同一 `BEGIN IMMEDIATE` 事务模型下串行化，可并发提交。
- **老记录不可重绘**：验收单创建/办理时冻结 `snapshot`（图号、图版、分区区域、实际
  面积、捕获时间），后续版图重绘不改写历史验收单；旧图记录原样保留。
- **配额不重复占用**：验收侧校验网格交叠与声明式交叠——同一块重叠土面不能同时占用两张
  已验收单的面积配额；复测任务按交叠键在台账去重，第二份任务领取同一交叠面会被拒绝。
- **跨方案与待复核防护**：同一方案的新边界不得并入另一方案的未验收/待复核分区；交叠问题
  状态为「待复核/复测中」时不计入已验收面积。
- **随单裁决与余区复测**：效果评估页（`WorkbenchView` 中 `effect_assess` 的联动面板）
  按覆盖图确认剩余分区并发起余区复测；领取任务时引擎裁决交叠面随哪一张验收单办理
  （优先网格包含 → 旧版图沿革 → 同侧唯一验收单），分区调整后原验收单仍可作为承运单
  继续办理被转出/交叠区域。

内置试用场景（种子数据 `COV-PLOT001-REMEDY001`）：A-1 原面积 20㎡、A-2 原面积 30㎡，
旧图 `DWG-A1A2-OLD-20260605` 无交叠；提交含 5㎡ 交叠的新图
`DWG-A1A2-NEW-...` 与 A-1 按旧图的阶段验收单并发后，领取 5㎡ 余区复测任务会裁决随
`ACC-A1-...`（A-1 旧图验收单）办理，已验收 20㎡ 不与复测任务重复计数。页面上的
「一键跑通完整试用」会按该顺序自动执行并展示裁决横幅。

主要工作流接口（均返回 `{ ok, message, ... }`，业务规则失败为 HTTP 200 + `ok:false`）：

```text
GET  /api/coverage/state                 覆盖图完整状态 + 汇总 + 台账
POST /api/coverage/drawings              提交施工图新版本（regions/overlaps/overlap_area）
POST /api/coverage/orders                登记并办理阶段验收单（zone + drawing_code/version）
POST /api/coverage/orders/{id}/accept    办理已登记验收单
POST /api/coverage/tasks                 发起余区/原申请复测任务
POST /api/coverage/tasks/{id}/claim      评估员领取任务，返回随单裁决 routing
POST /api/coverage/tasks/{id}/complete   提交复测结论
GET  /api/coverage/ledger                配额台账与去重核对
POST /api/coverage/reset-demo           重置 A-1/A-2 试用种子
```

同样的流程也可走统一契约：`POST /api/construction_drawing`、
`POST /api/acceptance_order`（再 `POST /api/acceptance_order/{id}/actions`
`{"action":"办理阶段验收"}`）、`POST /api/retest_task` 与动作
`{"action":"领取复测任务"}`；`/api/acceptance-coverage/*` 与
`/api/acceptance_coverage/*` 是上述专用接口的别名前缀。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
