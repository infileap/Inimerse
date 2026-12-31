# let 词法绑定与块级遮蔽

`let` 为 `.im` 增加块级词法绑定与显式遮蔽；普通赋值仍保持原有全局变量与最近绑定的规则。该特性不引入新的值表示，只在前端做名字解析与 alpha-renaming。

## 语义

- `let name = expr` 在所在块创建新绑定；同一块重复声明或与参数同名报 `duplicate binding '<name>' in the same block`。
- 内层块（`if`/`while`/`for`/`repeat`/`do`/`try` 的块）可遮蔽外层绑定，退出块后恢复外层；`for` body 每轮创建新的绑定。
- `let x = x + 1` 的右侧先读取外层 `x` 再建立新绑定；普通赋值写到最近的词法绑定。
- `let name: T = expr` 暂不支持类型标注：C 与自举前端均报 `let type annotations are not supported yet`。

## 实现

- C 前端：`src/lexer/lexer.c`/`.h` 新增 `TOK_LET`，`src/parser/ast.h` 新增 `STMT_LET`，`src/parser/parser.c` 的 `parse_let` 解析绑定与拒绝类型标注，`src/compiler/compiler.c` 的 `lower_lets` 在编译前对词法作用域做唯一名重命名并检查同块重名；`for` body 在 `lower_lets` 中按嵌套块处理。
- 自举前端：`selfhost/parser.im` 解析 `let`，`selfhost/compiler.im` 实现同样的块作用域、重复诊断、赋值寻址与闭包/线程快照语义；负例位于 `selfhost/tests/negative/`。
- 运行时仍使用全局槽表，`let` 名字仅通过内部唯一名隔离；不改变 VM 指令集。

## 验证

- `vtest/let_scope_v07.imt` 与 `vtest/let_duplicate_v07.imt` 分别由 CTest `let_scope_runtime`、`let_duplicate_runtime` 覆盖（后者断言 `duplicate binding 'a' in the same block` 并以 `--exit 1` 退出）。
- `selfhost_compare.py --check`：`20 target(s) byte-identical, 23 skipped`；新增 `selfhost/tests/let_shadow.im` 与 C 路径逐字节一致。
- `dec_selfcompile_probe.py --bin build/inimerse`：`fixed point OK`；文本 sha256 `015971c40efc7ba7652e76091cfd8f97a134f58342ada1a0e478238c894a31d8`（18,406 行 / 318,985 B），镜像 sha256 `534528137a7b1a3a17772caf004419cbbb0557b4984a34f12738122f5d022978`（7,942 行 / 278,358 B）。
- 基线重取：`src/` 72,144 行 / `.c` 68,660 行；`selfhost/` 58 个 `.im` / 5,868 行；仓库 `.im` 412 个。
- CTest 注册：新增 `let_scope_runtime`、`let_duplicate_runtime` 后总数 309；`tools/gate.sh` 的 `EXP_CTEST` 已同步。

## 已知边界

- 不改变原有 `int x = 1` 等类型标注装饰语义（类型信息仍被丢弃）。
- 自举前端当前不支持 label/lambda 语法，相关作用域逻辑无法在自举侧实测；自举侧重复绑定诊断当前打印错误后继续执行（与原有 parser 诊断约定一致），C 侧以 `--exit 1` 退出。
- `let` 绑定占用全局槽，不涉及堆分配或新 VM 对象；不承诺运行时性能变化。
