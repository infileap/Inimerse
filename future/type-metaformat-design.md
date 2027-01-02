# 类型 = 集合与元格式设计草案

> **状态：D1 原型已接入（E1 设计仍为唯一蓝图）。** 2027-01-02 起 `src/types/metaformat.c` 提供固定位宽子集的 C 验证器、独立文本解析器与进程内注册表；C 前端/自举前端已接入 D1a 语法（`format` 声明、`@size`/`@align`/`@endian`/`@version`、`@bits`、`bits:` 能力、`bool`/`reserved`）；C 引擎提供只读布局自省内置（`format_has`/`format_bits`/`format_align`/`format_endian`/`format_version`/`format_field_*`、`format_storage_class`），Inim OS 自测已消费；**尚未实现** pack/unpack、命名集合字段类型（D1b）、`requires`/变量长/浮点/向量、selfhost/AOT/wasm/优化器接入。
>
> 相关但不等价的既成裁定见 [TYPESET_V06.md](../docs/TYPESET_V06.md)、[PLAN_V06.md](../docs/PLAN_V06.md)、[PLAN_V07.md](../docs/PLAN_V07.md)、[language-extension-roadmap.md](language-extension-roadmap.md) 与 [infiverse-inim-os-summary.md](infiverse-inim-os-summary.md)。实现状态以 [STATUS.md](../docs/STATUS.md) 为准。

## 1. 已有设想与历史来源

- **U387 / U389**：元格式的原始六项能力是存储占用（字节或比特）、可作为集合扩增、按位提取、运算符重载、内置加解密、声明式零成本构造；U389 允许以元格式为基础用集合定义新类型。
- **v0.6 裁定**：`PLAN_V06.md` 只把“类型宽度声明与编译期校验（R3）”纳入 v0.6，其余元格式能力另立一条路线；`PLAN_V07.md` 把标准库、宏、元格式归入 v0.6，v0.7 不碰。
- **集合类型基础**：`TYPESET_V06.md` 的 R1–R6 已规定 `type NAME = <集合表达式>`、集合代数、`int/int32/...` 作为 `Z` 的有界子集、范围收窄需要证明、固定宽度只用于 ABI/序列化边界、越界报错不回绕。
- **小数位约束**：旧 `Float1..9` / `float1..9` 已决定移出核心，改为谓词类型；仓库里已有 `type float2 = {x in R | x*100 in Z}` 的先例。
- **错误码**：`ERROR_CODES_V06.md` 记录“错误码由元格式类型承载而非裸整数”的裁定，但该裁定只要求 R3 部分。
- **布局纪律**：Infiverse 设计摘要要求元格式写明对齐、端序、版本与兼容说明。
- **现状缺口**：`Value` 仍是固定大小的运行时值，没有语言层 pointer 类型；集合内核与 VM 的 `SetObj` 并行；任意精度整数/有理数、十进制和通用浮点塔尚未实现；`FloatN` 仍留在 VM 内置表中；元格式声明、位段分配与用户运算符均未实现。

## 2. 三层模型

为避免把“无限数学集合”和“固定位宽存储”混为一谈，本草案把每个类型拆成三个可分别检查的部分：

1. **语义类型（集合）**：`type Name = <集合表达式>`，描述值能取什么。
2. **表示格式（元格式）**：`format Name { ... }`，描述值在内存/字节流中的总位数、每一位的归属、对齐、端序、有效值谓词和版本。
3. **运算表**：类型或格式上声明的 `op`，描述运算符的签名、结果类型、精确性/舍入/报错语义。

一个可在机器上存储的类型必须同时有语义集合和兼容的表示格式；没有固定宽度的集合（如 `Z`、`Q`、`R`、任意长度字符串）只能使用变长/任意精度格式，不能被静默压进固定位宽。语义集合是“可接受值的范围”，格式是“这些值的一种编码”；格式可以比集合窄（此时类型实际上是该格式附带的值集约束，必须显式写出），但不能声称表示整个无限集合。

## 3. 根类型与有限类型

### 3.1 根类型

- `Z`：数学整数集合，实现目标为任意精度整数；`Z+`、`Z-`、`N`（含 0）是子集。
- `Q`：数学有理数集合，`Q+`、`Q-` 是子集；实现目标为任意精度有理数，四则运算无浮点误差。
- `R`：数学实数集合，包含 `Q` 以及 `π`、`e` 等无理常数；`Z ⊂ Q ⊂ R`。
- **实现口径必须先说明**：真 `R` 在有限机器上不可完整编码，一般实数相等/序关系也不可判定。`R` 只能作为理想语义集合；运行时必须选择可计算表示（符号表达式、带误差界的近似、bigfloat 等）和明确的舍入/报错策略。`Z`、`Q` 所谓“无限存储”是任意精度、按需分配，不是物理无限内存。

### 3.2 有限类型与包含关系

- `int`（默认 `int64`）及其派生 `int32`、`i8` 等是 `Z` 的有界子集：`int64 = Z ∩ [-2^63, 2^63-1]`，依此类推。
- `dec`（默认 `dec64`，具体采用 IEEE decimal64 或自定义十进制格式待定）是十进制可表示数值的集合，语义上属于 `Q`；其“十进制无误差”指十进制有限小数在给定精度内可精确表示、十进制运算按声明的舍入模式进行，不是任意精度无误差。
- `float`（默认 `float64`）是二进制浮点格式可表示的数值集合；`float32`、`float64` 等是其宽度实例。其值为二进制有理数，作为实数的近似属于 `R`；运算结果是舍入后的浮点值。
- 包含关系方向为 `int ⊂ Z`、`dec ⊂ Q`、`float ⊂ R`。反过来把 `Z` 的值装进 `int` 必须证明落在区间内；不能靠类型名字静默完成。
- **有限值与特殊值口径**：本草案集合表达式中的 `f32`/`f64`/`dec64` 默认指其**有限数值子集**（需要强调时写 `f32_finite`、`dec64_finite`）；IEEE 的 NaN、±Infinity 不属于 `Q` 或 `R`，必须作为单独的非数字标记或联合类型声明，不能参与 `R ∩ f32`、`Q ∩ dec` 或收窄证明。若要表示完整 IEEE 位型，可显式写 `f32_ieee = f32_finite ∪ NonFinite`，并对 NaN/Inf 的比较、传播和报错语义单独定义。
- `floatx` 的替代方案是集合交集/谓词，不复用 `float2` 这类名字。例如两位小数约束可写为：
  - `type fixed2 = dec ∩ { x ∈ Q | 100 * x ∈ Z }`
  - `type fixed3 = dec ∩ { x ∈ Q | 1000 * x ∈ Z }`
  
  这样类型仍然是一个集合，表示格式可选 `dec64` 并附带“构造/写入/解码后必须满足谓词”的检查；结果离开集合时按运算策略报错或舍入，不能自动改名成另一个 `floatx`。

### 3.3 编译器收窄

- 编译期对集合做区间/包含分析；只有当表达式集合已证明是目标窄集合的子集时，才把无限/宽类型收窄为 `int32`、`dec64`、`float32` 等。
- 证明不足时保留任意精度/宽表示，或在边界插入运行时检查；不得丢弃检查，也不得静默截断。
- 算术结果必须属于结果类型集合；越界/不满足谓词时必须报错或按显式舍入策略处理。
- `Z`/`Q`/`R` 作为函数签名时可接受子集值（例如 `int` 值可以作为 `Z` 传入）；反方向需要有证明或显式转换/运行时检查。

## 4. 元格式

### 4.1 布局声明

建议格式声明显式给出总位数、对齐、端序、版本、每一 bit 的归属和有效性谓词。所有字段必须恰好覆盖 0..total_bits-1，或明确标为 padding/reserved；不允许隐含位。

```text
format IPv4 @size(32) @align(4) @endian(big) @version(1) {
    version: u4  @bits(0..3)
    ihl:     u4  @bits(4..7)
    dscp:    u6  @bits(8..13)
    ecn:     u2  @bits(14..15)
    total:   u16 @bits(16..31)
    requires version == 4
}
```

变长格式（字符串、正则约束类型）不能用固定 `@size` 伪装；必须声明长度字段、数据关系或 fat pointer。

```text
format Email @variable {
    len:   u32 @bits(0..31)
    bytes: [u8; len]
    requires matches(RE_EMAIL, decode_str(bytes))
}
```

### 4.2 有限表示示例（不能静默收窄 `R`）

```text
type Vec3f = (R ∩ f32_finite) × (R ∩ f32_finite) × (R ∩ f32_finite)

format Vec3f @size(96) @align(4) @endian(native) {
    x: f32 @bits(0..31)
    y: f32 @bits(32..63)
    z: f32 @bits(64..95)
}
```

这里 `Vec3f` 的集合已经显式采用 `f32_finite` 网格；若声明 `type Vec3 = R × R × R`，则它没有固定 96 位格式，必须选择任意精度/变长表示或先显式写出收窄。这一区分落实 `TYPESET_V06.md` R4 的“收窄必须可证明，不可证明则保留符号表示加运行时检查”。

### 4.3 位操作能力（由类型声明，不是全局内建）

位运算是格式/类型契约的一部分：只有声明了位操作集合的类型才接受对应运算，其他类型在编译期直接拒绝。运算名沿用 `PLAN_V07` V1 的函数名，不新增运算符符号。

- 内置 `Z` 的格式声明 `bit_and`、`bit_or`、`bit_xor`、`bit_not`、`shl`、`shr` 六项，语义保持 `PLAN_V07` V2：按补码延伸到无限位，`shl` 变长且无溢出，`shr` 为算术右移。
- 定宽格式（`int32`、`u32`、`@bits(n)` 等）若要支持位运算，必须在自身格式中声明能力、宽度、补码/符号解释、移位越界与丢弃高位的策略；`bit_not` 只在声明的宽度内翻转，默认不允许隐式截断，溢出/移位越界是错误，只有显式 `wrap` 策略才回绕。
- `dec`/`float`、字符串、记录和指针默认不能做位运算；格式若声明了明确位级语义，才可以加入自己的位操作能力。按 `@bits` 位段取值/写入的 `bit_extract`/`bit_insert` 也必须由格式声明，保留位和 padding 不得被无意写入。
- 受限集合类型（如 `int ∩ [0~999]`）不能仅凭格式有位能力就接受所有位结果；结果必须满足集合谓词，或类型显式声明 `wrap`/报错策略。
- 能力表草图：

```text
format u32 @size(32) {
    bits: bit_and, bit_or, bit_xor, bit_not, shl, shr, bit_extract, bit_insert
    ...
}

format RGB24 @size(24) {
    r: u8 @bits(0..7)
    g: u8 @bits(8..15)
    b: u8 @bits(16..23)
    bits: bit_and, bit_or, bit_xor, bit_extract, bit_insert
}
```

- 没有 `bits:` 声明的类型，即使物理上由位组成，也不自动继承位运算；这使位操作成为元格式契约的一部分，而不是全局裸位操作。

### 4.4 运算符重载

```text
format Vec3f @size(96) ... {
    x: f32 @bits(0..31)
    y: f32 @bits(32..63)
    z: f32 @bits(64..95)

    op + (a: Vec3f, b: Vec3f) -> Vec3f { ... }
    op - (a: Vec3f, b: Vec3f) -> Vec3f { ... }
    op dot(a: Vec3f, b: Vec3f) -> (R ∩ f32_finite) { ... }
    op cross(a: Vec3f, b: Vec3f) -> Vec3f { ... }
}
```

- `op` 的签名以集合表达；结果必须能被结果类型的集合接纳，否则声明处需明确报错/舍入/转换策略。
- 运算符优先级和结合性由语言固定；重载只解析操作数集合匹配，存在多个同样匹配的实现时要求显式消歧。
- 运算实现可以是编译器内建、脱糖后的函数或用户代码；本草案不规定宏/模板级代码生成，留给宏机制设计。
- 运算结果是否保留类型不变量（如 `fixed2` 的小数位）必须在运算语义中写明。

### 4.5 向量、复数与字符串类型

- 向量/复数可定义为乘积集合；选择 `f32`、`f64`、`dec64` 或任意精度表示时，集合与格式一起声明，不能只在格式里改变精度。
- 复数示例：

```text
type Complexf = (R ∩ f32_finite) × (R ∩ f32_finite)

format Complexf @size(64) @align(4) {
    re: f32 @bits(0..31)
    im: f32 @bits(32..63)
    op + (a: Complexf, b: Complexf) -> Complexf { ... }
    op * (a: Complexf, b: Complexf) -> Complexf { ... }
}
```

- 正则邮箱是“值谓词 + 字符串布局”的类型：集合定义负责“哪些字符串合法”，表示格式负责长度/编码；构造、赋值、反序列化和外部输入入口都要验证谓词。正则成员关系可判定，但应在哪一层检查需与错误处理设计对齐。

### 4.6 指针（只保留安全核心）

当前 VM 的 `Value.ptr` 是承载字符串/数组/集合/闭包等对象的 opaque 句柄，不是语言层 pointer 类型。本草案把语言层指针收敛为安全核心：引用一个存活的值/对象并读写它、身份比较、取字段或下标；明确删除裸地址、`addr_of`、`ptr_add`/指针算术、指针与整数互转、指针类型重解释、空指针解引用，以及用 `@unsafe(borrow)` 为裸指针/空指针取得逃逸的做法。

- `ptr<T>`（也可写作 `ref<T>`）是 VM 托管或借用检查的 opaque 句柄，不是内存地址；非空时保证指向类型为 `T` 的存活值，只比较句柄身份，不做整数运算。
- 可空引用用显式可空类型（如 `Option<ptr<T>>` 或 `T?`）表达；解引用前必须检查，不在语言层引入裸 `null` 地址。
- `slice<T>` 保留“指针 + 长度”的 fat pointer 核心用法：`{ptr, len}`；下标/切片有边界检查，失效引用由生命周期或借用检查拒绝。
- 元格式仍定义句柄的存储宽度、位归属和有效性谓词，但位模式是 opaque 句柄，不暴露为目标地址：

```text
format Ptr<T> @size(64) @opaque {
    id: u64 @bits(0..63)
    requires id != 0        // 可空性由外层 Option 表示；非空指针的 id 不能是 0
}

format Slice<T> @size(128) @opaque {
    ptr: Ptr<T> @bits(0..63)
    len: u64    @bits(64..127)
}
```

- 指针不做位运算，不参与 `R/Q/Z` 数值塔，也不能被重解释为整数；跨 FFI/外部对象的边界若需要原生句柄，应作为单独的外部句柄类型声明，而不是给语言内 `ptr<T>` 增加裸地址能力。
- 指针待裁定项收敛为：句柄宽度与是否带 tag、非空编码、GC/所有权/生命周期与借用检查规则、跨线程/FFI 的有效性；裸指针与指针相关的 `@unsafe` 逃逸不再作为选项。`@unsafe` 作为 V10 的“必须点名的保证放弃标记”仍保留在语言层另行裁定（见 §4.7），但不用于绕过安全指针的借用/边界检查。
- **安全优先**：在 safe 操作（边界、空值、类型、初始化、生命周期、借用与指针有效性）被验证为确实安全之前，不研究、不实现任何 `@unsafe` 逃逸；不能用 `@unsafe` 掩盖缺失的 safe 检查。

### 4.7 从 iasm 继承的精华

iasm 的安全设计原则进入元格式；裸内存与不安全逃逸不进入。

- **类型化存储单元**：iasm 虚拟层的“寄存器带集合类型”映射为元格式字段/槽位的集合类型、宽度和归属；集合约束是类型的一部分。
- **所有权与借用**：iasm 的“安全内存访问（借用而非裸指针）”映射为安全 `ptr<T>`/`slice<T>` 与生命周期/借用检查；删除裸指针、地址算术与指针相关的 `@unsafe(borrow)` 逃逸，但保留 `@unsafe` 作为独立的安全契约标记。
- **运算直通底层**：iasm 的“与汇编助记符一致的运算”映射为 `bit_and`/`bit_or`/`bit_xor`/`bit_not`/`shl`/`shr` 的能力表和格式声明；运算由格式声明并映射到后端，不把物理寄存器语法作为用户层接口。
- **集合约束驱动代码生成**：iasm V9 的“指令选择必须读到集合约束、只改约束也能证明产物变化”映射为集合与 `@bits` 宽度作为收窄/后端选择的输入；仍需代码生成实现验证。
- **表示透明**：iasm 的 NaN Boxing 透明原则映射为“用户运算看到集合语义值，NaN Boxing/句柄装箱属于 VM 表示层，不泄漏到元格式运算定义”；`f32` 的 NaN/Inf 按 §3.2 作为非数值标记单独声明。
- **显式保证标记**：iasm V10 已裁定 `@unsafe` 不是一个“层”，而是必须点名“这一段放弃了哪几条保证”的标记（如 `@unsafe(borrow, bounds)`；裸 `@unsafe` 拒绝）；层二“看得见硬件”不需要 `@unsafe`。元格式仅保留这个可审计的命名原则作为未来契约；**按安全优先原则，在 safe 操作安全基线完成前不研究、不实现、不开放任何 `@unsafe` 逃逸**。安全指针的借用/边界检查不能靠 `@unsafe(borrow)` 重开裸指针逃逸；哪些非指针保证（bounds/sets/overflow/init 等）在元格式中开放仍需裁定。
- **可读的硬件对应**：iasm 的“看得见寄存器/指令”目标保留为编译器后端的 lowering/反汇编视图（例如每个格式操作对应哪些内建或指令）；用户不能借该视图绕过安全指针、位操作能力与已删除的指针/裸内存逃逸检查。
- **不继承**：`@asm.phys` 作为用户可写的物理寄存器层、`addr_of`/`ptr_add`、裸指针重解释、空指针解引用与用 `@unsafe(borrow)` 为裸指针开逃逸；物理层的“看得见硬件”由上一项后端 lowering 视图承接。`@unsafe` 的 V10 命名保证机制不删除，见上一项。若以后需要独立的汇编级优化回路，应作为编译器后端工具链单独设计，不混入元格式表面语法。

## 5. 与编译器、class 和脱糖的关系

- 现有 `class` 形状前端可对应“记录/乘积集合”的 P0 语义；元格式负责它的存储布局，运算表负责方法/运算符。class 的组合（并/交/差）是集合层操作，不能由位布局替代。
- `Z/Q/R` 的任意精度表示与 `dec/float` 的固定/变长表示都进入数值塔；现有 `Int/BigInt/Rational/Dec/BigFloat` 规划仍需落地，不能只靠类型名。
- 元格式还要声明位操作能力表与安全指针/借用约束：没有声明位能力的类型拒绝位运算；iasm 的虚拟寄存器、所有权、集合约束直通、NaN Boxing 透明与 `@unsafe` 命名保证机制进入语义，裸指针、地址算术和指针相关的 `@unsafe(borrow)` 逃逸不进入。
- 编译器需要新增：类型/格式声明解析、集合包含/收窄检查、位段布局验证（无重叠、无溢出、总宽一致）、位操作能力校验、安全指针/借用检查、谓词检查插入、运算重载消歧、与现有 `--desugar`/`--lang`/`--show-markers` 选项的接线。
- 本草案不改动已有已实现语法和 `TYPESET_V06.md` 已裁定的 R1–R6；若要改变 `int`/`dec`/`float` 的现行实现，需先经过版本裁定。

## 6. 分阶段建议

- **D0（当前）**：完成本设计草案，明确集合/格式/运算三层的接口与冲突点。
- **D1**：实现声明解析与静态检查原型，至少支持固定位宽字段、padding/reserved、总宽校验、集合包含检查和 `bits:` 位操作能力校验。
- **D2**：实现 `dec`/`fixedN` 谓词检查、一个用户运算重载与位操作/位段测试；把向量/复数作为标准库测试用例；给出安全 `ptr<T>`/`slice<T>` 的最小格式/检查原型。
- **D3**：任意精度 `Z/Q` 与近似 `R` 的运行时表示、收窄优化与运行时边界检查；安全指针的所有权/借用规则、正则类型与 iasm 的后端 lowering 视图。

每一阶段进入交付前，必须先写入 [`docs/STATUS.md`](../docs/STATUS.md) 并附可重复的测试命令。

## 7. 待决问题

1. `R` 是纯理想集合，还是需要具体运行时表示（符号、误差区间、bigfloat）？精度和舍入模式如何声明？
2. `Z/Q` 运行时默认任意精度，还是默认窄化、仅在无法证明时提升？收窄失败是报错、提升还是保留符号表示？
3. `dec`/`float` 的位数、精度、舍入模式和溢出行为；是否采用 IEEE decimal64/float，以及语言类型是否默认只含有限值、NaN/±Infinity 作为何种单独标记/联合。
4. 元格式是否只定义布局与基本运算，还是包含宏/代码生成能力？与 `@unfold`、脱糖的边界如何划分？
5. 安全指针的句柄宽度/可选 tag、可空编码、GC/所有权/生命周期与借用检查规则、跨线程/FFI 有效性如何落地？
6. 正则/谓词类型在编译期证明还是运行期检查，错误码和错误类型如何承载？
7. 若所有类型都必须是集合，函数类型、可变资源、线程/通道等非值类型如何声明集合与布局？
8. 定宽位运算的溢出/移位/回绕策略与 `bits:` 能力表语法；iasm 的物理寄存器/反汇编视图如何限定在后端而不回到用户表面语法？
9. `@unsafe` 作为 V10 的“必须点名的保证放弃标记”保留后，哪些保证（bounds/sets/overflow/init/borrow 等）允许在元格式中开放、是否禁止对安全指针使用 `@unsafe(borrow)`，需要重新裁定；在该裁定与 safe 操作安全基线完成前不研究/不实现任何 `@unsafe` 逃逸。

## 8. D1 B 布局分类（已实现，2027-01-02）

- 在保持 D1a 语义不变的前提下，新增只读的布局分类查询 `format_storage_class(name)`，返回 `native`/`byte`/`nibble`/`bit`：
  - `native`：总宽是 8/16/32/64 之一，且 `@align` 等于总宽（天然字对齐，后端可直接做定宽载入/存储优化）。
  - `byte`：总宽是 8 的倍数且对齐至少 8 位（起始偏移落在字节边界）。
  - `nibble`：总宽是 4 的倍数且对齐至少 4 位。
  - `bit`：其余（紧凑位流，需要位移/掩码或两位宽度打包）。
- 该分类只依赖 `@size` 与 `@align`，不改变字段的位寻址、集合域或错误诊断；C 的 `typeset_probe` 与 Inim OS 的 P1 selftest 覆盖四类代表格式。
- B 轮允许的 `@align` 仍以 bit 为单位，必须是 2 的幂并整除总宽；非字节总宽继续由 `bit`/`nibble` 类承载。D1b（命名集合字段）、pack/unpack、`requires`/变长、selfhost/AOT/wasm/优化器接入仍未实现。


## D1b named-set field types (C frontend slice)

The C parser now accepts a named integer set type as a field type (for
example `type Color = Z * [0~3]` and `c: Color @bits(0..1)`).  The compiler
resolves the set against the collect_decls named-type table, computes the
minimal signed/unsigned width of its values, and rewrites the type token to
canonical `uW`/`iW` before the existing width/overlap/domain checks and the
runtime `__format_register` string.  An unknown or non-integer named type is a
compile error.  The selfhost frontend does not implement this slice yet; the C
engine (and Inim OS) exercises it in `tools/metaformat_syntax.test.py` and
`examples/inim_os/desktop.im`.
