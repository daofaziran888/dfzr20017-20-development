# 非遗文化传承保护平台

非遗传承人、保护单位和专家协作管理非遗项目申报、传承人认定、技艺记录、文化活动组织和濒危等级评估，确保每项非遗技艺得到系统性记录与活态传承。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/AuthorizationView.vue  共同授权凭据控制台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装（含 authorization-api.ts）
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py       通用查询/导出/登记/动作接口
│   ├── app/routers/business.py       跨模块业务查询
│   ├── app/routers/authorization.py  共同授权凭据与独家资格工作流接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/authorization.py 凭据确认/撤回核实/范围核定/锁定消费
│   ├── app/services/base.py     共享服务骨架
│   ├── app/store.py          SQLite 持久仓库与示例数据（支持跨模块事务）
│   └── tests/test_authorization.py  共同授权完整场景测试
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
| 非遗项目 | `heritage_item` | 项目档案 | 项目名称、所属类别、申报地区 |
| 传承人名录 | `inheritor` | 传承人 | 姓名、代表技艺、传承谱系 |
| 技艺实录 | `skill_record` | 记录影像 | 关联项目、记录日期、记录形式 |
| 传习所 | `workshop` | 传习场所 | 场所名称、依托单位、学员容量 |
| 授徒记录 | `training` | 授徒台账 | 师傅姓名、徒弟姓名、传授技艺 |
| 展演活动 | `exhibition` | 活动方案 | 活动名称、展演形式、举办时间 |
| 田野调查 | `survey` | 调查报告 | 调查地点、调查对象、发现内容 |
| 濒危评估 | `endangerment` | 评估档案 | 评估项目、濒危等级、评估依据 |
| 专项经费 | `funding` | 经费拨付 | 拨款项目、拨付金额、用途说明 |
| 专家评审 | `audit` | 评审意见 | 评审项目、评审专家、评审结论 |
| 文献档案 | `documentation` | 文献条目 | 文献标题、文献类型、索引编号 |
| 修复保护 | `restoration` | 修复记录 | 修复对象、病害描述、修复方案 |
| 文创开发 | `product_dev` | 产品档案 | 产品名称、融入技艺、设计稿号 |
| 民俗节庆 | `festival` | 节庆安排 | 节庆名称、举办地点、时间安排 |
| 数字档案 | `digital_archive` | 数字化 | 源文件、格式转换、分辨率 |
| 合作交流 | `cooperation` | 合作协议 | 合作方、合作内容、签署日期 |
| 知识产权 | `rights` | 产权登记 | 权利类型、登记号、权利人 |
| 年度报告 | `annual_report` | 年报档案 | 报告年度、完成事项、资金使用 |

## 共同授权凭据与同月独家经营资格

产权登记支持一项产权多位共有权利人（`共有权利人` 为姓名列表，也可用顿号分隔文本）。
合作交流的独家经营申请按「合作用途 + 授权地区 + 授权月份」确定范围，配套新增
**共同授权凭据**（持久化集合 `authorization`，销售准备台账 `sales_preparation`）：

1. 一张凭据只针对同一用途/地区/月份，自动列入产权上**所有仍有资格的共有权利人**，
   每人一个确认位；不同用途的同意不能合并、不能跨凭据搬运。
2. 每位权利人的确认写入只追加的同意记录（含回执号、时间、版本）。按本人身份
   重新进入 `GET /api/my-authorizations?权利人=...` 只能看到**本人决定与凭据有效版本**；
   重复确认幂等返回原回执，非清单权利人无法代签。
3. 权利人可撤回同意，撤回须经经办人核实（`POST /api/consents/{id}/verify-withdrawal`）；
   核实确认后同意永久标记「撤回已核实」，凭据失效且该同意**不能给新申请重用**；
   驳回则原同意恢复。
4. 两份持完整授权的独家申请同时待办时，`GET /api/exclusive-eligibility`
   按「已签成优先、否则受理先后」查明本月资格方，`GET /api/exclusive-scopes/conflicts`
   列出全部竞争范围；经办人可用 `POST /api/cooperation/{id}/adjudicate`
   核定获胜 / 继续等候 / 重新约期（改期后须就新月份重新取得授权）。
5. 签订协议（通用动作 `签订协议` 或 `POST /api/cooperation/{id}/sign`）在同一
   数据库事务内**锁定并消费**完整有效凭据、校验范围一致与同月独家唯一性：
   同一用途地区月份的资格只给签成的一家，自动建立销售准备记录；竞争方转入
   「继续等候」并写入 `待签去向`，其权利人仍可回查本人原同意。

主要接口：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /api/authorization-credentials` | 为产权建立共同授权凭据 |
| `POST /api/cooperation/{id}/authorization-credentials` | 为独家申请建立凭据（范围取自申请） |
| `GET /api/authorization-credentials/{id}` | 凭据详情：全部确认位与同意台账 |
| `POST /api/authorization-credentials/{id}/confirm` | 权利人本人确认（幂等） |
| `POST /api/authorization-credentials/{id}/withdraw` | 权利人申请撤回 |
| `POST /api/consents/{consentId}/verify-withdrawal` | 经办人核实撤回（确认/驳回） |
| `POST /api/authorization-credentials/{id}/lock` | 锁定凭据给指定申请 |
| `GET /api/my-authorizations?权利人=` | 本人决定与有效版本回查 |
| `GET /api/exclusive-eligibility` | 查明某范围本月资格方与竞争候选 |
| `POST /api/cooperation/{id}/accept` | 受理独家申请并记录受理时间 |
| `POST /api/cooperation/{id}/sign` | 签订：锁定消费凭据 + 授予资格 + 销售准备 |
| `POST /api/cooperation/{id}/adjudicate` | 核定获胜 / 继续等候 / 重新约期 |
| `GET /api/cooperation/{id}/authorization` | 申请-凭据组合视图与待签去向 |
| `GET /api/sales-preparations` | 销售准备台账 |

资源名兼容别名：`/api/joint-authorizations`、`/api/joint-authorization-credentials`、
`/api/common-authorizations`、`/api/co-authorizations` 与上述凭据接口同构。
前端入口为侧边栏「共同授权」（`/authorization`，`AuthorizationView.vue`），
页面内「载入完整演示场景」可一键跑通上述双团队竞争流程；后端场景测试见
`backend/tests/test_authorization.py`（11 个用例，含 SQLite 重开持久回查）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
