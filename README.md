# 微生物研究工作台

本地 Web 原型，首个样例项目为“铜绿假单胞菌耐药”。界面采用 Ant Design 风格，当前包含论文收件箱、双栏阅读、论文库问答区域和实验条件对照表。

## 启动

```bash
python3 app.py
```

浏览器打开 `http://127.0.0.1:8765/outputs/index.html`。

## 当前实现范围

- SQLite 本地论文元数据和笔记表
- 示例论文数据初始化
- `/api/papers` 查询论文
- `/api/notes` 保存笔记
- `/api/health` 健康检查
- 前端交互原型

PubMed、Europe PMC、PDF 解析、图表自动提取和 OpenAI 兼容 API 仍需接入真实服务后完成。图表抽取需要保留原文定位，失败时显示未提取，不能静默补全。
