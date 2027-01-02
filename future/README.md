# future/ — 研究性愿景与设计草案

> **本目录保存设计与愿景，不代表实现状态。**
> 实现状态、路线图与版本裁定以 [../docs/STATUS.md](../docs/STATUS.md) 为唯一权威；
> 语言、API 与平台事实见 [../docs/API.md](../docs/API.md)。

仓库约定：`future/` 保存研究性愿景和设计草案；**已进入交付承诺的内容必须同步到版本路线图**（[`docs/STATUS.md`](../docs/STATUS.md)）**并补充可重复构建/测试命令**。

---

## 保留的 9 份指导文件

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| [infiverse-inim-os-summary.md](infiverse-inim-os-summary.md) | 概念白皮书（§1–§101，21 503 行） | Infiverse 与 Inim OS 的完整概念与技术路线。**必须遵守其自身声明**：「除非特别注明，"规划"不代表已经实现」。其中 **§64 的证据等级（E0–E6）** 与 **§67 的需求追踪格式** 是全仓库诚实化口径的来源 |
| [inim-os-capability-tiers.md](inim-os-capability-tiers.md) | 设计草案（2026-12-29，**design only**，E1） | Inim OS 四层能力分级 V0–V3（原生 / 宿主内嵌体验版 / 子实例 / 叶子）与“受限层向上一级借力”的规范；不裁决 Layer/VerseGroup 容器归属，也不表示引擎已实现 |
| [愿景.md](愿景.md) | 愿景总纲 | 「Infiverse 完全构想」——宇宙常数宣言与多元宇宙协议的价值主张 |
| [优化路线pro.md](优化路线pro.md) | 性能设计 | 「Inimerse 极致优化计划书（完整版）」——算法层、编译器、JIT、汇编接口、基准标准、安全与性能平衡 |
| [multi-agent-coordination-bridge.md](multi-agent-coordination-bridge.md) | 设计草案（624 行，**design only**） | 「多智能体协调桥接层设计：Slipstream / G²CP ↔ CRP · Verse Layer · UPP」——把 G²CP 的言语行为信封与社会承诺**投影**到既有的 CRP（能力令牌 / 会话 / 事件环）、Verse Layer（哈希链 / 外部锚点）、UPP（宿主生命周期）之上，用 SLIP 作线上词法。**不新增第五套机制、不含引擎代码改动**；状态 = `设计未实现` / E1，路线图条目见 [`docs/STATUS.md`](../docs/STATUS.md) §9.3 |
| [language-extension-roadmap.md](language-extension-roadmap.md) | 设计草案（2026-12-29，**design only**，E1） | 语言/编译器扩展路线图：标记与标签、带位置映射的脱糖/展开、编译选项、`eidos`→`class` 与 `&`/`|`/`-` 复杂组合、宏机制调研与性能目标；新增 `let` 显式遮蔽规则与“先保证 safe 操作安全、再研究 `@unsafe`”的安全优先原则；记录已核实事实、分阶段计划与未决决策。**不代表已实现**，不替代 `docs/STATUS.md` |
| [macro-design.md](macro-design.md) | 设计草案（2027-01-01，**design only**，E1） | 宏机制候选方案：token-tree/非类型化 AST 片段、卫生规则、展开上限、位置映射链、与标记/脱糖/class 的边界，以及待用户裁定的语法与阶段问题；不代表已实现 |
| [infiverse-2d-edition.md](infiverse-2d-edition.md) | 设计草案（2026-12-30，**design only**，E1） | Infiverse 2D 版的图形/游戏等级路线；新增 **L2.5（2.5D）**：2D 逻辑权威 + 等距/斜 45°/俯视投影 + 存档/回放/多人同步，面向经典网游、MOBA、战棋。给出当前 2D 基线、P0–P2 验收口径与待决问题；不代表已实现 |
| [type-metaformat-design.md](type-metaformat-design.md) | 设计草案（2026-12-31，**design only**，E1；2027-01-02 起有 C 层 D1 固定位宽验证/文本解析原型） | 类型=集合与元格式：语义集合、表示格式、运算符表三层模型；Z/Q/R 与 int/dec/float 的关系、小数位谓词替代 floatx、位段布局与用户运算、元格式位操作能力表、安全指针（裸指针/指针逃逸删除）、iasm 安全精华与 `@unsafe` 命名保证机制；列出实现差距与待决问题；不代表语言层已实现 |

## 已归档

其余 7 份（`Inim OS总纲.md`、`Inim OS特性.md`、`优化路线.md`、`函数式和错误处理.md`、`前沿.md`、`集合化.md`、`面对对象.md`）已移入 [archive/](archive/)，见 [archive/README.md](archive/README.md)。

## 使用约定

1. **不得**把本目录的内容表述为已实现功能。白皮书 §64.7 明确：「白皮书不得把讨论中方案写成已具备功能」。
2. 白皮书的章节编号（`§N`）在讨论中可直接引用，但引用时必须区分**规范要求**与**现状描述**。
3. 若要推动其中一项进入交付，先写成 [`docs/STATUS.md`](../docs/STATUS.md) 的路线图条目，并附上可重复的验收命令。
4. 白皮书 §77 的要求仍然有效：**下一阶段不再增加概念数量**，先选「一个最小 Layer、一个临时副本、一个服务器插件、一个客户端模组、一个训练沙盒」，验证创建·进入·同步·排空·恢复·撤销·回放。
