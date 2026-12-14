# Agent 目标：实测踩坑与写法（v3.3）

> 来源：实建编程、图标、新闻三个 agent 的过程。每条都是实际报错或实际需求。

## 1. 插件不是完整 agent

**坑**：把插件目录当成交付物，用户装上后不知道从哪里开始对话、怎么验收、出了事找谁。

**写法**：交付必须覆盖六层（见 `agent-six-layers.md`）：入口、内核、平台、扩展、质量、文档。SPEC 里必须有"六层落点"表；演示要跑通"入口 → 内核 → 平台 → 扩展"。

## 2. 生成物不写厂商名

**坑**：目录、文档、演示页里带着具体运行时名字，换一个运行时就得全文改，别人也容易误以为只能跑在那一套上。

**写法**：目录用 `<id>_agent`，技能用 `<id>-sop`，文档用"运行时"描述；安装步骤写"运行时的插件目录/工具开关"，需要精确命令时单独给。

## 3. handler 返回 JSON 的判定

**坑**：工具用 `_json()` 这种本地助手包 `json.dumps`，lint 只查 handler 函数体，误报 `agent-handler-not-json`。

**修法（skill 已改）**：先收集"自身调用 dumps 的本地函数名"，handler 调用这些助手也算通过。

## 4. 纯放行的 guard

**坑**：只读 agent 的 guard 永远返回 `None`，lint 因找不到 `"action"` 误报 `agent-guard-shape`。

**修法（skill 已改）**：只有"返回了 dict 但缺少 action"才警告；没有 dict 返回视为纯放行。

## 5. 有副作用的工具要跳过冒烟

**坑**：`verify` 冒烟对每个工具调 `handler({})`。跑测试、写文件、导出 SVG 都会真的执行。

**写法**：TOOLS 条目加 `"smoke": False`。

```python
{
    "name": "run_tests",
    "schema": {...},
    "handler": handler,
    "smoke": False,
}
```

## 6. pytest 不是必装

**坑**：目标机只有 Python，没装 pytest；verify 把"没有 pytest"当成失败或跳过，测试等于没跑。

**修法（skill 已改）**：pytest 不可用时，用标准库 runner 加载 `tests/test_*.py`，逐个调用 `test_*` 函数。测试写成纯函数，不依赖 fixture。

## 7. 路径必须锁在工作区

**写法**：

```python
def _safe_path(raw: str) -> Path:
    root = Path(os.environ.get("AGENT_ROOT") or os.getcwd()).resolve()
    candidate = (root / str(raw)).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("path escapes the workspace root")
    return candidate
```

根目录用环境变量覆盖，默认当前目录。

## 8. 命令只走白名单，不拼 shell

**写法**：`subprocess.run([sys.executable, "-m", "py_compile", path], shell=False, timeout=60)`；只允许 `.py` 文件或目录。

## 9. 测试不要依赖仓库自身风格

**坑**：拿 `tools.py` 当"干净文件"，结果文件里有一行 160 字符，检查器报长行，测试失败。

**写法**：测试用自己写的临时干净文件，不要拿被测仓库的文件当 fixture。

## 10. 对话式 agent 需要三样东西

1. 写入仅在任务需要时开放，配置审批和最小作用域。
2. **对话契约**：在 SKILL.md 写清"先问什么、什么时候出计划、什么时候等确认、审批拒绝怎么办"。
3. **人格**：SOUL.md 定义说话方式与边界；没有它，模型会按默认口吻把"生成了文件"说成"功能完成"。

## 11. 多个 agent 各自一页

**坑**：把三个 agent 放在同一个演示页，读者会以为是一个产品。

**写法**：一个 agent 一个 HTML，由各自的 `build_<id>.py` 真实调用工具生成；页面里只放这个 agent 的对话和门禁结果。

## 12. 验证顺序与交付口径

1. `auto-maker lint --target agent <dir>`；
2. `auto-maker verify --target agent <dir>`；
3. `build_<id>.py` 真调用出页面；
4. 安装到运行时，做 L3 会话验收。

仅需要演示时生成页面。第四步在目标运行时进行。交付时分列"已证明 / 未证明"，不要把"装上了"写成"验收通过"。