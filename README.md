# NJU_DL_Course_Work · 代码智能体运行框架（V0 基础版）

南京大学软件学院深度学习作业：按需求设计方案、编写代码并检查结果的 Harness，基于 OpenAI 兼容接口与 function calling 工具调用。正式评测数据集为 SWE-bench Lite。

## 依赖与安装

Python 3.10+，需要 git。

```bash
pip install openai python-dotenv
```

若要从 HuggingFace 直接加载 SWE-bench 变体，另需 `pip install datasets`。

## 环境变量

在项目根目录创建 `.env` 并填写（提交的压缩包中不要包含 `.env`）：

| 变量名 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | 模型 API 密钥，必填 |
| `OPENAI_BASE_URL` | OpenAI 兼容接口地址，默认 `https://api.stepfun.com/v1`（阶跃星辰 Step） |
| `IMPROVE_MODEL` | 可选，RSI 改进阶段使用的模型名，留空则沿用 `config.json` 的 `model` |

## 配置

`config.json` 三个版本共用：

- `model`：模型名
- `params`：传给聊天接口的参数对象
- `limit`：每题工具调用上限（正整数）
- `metric`：过程指标名，内置 `repeat_reads`（相同位置与哈希的成功读取，从第二次起计为重复）

## 题量划分与结果口径

正式评测数据集为 SWE-bench Lite（300 题），由 `splits.json` 以固定种子 `seed=42` 确定性切成互不重叠的三批：

| 批次 | 题数 | 运行版本 |
| --- | --- | --- |
| `dev_round_1` | 30 | V0 |
| `dev_round_2` | 30 | V1 |
| `test` | 240 | V0、V2 |

因此正式运行的 `results.jsonl` 共 30 + 30 + 240 + 240 = **540 行**（V1 不跑测试题）；`runs.jsonl` 按实际步数逐行记录。可运行 `python -m src.pipeline export` 导出三批题单到 `datasets/splits/`，全部跑完后用 `python -m src.pipeline merge` 合并日志与结果。

## 运行

按指定版本运行一道题，日志 `runs.jsonl` 与结果 `results.jsonl` 写入 `--output-dir`：

```bash
python run.py --instance-id pvlib__pvlib-python-1764 --version V0 \
    --split dev_round_1 --output-dir runs/v0_dev
```

`--split` 可选 `dev_round_1` / `dev_round_2` / `test`，会按 `splits.json` 校验题号是否属于该批。

`--dataset` 默认为 `lite`（SWE-bench Lite，正式评测题单），也可指向本地 JSONL 题目文件（每行含 `instance_id`、`repo`、`base_commit`、`problem_statement`），或填其他 HuggingFace 变体名 `verified`、`multilingual`、`multimodal`、`full`。`--repo-cache` 指定项目代码克隆缓存目录，`--limit` 可临时覆盖调用上限，`--time-budget` 可设单题时间预算（秒）。

## 源码结构

- `src/settings.py`：加载配置与环境变量
- `src/dataset.py`：题目加载与 SWE-bench 变体名映射
- `src/workspace.py`：按 `base_commit` 准备代码，实现 search/read/edit/run 与 git diff
- `src/llm.py`：模型调用与工具 schema
- `src/tools.py`：参数检查、工具执行与日志字段组装
- `src/harness.py`：`build_context`、主循环、逐步日志、补丁与状态保存
- `src/logger.py`：JSONL 读写与指标计算
- `src/batch.py`：并发批处理入口（每题独立 worktree 与独立 results，最后汇总）
- `src/pipeline.py`：题单导出与 runs/results 合并
- `src/improve.py`：RSI 改进函数骨架

## 并发运行

```bash
python -m src.batch --split dev_round_1 --version V0 \
    --output-dir runs/v0_dev_round_1 --workers 3 --limit 30 --time-budget 900
```

每题使用独立 git worktree（同 repo 只克隆一次），日志写到 `output_dir/tasks/<instance_id>__<version>/`，互不冲突；全部完成后由 `merge_outputs` 汇总为 `runs.jsonl` 与 `results.jsonl`。`--workers` 默认 3、上限 5，对应阶跃星辰 V0 档位（累计充值 <¥100）的并发上限 5，留余量防 429；账户提额后可调高。
