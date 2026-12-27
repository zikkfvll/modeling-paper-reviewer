<p align="center"><img src="web/mark.svg" alt="" width="64"></p>
<h1 align="center">数模审稿室</h1>
<p align="center">本机运行的数学建模论文审稿网页 · 中文报告 · 原文回查 · 可复算的审稿意见</p>

选择一份 **论文 PDF**，可再加一份 **赛题 PDF**。点击「开始审稿」后，程序会自动核查数值与单位、按题面对照论文、审读正文和候选图表，并从建模、创新、论证、表达四个角度提出答辩问题和改稿建议。点页码可以在同一窗口核对原稿。支持导出 Markdown、JSON 和 PDF。

> **[直接阅读示例报告](examples/review.md)**　[查看结构化证据](examples/review.json)
>
> 这份虚构渡船案例由[脚本](src/example.py)生成，用本地模型实跑。启动网页后可以点「查看示例报告」，无需先下载模型。点「载入样稿试审」可以用当前设备重新审稿。

## 它会怎样审一篇稿子

虚构样稿称，三艘船每天各跑一趟，每趟最多装 120 套补给品，4 天能送完 1,800 套。点击报告中的第 2 页，可以看到图上最后一根柱子只到 1,440。

- **复算运力**　每天最多 3 × 120 = 360 套。4 天最多送达 1,440 套，还差 360 套。在没有库存和其他渠道的条件下，至少需要 5 天。若停航一天，原期限内最多送达 1,080 套。
- **核对推荐方案**　第 3 页列出的 Bay 和 Cove 都写了 4 天，后者便宜 50 美元。这两个方案都要先满足运力约束，再讨论成本和可靠性。
- **追问验证方法**　文中说用同一测试集挑选参数、报告最终误差。应冻结参数，用未参与选参的记录重测。只用平静天气下的记录也难以判断风暴下的表现。

数字核验、模型意见、未能定位的内容分开标注。报告中的页码按 PDF 物理页计算，封面算第 1 页。模拟评议不预测奖次。

## 本机启动

建议先安装 [Poppler](https://poppler.freedesktop.org/)，确保 `pdftotext`、`pdftoppm`、`pdfinfo` 在 PATH 中。使用 Git 获取项目，或在 GitHub 下载 ZIP 后解压。

```bash
git clone https://github.com/zikkfvll/modeling-paper-reviewer.git
cd modeling-paper-reviewer
```

### Apple 芯片 Mac 上的自动深审

深审使用 [Qwen3.5 4B 的 MLX 四位量化版本](https://huggingface.co/mlx-community/Qwen3.5-4B-4bit)。需要原生 arm64 环境、Python 3.12 和可用的 Metal。安装依赖和约 3.06 GB 权重需要联网，日常审稿使用本地文件，无须 API 密钥。

```bash
brew install python@3.12 poppler
zsh 安装深审.command
zsh 启动审稿室.command
```

已装好依赖时可以直接双击 **启动审稿室.command**。打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)，顶部应显示「本机模型已就绪」。保留终端窗口，用 Control+C 停止服务。端口被占用时运行 `zsh 启动审稿室.command --port 0`，按终端打印的地址进入。

安装器使用项目内的 `.venv` 与 `.models/qwen`。下载固定版本的权重及配置并核对 SHA-256，支持断点续传。若安装中断可重新运行安装器。以下命令可校验权重并实际生成一次短回答。

```bash
.venv/bin/python -B scripts/doctor.py --inference
```

### 快速核查与示例

使用 Python 3.9 或更新版本和 Poppler 即可，无需安装 MLX。macOS 可用 `brew install poppler`，Debian 或 Ubuntu 对应软件包为 `poppler-utils`。在 Windows 上请把 Poppler 的可执行文件目录加入 PATH，并将下方的 `python3` 换成可用的 Python 命令。

```bash
python3 -B scripts/doctor.py
python3 -B src/server.py
```

不具备本地推理条件时，网页会选择「快速核查」。仍可审查论文、查看逐页索引、回查原稿和打开预生成样例。PDF 报告直出需要 ReportLab 和支持的中文字体，缺少时可使用浏览器打印，另有 Markdown、JSON 下载。字体探测见 [pdf_report.py](src/pdf_report.py)。

## 审稿流程与边界

| 环节 | 做什么 | 需要注意 |
| --- | --- | --- |
| 建立索引 | 读取物理页、图表标题、公式编号、引用与重复数字 | PDF 的上下标、多栏、扫描图可能丢失或错序 |
| 规则复算 | 检查可识别的算式、换算、占比、变化率、加权和、表格合计、交付上限与双目标比较 | 保留原单位和显示精度。无法可靠匹配的式子可能跳过 |
| 自动深审 | 分段读取正文，检索每项要求的对应摘录，再对重点主张提出反例和修改办法 | 最多对照 18 项、深入检验 9 组候选主张。未检索到证据不代表论文漏答 |
| 图表与交叉核对 | 视觉模型查看候选页，每页至多选一处。明确的费用与工期表按原生文字层重新排序 | 图像读数需回查原页。特定双参数运输热图另做两次 OCR，读数不直接判错 |
| 模拟评委 | 从四个维度生成有引文的评议、追问和改稿建议 | 小模型可能误读、漏读或误拦合理质疑。会显示未完成部分与覆盖页数 |
| 统一报告 | 逐问项关联已命中的检查与页码，保留证据摘录和文件校验值 | 已知冲突优先展示可复算证据。单项核验不能证明整问已完整回答 |

「确定矛盾」只针对明确的原文前提与可复算结果。「条件结论」需要先核实前提。「待核实」请回到原文或数据确认。「证据不足」说明未能可靠提取。「复算相容」仅表示当前检查没有排除该结果。模型解释与图像读数仍可能出错。

[运输模型扩展](src/transport.py)只在运力定义、公式、表头和相关假设匹配时启用。其他模型主要依靠通用核验与语义审读。程序不运行论文里的代码，不会自动复现任意求解器或全部仿真实验，也不联网核实参考文献真伪。

## 命令行

```bash
# 用虚构题面和论文进行快速核查
python3 -B src/review.py --demo --rules

# 正常深审，题面可以省略
.venv/bin/python -B src/review.py "论文.pdf" --problem "题面.pdf" --out "runs"

# 在本地目录生成可单独查看的虚构 PDF
python3 -B src/example.py "local/sample"
```

默认请求深审。`--rules` 只执行规则，`--no-vision` 跳过图像复核，`--no-ocr` 关闭本机 Vision 文字识别。安装了 macOS 命令行开发工具时，会尝试为文字很少的页面补充 OCR。命令行每次在输出目录下生成独立子目录。退出码 2 表示输入或处理失败，3 表示模型深审失败且已保存规则报告。请同时查看报告的状态和覆盖信息。

## 隐私与文件

- 服务仅监听 `127.0.0.1`，为个人本机使用设计。GitHub 仓库供下载程序。不要把该服务反向代理到公网，也不要在共享账户中处理保密稿。
- 网页将文件传给同一台电脑上的 Python 进程。每次最多一篇论文（60 页、32 MiB）和一份题面（20 页、12 MiB），一次运行一个任务。可以先读规则结果，过程中可取消。
- 清除任务、服务正常退出或已完成任务闲置约 30 分钟会删除相应临时副本。刷新页面会丢失报告入口。异常断电或强制终止可能留下系统临时文件。
- 自行下载的文件、命令行报告不会自动清除。它们可能包含原文、文件名和文档校验值。请保存在仓库外或被忽略的目录中，提交前检查文件清单。不要在公开 issue 中附上真实稿件或私有报告。
- 推理阶段设置离线环境变量，按本地路径加载模型，禁用远程模型代码。PDF 解析和模型推理都不是安全沙箱。请更新系统和 Poppler，谨慎处理来历不明的文件。

## 验证与项目结构

详见[验证记录与误报、漏报边界](docs/validation.md)。基础测试无需模型。

```bash
python3 -B -m unittest discover -s tests
python3 -B tests/evaluate.py
python3 -B tests/evaluate.py --challenge
# 复测 148 份合成 PDF，需要 ReportLab、中文字体和 Poppler
.venv/bin/python -B tests/evaluate.py --pdf
.venv/bin/python -B tests/evaluate.py --semantic
```

- [web](web) 包含网页、原页查看、筛选、任务控制和导出。
- [server.py](src/server.py) 与 [worker.py](src/worker.py) 负责本机请求和临时任务。
- [review.py](src/review.py)、[evidence.py](src/evidence.py) 和 [bounds.py](src/bounds.py) 负责读稿、复算和可行性检查。
- [deep.py](src/deep.py)、[corpus.py](src/corpus.py)、[local_model.py](src/local_model.py) 和 [reconcile.py](src/reconcile.py) 负责全文分段、模型审读、证据定位与结论核对。
- [scripts](scripts) 包含安装诊断、模型清单和从虚构材料重新生成样例的工具。
