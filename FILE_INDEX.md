# 仓库文件索引

本文件记录目录和文件的用途，路径均相对于仓库根目录。

覆盖已跟踪及未被忽略的项目文件，不收录环境、依赖、缓存和构建产物。忽略".xxxx"格式的隐藏目录。

原项目位置：`E:\Codes\autodeploykit`。迁移已有功能时，从该目录定位并阅读原实现。

## 目录用途

| 路径 | 用途 |
| --- | --- |
| `scripts/` | 项目安装与启动脚本。 |
| `docs/` | 项目 UI 规范与系统设计文档。 |
| `docs/UI规范/` | 全局 UI 设计与开发规范。 |
| `docs/系统设计文档/` | 系统功能与逻辑设计文档。 |
| `backend/` | FastAPI 后端项目。 |
| `backend/app/` | 后端应用包。 |
| `backend/app/api/` | HTTP 接口与共用依赖。 |
| `backend/app/api/v1/` | 第一版 API 路由。 |
| `backend/app/api/v1/endpoints/` | 按功能组织的接口端点。 |
| `backend/app/core/` | 应用配置与公共基础设施。 |
| `backend/app/core/migrations/` | 数据库结构迁移。 |
| `backend/app/repositories/` | 业务数据查询与持久化。 |
| `backend/app/services/` | 业务服务与任务执行。 |
| `backend/app/services/inspection_checks/` | 主机巡检采集与结果校验。 |
| `backend/app/schemas/` | 接口数据模型。 |
| `prototypes/03-monitoring/` | 智能监控与故障管理的独立 Vue 页面原型；故障详情突出状态、AI 判断与下一步，明细按需展开。 |
| [会话列表原型](prototypes/ui-standards/sessions.html) | 浏览器直接打开，使用本地示例演示置顶、重命名、删除和归档管理，不连接真实服务。 |
| `prototypes/ui-standards/` | 五项 UI 规则评审的隔离 Vue / Element Plus 原型；含主机、分组、规则对照、宽度和状态演示。2026-12-02 用户确认，正式规则已原位纳入 UI 规范；原型不作为生产功能。`style-directions.svg` 为已被用户否决的三方案历史对照；[control-center.html](prototypes/ui-standards/control-center.html) 为待评审的控制中心视觉候选。[agent-chat.html](prototypes/ui-standards/agent-chat.html) 是早期 Vue 对话任务样例，由 `agent-chat.ts` 以独立内存路由挂载正式控制台外壳，`DemoChatFrame.vue` 和 `DemoComposer.vue` 复用会话组件与对话输入布局，`AgentChat.vue`、`InvestigationDemo.vue`、`AgentResourceFields.vue` 承载场景，支持对话内嵌、右侧任务栏、顶部任务区三种布局。历史构建脚本为 `bundle-agent-chat.mjs`。当前设计基线见下方 A「专注对话」。固定数据演示连续追问、补充调查范围、短期观察、额度、澄清、逐份计划审批、暂停/中断、返回查看和中止，不连接真实服务，不作为正式功能。 |
| `prototypes/ui-standards/agent-investigation.html` | [AI 运维连续调查原型](prototypes/ui-standards/agent-investigation.html)，原生单文件，离线双击运行。旧版 A「对话内嵌」、B 右侧任务栏及 C 顶部任务区均为历史参考，对比同一模拟会话的补充、澄清、审批、采样、中止及恢复。 |
| [对话附件交互原型](prototypes/ui-standards/chat-attachments.html) | 已选定 B「分类菜单」，离线比较直接选择、分类菜单和附件侧栏。 |
| [AI 运维对话工作区](prototypes/ui-standards/agent-workspace.html) | 已选定 A「专注对话」为设计基线，左侧可折叠会话列表、中央连续对话、底部统一输入。离线单文件模拟后台调查，B「会话横栏」与 C「分轮阅读」供对照。正式交互见 AI 运维系统第 10.12 节。 |
| `frontend/` | Vue、TypeScript、Vite 前端项目。 |
| `frontend/src/` | 前端应用源码。 |
| `frontend/src/api/` | HTTP 请求封装及 API 调用。 |
| `frontend/src/components/` | 可复用 UI 组件。 |
| `frontend/src/router/` | 前端路由配置。 |
| `frontend/src/styles/` | 全局样式。 |
| `frontend/src/types/` | 前端 API 类型定义。 |
| `frontend/src/views/` | 页面视图。 |

## 根目录文件

| 路径 | 用途 |
| --- | --- |
| `.gitignore` | Git 文件忽略配置。 |
| `.gitattributes` | Git 文件属性与换行符配置。 |
| `README.md` | 项目介绍、环境安装、启动、配置与使用说明。 |
| `AGENTS.md` | 项目 AI 智能体工作约定。 |
| `FILE_INDEX.md` | 仓库目录与文件用途索引。 |
| `opencode.json` | OpenCode 项目配置。 |
| `main.py` | 兼容根目录 `uvicorn main:app` 启动方式的入口。 |
| `pyproject.toml` | 配置 pytest 测试目录和 Python 导入路径。 |
| `requirements.txt` | 根目录运行依赖入口，引用后端运行依赖清单。 |
| `requirements-dev.txt` | 根目录开发依赖入口，引用后端开发依赖清单。 |

## 项目规范与系统设计文档

| 路径 | 用途 |
| --- | --- |
| `docs/UI规范/01_UI设计与开发规范.md` | 唯一正式 UI 规范，包含源码视觉基线、已确认的空间/工具栏/间距/颜色层级/Element Plus 规则、交互、可访问性、原型确认记录与交付清单；第 3.1 节记录 B「靛蓝智感」共享主题已实施色值，第 3.1.1 节保留选型依据及待完成的运行时验收边界。 |
| [dsh-image-gen/image-79e88fe0.png](dsh-image-gen/image-79e88fe0.png) | 2026-12-02 用户选择的 B「靛蓝智感」静态配色原型；固定示例数据，用于视觉方向参考，不是生产运行截图。 |
| `docs/系统设计文档/00_资产管理系统.md` | 主机建档与组织、访问凭据、服务器身份信任、连接验证及基础信息维护的完整业务设计。 |
| `docs/系统设计文档/01_主机巡检系统.md` | 从规则维护、目标选择、主机检查到风险识别、AI 分析及报告管理的完整业务设计。 |
| `docs/系统设计文档/02_AI运维系统.md` | 兼容对话与目标驱动 Agent 设计。第 10 节涵盖连续调查、运行中补充、只读能力、逐计划审批、资源恢复、A「专注对话」操作流程与验收条件。 |
| `docs/系统设计文档/03_智能监控与故障管理系统.md` | 监控平台接入、告警与故障事件管理、AI 诊断、运维处置协同及后续监控基础设施管理的系统设计。 |

## 脚本文件

| 路径 | 用途 |
| --- | --- |
| `scripts/start.bat` | Windows 环境准备与项目启动脚本。 |
| `scripts/start.sh` | Linux/macOS 环境准备与项目启动脚本。 |
| `scripts/run_dev.py` | 前后端开发服务的统一启动与进程管理。 |

## 后端文件

| 路径 | 用途 |
| --- | --- |
| `backend/.env.example` | 后端环境变量模板。 |
| `backend/__init__.py` | 声明后端 Python 包。 |
| `backend/requirements.txt` | 后端运行依赖清单。 |
| `backend/requirements-dev.txt` | 后端开发与测试依赖清单。 |
| `backend/app/__init__.py` | 声明后端应用包。 |
| `backend/app/main.py` | FastAPI 应用入口与任务执行器生命周期管理。 |
| `backend/app/connection_models.py` | SSH 服务器信任与身份挑战数据库模型。 |
| `backend/app/inspection_models.py` | 巡检任务、执行结果与 AI 报告数据库模型。 |
| `backend/app/models.py` | 主机、分组、跳板机与 SSH 密钥数据库模型。 |
| `backend/app/ai_models.py` | AI 模型连接、会话、消息附件、巡检及非巡检命令计划与执行结果，以及 Agent 根任务、工作项、事件数据库模型。 |
| `backend/app/core/migrations/ai.py` | AI 业务数据库结构迁移。 |
| `backend/app/schemas/ai.py` | AI 配置、会话消息与任务结果、操作接口数据模型。 |
| `backend/app/repositories/ai.py` | AI 配置、会话、消息分支、巡检计划及直接查看执行历史持久化，按原消息定位失败任务主题。 |
| `backend/app/repositories/ai_tasks.py` | Agent 任务接受去重、会话资格、派发登记、中止、重启中断和事件持久化；写操作由调用方统一提交。 |
| `backend/app/services/ai_provider.py` | OpenAI 兼容与 Anthropic 模型调用协议、图文输入容量、流式用量采集及异常时可信统计保留。 |
| `backend/app/services/ai_chat.py` | 兼容对话及目标驱动单 Agent 的模型/工具批次、答复与结束校验、业务上下文重建和整理，复用查看、计划及版本化结果读取。 |
| `backend/app/services/ai_tasks.py` | Agent 持久接受、批次轮转、快照与事件、结束和澄清、调查补充与证据、采样和资源结算、中止与恢复，以及逐份计划和报告的等待唤醒。 |
| `backend/app/services/ai_task_resources.py` | 根任务资源阻断计算、可信用量快照合并及单调时钟活跃区间并集计量。 |
| `backend/app/services/ai_investigation.py` | 调查主题、历史回顾与实时查看的工具范围、逐项目标的证据及计划资格检查。 |
| `backend/app/services/ai_command_policy.py` | AI 命令的有限语法分类、破坏性/间接执行拒绝及字面量命令重建。 |
| `backend/app/services/ai_operations.py` | 查看命令直执行及已确认修改计划的共用 SSH 执行、只读命令退出码判定、互斥、取消和结果保存。 |
| `backend/app/services/ai_feature_models.py` | AI 对话与巡检汇报的模型选择、响应 token 额度配置管理。 |
| `backend/app/api/v1/endpoints/ai.py` | AI 模型配置、会话与计划决定、兼容发送 SSE，以及持久任务创建、输入、恢复和只读事件接口。 |
| `backend/app/api/__init__.py` | 声明 HTTP 接口包。 |
| `backend/app/api/dependencies.py` | 接口共用数据库依赖与查询辅助。 |
| `backend/app/api/v1/__init__.py` | 声明第一版 API 包。 |
| `backend/app/api/v1/router.py` | v1 API 路由汇总。 |
| `backend/app/api/v1/endpoints/ssh_connections.py` | SSH 连接测试接口。 |
| `backend/app/api/v1/endpoints/inspections.py` | 巡检规则、任务与报告管理接口。 |
| `backend/app/api/v1/endpoints/__init__.py` | 声明接口端点包。 |
| `backend/app/api/v1/endpoints/health.py` | 提供 v1 健康检查接口。 |
| `backend/app/api/v1/endpoints/hosts.py` | 主机管理接口。 |
| `backend/app/api/v1/endpoints/jump_hosts.py` | 独立跳板机管理接口。 |
| `backend/app/api/v1/endpoints/credentials.py` | 主机与跳板机共用凭据处理。 |
| `backend/app/api/v1/endpoints/ssh_keys.py` | 独立 SSH 密钥管理与引用查询接口。 |
| `backend/app/api/v1/endpoints/host_groups.py` | 主机分组管理接口。 |
| `backend/app/core/__init__.py` | 声明配置及公共基础设施包。 |
| `backend/app/core/config.py` | 后端应用配置。 |
| `backend/app/core/storage.py` | 数据库初始化、迁移与凭据加密密钥管理。 |
| `backend/app/core/ssh.py` | SSH 连接、认证与服务器公钥探测。 |
| `backend/app/core/ssh_commands.py` | SSH 单命令执行与输出采集。 |
| `backend/app/core/ssh_workflows.py` | SSH 多步骤命令流程编排。 |
| `backend/app/core/ssh_network.py` | SSH 网络解析与连接。 |
| `backend/app/core/migrations/__init__.py` | 声明数据库迁移包。 |
| `backend/app/core/migrations/ssh_connections.py` | SSH 连接与身份信任数据库结构迁移。 |
| `backend/app/core/migrations/inspections.py` | 巡检业务数据库结构迁移。 |
| `backend/app/core/migrations/retired_features.py` | 已退役业务数据库表清理。 |
| `backend/app/repositories/__init__.py` | 声明仓储包。 |
| `backend/app/repositories/assets.py` | 资产筛选与分页查询。 |
| `backend/app/repositories/pagination.py` | 共用数据库分页查询。 |
| `backend/app/repositories/ssh_connections.py` | SSH 连接资产与信任查询及连接状态持久化。 |
| `backend/app/repositories/inspections.py` | 巡检任务与执行记录持久化。 |
| `backend/app/services/__init__.py` | 声明业务服务包。 |
| `backend/app/services/ssh_assets.py` | SSH 资产连接配置与凭据解析。 |
| `backend/app/services/ssh_connections.py` | SSH 连接测试与状态更新。 |
| `backend/app/services/host_basic_info.py` | 主机基础信息采集与连接快照复核。 |
| `backend/app/services/inspection_tasks.py` | 后台主机巡检任务执行与取消管理。 |
| `backend/app/services/inspection_rules.py` | 巡检规则配置读取与保存。 |
| `backend/app/services/inspection_reports.py` | 巡检 Markdown 报告生成与归档导出。 |
| `backend/app/schemas/inspection_analysis.py` | 巡检 AI 分析报告与证据数据模型。 |
| `backend/app/repositories/inspection_analysis.py` | 巡检 AI 报告与生成状态持久化。 |
| `backend/app/services/inspection_analysis.py` | 巡检 AI 报告生成任务管理。 |
| `backend/app/services/inspection_analysis_input.py` | 巡检风险与日志证据提取。 |
| `backend/app/services/inspection_analysis_groups.py` | 巡检日志模板分组与证据映射。 |
| `backend/app/services/inspection_log_display.py` | 巡检详情日志的分组展示适配。 |
| `backend/app/services/inspection_analysis_engine.py` | 巡检 AI 诊断与报告结果校验。 |
| `backend/app/services/inspection_checks/__init__.py` | 巡检检查项注册、分发与共用校验。 |
| `backend/app/services/inspection_checks/basic.py` | 主机基础信息采集与解析。 |
| `backend/app/services/inspection_checks/resources.py` | 主机资源指标采集与阈值判定，光驱与 ISO 9660 仅保留容量明细。 |
| `backend/app/services/inspection_checks/services.py` | systemd 服务状态采集与判定。 |
| `backend/app/services/inspection_checks/network.py` | 主机网络地址与监听信息采集。 |
| `backend/app/services/inspection_checks/logs.py` | 主机错误日志采集与过滤。 |
| `backend/app/services/inspection_checks/log_window.py` | 巡检日志时间窗口、已知非报错记录过滤及旧版 awk 兼容。 |
| `backend/app/core/ssh_keys.py` | SSH 密钥校验与指纹生成。 |
| `backend/app/schemas/__init__.py` | 声明接口数据模型包。 |
| `backend/app/schemas/pagination.py` | 共用分页参数与响应数据模型。 |
| `backend/app/schemas/health.py` | 定义健康检查响应模型。 |
| `backend/app/schemas/assets.py` | 资产管理接口数据模型。 |
| `backend/app/schemas/host_basic_info.py` | 主机基础信息采集与定向更新接口数据模型。 |
| `backend/app/schemas/jump_hosts.py` | 跳板机接口数据模型。 |
| `backend/app/schemas/ssh_keys.py` | SSH 密钥与引用接口数据模型。 |
| `backend/app/schemas/ssh_connections.py` | SSH 连接测试请求与响应数据模型。 |
| `backend/app/schemas/inspections.py` | 巡检规则、任务与结果接口数据模型。 |

## 前端文件

| 路径 | 用途 |
| --- | --- |
| `frontend/.env.example` | 前端环境变量模板。 |
| `frontend/index.html` | 前端 HTML 入口。 |
| `frontend/package.json` | 前端依赖与运行脚本配置。 |
| `frontend/package-lock.json` | npm 依赖版本锁定文件。 |
| `frontend/tsconfig.json` | TypeScript 编译与类型检查配置。 |
| `frontend/vite.config.ts` | Vite 开发与构建配置。 |
| `frontend/src/App.vue` | 应用根组件与工作区装配。 |
| `frontend/src/api/health.ts` | 健康检查接口调用。 |
| `frontend/src/api/http.ts` | 共用 HTTP 请求、下载与 SSE 客户端。 |
| `frontend/src/api/assets.ts` | 资产管理接口调用。 |
| `frontend/src/api/host_basic_info.ts` | 主机基础信息采集与保存接口调用。 |
| `frontend/src/api/jump_hosts.ts` | 跳板机管理接口调用。 |
| `frontend/src/api/ssh_keys.ts` | SSH 密钥管理接口调用。 |
| `frontend/src/api/ssh_connections.ts` | SSH 连接测试接口调用。 |
| `frontend/src/api/inspections.ts` | 巡检规则、任务与报告接口调用。 |
| `frontend/src/api/ai.ts` | AI 配置、会话、持久任务提交与控制、事件订阅及操作接口调用。 |
| `frontend/src/types/ai.ts` | AI 模型、会话与操作类型定义。 |
| `frontend/src/components/ChatProposalCard.vue` | AI 巡检计划展示与确认卡片。 |
| `frontend/src/components/ChatOperationCard.vue` | AI 非巡检计划摘要与执行状态、确认弹窗及完整命令审阅；原始执行输出不在对话卡片展示。 |
| `frontend/src/components/ChatTaskCard.vue` | 对话关联巡检任务的状态、AI 报告原位展开与巡检记录入口卡片。 |
| `frontend/src/components/ChatInspectionDownloads.vue` | 助手回复中的巡检任务摘要、原始归档和 AI 分析报告下载入口。 |
| `frontend/src/components/useAgentTask.ts` | 会话任务快照、按水位订阅、控制提交、区分提交待核对与状态读取失败。 |
| `frontend/src/components/chatAttachments.ts` | 对话附件分类选择、校验、读取、多会话草稿与移除。 |
| `frontend/src/components/ChatInvestigation.vue` | 暂停或中断时显示任务状态及继续操作。 |
| `frontend/src/components/chatInspections.ts` | 同一会话内任务卡和下载入口共享的巡检任务、报告状态与轮询管理。 |
| `frontend/src/components/inspectionDownloads.ts` | 巡检记录和对话共用的原始报告归档下载、AI 文字汇报导出及重复点击保护。 |
| `frontend/src/components/DisclosurePanel.vue` | 共用可展开详情面板。 |
| `frontend/src/components/ModelConnectionDialog.vue` | 模型连接新增与编辑弹窗；OpenAI 兼容连接可显式请求返回流式用量统计。 |
| `frontend/src/components/FeatureModelsForm.vue` | AI 对话与巡检汇报模型选择、最大响应 token 配置表单。 |
| `frontend/src/views/ChatView.vue` | 专注对话工作区、会话草稿与阅读位置、消息编辑与重试、分支对话、统一输入与中止、后台任务及内嵌计划。新消息、编辑和重新回答通过持久任务提交，历史消息和计划按原归属处理。 |
| `frontend/src/components/ChatSessionList.vue` | 会话标题搜索、列表展开与收起、置顶、重命名、归档及删除入口。 |
| `frontend/src/components/ChatArchiveDialog.vue` | 已归档会话搜索、只读查看、取消归档和删除入口。 |
| `frontend/src/views/ModelConnectionsView.vue` | 模型连接管理与能力测试页面。 |
| `frontend/src/styles/ai.css` | AI 对话与模型配置样式。 |
| `frontend/src/components/sshConnectionTest.ts` | 单台 SSH 连接测试流程与行内状态管理。 |
| `frontend/src/components/BatchSSHConnectionDialog.vue` | 批量 SSH 连接测试弹窗。 |
| `frontend/src/components/HostSSHStatus.vue` | 主机 SSH 连接状态展示。 |
| `frontend/src/components/HostForm.vue` | 主机连接信息、基本信息与备注表单展示。 |
| `frontend/src/components/HostBasicInfoDialog.vue` | 主机基础信息采集预览、地址选择与保存弹窗。 |
| `frontend/src/components/BatchHostBasicInfoDialog.vue` | 批量基础信息统一预览、逐台 IP 选择与批量保存弹窗。 |
| `frontend/src/components/hostColumnWidths.ts` | 主机表格列宽调整、可用空间分配和浏览器列宽记忆。 |
| `frontend/src/components/hostDisplay.ts` | 主机名称与连接地址的显示标识。 |
| `frontend/src/components/TestStatus.vue` | 共用测试状态图标、可选图文标签及状态说明。 |
| `frontend/src/components/sshTestDisplay.ts` | SSH 测试状态与提示文案映射。 |
| `frontend/src/types/testStatus.ts` | 共用测试展示状态类型。 |
| `frontend/src/types/executionStatus.ts` | 五类执行状态的前端展示键类型。 |
| `frontend/src/components/ChatMessageItem.vue` | 对话消息、结果状态、原位编辑区域及复制、编辑、重试和分支操作入口。 |
| `frontend/src/components/ChatReasoningPanel.vue` | 正式对话仅按需展示默认折叠的公开思考文本，兼容旧原型传入的阶段提示。 |
| `frontend/src/components/ChatMessageActionButton.vue` | 消息图标按钮、Tooltip 名称、禁用状态与键盘焦点。 |
| `frontend/src/components/ChatMessageEditor.vue` | 已发送用户消息的原位编辑、校验与当前会话重新生成表单。 |
| `frontend/src/components/ChatMarkdownContent.vue` | AI 回复的安全 Markdown 渲染与表格展示。 |
| `frontend/src/components/InspectionConfigForm.vue` | 巡检规则配置表单。 |
| `frontend/src/components/InspectionCreateDialog.vue` | 巡检任务创建弹窗。 |
| `frontend/src/components/InspectionTaskHeader.vue` | 巡检报告与详情共用的任务标题、状态、进度与风险摘要。 |
| `frontend/src/components/InspectionTaskDetail.vue` | 主机巡检详情、检查结果与报告导出展示。 |
| `frontend/src/components/inspectionDisplay.ts` | 巡检状态、结论与结果展示映射。 |
| `frontend/src/components/timeDisplay.ts` | 共用日期时间展示工具。 |
| `frontend/src/components/ServiceStatus.vue` | 后端连接状态展示组件。 |
| `frontend/src/components/feedback.ts` | 共用请求错误与导航阻断消息反馈。 |
| `frontend/src/components/FieldError.vue` | 共用表单字段错误提示。 |
| `frontend/src/components/formFeedback.ts` | 共用表单错误定位与可访问性辅助。 |
| `frontend/src/components/ListPagination.vue` | 共用列表分页控件。 |
| `frontend/src/components/pagination.ts` | 共用分页配置与本地数组分页。 |
| `frontend/src/components/serverPagination.ts` | 共用服务端分页请求与状态管理。 |
| `frontend/src/components/AssetLoadError.vue` | 资产列表与表单的行内异常、手动重试和焦点恢复。 |
| `frontend/src/components/assetOptions.ts` | 资产分组、跳板机和 SSH 密钥关联选项的读取状态及过期响应处理。 |
| `frontend/src/components/ConsoleLayout.vue` | 控制台共用顶栏、侧栏与内容布局。 |
| `frontend/src/components/WorkspaceTabs.vue` | 工作区标签栏与页面面板。 |
| `frontend/src/components/WorkspacePage.vue` | 工作区页面路由与可见状态容器。 |
| `frontend/src/components/workspace.ts` | 工作区标签、导航与页面状态管理。 |
| `frontend/src/env.d.ts` | 补充 Vite 环境变量的 TypeScript 类型声明。 |
| `frontend/src/main.ts` | Vue 应用启动入口。 |
| `frontend/src/router/index.ts` | 前端页面路由配置。`/ai/chat` 通过 `persistentTasks` 启用持久任务入口。 |
| `frontend/src/styles/main.css` | 全局样式变量与 Element Plus 样式覆盖。 |
| `frontend/src/styles/console.css` | 控制台布局与工作区样式。 |
| `frontend/src/styles/ui.css` | 业务共用界面组件样式。 |
| `frontend/src/styles/assets.css` | 资产管理业务样式。 |
| `frontend/src/styles/inspections.css` | 巡检配置、详情与分析报告样式。 |
| `frontend/src/types/api.ts` | 资产与 SSH 连接测试接口类型定义。 |
| `frontend/src/types/hostBasicInfo.ts` | 主机基础信息采集与保存接口类型定义。 |
| `frontend/src/types/inspections.ts` | 巡检配置、任务、结果与报告类型定义。 |
| `frontend/src/views/HostsView.vue` | 主机管理与 SSH 连接测试页面。 |
| `frontend/src/views/HostGroupsView.vue` | 主机分组管理页面。 |
| `frontend/src/views/JumpHostsView.vue` | 跳板机管理与 SSH 连接测试页面。 |
| `frontend/src/views/SSHKeysView.vue` | SSH 密钥管理页面。 |
| `frontend/src/views/InspectionsView.vue` | 巡检任务创建与进度页面。 |
| `frontend/src/views/InspectionRecordsView.vue` | 巡检历史记录与报告概览页面。 |
| `frontend/src/views/InspectionRecordDetailView.vue` | 服务器巡检记录详情页面。 |
| `frontend/src/components/InspectionRecordSummary.vue` | 巡检记录概览与风险统计。 |
| `frontend/src/components/InspectionAnalysisReport.vue` | 巡检 AI 分析报告生成、展示与导出。 |
| `frontend/src/components/InspectionAnalysisGroup.vue` | 巡检分析报告按具体问题类型分组展示与独立分页。 |
| `frontend/src/components/InspectionAnalysisEvidence.vue` | 巡检分析证据筛选与展示。 |
| `frontend/src/components/InspectionAnalysisIssue.vue` | 巡检分析问题与建议展示。 |
| `frontend/src/components/inspectionAnalysisDisplay.ts` | 巡检分析报告与日志证据展示转换。 |
| `frontend/src/views/InspectionRulesView.vue` | 巡检规则管理页面。 |
| `frontend/src/components/InspectionTaskList.vue` | 巡检任务与历史记录共用列表。 |

## 独立 SSH 身份确认

| 路径 | 用途 |
| --- | --- |
| `backend/app/api/v1/endpoints/ssh_identities.py` | SSH 服务器身份检查与信任确认接口。 |
| `backend/app/schemas/ssh_identities.py` | SSH 服务器身份检查与确认数据模型。 |
| `backend/app/services/ssh_identities.py` | SSH 服务器身份探测与信任管理。 |
| `frontend/src/types/sshIdentity.ts` | SSH 服务器身份检查与确认类型定义。 |
| `frontend/src/api/ssh_identities.ts` | SSH 服务器身份接口调用与响应校验。 |
| `frontend/src/api/sshIdentity.ts` | SSH 身份检查与确认流程协调。 |
| `frontend/src/components/SSHIdentityDialog.vue` | 共用 SSH 服务器身份确认弹窗。 |
