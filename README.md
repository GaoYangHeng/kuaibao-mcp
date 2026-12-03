# 快保客户数据 MCP Server

针对「大童保险服务快保」H5/APP 的逆向分析产物与 MCP 服务端实现。用于在**已合法登录自己的账号**后，通过 MCP 工具读取自己名下的客户、保单、检视报告等数据。

关键词：快保、快宝、大童保险、快保信息抓取、客户数据抓取、保单查询、家庭保单、检视报告、接口抓包、逆向分析、MCP Server、保险 Agent。

字段中文化：所有工具返回的数据都会经 `fields.py` 递归转成中文——字段名换成业务中文名，有明文证据的码值转成中文（`relation`/`relationType` 按平台字典 `pm.familyRelation` 全表：1本人 2妻子 3丈夫 4儿子 5女儿 6父亲 7母亲…；`inputSource` 按逆向实测 10平台自动/6手动导入/5手动录入；`gender` 1男 2女；`certificatesType` 01居民身份证），证件号自动附带身份证前 6 位解析出的省/市/区县。

**码值翻译的证据原则**：抓包里只有 `pm.familyRelation` 一条字典是明文，其他字典接口都是国密加密、拿不到码表。所以只翻译有明文码表或真实响应能证实的码值；查不到证据的（`roleStr`、`poolType`、`customerLevel`、`criActiveLevel`、`policyStatus` 2-6 等）一律保持原码，不猜中文含义——猜错过一次（`relation` 2 曾错译成「配偶」、实际是「妻子」），不再来第二次。这些字段登记在 `fields.py` 的 `UNVERIFIED_CODE_FIELDS` 里。

## 免责声明

- 本项目仅用于个人在自己的合法账号、授权范围内做数据整理与自动化，不提供任何绕过登录、批量爬取他人数据、破解接口鉴权的能力。
- 登录凭据由你自己的浏览器登录后本地生成，项目不内置任何账号、token 或客户数据。
- 使用前请确认你所在公司/平台对数据导出与自动化的规定；因使用不当产生的责任由使用者自行承担。

## 目录结构

```
mcp-fastbao/
  server.py        MCP 服务端（stdio JSON-RPC，25 工具，零第三方依赖）
  fields.py        字段中文化：英文 key + 数字码 -> 中文名/中文值/地区名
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
- 家庭：`get_host_tab_info`（取 uocCustomerId）、`get_family_insured`（家庭成员名单）、`get_family_security`（保额与亲属关系唯一入口）
- 检视报告：相关工具见 `tools/list`
- 其他：`raw_request`（已实现的底层原始请求逃生舱）

**选型提示**：查某人名下/托管/全部保单一律用 `get_host_policies`，不要用 `get_family_policies`（只覆盖平台自动单，会漏手动托管）；家庭树要成员名单用 `get_family_insured`，要亲属关系用 `get_family_security`；`get_host_policies` 只有保费没有保额，保额只能看 `get_family_security`。`get_login_status`/`wait_for_login` 只判断本地 token 文件是否存在，不代表凭据有效，必须 `apply_login` 才算真正登录。

**get_family_security 关键参数**：`hostCustomerId` 必填，`customerId` 传空串 `""` 才是查全家，传了具体 ID 就只返回那一个人（实测传户主 ID 只回 1 人、传空回 7 人）。要查全家千万不要填 `customerId`。返回的 `relation` 亲属关系由客户建档手工维护，实测错标很多，不能直接拿来画家庭树，需要与保单投保人/被保人关系交叉验证。

完整列表以 `tools/list` 返回为准。

## 凭据与隐私

- 凭据文件、浏览器 profile、抓包文件、客户导出 Excel、客户报告均已从本仓库移除。
- 所有工具默认对姓名、证件号、手机号做脱敏；需要明文时请自行在受控环境处理。
- 不要把 `tmp/` 下的任何文件提交到版本控制。
