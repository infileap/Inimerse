# EXPECTED — Windows 检验的精确预期

本文件给出 Windows 端检验的**精确口径**，检验者照此逐项对照，偏差即回报。所有计数
由当前 `CMakeLists.txt` 的 `add_test(` 注册数推导，并与 Linux 门禁的 `EXP_CTEST`
互相印证。

## 一句话预期

```
100% tests passed, 0 tests failed out of 277
```

加上 `node tools/regression.js` 退出码 0，以及跳过守卫的四条（运行前两条 + 运行后一条）
全部退出 0。

## 计数推导

| 量 | 值 | 说明 |
| --- | --- | --- |
| Linux 注册 CTest | **298** | 即门禁 `EXP_CTEST`，与 `add_test(` 出现次数精确相等（无循环展开） |
| POSIX-only 注册（不注册到 Windows） | **12** | 由 `if(NOT WIN32)` 包裹 |
| Windows 注册 CTest | **286** | `298 − 12` |
| Windows `DISABLED TRUE` | **9** | 见下表 |
| Windows ctest 分母 | **277** | `286 − 9`（被 `DISABLED` 的测试从 `out of N` 分母中移除） |
| Windows `***Skipped` | **2** | 见下表；留在分母内、单次汇总计为通过，由 `--check-junit` 抓出 |

## 12 条 POSIX-only（Windows 不注册）

`verse_crp_closed_loop`、`crp_session_probe`、`headless_probe`、`http_probe`、
`hub_probe`、`wasm_probe`、`wasm_host`、`mod_semantics_regression`、
`logic_semantics_regression`、`resolve_timeout_runtime`、`literal_resolve_runtime`、
`websocket_probe`。

这些探测依赖 POSIX 网络/子进程语义，在 Windows 的 `if(NOT WIN32)` 块外，属平台能力
差异，**不是缺陷**。

## 9 条 DISABLED（Windows 端故意不跑）

| 测试 | 根因 |
| --- | --- |
| `http_large_package_regression` | 驱动 POSIX 完整 hub 的 `/package` body 上限；Windows 引擎链接 reduced hub，只回 436 字节 "Wrong port!" |
| `crp_session_flow_regression` | 驱动 `/session/*`；reduced hub 无 session 路由 |
| `hub_dist_regression` | 驱动 `/content/` 与 `/node/*` 分发；reduced hub 均不服务 |
| `vverse_cross_regression` | 驱动 WebSocket 门户 `/v/<id>`；仅 `src/platform/http_posix.c` 实现 |
| `node_discovery_regression` | 驱动 `/node/*` 发现；reduced hub 无 node 路由 |
| `lease_handoff_regression` | 驱动 `/session/*` 租约交接；无 session 路由 |
| `reconnect_generation_regression` | 驱动 `/session/*` 重连代次；无 session 路由 |
| `economy_domain_regression` | 驱动 `/economy/*`；reduced hub 不服务 |
| `economy_migration_regression` | 驱动 `/economy/*` 迁移；reduced hub 不服务 |

每一条都在 `tools/known-skips-windows.txt` 里带 `# <原因>` 声明，`--check-disabled`
会在跑套件**之前**核验：未声明的禁用、或声明了却不在注册表里的，都会红。

## 2 条 SKIPPED（跑了但自跳过）

| 测试 | 根因 |
| --- | --- |
| `xlang_python_bridge` | 需要桥能 `dlopen` 的 Python；runner 的 PATH 上没有 |
| `xlang_java_bridge` | 需要 JDK 与 `JAVA_HOME`；runner 两者皆无 |

单次 `ctest` 汇总把它们算进分母并计为通过，`--check-junit` 读 JUnit 后要求每一条
`status="notrun"` / `status="disabled"` 都在清单里声明，否则红。

## 与 Linux 的差额

| 项 | Linux | Windows |
| --- | --- | --- |
| 注册数 | 298 | 286 |
| DISABLED | 0 | 9 |
| SKIPPED | 0 | 2（在分母内） |
| ctest 分母 | 298 | 277 |
| 预期汇总 | 100% / 0 failed out of 298 | 100% / 0 failed out of 277 |

## reduced-hub 边界（判红前必读）

Windows 引擎链接的是 **reduced hub** `src/mod/verse_dist_mod.c`：只答 `/ping`、
`/v/<id>`、`/hub`、`/api/forge`，其余路径返回 436 字节 "Wrong port!"。POSIX 引擎链接
的是完整 hub `src/platform/http_posix.c`。上面 9 条禁用正是被这条边界挡掉的协议回归。

因此，**在 Windows 端看到 hub 相关测试缺失，不要判红**——那是平台能力差异，已声明、
已核验。判红的依据只有：CTest 有真实失败、跳过守卫四条非零、`regression.js` 非零。

## 注意：CI 注释里的历史计数已过期

`.github/workflows/windows-build.yml` 与 `tools/known-skips-windows.txt` 里的注释提到
"147 registered cases"、"out of 138" 等，是旧状态的历史说明，**与当前树不符**。当前
权威口径以本文件的 286 / 277 为准（由 `CMakeLists.txt` 当前注册数推导）。检验时以实际
`ctest -N` 与汇总行为准，若与本文件不符，按偏差回报，不要直接判红或判绿。
