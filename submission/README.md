# 代码智能体运行框架

按需求设计方案、编写代码并检查结果的 Harness，基于 OpenAI 兼容接口与 function calling 工具调用（`search` / `read` / `edit` / `run` / `finish`）。评测数据集为 SWE-bench Lite。本目录为 V0 初版源码，`changes/1.patch` 与 `changes/2.patch` 依次应用可重建 V1 与 V2。

## 依赖与安装

Python 3.10+，需要 git。

```bash
pip install openai python-dotenv
```

若要从 HuggingFace 直接按变体名加载 SWE-bench 题目，另需 `pip install datasets`。

## 环境变量

在项目根目录创建 `.env` 并填写（压缩包不含 `.env`，请勿提交密钥）：

| 变量名 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | 模型 API 密钥，必填 |
| `OPENAI_BASE_URL` | OpenAI 兼容接口地址，默认 `https://api.stepfun.com/v1` |
| `IMPROVE_MODEL` | 可选，RSI 改进阶段使用的模型名，留空则沿用 `config.json` 的 `model` |
| `PROXY` | 可选，访问 GitHub / HuggingFace 的代理地址，如 `http://127.0.0.1:7890` |

## 配置

`config.json` 三个版本共用：

- `model`：模型名，如 `step-3.5-flash`
- `params`：传给聊天接口的参数对象，如 `{"temperature": 0.0, "max_tokens": 4096}`
- `limit`：每题工具调用上限（正整数）
- `metric`：过程指标名，内置 `repeat_reads`（相同位置与哈希的成功读取，从第二次起计为重复）

## 运行

按指定版本运行一道题，日志 `runs.jsonl` 与结果 `results.jsonl` 写入 `--output-dir`：

```bash
python run.py --instance-id pvlib__pvlib-python-1764 --version V0 \
    --dataset lite --output-dir runs/v0_dev --limit 30 --time-budget 900
```

- `--instance-id`：题单中的 `instance_id`
- `--version`：`V0` / `V1` / `V2`，写入日志与结果
- `--dataset`：默认 `lite`（SWE-bench Lite），也可指向本地 JSONL 题目文件（每行含 `instance_id`、`repo`、`base_commit`、`problem_statement`），或填其他变体名 `verified`、`multilingual`、`multimodal`、`full`
- `--output-dir`：该题日志与结果的写入目录
- `--repo-cache`：项目代码克隆缓存目录，默认 `datasets/repos`
- `--limit`：临时覆盖 `config.json` 的调用上限
- `--time-budget`：单题时间预算（秒）

框架按 `base_commit` 准备项目代码，不向模型提供参考补丁与评测用例；每题从空会话开始，逐步记录操作与结果，收到 `finish` 或用完调用次数时保存完整 Git diff 与停止原因。

## 源码结构

- `src/settings.py`：加载配置与环境变量
- `src/dataset.py`：题目加载与 SWE-bench 变体映射
- `src/workspace.py`：按 `base_commit` 准备代码，实现 search/read/edit/run 与 git diff
- `src/llm.py`：模型调用与工具 schema
- `src/tools.py`：参数检查、工具执行与日志字段组装
- `src/harness.py`：`build_context`、主循环、逐步日志、补丁与状态保存
- `src/logger.py`：JSONL 读写与指标计算
- `src/improve.py`：RSI 改进函数
