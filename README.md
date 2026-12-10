# 岷江水务水费统计 · Home Assistant 自定义集成

> Home Assistant 集成：从岷江水务「微网厅」(`https://m.cdmjwater.com`) 拉取水费账户数据，
> 统计 **账户余额、欠费、本期用水量、本期水费、最近抄表读数、历史缴费记录**。

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)

## 目录

- [安装](#安装)
  - [方式一：HACS（推荐）](#方式一hacs推荐)
  - [方式二：手动](#方式二手动)
- [配置](#配置)
- [生成的实体](#生成的实体)
- [示例 Lovelace 卡片](#示例-lovelace-卡片)
- [字段映射（已按真实接口确定）](#重要字段映射已按真实接口确定)
- [兜底：导入浏览器 Token](#兜底导入浏览器-token)
- [工作原理（接口已逆向）](#工作原理接口已逆向)
- [说明与限制](#说明与限制)

---

## 安装

### 方式一：HACS（推荐）

本仓库可直接作为 **HACS 自定义仓库** 安装：

1. 打开 HACS → 右上角 **⋮ → 仓库 (Custom repositories)**。
2. 填写本仓库地址：
   - **Repository**：`https://github.com/dujiafeng/ha-mj-water`
   - **Category**：`Integration`
3. 点击添加，稍等列表刷新。
4. 找到「岷江水务 (Minjiang Water)」→ **下载 (Download)**。
5. 下载完成后 **重启 Home Assistant**。

> 若想让更新更方便，可在 GitHub 上给仓库打一个 Release tag（如 `v0.1.0`），
> HACS 会按 Release 追踪版本；不打 Release 时 HACS 会追踪默认分支。

### 方式二：手动

把 `custom_components/mj_water/` 整个目录复制到 HA 配置目录下的 `custom_components/`：

```
<你的HA配置>/custom_components/mj_water/
```

然后重启 Home Assistant。

## 配置

1. 设置 → 设备与服务 → 添加集成 → 搜索「岷江水务 / Minjiang Water」。
2. 选择**认证方式**（二选一）：
   - **账号密码登录（推荐）**：填写登录手机号、密码、户号(consNo)、刷新间隔。
     集成会自动完成加密握手（serverKey 注册 → 加密登录）并拉数据，token 过期自动重登。
   - **导入浏览器 Token（兜底）**：当账号被风控、不便提供密码时用，**只需粘贴请求头里的 `token`**
     （集成用自己的密钥对完成加解密，无需再导入 RSA 私钥），见 [兜底：导入浏览器 Token](#兜底导入浏览器-token)。
3. 保存后集成会立即登录/解密并拉取一次数据，随后自动生成实体。

> ✅ 本集成的登录与数据接口已用真实账号端到端验证通过：加密登录、`accountInfo`、
> `arrearage`（欠费/各期用量与费用）、`paymentInfoList`（历史缴费）均能正常解密。

## 生成的实体

| 实体 key | 名称 | 来源字段 | 说明 |
|---|---|---|---|
| `balance` | 账户余额 | `arrearage.balance` | 元，可为负（表示欠） |
| `pres_balance` | 预存余额 | `accountInfo.presBalance` | 元 |
| `owe` | 欠费金额 | `arrearage.qfje` | 元 |
| `period_fee` | 本期水费 | `oweFeeRecordList[-1].byys` | 元（仅当有欠费账单时有值） |
| `period_usage` | 本期用水量 | `mrInfo[-1].gasAmount` | m³（抄表历史，总是有值） |
| `sewage_fee` | 污水处理费 | `arrearage.zwsclf` | 元 |
| `period_month` | 当前账期 | `mrInfo[-1].ym` | 文本，如 `202611` |
| `last_reading` | 最近抄表读数 | `mrInfo[-1].thisNum` | m³（累计读数） |
| `paid_amount` | 最近缴费金额 | `paymentInfoList[0].paymentAmount` | 元 |
| `history_count` | 缴费记录数 | `paymentInfoList` | 条 |
| `user_name` / `address` | 户名 / 用水地址 | `accountInfo.userName` / `gasAddress` | 文本 |
| `debug` | 字段匹配调试 | — | 见下 |

## 示例 Lovelace 卡片

仓库提供了可直接粘贴的仪表盘配置：[`examples/lovelace-water-card.yaml`](examples/lovelace-water-card.yaml)，
含三种方案（Statistic 三卡并排 / Gauge+明细 / 精简 entities），默认展示**本月用水量、本期水费、账户余额**。

使用方法：
1. 先到「开发者工具 → 实体」搜 `mj_water`，确认本集成实际生成的 entity_id（带户号，如 `sensor.mj_water_2020xxxx_period_usage`），替换示例中的占位 entity_id。
2. 仪表盘 → 编辑 → 原始配置编辑器，粘贴 `方案 A`（文件顶部未注释部分）即可；`方案 B/C` 及统计配置在注释里，按需启用。
3. 想画历史趋势曲线，需先给对应实体「启用统计信息」（文件末尾附有 `recorder` 配置示例）。

## 重要：字段映射（已按真实接口确定）

本集成主体字段已根据实测的真实返回写定（见上方实体表的「来源字段」），**正常情况下无需你手动调**。

若某个实体长期为 `unavailable` 或数值不对（例如岷江水务后端改版、或你所在片区字段不同），再按下面校准：

1. 打开实体 `sensor.xxx_debug`（字段匹配调试），查看属性 `raw_json`；或
   **设置 → 设备与服务 → 岷江水务 → ⋮ → 下载诊断信息**（`raw` 为完整未截断 JSON，已脱敏）。
2. 在原始 JSON 里核对「余额/欠费/本期用量/本期费用」对应字段名。
3. 到 `coordinator.py` 调整取值（主映射在 `_async_update_data`，容错候选键在 `FIELD_CANDIDATES`）。
4. 重载集成（或重启）即可。

## 兜底：导入浏览器 Token

当账号被风控、不方便把密码交给插件时，用浏览器已登录会话的 `token` 兜底。
**现在只需 `token` 一个值**：集成会自己生成 RSA 密钥对、调 `serverKey` 拿到服务端公钥与 headerSecret，
用它完成请求加密与响应解密，再把导入的 `token` 放进请求头即可（已实测：自注册密钥对 + 导入 token 可正常拉数据）。

抓取步骤：
1. 用浏览器打开 `https://m.cdmjwater.com` 并登录。
2. 按 `F12` → **Network**，随便点一个 `api/` 开头的请求，在 **Request Headers** 里复制 `token` 的值
   （可选再复制 `busyToken`、整条 `Cookie`）。
3. 在集成的「导入浏览器 Token」表单里粘贴 token + 户号(consNo)，保存即可。

> token（JWT）是会话级、会过期的；到期后重新登录浏览器再抓取、在集成「配置」里更新。

## 工作原理（接口已逆向）

1. `POST /api/sec/serverKey`（明文）—— 上报随机生成的 RSA-1024 公钥，返回
   `obj{key: headerSecret（作为 `secret` 请求头）, data: 服务端 RSA 公钥（恒定）}`。
2. **请求体加密**：除 `serverKey`/`busyToken`/`createCaptcha` 外，所有接口（含登录）的
   请求体都需加密：随机 16 位字母数字 AES 密钥 → AES-128-ECB/PKCS7 加密 JSON 得 `data`；
   该 AES 密钥用**服务端公钥** RSA(PKCS#1 v1.5) 加密得 `key`；发送 `{key, data}`。
3. `POST /api/login/doLoginByPwd`（加密体 `{mobile,password}`）—— 拿到 JWT `token`。
4. 数据接口（加密体，带 `token`/`secret` 头）返回加密信封 `{key, data}`：
   `key` = 响应的 AES 密钥（用**我们的**公钥加密，故用我们自己的私钥解密），`data` = AES-128-ECB/PKCS7 的真实 JSON。

用到的接口：`/api/sec/serverKey`、`/api/login/doLoginByPwd`、`/api/app/busyToken`、
`/api/micro/bill/accountInfo`、`/api/micro/bill/arrearage`、`/api/micro/readMeter/mrInfo`、`/api/waterApi/fee/paymentInfoList`。

## 说明与限制

- **密码/token 只存于 HA config entry**，不写死在代码里；诊断下载已对手机号/身份证等脱敏。
- 该站点是**微信 H5 微网厅**，若岷江水务后端调整接口或加密方案，需要更新本集成。
- WSL 里跑 HA（`--net=host` 受限）不影响本集成，它只是普通 HTTPS 出网请求。

## 目录结构

```
ha-mj-water/                    # HACS 仓库根
├── hacs.json                   # HACS 仓库配置
├── README.md                   # 本文件（HACS 展示页）
├── LICENSE
├── examples/lovelace-water-card.yaml   # 示例仪表盘卡片
├── .github/workflows/          # HACS 校验 CI
└── custom_components/mj_water/
    ├── manifest.json
    ├── const.py
    ├── api.py          # 登录 + RSA/AES 解密 + 各数据接口
    ├── coordinator.py  # 轮询 + 容错字段解析（FIELD_CANDIDATES 在这里改）
    ├── config_flow.py  # 配置/选项流程（认证方式菜单）
    ├── sensor.py       # 传感器实体（含 debug）
    ├── diagnostics.py  # 诊断下载（完整 raw，脱敏）
    ├── strings.json
    └── translations/{en,zh-Hans}.json
```

## License

MIT
