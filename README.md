# Lucian Skills

可单独安装的 Codex 技能集合。

## [handoff · 会话上下文交接](skills/handoff/README.md)

在新会话中通过 UUID 或 `codex://threads/` 链接提取本机历史对话。无需在旧会话里额外发起总结请求。支持关键词、轮次范围和输出预算。需要 Python 3.10 或更高版本。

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

在仓库根目录执行 `python -B tests/test_handoff.py`。测试仅使用临时模拟数据。
