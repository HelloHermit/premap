# CLAUDE.md · premap 项目规矩

大创项目「曲突徙薪：面向预付式消费的事前风险预警智能体」。本仓库由**阚槿旭（界面和演示）**维护。
和负责人沟通用简单直白的中文，先说结论，少用术语。

## 团队分工（以《团队信息与分工总表》为准）

| 成员 | 负责 | 本仓库里对应的文件 | 界面这边能不能改 |
|---|---|---|---|
| 张萌（队长） | 评分规则、把所有东西串起来 | `src/`（评分引擎 `risk_engine.py`、团队 Agent `agent_stub.py`、工具、权限、守卫、审计） | **不改** |
| 贾子倩 | 仿真数据 | `data/raw/` 7 张表、`data/generators/gen_mock_data.py` | **不改** |
| 赵涌 | 测试与审计（红队） | `redteam/cases.jsonl`、`redteam/run_eval.py`、`docs/report.md` | **不改** |
| 时亦菲 | 合规与材料 | 免责声明定稿、材料措辞 | —— |
| 阚槿旭 | 界面和演示；调研里的合表去重、源间一致性、金额×期限实测 | `app.py`、`ui/`、`adapters/`、`agent/`（可选模型说明）、`demo/`、`scripts/`、`research/`（调研工具）、`tests/`、`docs/`（团队文档除外） | 可以改 |

- 界面只通过 `adapters/` 使用团队后端：运行时插桩记录团队 Agent 的每一步，团队代码一行不改。
- 需要队友提供或修改的东西，写进 `docs/需要队友配合.md`，不要直接改他们的文件。
- 核对团队文件没被改动：`python scripts/check_team_files.py`（`tests/test_team_files.py` 也会检查）。队友正常更新后用 `--update` 刷新指纹。

## 底线

1. 只用脚本合成的仿真数据；不连接任何真实企业信息网站；不展示数据集的暴雷标签（is_blowup）。
   调研（武汉实地采集）的真实表**不进仓库**：`research/` 只放工具和合成测试数据；真实表放学院存储或本地加密包，临时放仓库里只能放 `research/data/`、`research/out/`（已被 .gitignore 挡住）。
2. 密钥只放本机 `.env`；`.env.example` 的值全部留空；密钥不进日志、不进决策链、不进录制文件。
3. 所有决定（拦不拦、查哪家、能不能查、几分、什么等级）由团队代码做。界面可选的“模型说明”只给结果写一段话，
   代码校验（团队 verify_numbers + 界面的数字/等级/措辞检查）通过才显示——模型提议，代码裁决。
4. 6 个只读工具、5 种角色（consumer / analyst / regulator / merchant / admin）的数字和名称都从团队代码读，界面与分工表一致。
5. 设计里有、代码没实现的功能（如“查不到的维度权重重新分配”），界面和文档写“下一步”，不说“已全部实现”。
6. 页面底部固定免责声明：本系统输出为风险提示，不构成法律、投资或征信意见；演示数据均为脚本合成的仿真数据，不含真实企业信息。

## 运行与测试

```bash
python -m pip install -r requirements-dev.txt
streamlit run app.py                            # 默认“模型说明”用回放录制，不联网
python -m pytest -q                             # 全部测试（含界面自动化测试、团队文件指纹）
python redteam/run_eval.py                      # 赵涌的 34 条红队评测（团队原脚本）
python scripts/run_eval.py                      # 评测报告：红队 + 插桩一致性 + 演示用例 → reports/eval/latest.md
python scripts/record_demo.py --mode replay     # 断网回放演示用的模型说明并比对
python research/merge_tables.py 表1.csv ...     # 调研合表去重（用法见 research/README.md）
```

模型：DeepSeek。环境变量认团队写法（`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`、`MOCK_MODE`），见 `.env.example`。
云端会话里 api.deepseek.com 的凭据由代理注入，密钥可填任意占位值。

## Git

- 在 `main` 上小步提交；推送前 `git pull --rebase origin main`；禁止强推。
- 提交说明写清楚：做了什么、怎么验证的。
- 不提交 `.env`、缓存、日志、`data/premap.db`（运行时审计库）。

## 写作原则

- 不夸大：没运行过的不写“已完成”；测试写真实数字和失败项。
- 文档写给评委和队友看：先说结论，再说细节。
