# Lucian Skills

复制旧会话链接，在新会话输入 `$handoff 会话链接 --review`，即可查看上次的需求、进度和待办。需要 Python 3.10+ 和本机保存的 Codex 会话记录。

### 为什么用 handoff？

- **随时换会话。** 旧会话已经关闭也能提取，无需提前保存交接文档或再发一次总结请求。
- **少带无关内容。** 在本地过滤工具输出和调试过程，用 `--budget` 限制带入新会话的历史片段大小。
- **按任务接续。** 一条会话里处理过多个问题时，按关键词或轮次选取需要的部分。
- **按需运行。** 无需后台监听、额外的 API Key 或数据库。

## [handoff · 会话上下文交接](skills/handoff/README.md)

在新会话中通过 UUID 或 `codex://threads/` 链接提取本机历史对话。无需在旧会话里额外发起总结请求。支持关键词、轮次范围和输出预算。需要 Python 3.10 或更高版本。

1.2 在超出预算时尝试把用户要求和对应的处理结果一起带入新会话。内置离线 Token 计数器和约 1.1 MiB 的词表。默认输出上限从 8,000 调整为 24,000，仍可用 `$handoff ID --budget 8000` 指定原预算。支持普通和 Zstandard 压缩的 JSONL 会话。推荐使用带 compression.zstd 的 Python 3.14+，旧版 Python 读取压缩文件需要本机已有 libzstd。

使用 `$handoff ID --followups --inspect`，可以快速定位同一轮里追加过要求的对话。

### 1.3 分段传递

沿用 `$handoff ID`。脚本增加双重上限分段和按批次补取，Skill 优先将每段作为独立工具结果返回。见[传递与验证说明](skills/handoff/README.md#13-分段传递)。分段乱序时按编号还原，缺段按需补取。

### 1.4 实验版

超出预算时优先补齐已有回答对应的用户要求，尽量保留近期结论。自动生成的单张剪贴板截图信息会缩为附件标记和用户请求。详见[选择规则](skills/handoff/README.md#14-实验版)。

### 1.5 实验版

使用 `$handoff ID --balanced --review` 试用按指令、问答和段落分配预算的策略。默认行为不变，详见[使用说明](skills/handoff/README.md#15-实验选项)。

### 安装

- 使用 CC Switch 时，添加仓库 `LucianCreativeHub/lucian-skills`，选择 `main` 分支，安装 `handoff` 并启用 Codex。
- 手动安装时，将 [skills/handoff](skills/handoff) 整个目录复制到 `~/.agents/skills/handoff`。
- 选择一种方式即可。已有其他来源的同名技能时，请先停用旧挂载，避免重复显示。

### 快速开始

在新会话中输入以下命令，将 ID 替换为实际会话 UUID。

```text
$handoff ID --review
```

建议首次只查看恢复结果。脚本只读本地历史文件，返回的片段会进入当前模型上下文。凭据遮盖与内容筛选都可能遗漏，处理敏感数据前请先在本地检查。Codex 记录格式可能随版本变化。

### 测试

在仓库根目录执行 `python -B tests/test_handoff.py`。开发者可另用 `node tests/test_delivery.mjs` 验证分段乱序与冲突处理。测试仅使用模拟数据，使用 Skill 无需安装 Node.js。
