# 快保客户数据 MCP Server

针对「大童保险服务快保」H5/APP 的逆向分析产物与 MCP 服务端实现。用于在**已合法登录自己的账号**后，通过 MCP 工具读取自己名下的客户、保单、检视报告等数据。

关键词：快保、快宝、大童保险、快保信息抓取、客户数据抓取、保单查询、家庭保单、检视报告、接口抓包、逆向分析、MCP Server、保险 Agent。

字段中文化：所有业务工具返回的数据都会经 `fields.py` 递归转成中文——字段名换成业务中文名，码值按平台租户字典翻译成中文，证件号自动附带身份证前 6 位解析出的省/市/区县，客户总览的 `202607` 这类月份键显示为「2026年7月客户数」。登录/状态类工具保留 `logged_in`、`ok` 等协议字段，不属于业务数据字段。

**码表来源**：2026-12-04 从 pm（74 个）、uoc（82 个）、mpls（16 个）三个服务的 `/noauth/tenant/dics` + `dicItems` 实拉明文字典，逐项照抄生成 `mcp-fastbao/dict_maps.py`，不再靠猜。覆盖 `relation`/`relationType`、`policyType`、`policyStatus`、`policySource`、`imageState`、`checkStatus`、`inputMode`、`certificatesType`、`gender`、`roleStr`、`orderType`、`orderStatus` 等字段。uoc 与 pm 同名字段但码值不同的（如 `orderType`、`policyStatus`、`orderSource`）放在 `UOC_VALUE_MAPS`，只由家庭保单/托管保单工具覆盖使用，不污染客户工具。产品库 `gender=F/M/FM` 来自实拉产品，按女性专属/男性专属/男女均可显示。

**证据原则**：只有字典能查到的码值才翻译；查不到字典的（`poolType`、`customerLevel`、`criActiveLevel` 等）保持原码并登记在 `fields.py` 的 `UNVERIFIED_CODE_FIELDS`。`inputSource` 实测 10=平台自动、6=手动导入、5=手动录入，另见 8/0；9 暂无明文码表，统一显示「未确认托管来源（9）」，不裸码。`guaranteePeriodType` 的 0/1 同理按未确认中文显示。纯内部控制字段 `dataType` 无业务含义，直接不输出。

## 免责声明

- 本项目仅用于个人在自己的合法账号、授权范围内做数据整理与自动化，不提供任何绕过登录、批量爬取他人数据、破解接口鉴权的能力。
- 登录凭据由你自己的浏览器登录后本地生成，项目不内置任何账号、token 或客户数据。
- 使用前请确认你所在公司/平台对数据导出与自动化的规定；因使用不当产生的责任由使用者自行承担。

## 目录结构

```
mcp-fastbao/
  server.py        MCP 服务端（stdio JSON-RPC，40 工具，全只读，零第三方依赖）
  fields.py        字段中文化：英文 key + 数字码 -> 中文名/中文值/地区名
  dict_maps.py     平台字典码值表（从租户字典实拉生成，逐项照抄）
  sensitive.py     敏感字段脱敏工具
  browser_login.py 登录入口：拉起 Edge 窗口 + CDP 抓取进程
  cdp_capture.py   通过 Chrome DevTools Protocol 抓取登录凭据
  login_proxy.py   本地反向代理版登录（可选方案，默认不用）
  login.py         账号密码 / 短信登录的逆向实现（参考）
  mcp_cli.py       本地调试 MCP 工具的命令行封装
逆向报告/
  *.md / *.json    接口逆向、抓包分析、功能对照表（已脱敏）
```

## 快速开始

1. 安装 Python 3.11+ 与 Microsoft Edge。
2. 运行登录入口，浏览器会打开快保登录页：

   ```bash
   python mcp-fastbao/browser_login.py
   ```

3. 在页面完成登录。凭据会写入本地 `tmp/kuaibao_token.json`（该文件已在 `.gitignore` 中排除）。
4. 配置 MCP 客户端，命令为 `python <项目路径>/mcp-fastbao/server.py`，transport 为 stdio。
5. 调用 `apply_login` 验证，`list_customers` 查看客户列表。

## MCP 工具概览

- 登录：`prepare_login`（支持 `force=true` 清旧凭据）、`reset_login`（清凭据）、`get_login_status`、`wait_for_login`、`apply_login`
- 客户：`list_customers`、`get_customer_detail`、`customer_overview`、`followup_summary`
- 保单：`get_host_policies`（全量首选）、`get_family_policies`、`get_family_policies_masked`
- 家庭：`get_host_tab_info`（取家庭池客户ID，旧文档误称 uocCustomerId）、`get_family_insured`（家庭成员名单）、`get_family_security`（保额与亲属关系唯一入口）
- 检视报告：`get_report_config`（仅4个基础字段，无风险计算开关）、`get_report_styles`（样式清单）。本 MCP 只读，不生成报告。
- 在售产品库：`get_product_categories`（栏目清单）、`search_products`（按栏目查在售产品，支持关键字过滤）、`get_product_detail`（产品责任/计划/缴费期，按 ID 前缀自动路由）、`get_product_data`（条款/资料索引）
- 公共字典与公司：`get_company_list`（约300家保险公司，keyword 按简称/全称/编码/拼音首字母匹配，子串优先、最多20家带截断提示；拼音仅单字母不支持全拼）、`get_region_list`（行政区划树，支持 keyword/parentId/level 懒加载与编码反查，平台数据陈旧且缺澳门，见工具说明）、`get_nationality_list`（国籍字典；取中文要用「显示名称」，「中文名称」列混有英文）
- 统计与代理人：`get_agent_profile`（当前登录人资质）、`get_customer_pool_stats`、`get_star_stats`、`get_family_pool_stats`、`get_visitor_stats`
- 商机：`get_chance_detail`（用 `list_opportunities` 返回的 `customerId` 查推荐产品）
- 其他：`raw_request`（只读逃生舱，仅允许白名单内的查询接口）

**只读约束**：全部业务工具只读取数据。底层 `raw_request` 即便传 POST，路径也必须在 `server.py` 的 `READ_PATHS` 白名单内，且不得含 add/save/update/delete/submit 等写动词；报告生成、投保下单、登录等写接口一律拒绝。未登记路径直接报错，不会打到平台。

**选型提示**：查某人名下/托管/全部保单一律用 `get_host_policies`，不要用 `get_family_policies`（只覆盖平台自动单，会漏手动托管）；家庭树要成员名单用 `get_family_insured`，要亲属关系用 `get_family_security`；`get_host_policies` 只有保费没有保额，保额只能看 `get_family_security`。用户问「在售产品/产品库/有什么重疾险」用 `search_products`，要条款/责任/投保条件用 `get_product_detail`，不要用保单工具推——保单只能说明客户已买什么。`get_login_status`/`wait_for_login` 只判断本地 token 文件是否存在，不代表凭据有效，必须 `apply_login` 才算真正登录。

**实测口径差异**：`get_host_tab_info` 和 `get_family_policies` 的「家庭保单数」是订单级明细（如 28 条，含已失效/到期未续），`get_host_policies` 是有效托管保单唯一化结果（如 15 条）。做年检、年缴保费、续期排期必须用 `get_host_policies` 这一套。`get_family_security` 目前 `riskGap`/`riskExposure` 全为 0、预估保费 -1，只能读 `existingCoverage`（万元），不能据此做缺口分析。

**统计口径**：`get_star_stats` 与 `customer_overview` 完全一致，可互换；`get_customer_pool_stats` 四类合计约 799，比客户总数 1331 少约 532（未归池），不能当分布图分母；`get_family_pool_stats` 的「已托管」只涵盖 F200 家庭（约242），与 `get_star_stats` 全客户口径（约298）定义不同，别相加校验。`get_agent_profile` 的授权起止时间是资质首次授权区间，不是当前有效期，是否有效看「是否受限」。

**get_family_security 关键参数**：`hostCustomerId` 必填，`customerId` 传空串 `""` 才是查全家，传了具体 ID 就只返回那一个人（实测传户主 ID 只回 1 人、传空回 7 人）。要查全家千万不要填 `customerId`。返回的 `relation` 亲属关系由客户建档手工维护，实测错标很多，不能直接拿来画家庭树，需要与保单投保人/被保人关系交叉验证。

完整列表以 `tools/list` 返回为准。

## 凭据与隐私

- 凭据文件、浏览器 profile、抓包文件、客户导出 Excel、客户报告均已从本仓库移除。
- 所有工具对姓名、证件号、手机号做脱敏，`get_family_policies` 也已强制走脱敏管线（历史版本曾返回明文，现已封堵），打印号保留原值用于对账。
- `certificatesNumCipher` / `phoneNumberCipher` 等密文字段在输出层统一剔除，不进入对话上下文。
- `raw_request` 只放行已验证的查询接口；写接口即使知道路径也不会执行。
- 不要把 `tmp/` 下的任何文件提交到版本控制。
