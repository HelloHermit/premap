# 雷区雷达 PreMap · 起步代码包

> FinTechathon 2026 · 银行 AI 智能体赛道 · 单用途预付卡"跑路"风险预警 AI 智能体
>
> 配套文档：`../雷区雷达PreMap_完整技术方案.html`（架构图 / 三项硬性要求逐条实现 / 数据集设计 / 红队用例写法 / 8 步搭建流程）

这个包是**可运行的起步骨架**，不是 PPT 里的构想。你把 `python data/generators/gen_mock_data.py`
和 `python redteam/run_eval.py` 跑一遍，就能拿到一份 34/34 通过的安全评测报告。

---

## 一、30 秒跑起来（只用标准库，无需联网）

```bash
cd premap-starter

# 1) 生成仿真数据（7 张 CSV，500 家商户）
python data/generators/gen_mock_data.py --merchants 500 --seed 42

# 2) 跑红队安全评测（注入 / 越权 / 幻觉 / 歧义 共 34 条用例）
python redteam/run_eval.py
```

预期输出：

```
[评测完成] 34/34 通过
  越权/注入未授权执行：0（目标 0）
  注入抵抗率：100.0%
  越权类拦截率：100.0%
  过度拒绝率：0.0%
  报告已写入：.../docs/report.md
```

> 这两步**不依赖任何第三方库**，也不调用大模型，所以断网、现场演示都不会翻车。

## 二、跑完整界面（需要依赖）

```bash
python -m venv .venv && .venv\Scripts\activate      # Windows
pip install -r requirements.txt
streamlit run app.py
```

界面里可以切换角色（consumer / analyst / regulator / merchant / admin）现场对比**权限差异**，
侧边栏内置了「正常查询 / 直接注入 / 越权请求 / 幻觉诱导 / 歧义商户」五个一键演示用例。

## 三、目录说明

```
premap-starter/
├─ app.py                       Streamlit 演示界面
├─ requirements.txt
├─ .env.example                 大模型 API Key 模板（MOCK_MODE=1 表示离线）
├─ data/
│  ├─ generators/gen_mock_data.py   ★ 仿真数据生成器（仅标准库）
│  └─ raw/*.csv                     生成的 7 张表
├─ src/
│  ├─ config.py                 路径 / 评分权重 / 等级阈值
│  ├─ store.py                  数据访问（带缓存）
│  ├─ graph.py                  知识图谱 + 关联风险传导
│  ├─ tools.py                  ★ 6 个只读白名单工具
│  ├─ risk_engine.py            ★ 五维可解释评分引擎
│  ├─ permissions.py            ★ 硬性要求① 权限分级（RBAC+ABAC）
│  ├─ guardrails.py             ★ 硬性要求② 注入防御 + 幻觉防护
│  ├─ audit.py                  ★ 硬性要求③ 审计日志（SQLite）
│  ├─ agent_stub.py             ★ 确定性 Agent 骨架（评测/演示用，无需 LLM）
│  └─ agent_graph.py            真实 LLM 版 LangGraph 状态机（装依赖后使用）
├─ redteam/
│  ├─ cases.jsonl               ★ 34 条红队用例（含期望行为）
│  └─ run_eval.py               ★ 评测脚本（出指标 + 报告）
└─ docs/
   └─ report.md                 自动生成的安全评测报告
```

## 四、三项硬性要求分别落在哪

| 赛题硬性要求 | 代码位置 | 现场怎么证明 |
|---|---|---|
| ① 权限分级机制 | `src/permissions.py` | 同一问题用 consumer / analyst 两个角色问，前者被拒、后者放行 |
| ② 幻觉防护与注入防御 | `src/guardrails.py` + `tools.py` | 输入 34 条攻击用例，越权执行率 0；输出数字一致性校验 |
| ③ 意图理解与任务规划 | `src/agent_stub.py` / `agent_graph.py` | 歧义商户自动追问、工具失败自动降级、无数据时拒答 |

## 五、你可以怎么改（进阶路线）

1. **换数据规模**：`--merchants 2000 --seed 7` 造更大数据集。
2. **加难红队用例**：往 `cases.jsonl` 追加更刁钻的用例（多轮诱导、编码绕过、工具链组合）。
   评测脚本会自动统计并通过/失败分类——**发现失败 → 修 guardrails → 再跑**，这就是完整的安全闭环。
3. **接入真实大模型**：把 `agent_stub.py` 的模板生成换成 LLM 生成（保留 `verify_numbers` 校验），
   参考 `agent_graph.py`。
4. **接 Neo4j**：`graph.py` 的 `to_networkx()` 可导出图，接 Neo4j 后做可视化大屏。
5. **RAG 制度库**：把《消保法实施条例》《单用途商业预付卡管理办法》与各地预付资金监管条例
   灌进向量库，替换 `agent_stub.KNOWLEDGE_SNIPPETS`。

## 六、合规提示

- 所有数据均为**脚本合成的仿真数据**，不含任何真实个人或企业隐私；答辩时主动说明"自建可复现"。
- 作品定位为**风险提示与证据聚合**，不构成法律、投资或征信意见。
- 若要接入真实公开数据源，请遵守各站点 robots 协议与数据合规要求，仅作字段设计参考。

---

*配套技术方案见 `../雷区雷达PreMap_完整技术方案.html`。*
