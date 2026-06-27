# runtime-validation-runner-v2 README

## Purpose

`runtime-validation-runner-v2` 用于驱动真实 UnifiedProMax 客户端，执行项目侧 YAML 场景，并输出结构化证据。

当前已交付能力：
- Windows UIA 驱动
- 登录页 reachability 场景
- 登录 + 验证码 + Work 页 reachability 场景
- 结构化 `result.json`
- 截图与验证码调试产物
- 基于目标窗口的离屏截图
- 不抢占用户真实鼠标/键盘的窗口消息交互

当前未交付能力：
- Linux AT-SPI 真正执行链路
- 真实外部 AI 验证码兜底

## Directory Layout

```text
runtime-validation-runner-v2/
├── SKILL.md
├── README.md
├── requirements.txt
├── references/
│   └── scenarios/
│       ├── login-template.yaml
│       └── work-template.yaml
├── scripts/
│   ├── run.py
│   ├── scenario_loader.py
│   ├── models.py
│   ├── evidence.py
│   ├── executor.py
│   ├── captcha_solver.py
│   ├── ui_driver.py
│   └── drivers/
│       ├── windows_uia.py
│       └── linux_atspi.py
└── tests/
```

## Preconditions

运行前先确认：

```powershell
python --version
python -c "import yaml, pytest"
python -c "import uiautomation; from PIL import ImageGrab"
python -c "import cv2"
```

然后安装依赖：

```powershell
python -m pip install -r .claude/skills/runtime-validation-runner-v2/requirements.txt
```

如果你从 `.codex` 镜像目录执行，把上面的 `.claude` 替换成 `.codex`。

## How To Use

### 1. 准备项目侧场景

项目真实场景放在：

```text
scripts/rva/scenarios/
```

当前项目内已有：
- `RVA-LOGIN-001.yaml`
- `RVA-WORK-001.yaml`

如果要新增场景，先从 skill 内模板复制：

```text
.claude/skills/runtime-validation-runner-v2/references/scenarios/
```

### 2. 准备统一输入配置

先复制标准模板，再填写本地环境专用值：

```text
scripts/rva/config/runtime-validation.example.yaml
```

推荐创建未纳入版本管理的本地副本，例如：

```text
scripts/rva/config/runtime-validation.local.yaml
```

### 3. 运行登录场景

```powershell
python .claude/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-LOGIN-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

### 4. 运行 Work 场景

```powershell
python .claude/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-WORK-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

如确有必要，可临时用 CLI 覆盖配置值，但不应把这些值写回场景 YAML 或业务文档。

### 5. 理解输出

标准输出会返回摘要 JSON，例如：

```json
{
  "scenario_id": "RVA-WORK-001",
  "status": "passed",
  "result_path": "build/runtime-validation/<run-id>/result.json",
  "artifact_count": 3,
  "interface_error_count": 0,
  "error": null
}
```

完整产物位于：

```text
build/runtime-validation/<run-id>/
├── result.json
├── screenshots/
├── diagnostics/
└── captcha-debug/
```

## Result Contract

`result.json` 当前核心字段：
- `run_id`
- `scenario_id`
- `platform`
- `status`
- `started_at`
- `finished_at`
- `steps`
- `artifacts`
- `error`
- `assertions`
- `diagnostics`
- `input_profile`

不要在多个地方各自扩字段。统一在 `scripts/evidence.py` 里扩。

`diagnostics` 至少应包含：
- 日志来源列表
- 缺失日志路径列表
- 接口相关报错摘录
- 错误/告警数量
- 日志分析摘要

## Runtime Interaction Policy

- 所有截图默认必须来自目标客户端窗口的离屏抓图，不允许回退到整屏或前景窗口截图。
- 所有交互默认不得占用用户真实鼠标或键盘。
- 若 `ValuePattern` / `InvokePattern` 可用，优先使用控件能力。
- 若必须走坐标交互，使用窗口消息注入，不移动系统真实鼠标。
- `send_keys` 仅允许非侵入式实现；没有安全实现时应显式失败，而不是退回全局键盘注入。
- Work 类场景在等待 `work.main.content` 时，应自动处理可选升级弹窗，不要求每个场景手写重复步骤。

## Selector Rules

定位硬约束：
- 只允许 `Accessible.id`
- 或 `Accessible.name`
- 禁止 fallback、顺序猜测、结构猜测

当前项目依赖的关键锚点：
- `login.username.input`
- `login.password.input`
- `login.endpoint.input`
- `login.submit.button`
- `captcha.background.image`
- `captcha.slider.piece`
- `captcha.slider.track`
- `captcha.slider.handle`
- `work.main.content`

`Accessible.name` 统一使用英文、用户可理解的文本。

## How To Extend

### 扩展新场景

适用条件：
- 只是复用现有 action 组合

做法：
1. 从 `references/scenarios/*.yaml` 复制模板
2. 放到 `scripts/rva/scenarios/`
3. 替换可执行文件路径、窗口标题、控件锚点
4. 真实运行验证

如果只是新增场景，不要改 Python。

### 扩展新 action

适用条件：
- 现有 action 不够表达新交互

做法：
1. 在 `scripts/executor.py` 增加新的 action handler
2. 如果需要新驱动能力，先在 `scripts/ui_driver.py` 增加抽象接口
3. 再在 `scripts/drivers/windows_uia.py` 增加对应实现
4. 补单元测试
5. 更新 `SKILL.md` 和本 README

先扩抽象，再扩实现，不要直接把平台细节塞进 executor。

### 扩展新平台

适用条件：
- 需要 Linux / AT-SPI

做法：
1. 在 `scripts/ui_driver.py` 复用现有抽象接口
2. 在 `scripts/drivers/linux_atspi.py` 实现同名能力
3. 在 `run.py` 增加平台选择
4. 补平台专属测试与真实验证

不要为新平台修改项目侧 YAML 结构，优先保持场景契约稳定。

### 扩展验证码策略

优先级：
1. OpenCV
2. 明确的占位兜底 contract
3. 最后才考虑真实外部模型

做法：
1. 先在 `scripts/captcha_solver.py` 内扩算法
2. 保持返回值 contract 稳定
3. 不放宽成功判定

成功标准仍然是：
- 拖动后验证码背景消失
- 或后续页面锚点可见

## Testing

全量测试：

```powershell
python -m pytest .claude/skills/runtime-validation-runner-v2/tests -q
```

编码检查：

```powershell
python tools/check_text_encoding.py .claude/skills/runtime-validation-runner-v2
```

项目侧真实场景验证：

```powershell
python .claude/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-LOGIN-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml

python .claude/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-WORK-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

## Maintenance Notes

- `.claude` 是主维护目录
- `.codex` 是镜像副本，必须保持一致
- 每次改 `.claude/skills/runtime-validation-runner-v2/` 后，同步 `.codex/skills/runtime-validation-runner-v2/`
- 不要把 `build/`、`__pycache__/` 这类运行产物带进 skill 目录提交面
