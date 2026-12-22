# 可选的 Unity FBX 检查

先定位目标工程的 Unity 版本、渲染管线、模型、分离或内嵌的动画片段、Avatar 来源和导入设置。仅交付 Blender 或 GLB 时不要把源文件回读写成 Unity 验收。下面的探针只接受 FBX 作为模型和动作输入。GLB 走项目实际采用的导入器另测。

[unity_probe.py](../scripts/unity_probe.py) 使用 Python 3.10+ 和本机可用的 Unity 编辑器，在全新的临时工程中调用 [CharacterProbe.cs](../scripts/CharacterProbe.cs)，保留报告后清理临时工程。只在用户要求验证时运行。工作目录为技能根，变量使用实际绝对路径和未占用的报告目录。

```powershell
python scripts/unity_probe.py --unity $unity --model $model --clip $run --rig generic --loop Run --limit 4 --samples 9 --out $newDir
```

- 指定实际动作名，内嵌动作省略 `--clip`。可重复传入 `--clip`、`--loop`、`--once` 和 `--extra`。外部依赖支持 .mat、.png、.jpg、.jpeg、.tga。保留相邻 .meta 以复用导入设置和 GUID，避免同名文件与 GUID 冲突。缺少 .meta 时注明使用了默认导入行为。
- `--rig humanoid` 或 `--rig generic` 核对预期类型，省略时自动记录。按需通过 `--urp-version` 传准确的数字版本，Unity 可能解析包依赖。不要改动正在使用的内容工程。确认许可、包依赖和批处理可用。
- 检查 inputs.json、result.json、unity.log。退出码 0 为指定检查完成，2 为有警告需复核，1 为错误。检查 Avatar、骨和绑定矩阵、最大权重数、未加权顶点、材质与着色器、循环标志，以及各片段是否采到预期形变。
- PlayableGraph 与 BakeMesh 抽样只能说明这些时刻的局部形变。另按任务要求在目标工程验证比例朝向、重定向、材质贴图、挂点、Animator 转场、事件、根运动和实际镜头。区分临时工程、真实项目、真机三层证据。
