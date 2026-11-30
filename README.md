# 海洋环境监测数据分析系统

海洋学家、监测工程师和数据分析师共同管理海洋监测站点，记录水质与生物多样性数据，分析生态环境变化趋势后按监测周期编制评估报告。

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
| 站点登记 | `station_register` | 监测站点 | 站点编号、站点名称、所属海域 |
| 水质监测 | `water_quality` | 水质数据 | 监测站点、水温读数、盐度读数 |
| 浮游生物调查 | `plankton_survey` | 浮游生物记录 | 调查站点、网具型号、采样深度 |
| 底栖生物调查 | `benthos_survey` | 底栖生物记录 | 调查站点、底质类型、采样工具 |
| 沉积物分析 | `sediment_analysis` | 沉积物样品 | 采样站点、采样深度、粒度组成 |
| 营养盐监测 | `nutrient_monitor` | 营养盐数据 | 监测站点、硝酸盐浓度、磷酸盐浓度 |
| 赤潮预警 | `red_tide_alert` | 赤潮记录 | 发生海域、优势藻种、藻密度 |
| 赤潮巡查任务 | `red_tide_task` | 巡查任务 | 任务编号、影响海域、关联排查案件、巡查状态 |
| 赤潮巡查指派 | `red_tide_patrol` | 巡查指派 | 领取编号、实际核验地点、当时样点、指派状态 |
| 海气观测 | `meteorological_obs` | 气象数据 | 观测站点、风速读数、风向数据 |
| 海流测量 | `current_measure` | 海流数据 | 测量站点、流速数据、流向数据 |
| 生物多样性评估 | `biodiversity_index` | 评估记录 | 评估区域、Shannon指数、Simpson指数 |
| 污染源排查 | `pollution_source` | 排查记录 | 排查区域、污染类型、疑似来源 |
| 来源纠正回执 | `source_correction` | 来源纠正回执 | 回执编号、原来源编号、更正后来源编号、引用样点 |
| 栖息地制图 | `habitat_map` | 栖息地图层 | 图层名称、覆盖海域、底质类型 |
| 设备部署 | `equipment_deploy` | 设备记录 | 设备编号、设备类型、部署站点 |
| 数据校准 | `data_calibration` | 校准记录 | 仪器编号、校准项目、标准值 |
| 调查航次 | `research_voyage` | 航次档案 | 航次编号、调查海域、起止日期 |
| 模型模拟 | `model_simulation` | 模拟记录 | 模拟主题、模型类型、输入参数 |
| 评价报告 | `assessment_report` | 报告档案 | 报告标题、监测周期、评价海域 |
| 协作单位 | `cooperation_unit` | 协作档案 | 单位名称、协作内容、协作周期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 来源更正与赤潮巡查联动

`app/services/linking.py` 负责三个模块之间的编号解析与关联写入，跨模块的状态流转在
`store.edit_many` 的同一事务里完成。

- **来源纠正回执**（`source_correction`）：只能针对已确认的排查案件发起，原来源必须与案件当前
  已确认来源一致。回执记录 `source_entry_id`，写回时只改这一条案件，不会按 `S1` 这类编号
  去匹配其他海域的同名线索。`引用样点` 是案件快照，核实更正和补填备注都不会替换它。
- **领取与通知现场**：巡查指派领取时必填 `实际核验地点`，若关联了回执，会把 `领取编号` 和
  `实际核验地点` 同步写回回执。回执未核实前，不能按 `更正后来源编号` 作为现场排查依据。
- **现场结果与样点**：`同步结果` 只回填现场核实内容；`确认完成` 才进入已完成并冻结
  `当时样点`，之后仍可查询。
- **退回重查**：回执核实后可从原任务（`red_tide_task`）的「退回重查」把仍按旧来源领取、
  尚未完成的指派退回。已完成巡查、邻海区同名来源的已完成指派不会被移回待办；已完成指派
  退回会被拒绝并提示当时样点仍可查询。
- 回执列表会显示本次实地核查指向 `实际核验地点`，以及 `待重查任务` / `待重查指派`。
- 示例数据：北港案件 `排查记录#1` 的来源 `S1 → S3` 正在更正；南湾案件 `排查记录#2` 是另一片
  海域也叫 `S1` 的已完成巡查，用来核对更正不会波及其他案件。
