# CLAUDE.md · premap 项目规矩

大创项目「曲突徙薪：面向预付式消费的事前风险预警智能体」。本仓库由**界面与演示负责人**维护。
和负责人沟通用简单直白的中文，先说结论，少用术语。

## 分工边界（最重要）

| 模块 | 负责人 | 本仓库能不能改 |
|---|---|---|
| 评分引擎 | 张萌 | **不改**。界面只通过 `adapters/scoring.py` 调用 |
| 数据生成（data/raw/ 7 张仿真表） | 贾子倩 | **不改**。界面只通过 `adapters/data_source.py` 只读 |
| redteam/ 34 条红队用例 | 赵涌 | **不改**。评测脚本只读 |
| 界面（app.py、ui/）与演示（demo/、scripts/、agent/ 编排、docs/） | 界面与演示负责人 | 可以改 |

需要队友提供或修改的东西，写进 `docs/需要队友配合.md`，不要直接改他们的文件。

`standin/` 是 premap-starter 到位前的**临时替身**（替身数据 + 替身评分），只为让界面能跑；
正式数据和评分到位后，通过 `adapters/` 切换过去，替身不再作为正式结果展示。

## 底线

1. 只用脚本合成的仿真数据；不连接任何真实企业信息网站；界面上不出现真实企业名称。
2. 密钥只放本机 `.env`；`.env.example` 的值全部留空；密钥不进日志、不进决策链、不进录制文件。
3. 模型提议，代码裁决：分数、等级、权限、能调哪些工具都由代码决定；模型输出只是候选。
4. 回复里的数字必须来自工具结果（事实校验）；对不上就用代码模板重写。
5. 工具全部只读（6 个），角色 5 种（consumer / analyst / regulator / merchant / admin），界面数字与分工表一致。
6. 设计里有、代码没实现的功能（如“查不到的维度权重重新分配”），界面和文档写“下一步”，不说“已全部实现”。
7. 页面底部固定免责声明：本系统输出为风险提示，不构成法律、投资或征信意见；演示数据均为脚本合成的仿真数据，不含真实企业信息。

## 运行与测试

```bash
python -m pip install -r requirements-dev.txt
streamlit run app.py              # 默认回放模式，不联网
python -m pytest -q               # 单元测试 + 界面自动化测试
python scripts/record_demo.py --mode replay   # 断网回放五个演示用例并比对
python scripts/run_eval.py        # 评测：演示用例 + redteam/ 用例 → reports/eval/latest.md
```

模型：DeepSeek（`PREMAP_MODEL_*` 环境变量，见 `.env.example`）。云端会话里 api.deepseek.com 的凭据由代理注入，密钥可填任意占位值。

## Git

- 在 `main` 上小步提交；推送前 `git pull --rebase origin main`；禁止强推。
- 提交说明写清楚：做了什么、怎么验证的。
- 不提交 `.env`、缓存、日志。

## 写作原则

- 不夸大：没运行过的不写“已完成”；测试写真实数字和失败项。
- 文档写给评委和队友看：先说结论，再说细节。
