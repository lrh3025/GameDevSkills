# 修订记录

每个角色单独维护一个 JSONL 文件。每个阶段使用稳定名称，例如 concept、views、mesh、look、rig、skin、motion.run、export、unity。若修改装备需要单独追踪可细分阶段。每次只由一个进程写入。保留旧文件，修订件用新路径。只在本地可信的任务目录使用。

用 [handoff.py](../scripts/handoff.py) 记录产物摘要及实际依赖。--file 和 --parent 可重复。已有图作为入口时直接登记输入，略过未执行阶段。仅把已确认取代上一版的文件或已决定继续使用的工作版本登记为当前版本，未选中的候选保持独立。说明中写清工作稿、用户判定和仍需核实的项目。

```powershell
python scripts/handoff.py record --ledger history.jsonl --stage concept --file concept-r001.png --file brief-r001.md
python scripts/handoff.py record --ledger history.jsonl --stage views --file sheet-r001.png --parent concept
python scripts/handoff.py check --ledger history.jsonl --stage views
```

再次记录 concept 后，即使旧文件还在，views 及依赖它的后续阶段也会过期。脚本同时检查磁盘文件内容，旧文件丢失或被覆盖也会报告。CURRENT 仅表示与已登记的输入一致。STALE 表示应复核并登记新版本。命令返回 0 为已登记或一致，1 为过期，2 为调用错误或无法交接。登记依赖时不要遗漏真实输入，特别是独立纹理、Avatar 来源、动作文件和导入配置。脚本不会自动识别未声明的依赖，也不会授予审核通过状态。
