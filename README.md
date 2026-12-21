# IntentAtlas · SQLite 版

本地 Python 项目结构索引、逐层浏览和字面搜索。需要 Python 3.11+、Pydantic 2 和标准库 sqlite3。未包含 MCP、自动业务职责识别或源码片段命令。

## 从旧版升级（Windows PowerShell）

本包为独立源码副本，**不带任何项目状态**。不要把旧数据删除或重新 init。先退出正在使用旧项目的进程；升级期间不要同时用旧版写 JSON。建议把压缩包解压到空的临时目录，将其中 project-org 放到原目录旁边，再按下列步骤切换。请先确认原项目与上传时一致；如果后来改过源码，请先合并差异。以下路径均指 D:\IntentAtlas 下的目录。备份和目标目录必须尚不存在。先激活 pytorch 环境。

```powershell
cd D:\IntentAtlas
# 此时原目录为 project-org，解压得到的新目录已改名为 project-org-sqlite
if (Test-Path .\project-org-before-sqlite) { throw 'Backup already exists' }
if (!(Test-Path .\project-org-sqlite\pyproject.toml)) { throw 'Check extraction path' }
if (!(Test-Path .\project-org\.intentatlas\graph.json)) { throw 'Missing original JSON' }
if (Test-Path .\project-org\.intentatlas\graph.sqlite3) { throw 'Already migrated; do not restart' }
if (Test-Path .\project-org-sqlite\.intentatlas) { throw 'Use a clean extraction' }
Copy-Item .\project-org\.intentatlas .\project-org-sqlite\.intentatlas -Recurse -Force -ErrorAction Stop
Rename-Item .\project-org project-org-before-sqlite -ErrorAction Stop
Rename-Item .\project-org-sqlite project-org -ErrorAction Stop
cd .\project-org
python -m pip install -e .
if ($LASTEXITCODE) { throw 'Installation failed' }
python -m unittest discover -s tests/unit -p "test_*.py" -q
if ($LASTEXITCODE) { throw 'Tests failed' }
intentatlas migrate --project "$PWD"
if ($LASTEXITCODE) { throw 'Migration failed' }
intentatlas check --project "$PWD"
if ($LASTEXITCODE) { throw 'Check failed' }
intentatlas sync --project "$PWD" --dry-run
```

上传样本迁移后应见 verified_by_id=true、361 节点、360 边；请以本机原始数据为准。预览 blocked=false 后再执行：

```powershell
intentatlas sync --project "$PWD" --revision 0
intentatlas sync --project "$PWD"
intentatlas check --project "$PWD"
intentatlas browse --project "$PWD" --limit 5
intentatlas search PythonParser --project "$PWD" --type class
intentatlas backup .intentatlas\snapshot-01.sqlite3 --project "$PWD"
intentatlas export .intentatlas\review-01.json --project "$PWD"
```

第二次同步应为 unchanged、saved=false、parsed_files=0（期间源码不变）。新代码会增加节点，不能用同步后的数量判断迁移。若已有 Git 仓库或本地独有文件，优先在原仓库的备份分支合并源码差异，保留 .git、.intentatlas 与未提交工作，不要用新目录替换仓库。新项目才用 intentatlas init --project 已存在的根目录。

## 数据与恢复

主库 .intentatlas/graph.sqlite3。migrate 是一次性显式转换，检查旧 JSON v1/v2，在旁边构建临时库，重开后检查完整性、关系、计数、逐 ID 模型等价，最后用同一文件系统的硬链接无覆盖发布。要求本地文件系统支持硬链接（如 NTFS）；不支持时失败，不覆盖旧文件。原 graph.json 停留在迁移前；不会双写。只读命令不迁移，重复 migrate 拒绝覆盖。

backup 用 SQLite 在线备份 API；export 输出按 UUID 排序的 v2 JSON，包含结构和设计知识，不含修订号和解析缓存。都要求新的输出路径。请另存备份到独立位置。恢复演练：关闭全部进程，在独立空目录创建 .intentatlas，复制备份并命名为 graph.sqlite3，运行 check --project 该目录；若用导出 JSON，命名为 graph.json，先 migrate 再 check。不要在活动数据库上直接覆盖文件。确认恢复数据后才切换目录。若要退回升级前版本，先保留新目录和其全部数据，关闭进程，把新目录改为其他名称，再把 project-org-before-sqlite 改回 project-org，重新安装旧版。旧 JSON 不含迁移后的修改。

## 访问和性能边界

- browse / nodes / search / show --edges 后续页保持原查询参数，附上 --offset 上页的next_offset --revision 上页的revision。图变化时 revision_conflict，重新从首页读取。深 offset 有跳过成本。show --full 读取一个完整节点，nodes --all、check、backup、export 为显式全量操作。
- sync --revision N 要求基于 N 版；扫描解析不持有写锁，提交用 BEGIN IMMEDIATE，冲突请重读，storage_busy 表示等待约 3 秒仍未取得锁。sync --details 重新扫描，并非固定的报告快照。默认回滚日志模式，单写者。源文件扫描不是原子快照。
- 初次同步建立解析缓存，以后仍遍历目录、读取受支持文件并校验 SHA-256，按文件读取变动符号和祖先链；全项目文件/目录元数据、诊断和变更集仍占内存。未观察到的声明保留；重命名、移动需复核。目录挂接只自动修正旧的、无说明、proposed 的根至文件关系。
- Python API：build_repository(...).queries(...) 提供有界读取；写入使用 transaction(expected_revision) 与增量接口。旧全图 save 不再是主库 API。离线 load、原内存算法和 JSON 适配器保留用于兼容验证。
- 安装后运行 python benchmarks/records.py。见 docs/benchmark.jsonl。合成图每档一次，含宽层和跨节点关系，只有一个真实源文件。计时不含建库、解释器启动；查询不含打开连接。python_peak_kib 仅为 tracemalloc 追踪的 Python 分配，非进程总内存。没有真实十万文件仓库或 Windows 性能承诺。
